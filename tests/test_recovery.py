import hashlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ep133_mcp.protocol.projects import stored_pads, unpack_project, pack_project
from ep133_mcp.safety.backup import snapshot
from ep133_mcp.safety.capture import wav_bytes
from ep133_mcp.safety.errors import InvalidDestination, VerificationFailed
from ep133_mcp.safety.import_project import Importer
from ep133_mcp.safety.journal import Journal
from ep133_mcp.safety.recovery import parse_sound, plan_sounds, Restorer
from test_import_project import WriteDevice, ppak, wav, minimal_project, blank_ppak, approve, write_backup_pak


class Device(WriteDevice):
    def __init__(self):
        super().__init__()
        self.audio = {}

    def upload_sample(self, slot, name, pcm, channels=1, samplerate=46875):
        super().upload_sample(slot, name, pcm, channels, samplerate)
        self.audio[slot] = pcm
        self.samples[slot]['name'] = name

    def set_metadata(self, slot, fields):
        self.samples[slot].update(fields)

    def slot_pcm(self, slot):
        return self.audio[slot]


def setup(tmp_path):
    d = Device()
    backups = SimpleNamespace(require_current=Mock(side_effect=lambda *_: snapshot(d)), invalidate=Mock(),
                              path_of=Mock(return_value=str(tmp_path / 'session.pak')))
    return d, backups, Journal(tmp_path / 'journal')


def test_import_uploads_then_remaps_and_undo_keeps_audio(tmp_path):
    d, b, j = setup(tmp_path)
    write_backup_pak(d, tmp_path / 'session.pak')
    bid = hashlib.sha256((tmp_path / 'session.pak').read_bytes()).hexdigest()
    path = ppak(tmp_path, sounds={'/sounds/016 tone.wav': wav()})
    importer = Importer(b, j)
    first = importer.import_ppak(path, 7, bid, d, slot_map={'16': 40})
    assert first['impact']['sounds'][0]['slot'] == 40
    result = importer.import_ppak(path, 7, bid, d, first['confirm'], {'16': 40})
    assert result['status'] == 'imported'
    assert result['sounds'][0]['status'] == 'restored'
    assert stored_pads(d.tars[7])[6]['stored_slot'] == 40
    assert importer.undo(d)['status'] == 'undone'
    assert 40 in d.slots


def test_restore_metadata_and_reuse_requires_exact_audio(tmp_path):
    d, b, j = setup(tmp_path)
    data = wav_bytes(bytes(200), {'name': 'tone', 'sound.pan': 2, 'sound.rootnote': 60})
    source = ppak(tmp_path, sounds={'/sounds/040 tone.wav': data})
    restorer = Restorer(b, j)
    first = restorer.restore(source, [40], 'backup', d)
    result = restorer.restore(source, [40], 'backup', d, first['confirm'])
    assert result['status'] == 'restored'
    assert d.samples[40]['sound.pan'] == 2
    assert plan_sounds({'/sounds/040 tone.wav': data}, d)[0]['action'] == 'reuse'
    d.samples[40]['crc'] += 1
    with pytest.raises(InvalidDestination):
        plan_sounds({'/sounds/040 tone.wav': data}, d)


def test_upload_failure_never_writes_project(tmp_path):
    d, b, j = setup(tmp_path)
    d.fail_upload = 40
    path = ppak(tmp_path, files=minimal_project(pad7_slot=40), sounds={'/sounds/040 tone.wav': wav()})
    imp = Importer(b, j)
    first = imp.import_ppak(path, 7, 'backup', d)
    out = imp.import_ppak(path, 7, 'backup', d, first['confirm'])
    assert out['status'] == 'partial' and not d.written
    assert out['sounds'][0]['status'] == 'upload_attempted'


def test_raw_settings_mismatch_fails_and_undo_refuses_drift(tmp_path):
    d, b, j = setup(tmp_path)
    write_backup_pak(d, tmp_path / 'session.pak')
    imp = Importer(b, j)
    def corrupt(tar):
        files = unpack_project(tar)
        files['settings'] = files['settings'][:-1] + b'\x01'
        return pack_project(files)
    d.rewrite = corrupt
    _, out = approve(imp, d, blank_ppak(tmp_path), 7)
    assert out['status'] == 'partial' and 'settings' in out['differences']
    d.rewrite = None
    d.written.clear()
    _, out = approve(imp, d, blank_ppak(tmp_path, bpm=110, name='next.ppak'), 7)
    d.tars[7] = corrupt(d.tars[7])
    with pytest.raises(VerificationFailed):
        imp.undo(d)


def test_truncated_audio_mapping_and_capacity_refused(tmp_path):
    d, _, _ = setup(tmp_path)
    with pytest.raises(InvalidDestination):
        parse_sound('tone', wav()[:-2])
    sounds = {'/sounds/040 tone.wav': wav()}
    with pytest.raises(InvalidDestination):
        plan_sounds(sounds, d, {'40': 0})
    d.free = 200
    with pytest.raises(InvalidDestination):
        plan_sounds(sounds, d)


