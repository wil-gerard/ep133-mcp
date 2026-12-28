from ep133_mcp.device.session import DeviceSession
from test_app import ep, ports  # noqa: F401  (fixtures)

NODE = 2000 + 5000 + 200 + 7          # project 5, group A, pad 7
RECORD = {'sym': 40, 'sample.start': 0, 'sample.end': 100, 'sound.pitch': 0.0, 'sound.amplitude': 100,
          'sound.pan': 0, 'sound.playmode': 'oneshot'}


def test_change_a_pad_read_it_back_and_undo(ep):
    api, d = ep
    records = {NODE: dict(RECORD)}
    d.tars[5] = d.tars[7]                             # pad A7 of project 5 stores sound 40
    d.pad_metadata = lambda p, g, n: dict(records.get(2000 + 1000 * p + 200 + 100 * 'ABCD'.index(g) + n, {'sym': 0}))
    slot = d.metadata
    d.metadata = lambda i: dict(records[i]) if i in records else slot(i)
    d.set_metadata = lambda i, fields: records[i].update(fields)
    d.list_pads = lambda project=None, fields=False: DeviceSession.list_pads(d, project, fields)
    d.read_pad = lambda *a: DeviceSession.read_pad(d, *a)

    def pad():
        return next(p for p in api.read_pads(5)['pads'] if (p['group'], p['pad']) == ('A', 7))
    assert (pad()['name'], pad()['values']['sound.pitch']) == ('loop', 0.0)
    changes = {'sound.pitch': 3, 'sample.start': 10, 'sample.end': 60}
    asked = api.set_pad(5, 'A', 7, changes)
    assert asked['after'] == changes and records[NODE] == RECORD            # asking writes nothing
    assert api.set_pad(5, 'A', 7, changes, asked['confirm'])['saved']
    assert {k: pad()['values'][k] for k in changes} == changes
    assert 'before the end' in api.set_pad(5, 'A', 7, {'sample.start': 80})['problem']
    assert api.undo_pad()['pad']['values']['sound.pitch'] == 0.0 and records[NODE] == RECORD
    assert 'no pad change' in api.undo_pad()['problem']
