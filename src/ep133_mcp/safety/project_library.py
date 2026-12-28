"""Save a whole project from the device into the owner's library folder.

One folder per save: project.ppak (the project and every sound it uses that is on the device) and
info.json (name, note, date, bpm, sounds). Saves are never overwritten; a later save of the same
project is a new folder. Audio already in an earlier save is copied from it when the CRC matches,
because the device streams only about 25 KiB/s.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import zipfile
import zlib

from ..device import DeviceError
from ..protocol.projects import build_ppak, project_meta, read_pak
from .capture import meta_json, wav_bytes, wav_pcm
from .errors import InvalidDestination, VerificationFailed
from .import_project import inspect_ppak
from .library import references, sound_index
from .params import MAX_NAME
from .recovery import parse_sound

PPAK, INFO = 'project.ppak', 'info.json'


def library_root() -> Path:
    return Path(os.environ.get('EP133_LIBRARY_DIR', '~/Documents/ep133-library/projects')).expanduser()


def _saved_audio(root):
    """{crc: (ppak path, slot)} over every readable save; the bytes are checked when used."""
    found = {}
    for path in sorted(root.glob(f'*/{INFO}')):
        try:
            for sound in json.loads(path.read_text())['sounds']:
                found[sound['crc']] = (path.parent / PPAK, sound['slot'])
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def _reuse(saved, crc):
    if crc not in saved:
        return None
    path, slot = saved[crc]
    try:
        pcm = wav_pcm(sound_index(read_pak(path.read_bytes())[2])[slot][2])
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, DeviceError):
        return None
    return pcm if pcm is not None and zlib.crc32(pcm) == crc else None


def _entry_name(name, slot):
    """A name our own load accepts: printable ASCII, no path separator, at most MAX_NAME characters."""
    clean = ''.join(c if c.isascii() and c.isprintable() and c not in '/\\' else '_' for c in str(name or ''))
    return clean[:MAX_NAME] or f'{slot:03d}'


def store(root, title, note, project, tar, sounds, listing, missing, meta, when):
    """Write one checked save as a new folder; (folder, info). Nothing is left behind on failure."""
    data = build_ppak(project, tar, project_meta(meta, now=when), sounds, now=when)
    content = hashlib.sha256(tar + json.dumps([[s['slot'], s['crc']] for s in listing]).encode()).hexdigest()
    slug = re.sub(r'[^a-z0-9]+', '-', title.lower()).strip('-')[:40]
    stem = '-'.join(filter(None, (time.strftime('%Y%m%d-%H%M%S', time.localtime(when)), f'P{project:02d}', slug)))
    root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='.saving-', dir=root))
    try:
        (work / PPAK).write_bytes(data)
        report = inspect_ppak(work / PPAK, project)
        if report['problems'] or read_pak((work / PPAK).read_bytes())[1:] != ({project: tar}, sounds):
            raise VerificationFailed('The saved file failed its check; nothing saved', observed=report['problems'],
                                     next_step='Retry the save.')
        info = {'name': title, 'note': note, 'saved_at': report['meta']['generated_at'], 'project': project,
                'bpm': report['contents']['bpm'], 'device_version': report['meta']['device_version'],
                'content_sha256': content, 'ppak_sha256': hashlib.sha256(data).hexdigest(),
                'sounds': listing, 'missing_slots': missing}
        (work / INFO).write_text(json.dumps(info, indent=2) + '\n')
        folder, version = root / stem, 1
        while folder.exists():
            version += 1
            folder = root / f'{stem}-{version}'
        work.rename(folder)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    return folder, info


def save_project(device, project, name='', note='', root=None, progress=lambda done, total: None):
    """progress(done, total) is called before each sound and after the last."""
    if type(project) is not int or not 1 <= project <= 9:
        raise InvalidDestination('project must be 1..9', observed=project, next_step='Pick the project to save.')
    root = Path(root).expanduser() if root else library_root()
    saved = _saved_audio(root)
    started = time.time()
    greeting = device.greet()
    tar = device.project_tar(project)
    device.begin_read()
    sounds, listing, missing, reused = {}, [], [], 0
    slots = sorted(references({project: tar}))
    for done, slot in enumerate(slots):
        progress(done, len(slots))
        if not 1 <= slot <= 999 or not device.slot_exists(slot):
            missing.append(slot)
            continue
        meta = device.metadata(slot)
        if not meta or 'crc' not in meta:
            raise VerificationFailed('Sound details could not be read; nothing saved', observed=slot,
                                     next_step='Retry the save.')
        pcm = _reuse(saved, meta['crc'])
        if pcm is None:
            pcm = device.slot_pcm(slot)            # checked against the device's CRC
        else:
            reused += 1
        entry_name = _entry_name(meta.get('name'), slot)
        wav = wav_bytes(pcm, meta)
        parse_sound(entry_name, wav)               # refuse now, not when the owner loads it back
        sounds[f'/sounds/{slot:03d} {entry_name}.wav'] = wav
        listing.append({'slot': slot, 'name': meta.get('name'), 'crc': meta['crc'], 'bytes': len(pcm),
                        'metadata': meta})
    progress(len(slots), len(slots))
    title = name.strip() or f'Project {project}'
    folder, info = store(root, title, note, project, tar, sounds, listing, missing, meta_json(greeting, started), started)
    return {'status': 'saved', 'path': str(folder / PPAK), 'project': project, 'name': title, 'bpm': info['bpm'],
            'sounds': len(listing), 'sounds_reused': reused, 'sound_bytes': sum(s['bytes'] for s in listing),
            'missing_slots': missing, 'content_sha256': info['content_sha256'], 'seconds': round(time.time() - started, 1)}
