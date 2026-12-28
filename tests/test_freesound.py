"""freesound_kit: license screening, attribution, reference matching, kit shape, .env loading.

No test touches the network: ep133_mcp.audio.freesound._http_get is replaced by a
fake Freesound that serves synthesized Ogg previews.
"""

import json
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse

import pytest

np = pytest.importorskip('numpy', reason='audio extra not installed')
sf = pytest.importorskip('soundfile', reason='audio extra not installed')
pytest.importorskip('librosa', reason='audio extra not installed')

from ep133_mcp import env
from ep133_mcp.audio import freesound as fs
from ep133_mcp.audio import kit as kit_module
from ep133_mcp.audio.errors import FetchFailed, InvalidReference
from ep133_mcp.safety import preflight

RATE = 44100
CC0 = 'http://creativecommons.org/publicdomain/zero/1.0/'
BY3 = 'http://creativecommons.org/licenses/by/3.0/'
BY4 = 'https://creativecommons.org/licenses/by/4.0/'
BYNC = 'http://creativecommons.org/licenses/by-nc/4.0/'
SAMPLING = 'http://creativecommons.org/licenses/sampling+/1.0/'


# --- synthesized sounds -------------------------------------------------------------------

def decay(seconds, tau):
    t = np.arange(int(RATE * seconds)) / RATE
    return t, np.exp(-t / tau)


def kick(freq=55.0):
    t, env_ = decay(0.6, 0.12)
    return 0.8 * np.sin(2 * np.pi * freq * t) * env_


def snare():
    t, env_ = decay(0.4, 0.06)
    rng = np.random.default_rng(1)
    return 0.5 * (rng.standard_normal(len(t)) * 0.6 + np.sin(2 * np.pi * 190 * t)) * env_


def hat():
    t, env_ = decay(0.15, 0.02)
    rng = np.random.default_rng(2)
    noise = rng.standard_normal(len(t))
    return 0.4 * np.diff(noise, prepend=0.0) * env_


def tone(midi, seconds=0.8):
    t, env_ = decay(seconds, 0.4)
    return 0.6 * np.sin(2 * np.pi * 440.0 * 2 ** ((midi - 69) / 12) * t) * env_


def with_silence(y, lead=0.25, tail=0.5):
    return np.concatenate([np.zeros(int(RATE * lead)), y, np.zeros(int(RATE * tail))]).astype(np.float32)


def ogg_bytes(tmp_path, name, y):
    path = tmp_path / f'{name}.ogg'
    sf.write(str(path), np.stack([y, y], axis=1), RATE, format='OGG', subtype='VORBIS')
    return path.read_bytes()


class FakeFreesound:
    """Search results by query substring; previews by URL. Records every request."""

    def __init__(self, tmp_path, catalogue):
        self.requests = []
        self.previews = {}
        self.results = {}
        for query, sounds in catalogue.items():
            rows = []
            for sound_id, name, license_url, audio in sounds:
                url = f'https://cdn.freesound.org/previews/{sound_id}-hq.ogg'
                self.previews[url] = ogg_bytes(tmp_path, str(sound_id), with_silence(audio))
                rows.append({'id': sound_id, 'name': name, 'username': f'user{sound_id}', 'license': license_url,
                             'url': f'https://freesound.org/people/user{sound_id}/sounds/{sound_id}/',
                             'duration': 1.2, 'previews': {fs.PREVIEW: url}})
            self.results[query] = rows

    def __call__(self, url, headers):
        self.requests.append((url, headers))
        if url in self.previews:
            assert 'Authorization' not in headers, 'previews must not carry the key'
            return self.previews[url]
        parsed = urlparse(url)
        assert parsed.path == '/apiv2/search/'
        assert headers['Authorization'] == 'Token test-key'
        query = parse_qs(parsed.query)['query'][0]
        rows = next((rows for q, rows in self.results.items() if q in query), [])
        return json.dumps({'count': len(rows), 'results': rows}).encode()

    def searches(self):
        return [parse_qs(urlparse(u).query) for u, _ in self.requests if '/search/' in u]

    def fetched(self):
        return [u for u, _ in self.requests if u in self.previews]


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv('EP133_REFERENCES_DIR', str(tmp_path / 'references'))
    monkeypatch.setenv(fs.ENV_KEY, 'test-key')


