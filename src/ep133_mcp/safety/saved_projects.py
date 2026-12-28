"""Browse the owner's saved projects, name them, and copy in the ones from old backups.

Reads only files: no device. Saves whose patterns share most of their notes are versions of one
song, whatever project number or name they have. The song's name is kept in every version, and
each version has its own note. Old backups are only ever read.
"""

import fcntl
import json
import os
from datetime import datetime
from pathlib import Path
import tempfile
import time
import zipfile
import zlib

from ..device import DeviceError
from ..protocol.decode import decode_project
from ..protocol.patterns import GROUPS, STEPS_PER_BAR, TICKS_PER_STEP
from ..protocol.projects import project_entry, read_pak
from .capture import wav_pcm
from .errors import InvalidDestination, VerificationFailed
from .library import references, sound_index
from .playback import factory_sounds, parts, playback
from .project_library import INFO, PPAK, library_root, store

SEEN = '.backups-read.json'
SAME_SONG = 0.5     # Shared notes over the smaller version's. The owner's files are all under 0.2 or over 0.8.
UNREADABLE = (OSError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile, DeviceError)


def backups_root() -> Path:
    return Path(os.environ.get('EP133_BACKUPS_DIR', '~/Documents/ep133-backups')).expanduser()


def _notes(decoded):
    return frozenset((p['group'], p['index'], e['pad'], e['tick'], e['note'], e['velocity'], e['duration'])
                     for p in decoded['patterns'] for e in p['events'])


def _picture(decoded):
    """Four rows, one per group: the 16 steps of the group's busiest bar."""
    rows = []
    for group in GROUPS:
        bars = {}
        for pattern in decoded['patterns']:
            if pattern['group'] == group:
                for event in pattern['events']:
                    bar, step = divmod(round(event['tick'] / TICKS_PER_STEP), STEPS_PER_BAR)
                    bars.setdefault((pattern['index'], bar), set()).add(step)
        rows.append(sorted(max(bars.values(), key=len, default=())))
    return rows


def _saves(root):
    """([(folder, info, decoded project)], [names of saves that cannot be read])"""
    good, bad = [], []
    for path in sorted(root.glob(f'[!.]*/{INFO}')):
        try:
            info = json.loads(path.read_text())
            with zipfile.ZipFile(path.parent / PPAK) as z:
                decoded = decode_project(z.read(project_entry(info['project'])))
            datetime.fromisoformat(info['saved_at'])
            info['name'], info['note'], info['bpm'], info['sounds'], info['missing_slots']
            good.append((path.parent, info, decoded))
        except UNREADABLE:
            bad.append(path.parent.name)
    return good, bad


def list_songs(root=None):
    """{'songs': [[version, ...], ...], 'unreadable': [...]}, newest version and newest song first."""
    root = root or library_root()
    good, bad = _saves(root)
    factory = {slot: name for slot, (name, _) in factory_sounds(root).items()}
    songs = []
    for folder, info, decoded in good:
        notes = _notes(decoded)
        version = {'id': folder.name, 'name': info['name'], 'note': info['note'], 'saved_at': info['saved_at'],
                   'project': info['project'], 'bpm': info['bpm'], 'sounds': len(info['sounds']),
                   'missing': sum(slot not in factory for slot in info['missing_slots']),
                   'picture': _picture(decoded),
                   'parts': parts(decoded, {sound['slot'] for sound in info['sounds']}, factory)}
        same = [s for s in songs if any(notes and n and len(notes & n) > SAME_SONG * min(len(notes), len(n))
                                        for n, _ in s)]
        songs = [s for s in songs if s not in same] + [[(notes, version), *(v for s in same for v in s)]]
    songs = [sorted((v for _, v in s), key=lambda v: v['saved_at'], reverse=True) for s in songs]
    songs.sort(key=lambda s: s[0]['saved_at'], reverse=True)
    return {'songs': songs, 'unreadable': bad}


