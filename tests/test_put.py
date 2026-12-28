"""Put on pad, against the pretend EP-133 of test_app."""

import base64
import io
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

np = pytest.importorskip('numpy', reason='audio extra not installed')
sf = pytest.importorskip('soundfile', reason='audio extra not installed')

from ep133_mcp.protocol.projects import pack_project, stored_pads, unpack_project
from test_app import ep, ports  # noqa: F401


@pytest.fixture
def pads(ep):  # noqa: F811
    """The pretend EP-133 with pads that live in its projects, as on the real one."""
    api, d = ep

    def pad_metadata(project, group, pad):
        slot = next(p['stored_slot'] for p in stored_pads(d.tars[project]) if (p['group'], p['pad']) == (group, pad))
        return {'sym': slot if slot in d.slots else 0}

    def assign_pad(node, slot):
        project, rest = divmod(node - 2200, 1000)
        name = f"pads/{'abcd'[rest // 100]}/p{rest % 100:02}"
        files = unpack_project(d.tars[project])
        raw = bytearray(files[name])
        struct.pack_into('<H', raw, 1, slot)
        struct.pack_into('<I', raw, 8, d.samples[slot]['sample.end'] if slot else 0)
        d.tars[project] = pack_project(files | {name: bytes(raw)})
    d.pad_metadata, d.assign_pad = pad_metadata, assign_pad
    return api, d


def sound(kind='FLAC', rate=46875, channels=1, name='Synth \u2013 a very long name'):
    out = io.BytesIO()
    sf.write(out, np.full((rate // 10, channels), .25), rate, format=kind, subtype='PCM_16')
    return {'name': name, 'audio': base64.b64encode(out.getvalue()).decode()}


def test_new_audio_goes_on_an_empty_pad_of_the_open_project(pads):
    api, d = pads
    before, slots = dict(d.tars), set(d.slots)
    asked = api.put_on_pad({'name': 'x'})
    assert asked['project'] == 3 and asked['pads']['A1'] == {'name': '', 'confirm': 'empty'} and len(asked['pads']) == 48
    assert (d.tars, d.slots) == (before, slots)                     # asking writes nothing
    done = api.put_on_pad(sound(), 3, 'B', 12, asked['pads']['B12']['confirm'])
    assert done == {'put': 'Synth a very lon', 'slot': 1, 'project': 3}
    assert d.samples[1]['name'] == 'Synth a very lon' and d.samples[1]['sample.end'] == 4687
    assert d.pad_metadata(3, 'B', 12) == {'sym': 1}


def test_other_formats_are_converted(pads):
    api, d = pads
    assert api.put_on_pad(sound('WAV', 44100, 2), 5, 'A', 1, 'empty')['slot'] == 1
    assert d.samples[1]['channels'] == 1 and d.samples[1]['sample.end'] == pytest.approx(4687, abs=2)


@pytest.mark.parametrize('new', [sound(), {'name': 'unused', 'slot': 41}])
def test_a_used_pad_is_named_replaced_and_can_be_undone(pads, new):
    api, d = pads
    held = api.put_on_pad(new, 7)['pads']['A7']
    assert held['name'] == 'loop'
    again = api.put_on_pad(new, 7, 'A', 7, 'empty')                 # agreed to something else
    assert again['changed'] and d.pad_metadata(7, 'A', 7) == {'sym': 40}
    done = api.put_on_pad(new, 7, 'A', 7, held['confirm'])
    assert done['slot'] == new.get('slot', 1) and d.pad_metadata(7, 'A', 7) == {'sym': done['slot']}
    api._installer.undo(d)
    assert d.pad_metadata(7, 'A', 7) == {'sym': 40}


def test_problems_are_said_plainly(pads):
    api, d = pads
    assert 'not on your EP-133 any more' in api.put_on_pad({'name': 'x', 'slot': 99}, 3, 'A', 1, 'empty')['problem']
    d.free = 100
    assert 'not enough room' in api.put_on_pad(sound(), 3, 'A', 1, 'empty')['problem']


@pytest.mark.skipif(not shutil.which('node'), reason='node not installed')
def test_every_result_row_has_the_button(tmp_path):
    """Click it on the original cut and on a result, in a page that only knows how to make elements."""
    code = (Path(__file__).parents[1] / 'src/ep133_mcp/app/song.js').read_text()
    row = code[code.index('function matchRow'):code.index("$('go-song').onclick")]
    script = tmp_path / 'row.js'
    script.write_text(row + '''
const element = (tag, className, ...children) => ({ tag, className, children, dataset: {}, setAttribute() {}, append(...c) { this.children.push(...c); } });
const hush = () => {}, got = [], putOnPad = sound => got.push(sound);
const asked = { part: 'synth', song: 'Night drive' };
for (const r of [matchRow(null, -1, {}, asked, 'cut'), matchRow({ name: 'Saw', about: '' }, 0, {}, asked, 'saw')])
  r.children.find(c => c.children.includes('Put on pad')).onclick();
console.log(JSON.stringify(got));
''')
    out = subprocess.run(['node', str(script)], capture_output=True, text=True, check=True).stdout
    assert out.strip() == '[{"name":"synth Night drive","audio":"cut"},{"name":"Saw","audio":"saw"}]'