def install(monkeypatch, fake):
    monkeypatch.setattr(fs, '_http_get', fake)
    return fake


def catalogue():
    return {
        'kick': [(101, 'Bright kick', CC0, kick(180.0)), (102, 'Sub kick', CC0, kick(50.0)),
                 (103, 'Sampled kick', SAMPLING, kick(60.0))],
        'snare': [(201, 'Snare credit', BY3, snare()), (202, 'Snare free', CC0, snare())],
        'hihat': [(301, 'Hat nc', BYNC, hat()), (302, 'Hat free', CC0, hat())],
        'bass': [(401, 'Bass C2', CC0, tone(36)), (402, 'Bass G2', CC0, tone(43))],
    }


# --- licenses -----------------------------------------------------------------------------

@pytest.mark.parametrize('url, key', [(CC0, 'cc0'), (BY3, 'by'), (BY4, 'by'), (BYNC, 'by-nc'),
                                      (SAMPLING, None), (None, None), ('', None)])
def test_license_urls_are_classified(url, key):
    assert fs.classify_license(url)[0] == key


def test_license_names_carry_versions():
    assert fs.classify_license(BY4)[1] == 'CC BY 4.0'
    assert fs.classify_license(CC0)[1] == 'CC0 1.0'


def test_license_filter_matches_freesound_syntax():
    assert fs.license_filter(['cc0']) == 'license:"Creative Commons 0"'
    assert fs.license_filter(['cc0', 'by']) == 'license:("Creative Commons 0" OR "Attribution")'


def test_unknown_policy_is_refused():
    with pytest.raises(InvalidReference):
        fs._validate_licenses(['sampling+'])


# --- building a kit -------------------------------------------------------------------------

def test_cc0_kit_screens_licenses_before_download(tmp_path, monkeypatch):
    fake = install(monkeypatch, FakeFreesound(tmp_path, catalogue()))
    record = fs.freesound_kit(want=['kick', 'snare', 'hat'], out=str(tmp_path / 'kit'))

    assert record['status'] == 'built' and record['source'] == 'freesound'
    assert [s['freesound_id'] for s in record['slices']] == [101, 202, 302]
    reasons = {r['id']: r['reason'] for r in record['rejected']}
    assert reasons[103] == 'license not recognised'
    assert reasons[201].startswith('license CC BY 3.0 not allowed')
    assert reasons[301].startswith('license CC BY-NC 4.0 not allowed')
    # Rejected sounds are never downloaded.
    assert not any(str(i) in u for u in fake.fetched() for i in (103, 201, 301))
    assert all(s['filter'][0].startswith('license:"Creative Commons 0" duration:[* TO 3]') for s in fake.searches())
    assert record['attribution_required'] is False and record['attribution_file'] is None
    assert not (tmp_path / 'kit' / 'ATTRIBUTION.txt').exists()


def test_slices_fit_the_device_and_match_install_kit(tmp_path, monkeypatch):
    install(monkeypatch, FakeFreesound(tmp_path, catalogue()))
    record = fs.freesound_kit(want=['kick', 'snare', 'hat', 'bass'], out=str(tmp_path / 'kit'))
    samples = [preflight.read_sample(s['path']) for s in record['slices']]
    assert all(s.duration_seconds <= kit_module.MAX_SLICE_S for s in samples)
    assert sum(len(s.pcm) for s in samples) == record['required_pcm_bytes']
    assert record['install_mapping'] == [{'pad': s['pad'], 'path': s['path']} for s in record['slices']]
    # Lead silence is trimmed: the synthesized sounds start 250 ms into the preview.
    assert all(0.24 <= s['source_s'][0] <= 0.25 for s in record['slices'])
    # The written kit.json is what the tool returned, minus status.
    on_disk = json.loads((tmp_path / 'kit' / 'kit.json').read_text())
    assert on_disk == {k: v for k, v in record.items() if k != 'status'}


