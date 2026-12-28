import base64
import struct
import zipfile

import pytest

from ep133_mcp.app.api import Api
from ep133_mcp.protocol.decode import decode_pad_record
from ep133_mcp.protocol.patterns import patch_scene
from ep133_mcp.protocol.projects import pack_project
from ep133_mcp.safety.errors import InvalidDestination
from ep133_mcp.safety.saved_projects import import_backups, list_songs, play_save
from test_pack_project import minimal_project
from test_saved_projects import backup, note, wav


def pattern(*notes, bars=1):
    return bytes([0, bars, len(notes), 0]) + b''.join(notes)


def pad_record(slot, start=0, length=0, level=100, pitch=0, pan=0, attack=0, release=255, mute=0, mode=0, root=60,
               time=0, bpm=0, bars=0):
    return (struct.pack('<BHBIIf', 0, slot, 0, start, length, bpm)
            + struct.pack('<BbbBBBBBB', level, pitch, pan, attack, release, time, mute, mode, root)
            + struct.pack('<bB', bars, 0))


def saved(tmp_path, scenes, patterns, pads, sounds=(40,), faders={}):
    """The library root and the id of one saved project made of these parts."""
    files = minimal_project() | {f'pads/{k}': v for k, v in pads.items()}
    del files['patterns/a01'], files['patterns/b03']
    files |= {f'patterns/{k}': v for k, v in patterns.items()}
    settings = bytearray(files['settings'])
    struct.pack_into('<48f', settings, 24, *(faders.get(i, -1) for i in range(48)))
    files['settings'] = bytes(settings)
    for number, indexes in scenes.items():
        files['scenes'] = patch_scene(files['scenes'], number, dict(zip('ABCD', indexes)))
    backup(tmp_path / 'backups/a.pak', {1: pack_project(files)}, sounds)
    root = tmp_path / 'library'
    assert import_backups(tmp_path / 'backups', root) == {'added': 1, 'unreadable': []}
    return root, list_songs(root)['songs'][0][0]


def test_pad_settings_are_read_from_their_places():
    pad = decode_pad_record(pad_record(40, 1000, 99000, 75, -2, -8, 20, 15, 1, 2, 48))
    assert {k: v for k, v in pad.items() if k != 'raw'} == {
        'stored_slot': 40, 'trim_start': 1000, 'stored_length': 99000, 'level': 75, 'pitch': -2, 'pan': -8,
        'attack': 20, 'release': 15, 'time_mode': 0, 'mute_group': True, 'play_mode': 'legato', 'root_note': 48,
        'stretch_bpm': 0, 'stretch_bars': 1}


def test_scenes_are_shown_once_and_other_patterns_follow(tmp_path):
    _, version = saved(
        tmp_path, {1: (1, 1, 1, 1), 2: (1, 1, 1, 1), 3: (2, 1, 1, 1), 5: (9, 9, 9, 9)},
        {'a01': pattern(note(0), note(96)), 'a02': pattern(note(0, pad=8)), 'a07': pattern(note(0)),
         'a08': pattern(), 'b01': pattern()},
        {'a/p07': pad_record(40), 'a/p08': pad_record(41)})
    assert version['parts'] == [
        {'name': 'Scene 1', 'patterns': [['A', 1]], 'notes': 2, 'heard': 2, 'factory': []},
        {'name': 'Scene 3', 'patterns': [['A', 2]], 'notes': 1, 'heard': 0, 'factory': []},     # slot 41 is not in the save
        {'name': 'Scene 5', 'patterns': [], 'notes': 0, 'heard': 0, 'factory': []},
        {'name': 'Pattern A 7', 'patterns': [['A', 7]], 'notes': 1, 'heard': 1, 'factory': []}]


def test_a_pad_turned_down_to_zero_is_not_heard(tmp_path):
    root, version = saved(tmp_path, {1: (1, 1, 1, 1)}, {'a01': pattern(note(0))}, {'a/p07': pad_record(40, level=0)})
    assert version['parts'][0]['heard'] == 0
    assert play_save(version['id'], root)['sounds'] == {}


