import io
import json
import struct
import wave

import pytest

from ep133_mcp.app.api import Api
from ep133_mcp.protocol.projects import pack_project, project_meta, read_pak
from ep133_mcp.safety.errors import InvalidDestination
from ep133_mcp.safety.import_project import inspect_ppak
from ep133_mcp.safety.saved_projects import edit_save, import_backups, list_songs
from test_pack_project import minimal_project


def note(tick, pad=7):
    return struct.pack('<HBBBHB', tick, (pad - 1) << 3, 60, 100, 24, 0)


def project(ticks=(0,), slot=40, trim=100):
    files = minimal_project(pad7_slot=slot)
    files['patterns/a01'] = bytes([0, 2, len(ticks), 0]) + b''.join(map(note, ticks))
    record = bytearray(files['pads/a/p07'])
    struct.pack_into('<I', record, 8, trim)
    files['pads/a/p07'] = bytes(record)
    return pack_project(files)


def wav():
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setparams((1, 2, 46875, 0, 'NONE', ''))
        w.writeframes(bytes(range(100)) * 2)
    return out.getvalue()


def backup(path, projects, sounds=(), day=11):
    """A backup file made on the given day of September 2026, with several projects like a .pak."""
    import zipfile
    meta = project_meta({'device_version': '2.5.1'}) | {'generated_at': f'2026-09-{day:02}T17:00:00.000Z'}
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, 'w') as z:
        for number, tar in projects.items():
            z.writestr(f'/projects/P{number:02}.tar', tar)
        for slot in sounds:
            z.writestr(f'/sounds/{slot:03} kick.wav', wav())
        z.writestr('/meta.json', json.dumps(meta))


@pytest.fixture
def folders(tmp_path):
    return tmp_path / 'backups', tmp_path / 'library'


def test_import_splits_a_backup_and_keeps_only_each_projects_sounds(folders):
    source, root = folders
    backup(source / 'keep/all.pak', {1: project((0, 24)), 2: project((48,), slot=41)}, [40, 99])
    assert import_backups(source, root) == {'added': 2, 'unreadable': []}
    songs = list_songs(root)['songs']
    first, second = sorted((v for s in songs for v in s), key=lambda v: v['project'])
    assert (first['name'], first['sounds'], first['missing']) == ('Project 1, 11 Sep', 1, 0)
    assert (second['name'], second['sounds'], second['missing']) == ('Project 2, 11 Sep', 0, 1)
    ppak = root / first['id'] / 'project.ppak'
    assert inspect_ppak(ppak, 1)['problems'] == []
    assert read_pak(ppak.read_bytes())[1:] == ({1: project((0, 24))}, {'/sounds/040 kick.wav': wav()})


def test_import_never_changes_the_backups(folders):
    source, root = folders
    backup(source / 'a.pak', {1: project()}, [40])
    (source / 'a.pak').chmod(0o400)
    source.chmod(0o500)
    before = (source / 'a.pak').read_bytes(), (source / 'a.pak').stat()
    try:
        assert import_backups(source, root)['added'] == 1
        assert [p.name for p in source.iterdir()] == ['a.pak']
        after = (source / 'a.pak').stat()
        assert before[0] == (source / 'a.pak').read_bytes() and before[1].st_mtime_ns == after.st_mtime_ns
    finally:
        source.chmod(0o700)


def test_importing_twice_adds_nothing_even_without_the_list_of_read_files(folders):
    source, root = folders
    backup(source / 'a.pak', {1: project()}, [40])
    import_backups(source, root)
    assert import_backups(source, root)['added'] == 0
    (root / '.backups-read.json').unlink()
    assert import_backups(source, root)['added'] == 0


def test_a_later_backup_adds_only_what_is_new(folders):
    source, root = folders
    backup(source / 'a.pak', {1: project()}, [40])
    import_backups(source, root)
    backup(source / 'b.pak', {1: project(), 2: project((96,))}, [40], day=12)
    assert import_backups(source, root)['added'] == 1