def edit_save(save, root=None, **changes):
    """Change a save's name or note in its info.json; nothing else in the folder is touched."""
    path = _info_path(save, root)
    _replace(path, json.loads(path.read_text()) | changes)


def play_save(save, root=None):
    """The notes, pad settings and sounds of one save, for the page to play."""
    path = _info_path(save, root)
    return playback(path.parent, json.loads(path.read_text()))


def ppak_path(save, root=None):
    return _info_path(save, root).parent / PPAK


def _info_path(save, root):
    root = root or library_root()
    path = root / save / INFO
    if path.parent.parent != root or save.startswith('.') or not path.is_file():
        raise InvalidDestination('No such save', observed=save, next_step='Reopen the app.')
    return path


def _replace(path, value):
    """Write JSON so that a crash leaves the old file or the new one, never half of one."""
    fd, work = tempfile.mkstemp(prefix='.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            f.write(json.dumps(value, indent=2) + '\n')
        os.replace(work, path)
    except BaseException:
        Path(work).unlink(missing_ok=True)
        raise


def import_backups(source=None, root=None):
    """Copy each different project in the backups into the library: {'added', 'unreadable'}.

    Projects with the same number and the same notes count as one; the copy with the most sounds
    is kept, then the oldest. Projects without notes are skipped. Files already read are not read again.
    """
    source, root = source or backups_root(), root or library_root()
    if not source.is_dir():
        return {'added': 0, 'unreadable': []}
    files = {}
    for path in [*source.rglob('*.pak'), *source.rglob('*.ppak')]:
        stat = path.stat()
        files[str(path.relative_to(source))] = [stat.st_size, stat.st_mtime_ns]
    root.mkdir(parents=True, exist_ok=True)
    with (root / '.import.lock').open('w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)        # two open windows must not both add a project
        try:
            seen = json.loads((root / SEEN).read_text())
        except (OSError, ValueError):
            seen = {}
        new = [name for name in files if seen.get(name) != files[name]]
        if not new:
            return {'added': 0, 'unreadable': []}
        have = {(info['project'], _notes(decoded)) for _, info, decoded in _saves(root)[0]}
        best, bad = {}, []
        for name in new:
            try:
                _collect(source, name, have, best)
            except UNREADABLE:
                bad.append(name)
        added = 0
        for (project, _), (_, name, when, tar, sounds, listing, missing, meta) in best.items():
            day = time.localtime(when)
            try:
                store(root, f'Project {project}, {day.tm_mday} {time.strftime("%b", day)}', '',
                      project, tar, sounds, listing, missing, meta, when)
                added += 1
            except (VerificationFailed, *UNREADABLE):
                bad.append(name)
        # Files that failed stay out of the list, so the next start tries them again.
        _replace(root / SEEN, {name: files[name] for name in files if name not in bad})
        return {'added': added, 'unreadable': sorted(set(bad))}


def _collect(source, name, have, best):
    """Put each project of one backup in `best` when it is new or has more sounds than the one there."""
    path = source / name
    meta, projects, entries = read_pak(path.read_bytes())
    index = sound_index(entries)
    made = meta.get('generated_at')
    when = datetime.fromisoformat(made).timestamp() if made else path.stat().st_mtime
    for project, tar in projects.items():
        key = (project, _notes(decode_project(tar)))
        if not key[1] or key in have:
            continue
        slots = sorted(references({project: tar}))
        found = [slot for slot in slots if slot in index]
        rank = (len(found), -when)
        if key in best and best[key][0] >= rank:
            continue
        sounds, listing = {}, []
        for slot in found:
            entry, sound, wav = index[slot]
            pcm = wav_pcm(wav)
            if pcm is None:
                raise ValueError(f'{entry} is not a readable WAV')
            sounds[entry] = wav
            listing.append({'slot': slot, 'name': sound, 'crc': zlib.crc32(pcm), 'bytes': len(pcm)})
        best[key] = (rank, name, when, tar, sounds, listing, [s for s in slots if s not in index], meta)