def test_attribution_sidecars_when_credit_is_allowed(tmp_path, monkeypatch):
    install(monkeypatch, FakeFreesound(tmp_path, catalogue()))
    record = fs.freesound_kit(want=['snare', 'snare'], licenses=['cc0', 'by'], out=str(tmp_path / 'kit'))
    assert [s['freesound_id'] for s in record['slices']] == [201, 202]   # relevance order, each sound once
    credited = json.loads((tmp_path / 'kit' / '01_snare.json').read_text())
    assert credited['license'] == 'CC BY 3.0' and credited['license_url'] == BY3
    assert credited['obligations'] and credited['author'] == 'user201'
    assert credited['url'] in credited['attribution'] and 'CC BY 3.0' in credited['attribution']
    free = json.loads((tmp_path / 'kit' / '02_snare.json').read_text())
    assert free['obligations'] == []
    assert record['attribution_required'] is True
    text = (tmp_path / 'kit' / 'ATTRIBUTION.txt').read_text()
    assert 'Snare credit' in text and 'Snare free' not in text


def test_pitched_pads_report_their_note(tmp_path, monkeypatch):
    install(monkeypatch, FakeFreesound(tmp_path, catalogue()))
    record = fs.freesound_kit(want=['bass', 'bass'], out=str(tmp_path / 'kit'))
    assert sorted(s['note'] for s in record['slices']) == [36, 43]


def test_reference_kit_picks_the_nearest_sound(tmp_path, monkeypatch):
    install(monkeypatch, FakeFreesound(tmp_path, catalogue()))
    ref_dir = tmp_path / 'ref' / 'kit'
    ref_dir.mkdir(parents=True)
    sf.write(str(ref_dir / '01_kick.wav'), kick(50.0).astype(np.float32), RATE, subtype='PCM_16')
    (ref_dir / 'kit.json').write_text(json.dumps({
        'clip': str(tmp_path / 'ref' / 'clip.wav'), 'bpm': 120.0, 'key': 'C minor',
        'slices': [{'pad': 1, 'class': 'kick', 'note': None, 'path': str(ref_dir / '01_kick.wav')},
                   {'pad': 2, 'class': 'bass', 'note': 43, 'path': str(ref_dir / '02_bass.wav')}]}))
    record = fs.freesound_kit(want=['kick', 'bass'], kit=str(ref_dir / 'kit.json'), out=str(tmp_path / 'kit'))
    # Relevance order would give 101 (bright) and 401 (C2); the reference wants a sub kick and G2.
    assert [s['freesound_id'] for s in record['slices']] == [102, 402]
    assert record['reference_kit'] == str(ref_dir / 'kit.json') and record['bpm'] == 120.0
    assert all('distance_from_reference' in s for s in record['slices'])


def voice(midi, partials, seconds=0.8, attack=0.002, tau=0.4):
    """A note with the given harmonic strengths, attack and fade."""
    t = np.arange(int(RATE * seconds)) / RATE
    f = 440.0 * 2 ** ((midi - 69) / 12)
    y = sum(a * np.sin(2 * np.pi * f * (k + 1) * t) for k, a in enumerate(partials))
    return 0.5 * y / np.abs(y).max() * np.minimum(1, t / attack) * np.exp(-t / tau)


SAW = [1 / k for k in range(1, 25)]
SINE = [1.0]


def pitched_kit(tmp_path, monkeypatch, cls, note, target, sounds):
    query = {'bass': 'bass', 'melodic': 'synth stab'}[cls]
    install(monkeypatch, FakeFreesound(tmp_path, {query: sounds}))
    ref_dir = tmp_path / 'ref'
    ref_dir.mkdir()
    sf.write(str(ref_dir / 'target.wav'), target.astype(np.float32), RATE, subtype='PCM_16')
    (ref_dir / 'kit.json').write_text(json.dumps({'slices': [
        {'pad': 1, 'class': cls, 'note': note, 'path': str(ref_dir / 'target.wav')}]}))
    return fs.freesound_kit(want=[cls], kit=str(ref_dir / 'kit.json'), out=str(tmp_path / 'kit'))['slices'][0]


