"""From a song: opening, splitting, pointing at one sound and matching it. No network, no models."""

import base64
import io
import json
import threading
import zipfile

import pytest

np = pytest.importorskip('numpy', reason='audio extra not installed')
sf = pytest.importorskip('soundfile', reason='audio extra not installed')
pytest.importorskip('librosa', reason='audio extra not installed')

from ep133_mcp.app.api import Api
from ep133_mcp.audio import freesound as fs
from ep133_mcp.audio import build, song
from ep133_mcp.audio.errors import FetchFailed, InvalidReference

from test_freesound import CC0, BY4, RATE, SAW, SINE, FakeFreesound, voice


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv('EP133_REFERENCES_DIR', str(tmp_path / 'references'))
    monkeypatch.setenv(fs.ENV_KEY, 'test-key')
    monkeypatch.setattr(song, '_mp3', lambda source, dest: b'mp3')
    monkeypatch.setattr(song, '_measured', {})

    def separate(clip, folder):
        folder.mkdir(parents=True)
        y = np.concatenate([np.zeros(RATE), voice(60, SAW), np.zeros(RATE)])
        for name in ('drums', 'bass', 'other', 'vocals', 'both'):
            sf.write(str(folder / f'{name}.wav'), y, RATE, subtype='PCM_16')
        (folder / 'done').touch()

    def drums(stem):
        folder = stem.parent.parent / 'drum_parts'
        folder.mkdir(exist_ok=True)
        for name in ('kick', 'snare', 'hat'):
            sf.write(str(folder / f'{name}.wav'), voice(40, SINE), RATE, subtype='PCM_16')
    monkeypatch.setattr(song, '_separate', separate)
    monkeypatch.setattr(song, 'split_drums', drums)
    path = tmp_path / 'my song.wav'
    sf.write(str(path), np.tile(voice(60, SAW, seconds=5.0)[:, None], (1, 2)), RATE)
    return path


def split(api, path):
    opened = api.open_song(str(path))
    return opened, api.split_song(opened['id'], 0.0, 4.0)


def test_open_split_and_match(home, tmp_path, monkeypatch):
    monkeypatch.setattr(fs, '_http_get', FakeFreesound(tmp_path, {'synth': [
        (1, 'Dull', CC0, voice(60, SINE)), (2, 'Right', CC0, voice(62, SAW)), (3, 'Not free', BY4, voice(60, SAW))]}))
    api = Api()
    opened, parts = split(api, home)
    assert opened['title'] == 'my song.wav' and base64.b64decode(opened['audio']) == b'mp3'
    assert [s['id'] for s in api.recent_songs()] == [opened['id']]
    assert [p['part'] for p in parts['parts']] == list(song.PARTS) and not parts['missing']
    synth = next(p for p in parts['parts'] if p['part'] == 'synth')
    assert synth['suggest'][0] == pytest.approx(1.0, abs=0.05)
    found = api.find_sounds('freesound', parts['section'], 'synth', *synth['suggest'], '')
    assert [m['id'] for m in found['matches']] == [2, 1]
    assert found['note'] == 60 and found['matches'][0]['retuned'] == -2
    assert base64.b64decode(found['target'])[:4] == b'fLaC'


def test_the_owners_words_are_searched(home, tmp_path, monkeypatch):
    fake = FakeFreesound(tmp_path, {'organ synth': [(1, 'Organ', CC0, voice(60, SAW))]})
    monkeypatch.setattr(fs, '_http_get', fake)
    api = Api()
    _, parts = split(api, home)
    assert [m['id'] for m in api.find_sounds('freesound', parts['section'], 'synth', 1.0, 1.5, ' organ synth ')['matches']] == [1]
    assert {q['query'][0] for q in fake.searches()} == {'organ synth', 'organ synth one shot'}


def test_the_library_and_saved_projects_are_searched_once_each(home, tmp_path, monkeypatch):
    monkeypatch.setenv('EP133_LIBRARY_DIR', str(tmp_path / 'library/projects'))
    save = tmp_path / 'library/projects/one'
    save.mkdir(parents=True)
    dull, right = tmp_path / 'library/012 dull.wav', tmp_path / 'right.wav'
    sf.write(str(dull), voice(60, SINE), RATE)
    sf.write(str(right), voice(62, SAW), RATE)
    (save / 'info.json').write_text(json.dumps({'name': 'My beat'}))
    with zipfile.ZipFile(save / 'project.ppak', 'w') as pack:
        pack.writestr('/sounds/001 right.wav', right.read_bytes())
        pack.writestr('/sounds/002 dull again.wav', dull.read_bytes())
    damaged = tmp_path / 'library/projects/two'
    damaged.mkdir()
    (damaged / 'info.json').write_text('{"name": "Damaged"}')
    (damaged / 'project.ppak').write_bytes(b'not a zip')
    api = Api()
    _, parts = split(api, home)
    ask = ('library', parts['section'], 'synth', 1.0, 1.8, '')
    found = api.find_sounds(*ask)
    assert found['searched'] == 2
    assert [(m['name'], m['about'], m['retuned']) for m in found['matches']] == [
        ('right', 'Sound 1 in your project My beat', -2), ('dull', 'Sound 12 in your library', 0)]

    listened = []
    real = song.pitched_onsets
    monkeypatch.setattr(song, 'pitched_onsets', lambda *a: listened.append(1) or real(*a))
    assert [m['id'] for m in api.find_sounds(*ask)['matches']] == [m['id'] for m in found['matches']]
    assert len(listened) == 1       # the target only: the notes of the library are remembered


