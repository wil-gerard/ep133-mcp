"""The Sounds screen: every sound on this Mac and on the EP-133, each once.

Two sounds are the same when their audio is, whatever they are called.
"""

from __future__ import annotations

import base64
import hashlib
import io
import re
import subprocess
import wave
import zlib

from ..audio import song as _song
from ..safety import library
from ..safety.capture import wav_pcm
from .put import _write_wav

_audio: dict[str, bytes] = {}       # {key: WAV bytes} of the Mac's sounds, from the last listing
_ep: list[dict] | None = None       # what the last check found on the EP-133


def read_ep(device) -> None:
    """Remember the sounds on the EP-133. Only reads it."""
    global _ep
    _ep = library.list_samples(device)['samples']


def listing() -> dict:
    """{'sounds': [...], 'checked': whether the EP-133 has been checked}, sorted by name."""
    _audio.clear()
    rows: dict[object, dict] = {}
    for content, (name, where, data) in _song._library_sounds().items():
        pcm = wav_pcm(data)
        crc = content if pcm is None else zlib.crc32(pcm)
        if crc not in rows:
            _audio[content] = data
            rows[crc] = {'key': content, 'name': name, 'where': where[0].upper() + where[1:],
                         'seconds': _seconds(data), 'ep': []}
    for sample in _ep or []:
        crc = sample.get('crc', f'slot {sample["slot"]}')
        row = rows.setdefault(crc, {'key': f'ep {sample["slot"]}', 'name': str(sample.get('name') or 'No name'),
                                    'where': None, 'seconds': None, 'ep': []})
        row['ep'].append({'slot': sample['slot'], 'name': str(sample.get('name') or ''),
                          'projects': sorted({use['project'] for use in sample['references']})})
    return {'sounds': sorted(rows.values(), key=lambda row: (row['name'].lower(), row['key'])),
            'checked': _ep is not None}


def audio(key: str) -> bytes:
    """One Mac sound as WAV bytes; empty when it is not there."""
    if key not in _audio:
        listing()
    return _audio.get(key, b'')


def save(name: str, sound: str) -> dict:
    """Keep base64 WAV or FLAC in My sounds, as the EP-133 wants it: {'name'}. Never replaces a file."""
    folder = _song.my_sounds()
    folder.mkdir(parents=True, exist_ok=True)
    wanted = ' '.join(re.sub(r'[^\w .()#-]', ' ', name).split()).strip('. ')[:60] or 'Sound'
    path, n = folder / f'{wanted}.wav', 2
    while path.exists():
        path, n = folder / f'{wanted} {n}.wav', n + 1
    _write_wav(base64.b64decode(sound), path)
    return {'name': path.stem}


def show_in_finder(name: str) -> None:
    path = _song.my_sounds() / f'{name}.wav'
    if path.parent == _song.my_sounds() and path.is_file():
        subprocess.run(['open', '-R', str(path)], check=False)


def _seconds(data: bytes) -> float | None:
    try:
        with wave.open(io.BytesIO(data)) as w:
            return round(w.getnframes() / w.getframerate(), 1)
    except (wave.Error, EOFError, ZeroDivisionError):
        return None