@pytest.mark.parametrize('cls, note', [('bass', 40), ('melodic', 64)])
def test_tone_beats_note_and_the_slice_is_tuned(tmp_path, monkeypatch, cls, note):
    s = pitched_kit(tmp_path, monkeypatch, cls, note, voice(note, SAW),
                    [(1, 'Same note, dull', CC0, voice(note, SINE)), (2, 'Right tone', CC0, voice(note + 5, SAW))])
    assert s['freesound_id'] == 2
    assert s['note'] == note and s['retuned_semitones'] == -5
    y, sr = fs.load_mono(fs.Path(s['path']))
    heard = kit_module.pitched_onsets(y, sr, [0.0], [0.5], kit_module.PITCH_RANGES[cls])
    assert heard[0]['midi'] == note


def test_attack_and_fade_count(tmp_path, monkeypatch):
    s = pitched_kit(tmp_path, monkeypatch, 'melodic', 60, voice(60, SAW, tau=0.08),
                    [(1, 'Slow swell', CC0, voice(60, SAW, attack=0.4, tau=2.0)),
                     (2, 'Short pluck', CC0, voice(60, SAW, tau=0.08))])
    assert s['freesound_id'] == 2


def test_a_reference_cut_short_does_not_punish_a_longer_sound():
    whole = voice(60, SAW)
    assert fs.tone_distance(whole[:int(0.15 * RATE)], RATE, whole, RATE) < 1.0


def test_tone_distance_does_not_depend_on_loudness_or_the_other_candidates():
    saw, sine = voice(60, SAW), voice(60, SINE)
    assert fs.tone_distance(saw, RATE, saw * 0.1, RATE) < 0.5
    assert fs.tone_distance(saw, RATE, sine, RATE) > 5


def test_a_short_closed_hat_is_not_matched_by_a_ringing_one():
    ringing = voice(100, [1, .8, .9, .7], seconds=0.9, tau=0.5)
    closed = np.concatenate([hat(), np.zeros(int(0.1 * RATE))])
    other = hat()[:int(0.12 * RATE)] * 0.5
    assert fs.tone_distance(closed, RATE, other, RATE) < fs.tone_distance(closed, RATE, ringing, RATE) / 2


def test_options_come_from_different_packs_and_do_not_sound_the_same():
    def option(i, pack, y):
        y = y.astype(np.float32)
        return (float(i), {'sound': {'id': i, 'username': 'u', 'pack': pack}, 'y': y, 'sr': RATE,
                           'start': 0.0, 'end': len(y) / RATE})
    ranked = [option(1, 'a', voice(60, SAW)), option(2, 'a', voice(60, SINE)), option(3, 'b', voice(60, SAW) * 0.5),
              option(4, 'c', voice(60, SINE)), option(5, None, voice(60, SAW, tau=0.05))]
    assert [c['sound']['id'] for _, c in fs.distinct(ranked, 3)] == [1, 4, 5]


def test_a_note_too_far_to_retune_loses(tmp_path, monkeypatch):
    s = pitched_kit(tmp_path, monkeypatch, 'melodic', 48, voice(48, SAW),
                    [(1, 'Two octaves up', CC0, voice(72, SAW)), (2, 'In reach', CC0, voice(50, SINE))])
    assert s['freesound_id'] == 2


def test_clip_without_extract_kit_is_refused(tmp_path, monkeypatch):
    install(monkeypatch, FakeFreesound(tmp_path, catalogue()))
    with pytest.raises(InvalidReference, match='Reference kit not found'):
        fs.freesound_kit(want=['kick'], clip=str(tmp_path / 'song' / 'clip.wav'))


def test_queries_by_pad_and_vibe(tmp_path, monkeypatch):
    fake = install(monkeypatch, FakeFreesound(tmp_path, catalogue()))
    record = fs.freesound_kit(want=['kick', 'perc'], vibe='dusty', queries={'2': 'hihat shaker'},
                              out=str(tmp_path / 'kit'))
    assert [q['query'][0] for q in fake.searches()] == ['dusty kick drum', 'hihat shaker']
    assert [s['query'] for s in record['slices']] == ['dusty kick drum', 'hihat shaker']