def test_a_sound_is_built_with_the_notes_of_the_song(home, monkeypatch):
    monkeypatch.setattr(build, 'BUILD_S', 1.0)
    api = Api()
    _, parts = split(api, home)
    found = api.find_sounds('build', parts['section'], 'synth', 1.0, 1.5, '')
    assert found['matches'][0]['name'] == 'Built sound' and 'C4' in found['matches'][0]['about']
    for match in found['matches']:
        y, sr = sf.read(io.BytesIO(base64.b64decode(match['audio'])))
        assert 0.05 < np.abs(y).max() < 1
    assert 'Only bass and synth' in api.find_sounds('build', parts['section'], 'kick', 0.0, 0.5, '')['problem']


@pytest.mark.parametrize('notes', [[36], [60], [50, 53, 57, 62], [60, 64, 67]])
def test_notes_are_read_from_a_sound(notes):
    y = build.render([.6, 8, 11, .7, 1, .2, 2, 1, .5, -2, .5, .8, 0, 0], notes, [0] * len(notes), 1.0)
    found = build.find_notes(y, build.RATE)
    assert found[0] == notes[0]
    assert {n % 12 for n in found} == {n % 12 for n in notes}


def test_a_built_sound_goes_on_after_a_short_pick(home, monkeypatch):
    held, dying = [.6, 8, 11, .7, 1, .2, 2, 1, .5, -2, .5, 1, 0, 0], [.6, 8, 11, .7, 1, .2, 2, 1, .5, -2, -1, 0, 0, 0]
    api = Api()
    _, parts = split(api, home)
    for settings, least, most in ((held, 3.5, 4.0), (dying, 0.2, 1.0)):
        monkeypatch.setattr(build, 'build', lambda y, rate, notes, *a: (settings, [0] * len(notes), 0.0))
        found = api.find_sounds('build', parts['section'], 'synth', 1.0, 1.25, '')
        y, sr = sf.read(io.BytesIO(base64.b64decode(found['matches'][0]['audio'])))
        assert least < len(y) / sr <= most
        assert np.abs(y[-int(.01 * sr):]).max() < .1 * np.abs(y).max()      # rings out, no sudden stop


def test_a_pulse_opens_on_every_hit_and_is_found_again():
    steady_and_closing = [.7, 9, 6.9, 1.5, 1, 0, 2, 1, .5, -2.5, .5, 1, 4, -1]
    y = build.render(steady_and_closing, [33], [0], 3.0, every=.24)
    assert build.pulse(y, build.RATE, .22) == pytest.approx(.24, abs=.003)
    assert build.pulse(build.render(steady_and_closing, [33], [0], 3.0), build.RATE, .22) is None

    def loudness(low, high, start):
        part = y[int(start * RATE):int((start + .04) * RATE)]
        hz = np.fft.rfftfreq(len(part), 1 / RATE)
        return 10 * np.log10((np.abs(np.fft.rfft(part * np.hanning(len(part))))[(hz >= low) & (hz < high)] ** 2).sum())
    buzz, low = ([loudness(*band, .96 + at) for at in (.01, .19)] for band in ((800, 3000), (0, 150)))
    assert buzz[0] - buzz[1] > 10 and abs(low[0] - low[1]) < 6         # 40 ms holds only two waves of this note


def test_drums_that_do_not_split_leave_the_other_parts(home, monkeypatch):
    def fail(stem):
        raise FetchFailed('no model', next_step='')
    monkeypatch.setattr(song, 'split_drums', fail)
    _, parts = split(Api(), home)
    assert parts['missing'] and [p['part'] for p in parts['parts']] == ['bass', 'synth', 'both', 'vocals']


def test_problems_are_said_and_nothing_else_is_locked(home):
    api = Api()
    opened, parts = split(api, home)
    assert 'no sound there' in api.find_sounds('freesound', parts['section'], 'synth', 0.1, 0.5, '')['problem']
    assert 'problem' in api.split_song('../x', 0.0, 4.0)
    assert 'too long' in api.split_song(opened['id'], 0.0, 31.0)['problem']
    assert not api._listening.locked()
    with pytest.raises(InvalidReference):
        song._part_file('../../x', 'synth')


def test_one_thing_at_a_time_and_no_new_code_meanwhile(home, monkeypatch):
    api, started, go_on = Api(), threading.Event(), threading.Event()

    def slow(link):
        started.set()
        go_on.wait(5)
        return {'id': 'x'}
    monkeypatch.setattr(song, 'open_song', slow)
    thread = threading.Thread(target=api.open_song, args=('x',))
    thread.start()
    started.wait(5)
    api._code = api._broken = None
    assert 'still working' in api.split_song('x', 0, 1)['problem']
    assert api.update_if_changed(True) == 'waiting'
    go_on.set()
    thread.join()


def test_ratings_are_kept(home):
    api = Api()
    api.rate_sound({'sound': 1, 'close': True})
    api.rate_sound({'sound': 2, 'close': False})
    rows = [json.loads(line) for line in (song.references_dir() / 'ratings.jsonl').read_text().splitlines()]
    assert [(r['sound'], r['close']) for r in rows] == [(1, True), (2, False)] and rows[0]['at']
