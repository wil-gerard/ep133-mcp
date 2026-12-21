"""extract_kit with DrumSep parts: every pad cut from its own drum, old clustering as the fallback.

The separator is replaced with synthesized parts; no model or subprocess runs.
"""

import subprocess

import pytest

np = pytest.importorskip('numpy', reason='audio extra not installed')
pytest.importorskip('librosa', reason='audio extra not installed')
import soundfile as sf

from ep133_mcp.audio import deps, drums, kit
import synth_reference

SR = 44100
KICKS = [0.5 * i for i in range(8)]
SNARES = [0.5 + i for i in range(4)]
HATS = [0.25 + 0.5 * i for i in range(8)]


def burst(times, tone, length, level, duration):
    y = np.zeros(int(duration * SR), dtype=np.float32)
    t = np.arange(int(length * SR)) / SR
    rng = np.random.default_rng(0)
    sound = (np.sin(2 * np.pi * tone * t) if tone else rng.uniform(-1, 1, len(t))) * np.exp(-t * 6 / length)
    for start in times:
        i = int(start * SR)
        n = min(len(sound), len(y) - i)
        y[i:i + n] += (level * sound[:n]).astype(np.float32)
    return y


@pytest.fixture
def clip(tmp_path):
    return synth_reference.write(tmp_path / 'ref')['clip']


@pytest.fixture
def analyzed(clip, monkeypatch):
    """The fallback analysis, labelled demucs so the drum split is attempted."""
    record = kit.analyze_reference(clip, 'hpss', 'librosa')
    record = {**record, 'separation': {'method': 'demucs', 'model': 'htdemucs'}}
    monkeypatch.setattr(kit, 'analyze_reference', lambda *a, **k: record)
    return record


def fake_separator(monkeypatch, duration, crash_level=0.0005, hats=HATS, hat_level=0.5):
    parts = {
        'kick': burst(KICKS, 60, 0.3, 0.8, duration), 'snare': burst(SNARES, 900, 0.15, 0.7, duration),
        'hh': burst(hats, 9000, 0.06, hat_level, duration), 'toms': np.zeros(int(duration * SR), dtype=np.float32),
        'ride': np.zeros(int(duration * SR), dtype=np.float32),
        'crash': burst([1.0], None, 0.8, crash_level, duration),
    }
    calls = []

    def run(cmd, timeout):
        calls.append(cmd)
        out = cmd[cmd.index('--output_dir') + 1]
        for name, y in parts.items():
            sf.write(f'{out}/drums_({name})_model.wav', np.stack([y, y], axis=1), SR)
        return subprocess.CompletedProcess(cmd, 0, '', '')

    monkeypatch.setattr(drums, '_run', run)
    monkeypatch.setattr(deps, 'which', lambda name: f'/bin/{name}')
    return calls


def low_share(path):
    y, sr = sf.read(path)
    power = np.abs(np.fft.rfft(y)) ** 2
    return power[np.fft.rfftfreq(len(y), 1 / sr) < 150].sum() / power.sum()


def test_each_pad_comes_from_its_own_part(clip, analyzed, monkeypatch):
    fake_separator(monkeypatch, analyzed['duration_s'])
    record = kit.extract_kit(clip, want=['kick', 'snare', 'hat'])
    assert record['drum_split']['method'] == 'drumsep'
    by_class = {s['class']: s for s in record['slices']}
    assert [by_class[c]['part'] for c in ('kick', 'snare', 'hat')] == ['kick', 'snare', 'hat']
    assert low_share(by_class['kick']['path']) > 0.9
    assert low_share(by_class['snare']['path']) < 0.01 and low_share(by_class['hat']['path']) < 0.01
    for cls, times in (('kick', KICKS), ('snare', SNARES), ('hat', HATS)):
        # Cut on the attack, so the pad does not sound late.
        start = by_class[cls]['source_s'][0]
        assert min(abs(start - t) for t in times) < 0.006
    assert record['drum_clusters']['snare']['onsets'] == len(SNARES)


def test_near_silent_parts_are_not_offered_as_perc(clip, analyzed, monkeypatch):
    fake_separator(monkeypatch, analyzed['duration_s'])
    assert [u['class'] for u in kit.extract_kit(clip, want=['kick', 'perc'])['unfilled']] == ['perc']


def test_an_audible_extra_part_fills_perc(clip, analyzed, monkeypatch):
    fake_separator(monkeypatch, analyzed['duration_s'], crash_level=0.5)
    record = kit.extract_kit(clip, want=['kick', 'perc'])
    assert [(s['class'], s['part']) for s in record['slices']] == [('kick', 'kick'), ('perc', 'crash')]


def test_quiet_hats_that_repeat_are_kept(clip, analyzed, monkeypatch):
    level = 0.06 * float(np.abs(sf.read(analyzed['stems']['drums']['path'])[0]).max())   # -24 dB
    fake_separator(monkeypatch, analyzed['duration_s'], hat_level=level)
    record = kit.extract_kit(clip, want=['hat'])
    assert record['unfilled'] == [] and record['drum_clusters']['hat']['onsets'] == len(HATS)


def test_one_quiet_hat_is_leakage(clip, analyzed, monkeypatch):
    level = 0.06 * float(np.abs(sf.read(analyzed['stems']['drums']['path'])[0]).max())
    fake_separator(monkeypatch, analyzed['duration_s'], hats=[1.5], hat_level=level)
    record = kit.extract_kit(clip, want=['kick', 'hat'])
    assert record['unfilled'] == [{'pad': 2, 'class': 'hat', 'reason': 'no hat in the separated drums'}]


def test_parts_are_cached(clip, analyzed, monkeypatch):
    calls = fake_separator(monkeypatch, analyzed['duration_s'])
    kit.extract_kit(clip, want=['kick'])
    kit.extract_kit(clip, want=['snare'])
    assert len(calls) == 1


@pytest.mark.parametrize('failure', ['missing', 'exit', 'timeout'])
def test_falls_back_to_clustering_and_says_why(clip, analyzed, monkeypatch, failure):
    fake_separator(monkeypatch, analyzed['duration_s'])
    if failure == 'missing':
        monkeypatch.setattr(deps, 'which', lambda name: None)
    elif failure == 'exit':
        monkeypatch.setattr(drums, '_run', lambda cmd, timeout: subprocess.CompletedProcess(cmd, 1, '', 'boom'))
    else:
        def slow(cmd, timeout):
            raise subprocess.TimeoutExpired(cmd, timeout)
        monkeypatch.setattr(drums, '_run', slow)
    record = kit.extract_kit(clip, want=['kick', 'snare', 'hat'])
    assert record['drum_split']['method'] == 'clusters' and record['drum_split']['reason']
    assert [s['class'] for s in record['slices']] == ['kick', 'snare', 'hat']


def test_hpss_analysis_does_not_run_the_separator(clip, monkeypatch):
    calls = fake_separator(monkeypatch, 8)
    record = kit.extract_kit(clip, want=['kick'], separation='hpss', beat_tracker='librosa')
    assert calls == [] and record['drum_split']['method'] == 'clusters'