def test_superset_backup_undo_restores_exact_preimage(tmp_path):
    d, b, j = setup(tmp_path)
    write_backup_pak(d, tmp_path / 'session.pak')
    files = unpack_project(d.tars[7])
    files['settings'] = files['settings'][:-1] + b'\x02'
    d.tars[7] = pack_project(files)
    exact = d.tars[7]
    importer = Importer(b, j)
    approve(importer, d, blank_ppak(tmp_path), 7)
    assert importer.undo(d)['status'] == 'undone'
    assert d.tars[7] == exact


def test_confirmation_rebinds_changed_audio_and_project(tmp_path):
    d, b, j = setup(tmp_path)
    importer = Importer(b, j)
    path = ppak(tmp_path, files=minimal_project(pad7_slot=40), sounds={'/sounds/040 tone.wav': wav()})
    first = importer.import_ppak(path, 7, 'backup', d)
    ppak(tmp_path, files=minimal_project(pad7_slot=40), sounds={'/sounds/040 tone.wav': wav(99)})
    second = importer.import_ppak(path, 7, 'backup', d, first['confirm'])
    assert second['status'] == 'needs_confirmation' and not d.writes
    d.tars[7] = pack_project(minimal_project(pad7_slot=0))
    third = importer.import_ppak(path, 7, 'backup', d, second['confirm'])
    assert third['status'] == 'needs_confirmation' and not d.writes


def test_active_target_and_changed_backup_block_undo(tmp_path):
    d, b, j = setup(tmp_path)
    path = tmp_path / 'session.pak'
    write_backup_pak(d, path)
    importer = Importer(b, j)
    approve(importer, d, blank_ppak(tmp_path), 7)
    d.active = 7
    with pytest.raises(InvalidDestination):
        importer.undo(d)
    d.active = 3
    path.write_bytes(path.read_bytes() + b'changed')
    with pytest.raises(VerificationFailed):
        importer.undo(d)
    assert len(d.written) == 1


@pytest.mark.parametrize('channels, rate', [(2, 44100), (1, 22050)])
def test_import_keeps_stereo_and_stored_rate(tmp_path, channels, rate):
    d, b, j = setup(tmp_path)
    pcm = bytes(range(200)) * 2
    data = wav_bytes(pcm, {'channels': channels, 'samplerate': rate, 'sample.end': len(pcm) // 2 // channels})
    path = ppak(tmp_path, files=minimal_project(pad7_slot=40), sounds={'/sounds/040 tone.wav': data})
    _, out = approve(Importer(b, j), d, path, 7)
    assert out['status'] == 'imported'
    assert d.audio[40] == pcm
    assert (d.samples[40]['channels'], d.samples[40]['samplerate']) == (channels, rate)


def test_wrong_stored_rate_stops_before_the_project_write(tmp_path):
    d, b, j = setup(tmp_path)
    d.metadata = lambda slot: Device.metadata(d, slot) | ({'samplerate': 46875} if slot else {})
    data = wav_bytes(bytes(400), {'channels': 2, 'samplerate': 44100})
    path = ppak(tmp_path, files=minimal_project(pad7_slot=40), sounds={'/sounds/040 tone.wav': data})
    _, out = approve(Importer(b, j), d, path, 7)
    assert out['status'] == 'partial' and not d.written


def test_import_moves_a_colliding_sound_then_reuses_it(tmp_path):
    d, b, j = setup(tmp_path)
    d.samples[16] = {'name': 'other', 'crc': 1, 'channels': 1, 'samplerate': 46875}
    d.tars[2] = pack_project(minimal_project(pad7_slot=1))     # a stale reference elsewhere: leave slot 1 empty
    path = ppak(tmp_path, sounds={'/sounds/016 tone.wav': wav()})
    importer = Importer(b, j)
    _, out = approve(importer, d, path, 7)
    assert out['status'] == 'imported' and out['sounds'][0]['slot'] == 2
    assert stored_pads(d.tars[7])[6]['stored_slot'] == 2 and d.samples[16]['name'] == 'other'
    d.written.clear()
    _, again = approve(importer, d, path, 7)
    assert (again['sounds'][0]['slot'], again['sounds'][0]['status']) == (2, 'reused')


def test_import_with_missing_sounds_needs_the_flag(tmp_path):
    d, b, j = setup(tmp_path)
    path = ppak(tmp_path, files=minimal_project(pad7_slot=40))
    importer = Importer(b, j)
    with pytest.raises(InvalidDestination):
        importer.import_ppak(path, 7, 'backup', d)
    first = importer.import_ppak(path, 7, 'backup', d, allow_missing_sounds=True)
    assert first['impact']['sounds_not_in_file'] == {'absent_from_device': [40], 'uses_device_sound': []}
    assert importer.import_ppak(path, 7, 'backup', d, first['confirm'], allow_missing_sounds=True)['status'] == 'imported'