def test_the_copy_with_most_sounds_wins_then_the_oldest(folders):
    source, root = folders
    backup(source / 'a.ppak', {3: project()}, day=10)
    backup(source / 'b.pak', {3: project(trim=7)}, [40], day=12)
    backup(source / 'c.pak', {3: project(trim=9)}, [40], day=11)
    assert import_backups(source, root)['added'] == 1
    [[only]] = list_songs(root)['songs']
    assert only['saved_at'].startswith('2026-09-11') and only['sounds'] == 1


def test_projects_without_notes_are_skipped(folders):
    source, root = folders
    backup(source / 'a.pak', {1: project(())}, [40])
    assert import_backups(source, root)['added'] == 0


def test_a_broken_backup_is_reported_and_tried_again(folders):
    source, root = folders
    backup(source / 'good.pak', {1: project()})
    (source / 'bad.pak').write_bytes(b'not a backup')
    assert import_backups(source, root) == {'added': 1, 'unreadable': ['bad.pak']}
    assert import_backups(source, root) == {'added': 0, 'unreadable': ['bad.pak']}


def test_no_backups_folder_is_fine(folders):
    assert import_backups(*folders) == {'added': 0, 'unreadable': []}


def test_versions_are_grouped_by_shared_notes_not_project_number(folders):
    source, root = folders
    song = (0, 24, 48, 72)
    backup(source / 'a.pak', {3: project(song), 1: project((500, 524))}, day=10)
    backup(source / 'b.pak', {6: project((*song, 96)), 1: project((600,))}, day=12)
    import_backups(source, root)
    assert sorted([v['project'] for v in s] for s in list_songs(root)['songs']) == [[1], [1], [6, 3]]


def test_picture_shows_the_busiest_bar_of_each_group(folders):
    source, root = folders
    backup(source / 'a.pak', {1: project((0, 384, 384 + 97, 384 + 190))})
    import_backups(source, root)
    assert list_songs(root)['songs'][0][0]['picture'] == [[0, 4, 8], [], [], []]


def test_an_unreadable_save_does_not_hide_the_others(folders):
    source, root = folders
    backup(source / 'a.pak', {1: project()})
    import_backups(source, root)
    (root / 'broken').mkdir()
    (root / 'broken/info.json').write_text('{')
    out = list_songs(root)
    assert len(out['songs']) == 1 and out['unreadable'] == ['broken']


def test_rename_and_note_change_only_info(folders, monkeypatch):
    source, root = folders
    monkeypatch.setenv('EP133_LIBRARY_DIR', str(root))
    backup(source / 'a.pak', {3: project((0, 24)), 6: project((0, 24, 48))})
    import_backups(source, root)
    [versions] = Api().songs()['songs']
    ids = [v['id'] for v in versions]
    info = json.loads((root / ids[0] / 'info.json').read_text())
    data = (root / ids[0] / 'project.ppak').read_bytes()
    Api().rename(ids, ' Night bus ')
    Api().set_note(ids[0], 'the slow one')
    [after] = Api().songs()['songs']
    assert [(v['id'], v['name'], v['note']) for v in after] == [
        (ids[0], 'Night bus', 'the slow one'), (ids[1], 'Night bus', '')]
    assert json.loads((root / ids[0] / 'info.json').read_text()) == info | {'name': 'Night bus', 'note': 'the slow one'}
    assert (root / ids[0] / 'project.ppak').read_bytes() == data
    assert sorted(p.name for p in (root / ids[0]).iterdir()) == ['info.json', 'project.ppak']


@pytest.mark.parametrize('save', ['..', '../outside', 'missing', '', 'x/../../outside'])
def test_edit_stays_inside_the_library(tmp_path, save):
    root = tmp_path / 'library'
    root.mkdir()
    for folder in (tmp_path, tmp_path / 'outside'):
        folder.mkdir(exist_ok=True)
        (folder / 'info.json').write_text('{}')
    with pytest.raises(InvalidDestination):
        edit_save(save, root, name='x')
    assert (tmp_path / 'outside/info.json').read_text() == '{}'
