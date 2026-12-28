import base64

from ep133_mcp.app import sounds
from test_app import ep, ports  # noqa: F401  (fixtures)


def test_each_sound_once_and_says_whether_it_is_on_the_ep(ep, tmp_path, monkeypatch):  # noqa: F811
    api, d = ep
    d.slots.discard(16)                                 # the pretend device's slot with no details
    monkeypatch.setattr(sounds, '_ep', None)
    api.save_from_ep(7, 'Night drive')                  # the Mac now has the sound in slot 40

    before = api.sound_list()
    assert not before['checked']
    (row,) = before['sounds']
    assert (row['name'], row['where'], row['ep']) == ('loop', 'Sound 40 in your project Night drive', [])
    assert base64.b64decode(api.sound_audio(row['key']))[:4] == b'RIFF'

    after = api.check_sounds()
    assert after['checked']
    assert [(r['name'], bool(r['where']), r['ep'][0]['slot'], r['ep'][0]['projects']) for r in after['sounds']] == [
        ('loop', True, 40, [7]), ('unused', False, 41, [])]
