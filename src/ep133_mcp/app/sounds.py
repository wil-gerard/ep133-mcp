"""The Sounds screen: every sound on this Mac and on the EP-133, each once.

Two sounds are the same when their audio is, whatever they are called.
"""

from __future__ import annotations

import hashlib
import io
import wave
import zlib

from ..audio import song as _song
from ..safety import library
from ..safety.capture import wav_pcm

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


def _seconds(data: bytes) -> float | None:
    try:
        with wave.open(io.BytesIO(data)) as w:
            return round(w.getnframes() / w.getframerate(), 1)
    except (wave.Error, EOFError, ZeroDivisionError):
        return None
