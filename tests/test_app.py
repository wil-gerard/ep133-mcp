import fcntl
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from ep133_mcp.app.api import Api
from ep133_mcp.device.session import lock_path


@pytest.fixture
def ports(monkeypatch, tmp_path):
    """The MIDI port names the app sees, as [outputs, inputs]; both start with the EP-133."""
    import mido
    names = [['EP-133'], ['EP-133']]
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    monkeypatch.setattr(mido, 'get_output_names', lambda: names[0])
    monkeypatch.setattr(mido, 'get_input_names', lambda: names[1])
    return names


def test_connected_before_any_tool_has_used_the_device(ports):
    assert not lock_path().exists()
    assert Api().connection() == 'connected'


@pytest.mark.parametrize('outputs, inputs', [([], []), (['EP-133'], []), (['Other'], ['Other'])])
def test_unplugged_without_both_ports(ports, outputs, inputs):
    ports[:] = [outputs, inputs]
    assert Api().connection() == 'unplugged'


def test_port_being_removed_has_no_name(ports):
    ports[:] = [[None], [None]]
    assert Api().connection() == 'unplugged'


def test_busy_only_while_another_tool_holds_the_device(ports):
    lock_path().parent.mkdir(parents=True)
    with lock_path().open('a') as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert Api().connection() == 'busy'
    assert Api().connection() == 'connected'


