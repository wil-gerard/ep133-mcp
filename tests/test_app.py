import fcntl
from pathlib import Path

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
    monkeypatch.setattr(webview, 'create_window', lambda *a, **k: None)
    monkeypatch.setattr(webview, 'start', lambda: asked_before_start.extend(asked))
    main()
    assert asked_before_start[:1] == [threading.main_thread()]


def test_restarts_only_for_changed_code_that_loads(monkeypatch):
    from types import SimpleNamespace

    from ep133_mcp.app import api as module
    code, exit_code, restarts = {'a.py': 1}, [1], []
    monkeypatch.setattr(module, '_code', lambda: dict(code))
    monkeypatch.setattr(module.subprocess, 'run', lambda *a, **k: SimpleNamespace(returncode=exit_code[0]))
    monkeypatch.setattr(module.os, 'execv', lambda *a: restarts.append(a))
    api = Api()
    exit_code[0] = 0
    assert not api.restart_if_changed(True) and not restarts        # nothing changed
    code['a.py'], exit_code[0] = 2, 1
    assert not api.restart_if_changed(True) and not restarts        # half-written code
    code['a.py'], exit_code[0] = 3, 0
    assert api.restart_if_changed(False) and not restarts           # a project is playing
    api.restart_if_changed(True)
    assert len(restarts) == 1