def test_unfilled_pads_say_why(tmp_path, monkeypatch):
    install(monkeypatch, FakeFreesound(tmp_path, catalogue()))
    record = fs.freesound_kit(want=['kick', 'kick', 'kick'], out=str(tmp_path / 'kit'))
    assert [s['freesound_id'] for s in record['slices']] == [101, 102]
    assert record['unfilled'] == [{'pad': 3, 'class': 'kick', 'query': 'kick drum',
                                   'reason': 'no unused candidate under the license policy'}]


def test_previews_are_cached(tmp_path, monkeypatch):
    fake = install(monkeypatch, FakeFreesound(tmp_path, catalogue()))
    fs.freesound_kit(want=['kick'], out=str(tmp_path / 'a'))
    first = len(fake.fetched())
    fs.freesound_kit(want=['kick'], out=str(tmp_path / 'b'))
    assert len(fake.fetched()) == first


# --- failures ---------------------------------------------------------------------------------

def test_missing_key_is_structured(monkeypatch):
    monkeypatch.delenv(fs.ENV_KEY)
    assert fs.status()['configured'] is False
    with pytest.raises(fs.FreesoundUnavailable) as e:
        fs.freesound_kit(want=['kick'])
    assert fs.ENV_KEY in e.value.detail['next_step']


def test_rejected_key_and_rate_limit(monkeypatch):
    def refuse(code):
        def fake(url, headers):
            raise HTTPError(url, code, 'no', {}, None)
        return fake

    monkeypatch.setattr(fs, '_http_get', refuse(401))
    with pytest.raises(fs.FreesoundUnavailable):
        fs.freesound_kit(want=['kick'])
    monkeypatch.setattr(fs, '_http_get', refuse(429))
    with pytest.raises(FetchFailed, match='rate limit'):
        fs.freesound_kit(want=['kick'])


def test_status_never_reports_the_key():
    assert fs.status() == {'configured': True}


# --- transcribe_groove with a Freesound kit -------------------------------------------------

def test_classify_detector_refuses_a_freesound_kit(tmp_path, monkeypatch):
    import synth_reference
    from ep133_mcp.audio import groove

    install(monkeypatch, FakeFreesound(tmp_path, catalogue()))
    truth = synth_reference.write(tmp_path / 'song')
    record = fs.freesound_kit(want=['kick', 'snare', 'hat'], out=str(tmp_path / 'kit'))
    args = dict(separation='hpss', beat_tracker='librosa')
    with pytest.raises(InvalidReference, match='Freesound kit'):
        groove.transcribe_groove(truth['clip'], record['kit'], **args)
    banded = groove.transcribe_groove(truth['clip'], record['kit'], detector='bands', **args)
    assert set(banded['pattern']['steps']) == {'1', '2', '3'}
    assert banded['kit'] == record['kit']
    assert all('x' in row for row in banded['pattern']['steps'].values())


# --- .env --------------------------------------------------------------------------------------

def test_parse_env_dotenv_lines():
    text = '# creds\nexport FREESOUND_API_KEY="abc"\nOTHER = x=y\nnot a line\n'
    assert env.parse_env(text) == {'FREESOUND_API_KEY': 'abc', 'OTHER': 'x=y'}


def test_parse_env_mcp_config_snippet():
    text = json.dumps({'mcpServers': {'ep133': {'command': 'uv', 'env': {'FREESOUND_API_KEY': 'abc'}}}})
    assert env.parse_env(text) == {'FREESOUND_API_KEY': 'abc'}
    assert env.parse_env('{not json') == {}


def test_load_env_never_overrides(tmp_path, monkeypatch):
    path = tmp_path / '.env'
    path.write_text('EP133_TEST_A=from-file\nEP133_TEST_B=from-file\n')
    monkeypatch.setenv('EP133_TEST_A', 'already')
    monkeypatch.delenv('EP133_TEST_B', raising=False)
    assert env.load_env([path, path]) == ['EP133_TEST_B']
    import os
    assert os.environ['EP133_TEST_A'] == 'already' and os.environ['EP133_TEST_B'] == 'from-file'
    monkeypatch.delenv('EP133_TEST_B')