def test_checking_does_not_take_the_device(ports):
    """A tool may open the EP-133 at any moment, so looking must never hold its lock."""
    lock_path().parent.mkdir(parents=True)
    lock_path().touch()
    api = Api()
    assert api.connection() == 'connected'
    with lock_path().open('a') as mine:
        fcntl.flock(mine, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_unplugged_wins_over_a_stale_lock(ports):
    ports[:] = [[], []]
    lock_path().parent.mkdir(parents=True)
    with lock_path().open('a') as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert Api().connection() == 'unplugged'


def test_midi_is_first_asked_on_the_main_thread_before_the_window_runs(ports, monkeypatch):
    """macOS sends plug and unplug news to the thread that asks first; page calls run on brief ones."""
    webview = pytest.importorskip('webview')
    import threading

    import mido
    from ep133_mcp.app.__main__ import main
    asked, asked_before_start = [], []
    monkeypatch.setattr(mido, 'get_input_names', lambda: asked.append(threading.current_thread()) or [])
    monkeypatch.setattr(webview, 'create_window', lambda *a, **k: MagicMock())
    monkeypatch.setattr(webview, 'start', lambda: asked_before_start.extend(asked))
    main()
    assert asked_before_start[:1] == [threading.main_thread()]


def test_new_code_is_used_without_a_restart(monkeypatch):
    from ep133_mcp.app import api as module
    code = {'a.py': 1}
    monkeypatch.setattr(module, '_code', lambda: dict(code))

    class Newer(Api):
        def songs(self):
            return 'newer'

    def broken():
        raise SyntaxError
    api = Api()
    monkeypatch.setattr(module, '_newest_api', broken)
    assert api.update_if_changed(True) == ''                        # nothing changed
    code['a.py'] = 2
    assert api.update_if_changed(True) == '' and type(api) is Api   # half-written code
    monkeypatch.setattr(module, '_newest_api', lambda: Newer)
    assert api.update_if_changed(True) == ''                        # the same broken files are not tried again
    code['a.py'] = 3
    assert api.update_if_changed(False) == 'waiting' and type(api) is Api
    assert api.update_if_changed(True) == 'updated' and api.songs() == 'newer'
    assert api.update_if_changed(True) == ''


def test_code_that_does_not_load_leaves_the_old_code_in_place(monkeypatch):
    import sys

    from ep133_mcp.app import api as module
    before = dict(sys.modules)

    def fail(name):
        raise SyntaxError
    monkeypatch.setattr(module.importlib, 'import_module', fail)
    with pytest.raises(SyntaxError):
        module._newest_api()
    assert {k: v for k, v in sys.modules.items() if k.startswith('ep133_mcp')} == {
        k: v for k, v in before.items() if k.startswith('ep133_mcp')}


# ---- save and load ------------------------------------------------------------------------

@pytest.fixture
def ep(ports, monkeypatch, tmp_path):
    """The app with a pretend EP-133: project 7 plays the sound in slot 40, project 3 is open."""
    from contextlib import nullcontext

    from ep133_mcp.app import api as module
    from test_project_library import device
    d = device()
    monkeypatch.setenv('EP133_LIBRARY_DIR', str(tmp_path / 'library'))
    monkeypatch.setenv('EP133_JOURNAL_DIR', str(tmp_path / 'state/journal'))
    monkeypatch.setattr(module, 'DeviceSession', lambda: nullcontext(d))
    return Api(), d


def test_save_then_load_into_another_number(ep):
    api, d = ep
    saved = api.save_from_ep(7, 'Night drive')
    assert (saved['name'], saved['missing']) == ('Night drive', 0)
    before = d.tars[5]
    asked = api.load_to_ep(saved['id'], 5)
    assert asked['confirm'] and (asked['silent'], asked['different']) == (0, 0)
    assert d.tars[5] == before                      # asking writes nothing
    assert api.load_to_ep(saved['id'], 5, asked['confirm']) == {'loaded': True}
    assert d.tars[5] == d.tars[7]


def test_load_says_which_sounds_the_save_lacks(ep):
    api, d = ep
    d.slots.discard(40)
    saved = api.save_from_ep(7, '')
    assert saved['missing'] == 1
    assert api.load_to_ep(saved['id'], 5)['silent'] == 1
    d.upload_sample(40, 'something else', bytes(10))
    assert api.load_to_ep(saved['id'], 5)['different'] == 1


def test_open_project_is_not_replaced(ep):
    api, d = ep
    saved = api.save_from_ep(7, '')
    assert 'Project 3 is open' in api.load_to_ep(saved['id'], 3)['problem']


def test_unplugged_and_busy_are_said_plainly(ep, ports):
    api, d = ep
    from ep133_mcp.app import api as module
    from ep133_mcp.device import DeviceUnavailable

    def taken():
        raise DeviceUnavailable('held')
    module.DeviceSession = taken                    # the fixture puts the real one back
    assert api.save_from_ep(7, '')['problem'] == module.BUSY
    ports[:] = [[], []]
    assert api.save_from_ep(7, '')['problem'] == module.UNPLUGGED


def test_unplugged_while_sending_sounds_leaves_the_project(ep, ports):
    api, d = ep
    from ep133_mcp.device import DeviceTimeout
    saved = api.save_from_ep(7, '')
    d.slots.discard(40)
    asked, before = api.load_to_ep(saved['id'], 5), d.tars[5]

    def pulled(*a, **k):
        ports[:] = [[], []]
        raise DeviceTimeout('no response')
    d.upload_sample = pulled
    problem = api.load_to_ep(saved['id'], 5, asked['confirm'])['problem']
    assert 'came unplugged' in problem and 'was not changed' in problem and d.tars[5] == before


def test_no_new_code_and_no_second_job_while_working(ep):
    api, d = ep
    seen = []
    read = d.slot_pcm

    def during(slot):
        api._code = {'old': 1}
        seen.append((api.connection(), api.update_if_changed(True), api.progress()['text'],
                     'already' in api.save_from_ep(7, '')['problem']))
        return read(slot)
    d.slot_pcm = during
    assert 'id' in api.save_from_ep(7, '')
    assert seen == [('working', '', 'Reading sounds, 1 of 1', True)] and type(api) is Api
    assert api.connection() == 'connected'


# ---- make room ----------------------------------------------------------------------------

@pytest.fixture
def full(ep):
    """Project 7 is saved. It uses sound 40 alone, and shares sound 41 with project 2."""
    import struct

    from ep133_mcp.protocol.projects import pack_project, unpack_project
    api, d = ep
    d.slots.discard(16)                             # the pretend device has no details for it
    files = unpack_project(d.tars[7])
    files['pads/b/p01'] = files['pads/b/p01'][:1] + struct.pack('<H', 41) + files['pads/b/p01'][3:]
    d.tars[7] = pack_project(files)
    other = unpack_project(d.tars[2])
    other['pads/c/p01'] = files['pads/b/p01']
    d.tars[2] = pack_project(other)

    def delete(slot):
        d.slots.discard(slot)
        d.free += len(d.audio[slot])
        return True
    d.delete_slot = delete
    api.saved = api.save_from_ep(7, 'Night drive')
    return api, d


def edit(d, project, name, change):
    from ep133_mcp.protocol.projects import pack_project, unpack_project
    files = unpack_project(d.tars[project])
    files[name] = change(files[name])
    d.tars[project] = pack_project(files)


def refused(api, d, project=7, confirm=None):
    """Clearing is refused and writes nothing; the answer."""
    before = dict(d.tars), set(d.slots)
    answer = api.clear_from_ep(project, confirm)
    assert 'problem' in answer and (d.tars, d.slots) == before
    return answer


def test_clear_removes_the_project_and_only_its_own_sounds(full):
    api, d = full
    tars, slots, project = dict(d.tars), set(d.slots), d.tars[7]
    asked = api.clear_from_ep(7)
    assert (asked['name'], asked['remove'], asked['bytes'], asked['kept'], asked['kept_for']) == ('Night drive', 1, 400, 1, [2])
    assert (d.tars, d.slots) == (tars, slots)                       # asking writes nothing
    assert api.clear_from_ep(7, asked['confirm']) == {'cleared': True, 'removed': 1, 'freed': 400, 'free': d.free}
    assert d.slots == slots - {40}
    assert {n: t for n, t in d.tars.items() if n != 7} == {n: t for n, t in tars.items() if n != 7}
    assert 'already empty' in refused(api, d)['problem']
    back = api.load_to_ep(api.saved['id'], 7)                       # and the save brings it all back
    assert api.load_to_ep(api.saved['id'], 7, back['confirm']) == {'loaded': True}
    assert d.tars[7] == project and d.slots == slots


def test_clear_can_leave_the_sounds(full):
    api, d = full
    slots, asked = set(d.slots), api.clear_from_ep(7)
    done = api.clear_from_ep(7, asked['confirm'], True)
    assert done == {'cleared': True, 'removed': 0, 'freed': 0, 'free': d.free} and d.slots == slots
    assert 'already empty' in refused(api, d)['problem']


def test_clear_refuses_what_is_not_saved(full):
    import shutil

    from ep133_mcp.safety.project_library import library_root
    api, d = full
    shutil.rmtree(library_root())
    answer = refused(api, d)
    assert answer['save'] and 'not in your library' in answer['problem']


@pytest.mark.parametrize('name, change', [
    ('patterns/a01', lambda b: b[:-2] + bytes([25, 0])),            # one note a little longer
    ('pads/a/p07', lambda b: b[:16] + bytes([50]) + b[17:]),        # one pad quieter
    ('settings', lambda b: b[:-1] + bytes([1]))])
def test_clear_refuses_what_changed_since_the_save(full, name, change):
    api, d = full
    edit(d, 7, name, change)
    answer = refused(api, d)
    # Its only note: when that changes, nothing ties the project to the save any more.
    said = 'not in your library' if name == 'patterns/a01' else 'not the same as your save \u201cNight drive\u201d'
    assert answer['save'] and said in answer['problem']
    api.save_from_ep(7, '')
    assert api.clear_from_ep(7)['confirm']


def test_clear_refuses_when_the_save_lacks_a_sound_as_it_is_now(full):
    api, d = full
    d.samples[40]['sound.pan'] = 5                                  # same audio, other setting
    assert 'EP-133: loop.' in refused(api, d)['problem']
    d.samples[40].pop('sound.pan')
    assert api.clear_from_ep(7)['confirm']
    d.upload_sample(40, 'loop', bytes(400), 2, 44100)               # other audio in the same place
    assert refused(api, d)['save']


def test_clear_refuses_a_sound_that_was_missing_when_saved(ep):
    api, d = ep
    d.slots.discard(40)
    api.save_from_ep(7, '')
    assert api.clear_from_ep(7)['remove'] == 0                      # still gone: nothing to lose
    d.upload_sample(40, 'new here', bytes(10))
    assert 'new here' in refused(api, d)['problem']


def test_clear_refuses_the_open_project(full):
    api, d = full
    asked = api.clear_from_ep(7)
    d.active = 7
    assert 'Project 7 is open' in refused(api, d)['problem']
    assert 'Project 7 is open' in refused(api, d, confirm=asked['confirm'])['problem']


def test_clear_keeps_a_sound_the_open_project_only_plays_live(full):
    """Its file on the EP-133 can be behind what its pads hold."""
    api, d = full
    d.pads[3, 'A', 1] = (40, 0)
    asked = api.clear_from_ep(7)
    assert (asked['remove'], asked['kept'], asked['kept_for']) == (0, 2, [2, 3])


def test_clear_asks_again_when_another_project_starts_using_a_sound(full):
    api, d = full
    asked, tars = api.clear_from_ep(7), dict(d.tars)
    edit(d, 5, 'pads/a/p07', lambda b: b[:1] + bytes([40, 0]) + b[3:])
    again = api.clear_from_ep(7, asked['confirm'])
    assert again['confirm'] != asked['confirm'] and again['remove'] == 0
    assert d.tars[7] == tars[7] and 40 in d.slots


def test_clear_knows_a_save_whose_sounds_moved(full):
    api, d = full
    d.upload_sample(40, 'in the way', bytes(10))
    asked = api.load_to_ep(api.saved['id'], 5)
    assert api.load_to_ep(api.saved['id'], 5, asked['confirm']) == {'loaded': True}
    assert d.tars[5] != d.tars[7]
    asked = api.clear_from_ep(5)
    assert (asked['name'], asked['remove'], asked['kept']) == ('Night drive', 1, 1)


def test_unplugged_while_emptying_the_project_keeps_its_sounds(full, ports):
    from ep133_mcp.device import DeviceTimeout
    api, d = full
    asked, slots = api.clear_from_ep(7), set(d.slots)

    def pulled(*a):
        ports[:] = [[], []]
        raise DeviceTimeout('no response')
    d.write_project = pulled
    problem = api.clear_from_ep(7, asked['confirm'])['problem']
    assert 'came unplugged' in problem and 'sounds are still there' in problem and d.slots == slots


def test_unplugged_while_removing_sounds_says_what_may_be_left(full, ports):
    from ep133_mcp.device import DeviceTimeout
    api, d = full
    asked = api.clear_from_ep(7)

    def pulled(*a):
        ports[:] = [[], []]
        d.greet = pulled
        raise DeviceTimeout('no response')
    d.delete_slot = pulled
    answer = api.clear_from_ep(7, asked['confirm'])
    assert answer['cleared'] and 'came unplugged' in answer['left'] and 40 in d.slots
    assert api.connection() == 'unplugged'                          # and the app is free again


def test_a_sound_the_ep_does_not_delete_is_not_called_gone(full):
    api, d = full
    d.delete_slot = lambda slot: False
    assert 'may still take up room' in api.clear_from_ep(7, api.clear_from_ep(7)['confirm'])['left']
