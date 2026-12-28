"""What the page needs to play a saved project: its scenes, notes, pad settings and sounds.

Reads only files: no device. Pad fields are explained in docs/handoff/app-build-handoff.md.
"""

import base64
import io
import wave
import zipfile

from ..protocol.decode import decode_project
from ..protocol.patterns import GROUPS, STEPS_PER_BAR, TICKS_PER_STEP
from ..protocol.projects import read_pak
from .capture import SOUND_NAME
from .library import sound_index

FACTORY = 'factory-sounds.pak'      # Teenage Engineering's own pack, next to the library folder


LEVEL, PITCH = 0, 1                 # what a group's fader can be set to; the project keeps 12 for each group
PITCH_RANGE = 5                     # semitones at either end: a guess that makes the owner's loops fit their bars


def _fader(decoded, group, function, default):
    """Where a group's fader was left for one function, 0 to 1."""
    value = decoded['settings']['params'][12 * GROUPS.index(group) + function]
    return default if value < 0 else value


def _note(decoded, pattern, event):
    """The event's note, moved by the pitch fader: the last recorded move before it, or where it was left."""
    moves = [a for a in pattern['automation'] if a['param'] == PITCH and a['tick'] <= event['tick']]
    fader = (max(moves, key=lambda a: a['tick'])['value'] / 32767 if moves
             else _fader(decoded, pattern['group'], PITCH, .5))
    return event['note'] if fader == .5 else event['note'] + (fader - .5) * 2 * PITCH_RANGE


def _stretched(pad, seconds, bpm):
    """How long a time-stretched sound lasts, or None when it is not stretched."""
    if pad['time_mode'] == 1 and pad['stretch_bpm'] > 0:
        return seconds * pad['stretch_bpm'] / bpm
    return pad['stretch_bars'] * 240 / bpm if pad['time_mode'] == 2 else None


def _notes(pattern):
    """A pattern may still hold notes past its last bar; the device does not reach them."""
    return [e for e in pattern['events'] if e['tick'] < pattern['bars'] * STEPS_PER_BAR * TICKS_PER_STEP]


def factory_sounds(root, slots=None):
    """{slot: (name, WAV)} from the factory pack; no `slots` means every slot, with None for the WAV."""
    try:
        with zipfile.ZipFile(root.parent / FACTORY) as z:
            found = {int(m[1]): (m[2], entry) for entry in z.namelist() if (m := SOUND_NAME.fullmatch(entry))}
            return {slot: (name, None if slots is None else z.read(entry))
                    for slot, (name, entry) in found.items() if slots is None or slot in slots}
    except (OSError, zipfile.BadZipFile):
        return {}


def parts(decoded, slots, factory):
    """Everything that can be picked: each different scene once, then patterns that are in no scene.

    `slots` are the sounds the save holds; `factory` ({slot: name}) fills in for the others.
    'heard' counts the notes that will make a sound, 'factory' names the filled-in sounds among them.
    """
    audible = {(p['group'], p['pad']): p['stored_slot'] for p in decoded['pads']
               if p['level'] and (p['stored_slot'] in slots or p['stored_slot'] in factory)}
    filled = {}
    count = {}
    for pattern in decoded['patterns']:
        notes = _notes(pattern)
        if notes:
            count[pattern['group'], pattern['index']] = (
                len(notes), sum((pattern['group'], e['pad']) in audible for e in notes))
            used = {audible.get((pattern['group'], e['pad'])) for e in notes}
            filled[pattern['group'], pattern['index']] = {s for s in used if s in factory and s not in slots}
    found, in_scenes = {}, set()
    for scene in (decoded['scenes'] or {'scenes': []})['scenes']:
        used = [(group, scene[group]) for group in GROUPS]
        in_scenes.update(used)
        found.setdefault(tuple(k for k in used if k in count), f"Scene {scene['scene']}")
    named = [(name, used) for used, name in found.items()]
    named += [(f'Pattern {group} {index}', ((group, index),))
              for group, index in count if (group, index) not in in_scenes]
    return [{'name': name, 'patterns': [list(k) for k in used],
             'notes': sum(count[k][0] for k in used), 'heard': sum(count[k][1] for k in used),
             'factory': [factory[s] for s in sorted(set().union(*(filled[k] for k in used)))]}
            for name, used in named]


def playback(folder, info):
    """{'bpm', 'patterns', 'pads', 'sounds'}: only pads that notes use and only the sounds they need.

    Trims are in seconds, because the sounds have different sample rates and the browser converts them.
    """
    _, projects, entries = read_pak(folder.joinpath('project.ppak').read_bytes())
    decoded = decode_project(projects[info['project']])
    index = {slot: data for slot, (_, _, data) in sound_index(entries).items()}
    patterns = [{'group': p['group'], 'index': p['index'], 'ticks': p['bars'] * STEPS_PER_BAR * TICKS_PER_STEP,
                 'notes': sorted(([e['tick'], e['pad'], _note(decoded, p, e), e['velocity'], e['duration']] for e in _notes(p)))}
                for p in decoded['patterns'] if _notes(p)]
    used = {(p['group'], n[1]) for p in patterns for n in p['notes']}
    missing = {p['stored_slot'] for p in decoded['pads'] if (p['group'], p['pad']) in used} - set(index)
    index |= {slot: data for slot, (_, data) in factory_sounds(folder.parent, missing).items()}
    pads, sounds = {}, {}
    for pad in decoded['pads']:
        slot = pad['stored_slot']
        if (pad['group'], pad['pad']) not in used or slot not in index or not pad['level']:
            continue
        data = index[slot]
        with wave.open(io.BytesIO(data)) as w:
            rate, frames = w.getframerate(), w.getnframes()
        # A length of 0 means the device never wrote one for this sound: play all of it.
        length = (pad['stored_length'] or frames) / rate
        pads[f"{pad['group']}{pad['pad']}"] = {
            'slot': slot, 'start': pad['trim_start'] / rate, 'length': length,
            'stretched': _stretched(pad, length, info['bpm']),
            'level': pad['level'] * _fader(decoded, pad['group'], LEVEL, 1),
            **{k: pad[k] for k in ('pitch', 'pan', 'attack', 'release', 'mute_group', 'play_mode', 'root_note')}}
        sounds[slot] = base64.b64encode(data).decode()
    return {'bpm': info['bpm'], 'patterns': patterns, 'pads': pads, 'sounds': sounds}
