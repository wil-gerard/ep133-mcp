"""Put one sound on a pad: new audio, or a sound that is already on the EP-133."""

import base64
import io
import logging
import tarfile
import tempfile
import unicodedata
from pathlib import Path

from ..device import DeviceError
from ..protocol.payloads import NATIVE_RATE
from ..safety.backup import snapshot
from ..safety.errors import NoSafeSlot, TooLarge
from ..safety.install import device_id, pad_record
from ..safety.preflight import validate_destination

NAME_LENGTH = 16                # the EP-133 cuts longer names
_log = logging.getLogger(__name__)


def put_on_pad(installer, device, sound, project, group, pad, confirm, show) -> dict:
    show('Reading the pads\u2026')
    device.greet()
    device.begin_read()
    project = project or device.active_project()
    if confirm is None:
        return {'project': project, 'pads': _pads(device, project)}
    node = validate_destination(project, group, pad)
    if _held(device, project, group, pad)['confirm'] != confirm:
        return {'project': project, 'pads': _pads(device, project), 'changed': True}
    where = f'pad {group}{pad}'
    try:
        if sound.get('slot'):
            show('Putting it on the pad\u2026')
            slot, name, stopped = _assign(installer, device, sound['slot'], project, group, pad, node)
        else:
            show('Sending the sound\u2026')
            slot, name, stopped = _install(installer, device, sound, project, group, pad)
    except TooLarge:
        return {'problem': 'This sound is too long, or there is not enough room for it on your EP-133. Nothing was changed.'}
    except NoSafeSlot:
        return {'problem': 'Every sound place on your EP-133 is taken. Nothing was changed.'}
    if slot is None:
        return {'problem': 'This sound is not on your EP-133 any more. Nothing was changed.'}
    if stopped:
        _log.error('put on %s stopped: %s', where, stopped)
        if not _plays(device, project, group, pad, slot):
            return {'problem': 'This stopped before the app could check it. The pad may have changed, and the sound may '
                               'already be on your EP-133. Check the pad, then try again.'}
    return {'put': name, 'slot': slot, 'project': project}


def _pads(device, project) -> dict:
    return {f'{group}{pad}': _held(device, project, group, pad) for group in 'ABCD' for pad in range(1, 13)}


def _held(device, project, group, pad) -> dict:
    """What a pad plays now. `confirm` stands for exactly this sound, so an answer to it cannot replace another."""
    slot = int(device.pad_metadata(project, group, pad)['sym'] or 0)
    if not slot:
        return {'name': '', 'confirm': 'empty'}
    about = device.metadata(slot) or {}
    return {'name': about.get('name') or f'Sound {slot}', 'confirm': f"{slot} {about.get('crc')}"}


def _install(installer, device, sound, project, group, pad):
    name = _name(sound['name'])
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / 'sound.wav'
        _write_wav(base64.b64decode(sound['audio']), path)
        ask = lambda confirm: installer.install([{'pad': pad, 'path': str(path)}], project, group, 'none', device,
                                                confirm, name=name)
        answer = ask(None)
        if answer['status'] == 'needs_confirmation':        # the page already asked about this pad
            answer = ask(answer['confirm'])
    entry = answer['entries'][0]
    return entry['slot'], name, entry.get('failure')


def _assign(installer, device, slot, project, group, pad, node):
    """Point a pad at a sound, in a record that undo_last_install can put back."""
    live = snapshot(device)
    if slot not in live['slots']:
        return None, None, None
    about = device.metadata(slot)
    before = live['pads'][project, group, pad]
    entry = {'project': project, 'group': group, 'pad': pad, 'node': node, 'slot': slot,
             'prior_slot': before[0], 'prior_length': before[1], 'frames': about['sample.end'],
             'status': 'assignment_attempted'}
    record = installer.journal.create(device_id(live), 'none', [entry])
    try:
        device.assign_pad(node, slot)
        stored = pad_record(device, project, group, pad)
        if stored[0] != slot:
            raise DeviceError('stored pad assignment differs after write', observed=stored, expected=slot)
        entry.update(status='installed', frames=stored[1])
        record['status'] = 'installed'
    except (DeviceError, ValueError, OSError, tarfile.TarError) as e:
        entry['failure'] = {'error': type(e).__name__, 'message': str(e)}
        record['status'] = 'partial'
    installer.journal.save(record)
    return slot, about.get('name') or f'Sound {slot}', entry.get('failure')


def _plays(device, project, group, pad, slot) -> bool:
    """The stored record of the open project can be behind, so ask the pad itself."""
    try:
        device.greet()
        device.begin_read()
        return int(device.pad_metadata(project, group, pad)['sym'] or 0) == slot
    except (DeviceError, ValueError, OSError):
        return False


def _name(text) -> str:
    plain = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode()
    return ' '.join(''.join(c if c.isprintable() else ' ' for c in plain).split())[:NAME_LENGTH].strip() or 'sound'


def _write_wav(data: bytes, path: Path) -> None:
    """Any WAV or FLAC as the EP-133 wants it: mono, 16-bit, 46875 Hz."""
    import soundfile as sf

    audio, rate = sf.read(io.BytesIO(data), dtype='float32', always_2d=True)
    audio = audio.mean(axis=1)
    if rate != NATIVE_RATE:
        import librosa
        audio = librosa.resample(audio, orig_sr=rate, target_sr=NATIVE_RATE, res_type='soxr_hq')
    sf.write(path, audio, NATIVE_RATE, subtype='PCM_16')