def test_playback_holds_what_the_notes_need(tmp_path, monkeypatch):
    root, version = saved(
        tmp_path, {1: (1, 1, 1, 1)}, {'a01': pattern(note(96), note(0), note(384), note(0, pad=8))},
        {'a/p07': pad_record(40, start=10, length=50, pitch=-3), 'a/p08': pad_record(41), 'b/p01': pad_record(42)},
        (40, 42))
    monkeypatch.setenv('EP133_LIBRARY_DIR', str(root))
    out = Api().playback(version['id'])
    assert out['bpm'] == 120
    # The note at tick 384 is past the only bar.
    assert out['patterns'] == [{'group': 'A', 'index': 1, 'ticks': 384, 'notes': [
        [0, 7, 60, 100, 24], [0, 8, 60, 100, 24], [96, 7, 60, 100, 24]]}]
    assert out['pads'] == {'A7': {
        'slot': 40, 'start': 10 / 46875, 'length': 50 / 46875, 'stretched': None, 'level': 100, 'pitch': -3, 'pan': 0, 'attack': 0,
        'release': 255, 'mute_group': False, 'play_mode': 'oneshot', 'root_note': 60}}
    assert {slot: base64.b64decode(data) for slot, data in out['sounds'].items()} == {40: wav()}


def test_a_pad_without_a_length_plays_the_whole_sound(tmp_path):
    root, version = saved(tmp_path, {1: (1, 1, 1, 1)}, {'a01': pattern(note(0))}, {'a/p07': pad_record(40)})
    assert play_save(version['id'], root)['pads']['A7']['length'] == 100 / 46875


def test_playing_stays_inside_the_library(tmp_path):
    with pytest.raises(InvalidDestination):
        play_save('../outside', tmp_path)


def test_factory_sounds_fill_only_the_missing_ones(tmp_path):
    (tmp_path / 'factory-sounds.pak').write_bytes(b'not a zip')     # ignored until it can be read
    root, version = saved(
        tmp_path, {1: (1, 1, 1, 1)}, {'a01': pattern(note(0), note(24, pad=8), note(48, pad=9))},
        {'a/p07': pad_record(40), 'a/p08': pad_record(41, start=10, length=50), 'a/p09': pad_record(42)})
    before = {p: p.read_bytes() for p in root.rglob('*') if p.is_file()}
    assert (version['missing'], version['parts'][0]['heard']) == (2, 1)
    other = wav()[:-2] + b'zz'
    with zipfile.ZipFile(tmp_path / 'factory-sounds.pak', 'w') as z:
        z.writestr('/sounds/040 factory kick.wav', other)
        z.writestr('/sounds/041 factory snare.wav', other)
    version = list_songs(root)['songs'][0][0]
    assert version['missing'] == 1
    assert version['parts'] == [
        {'name': 'Scene 1', 'patterns': [['A', 1]], 'notes': 3, 'heard': 2, 'factory': ['factory snare']}]
    out = play_save(version['id'], root)
    assert {slot: base64.b64decode(data) for slot, data in out['sounds'].items()} == {40: wav(), 41: other}
    assert out['pads']['A8']['start'] == 10 / 46875
    assert {p: p.read_bytes() for p in root.rglob('*') if p.is_file()} == before


def test_group_faders_move_level_and_pitch(tmp_path):
    move = struct.pack('<HBBBHB', 90, 1, 1, 0, 32767, 0)       # the pitch fader recorded going all the way up
    root, version = saved(
        tmp_path, {1: (1, 1, 1, 1)}, {'a01': pattern(note(0), move, note(96)), 'b01': pattern(note(0))},
        {'a/p07': pad_record(40), 'b/p07': pad_record(40)}, faders={0: .5, 1: 0})
    out = play_save(version['id'], root)
    assert [[n[2] for n in p['notes']] for p in out['patterns']] == [[55, 65], [60]]
    assert (out['pads']['A7']['level'], out['pads']['B7']['level']) == (50, 100)


def test_stretched_pads_say_how_long_they_last(tmp_path):
    root, version = saved(
        tmp_path, {1: (1, 1, 1, 1)}, {'a01': pattern(note(0), note(0, pad=8))},
        {'a/p07': pad_record(40, time=2, bars=-1), 'a/p08': pad_record(40, time=1, bpm=90)})
    pads = play_save(version['id'], root)['pads']
    assert pads['A7']['stretched'] == 1                         # half a bar at 120 BPM
    assert pads['A8']['stretched'] == pytest.approx(100 / 46875 * 90 / 120)
