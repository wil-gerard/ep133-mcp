"""What the page needs to play a saved project: its scenes, notes, pad settings and sounds.

Reads only files: no device. Pad fields are explained in docs/handoff/app-build-handoff.md.
"""

import base64
import io
import wave

from ..protocol.decode import decode_project
from ..protocol.patterns import GROUPS, STEPS_PER_BAR, TICKS_PER_STEP
from ..protocol.projects import read_pak
from .library import sound_index


def _notes(pattern):
    """A pattern may still hold notes past its last bar; the device does not reach them."""
    return [e for e in pattern['events'] if e['tick'] < pattern['bars'] * STEPS_PER_BAR * TICKS_PER_STEP]


def parts(decoded, slots):
    """Everything that can be picked: each different scene once, then patterns that are in no scene.

    `slots` are the sounds the save holds. 'heard' counts the notes that will make a sound.
    """
    audible = {(p['group'], p['pad']) for p in decoded['pads'] if p['stored_slot'] in slots and p['level']}
    count = {}
    for pattern in decoded['patterns']:
        notes = _notes(pattern)
        if notes:
            count[pattern['group'], pattern['index']] = (
                len(notes), sum((pattern['group'], e['pad']) in audible for e in notes))
    found, in_scenes = {}, set()
    for scene in (decoded['scenes'] or {'scenes': []})['scenes']:
        used = [(group, scene[group]) for group in GROUPS]
        in_scenes.update(used)
        found.setdefault(tuple(k for k in used if k in count), f"Scene {scene['scene']}")
    named = [(name, used) for used, name in found.items()]
    named += [(f'Pattern {group} {index}', ((group, index),))
              for group, index in count if (group, index) not in in_scenes]
    return [{'name': name, 'patterns': [list(k) for k in used],
             'notes': sum(count[k][0] for k in used), 'heard': sum(count[k][1] for k in used)}
            for name, used in named]


def playback(folder, info):
    """{'bpm', 'patterns', 'pads', 'sounds'}: only pads that notes use and only the sounds they need.

    Trims are in seconds, because the sounds have different sample rates and the browser converts them.
    """
    _, projects, entries = read_pak(folder.joinpath('project.ppak').read_bytes())
    decoded = decode_project(projects[info['project']])
    index = sound_index(entries)
    patterns = [{'group': p['group'], 'index': p['index'], 'ticks': p['bars'] * STEPS_PER_BAR * TICKS_PER_STEP,
                 'notes': sorted(([e['tick'], e['pad'], e['note'], e['velocity'], e['duration']] for e in _notes(p)))}
                for p in decoded['patterns'] if _notes(p)]
    used = {(p['group'], n[1]) for p in patterns for n in p['notes']}
    pads, sounds = {}, {}
    for pad in decoded['pads']:
        slot = pad['stored_slot']
        if (pad['group'], pad['pad']) not in used or slot not in index or not pad['level']:
            continue
        data = index[slot][2]
        with wave.open(io.BytesIO(data)) as w:
            rate, frames = w.getframerate(), w.getnframes()
        # A length of 0 means the device never wrote one for this sound: play all of it.
        pads[f"{pad['group']}{pad['pad']}"] = {
            'slot': slot, 'start': pad['trim_start'] / rate, 'length': (pad['stored_length'] or frames) / rate,
            **{k: pad[k] for k in ('level', 'pitch', 'pan', 'attack', 'release', 'mute_group', 'play_mode', 'root_note')}}
        sounds[slot] = base64.b64encode(data).decode()
    return {'bpm': info['bpm'], 'patterns': patterns, 'pads': pads, 'sounds': sounds}
