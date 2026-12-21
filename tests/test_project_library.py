import json
from pathlib import Path

import pytest

from ep133_mcp.device import DeviceError
from ep133_mcp.protocol.projects import pack_project, read_pak
from ep133_mcp.safety.import_project import inspect_ppak
from ep133_mcp.safety.project_library import save_project
from ep133_mcp.safety.recovery import parse_sound
from test_pack_project import minimal_project
from test_recovery import Device


def device():
    d = Device()
    d.upload_sample(40, 'loop', bytes(range(200)) * 2, 2, 44100)
    d.upload_sample(41, 'unused', bytes(10))
    d.tars[7] = pack_project(minimal_project(pad7_slot=40))
    d.reads = []
    read = d.slot_pcm
    d.slot_pcm = lambda slot: d.reads.append(slot) or read(slot)
    return d


def test_save_holds_the_project_and_only_its_sounds(tmp_path):
    d = device()
    out = save_project(d, 7, 'Night drive', 'the slow one', root=tmp_path)
    assert out['status'] == 'saved' and out['missing_slots'] == []
    path = Path(out['path'])
    assert inspect_ppak(path, 7)['problems'] == []
    _, projects, sounds = read_pak(path.read_bytes())
    assert projects == {7: d.tars[7]} and list(sounds) == ['/sounds/040 loop.wav']
    sound = parse_sound('loop', sounds['/sounds/040 loop.wav'])
    assert (sound['pcm'], sound['channels'], sound['samplerate']) == (d.audio[40], 2, 44100)
    info = json.loads((path.parent / 'info.json').read_text())
    assert (info['name'], info['note'], info['project'], info['bpm']) == ('Night drive', 'the slow one', 7, 120.0)


def test_second_save_is_a_new_version_and_reuses_audio(tmp_path):
    d = device()
    first = save_project(d, 7, 'x', root=tmp_path)
    before = Path(first['path']).read_bytes()
    second = save_project(d, 7, 'x', root=tmp_path)
    assert second['path'] != first['path'] and Path(first['path']).read_bytes() == before
    assert d.reads == [40] and second['sounds_reused'] == 1


def test_missing_sound_is_listed_not_fatal(tmp_path):
    d = device()
    d.slots.discard(40)
    out = save_project(d, 7, root=tmp_path)
    assert out['status'] == 'saved' and out['missing_slots'] == [40]


def test_failed_read_leaves_no_save(tmp_path):
    d = device()
    def fail(slot):
        raise DeviceError('crc mismatch')
    d.slot_pcm = fail
    with pytest.raises(DeviceError):
        save_project(d, 7, root=tmp_path)
    assert list(tmp_path.iterdir()) == []
