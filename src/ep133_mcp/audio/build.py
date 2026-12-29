"""Build a synth sound that measures like one spot in a song.

Two slightly detuned saw/square oscillators per note, a low-pass that opens at each hit and closes
in its own time, soft drive, a flanger and a simple volume shape. A pulsing bass often keeps its volume:
only what is above the low-pass comes and goes. The notes are read from the target; every
other setting is searched for until the sound is as close as it gets in BUILD_S seconds.
Fitted at half the device's usual rate for speed, rendered at the full rate.
"""

from __future__ import annotations

import math
import time

FIT_RATE = 22050
RATE = 44100
BUILD_S = 25.0
FIT_S = 1.5                     # a longer sound is judged by its start, or there is time for too few tries
MAX_NOTES = 6
LOW_NOTE, HIGH_NOTE = 24, 96
FLOOR_DB = -45.0
MOVING_DB = -30.0               # quieter bands do not say how a sound moves
BASE_HZ = 27.5
FINE, COARSE = 24, 6            # bands per octave: fine enough to tell notes apart, coarse for how the sound moves

# saw against square, detune in cents, log2 of the low-pass, its resonance, drive, flanger mix, delay ms,
# sweep ms, sweep Hz, log10 attack s, log10 fade s, level held after the fade, octaves the low-pass opens,
# log10 seconds in which it closes
SETTINGS = [(0, 1), (0, 25), (7, 13.3), (.5, 5), (.1, 3), (0, .9), (.3, 6), (0, 2), (.1, 2),
            (-3, -.5), (-1.7, .7), (0, 1), (0, 4.5), (-1.7, .3)]


def _blep(phase, step):
    import numpy as np

    out = np.zeros_like(phase)
    start = phase < step
    t = phase[start] / step
    out[start] = t + t - t * t - 1
    end = phase > 1 - step
    t = (phase[end] - 1) / step
    out[end] = t * t + t + t + 1
    return out


def _oscillator(hz: float, n: int, rate: int, saw: float, phase: float):
    import numpy as np

    step = hz / rate
    p = (np.arange(1, n + 1) * step + phase) % 1
    edge = _blep(p, step)
    square = np.where(p < .5, 1., -1.) + edge - _blep((p + .5) % 1, step)
    return saw * (2 * p - 1 - edge) + (1 - saw) * square


def _low_pass(x, hz: float, resonance: float, rate: int):
    import numpy as np
    from scipy.signal import lfilter

    w = 2 * math.pi * min(hz, .45 * rate) / rate
    for q in (resonance, .7):
        a, c = math.sin(w) / (2 * q), math.cos(w)
        x = lfilter(np.array([(1 - c) / 2, 1 - c, (1 - c) / 2]) / (1 + a), [1, -2 * c / (1 + a), (1 - a) / (1 + a)], x)
    return x


def render(settings, notes: list[int], levels, seconds: float, rate: int = RATE, ring: float = .01,
           every: float | None = None):
    """The sound at these notes, levels in dB, fading to nothing over its last `ring` seconds.

    With `every`, it is hit again each so many seconds, a little differently each time."""
    import numpy as np

    saw, cents, cut, q, drive, wet, delay, sweep, speed, attack, fade, held, opens, close = settings
    n = int(seconds * rate)
    t = np.arange(n) / rate
    phases = np.random.default_rng(3).random(2 * len(notes))
    x = np.zeros(n)
    for i, (note, level) in enumerate(zip(notes, levels)):
        hz = 440 * 2 ** ((note - 69) / 12)
        for side in (0, 1):
            x += 10 ** (level / 20) * _oscillator(hz * 2 ** ((2 * side - 1) * cents / 1200), n, rate, saw, phases[2 * i + side])
    since, strength = t, 1.0                    # the time since the last hit, and how hard it was
    if every:
        hit = (t / every).astype(int)
        since = t - hit * every
        strength = 10 ** (np.random.default_rng(5).normal(0, 1.5, hit[-1] + 1) / 20)[hit]
    falling = np.exp(-since / 10 ** fade)
    closed = _low_pass(x, 2 ** cut, q, rate)
    if opens > .1:
        half, full = (_low_pass(x, 2 ** (cut + share * opens), q, rate) - closed for share in (.5, 1))
        wide = np.minimum(1, since / .005) * np.exp(-since / 10 ** close) * strength
        x = closed + (np.sqrt(wide) * half + wide * full) / 2
    else:
        x = closed
    x = np.tanh(x * drive / (np.abs(x).max() + 1e-9))
    if wet > .02:
        behind = (delay + sweep * (1 + np.sin(2 * math.pi * speed * t)) / 2) / 1000 * rate
        k = np.arange(n)
        x = x + wet * np.interp(k - behind, k, x, left=0)
    shape = np.minimum(1, t / 10 ** attack) * (held + (1 - held) * falling) * np.minimum(1, (seconds - t) / ring)
    return x * shape


class _Picture:
    """What a sound is judged by: its long-term spectrum in fine bands, and coarse bands over time."""

    def __init__(self, n: int):
        import numpy as np

        self.size = 4096
        self.short = 1024
        self.n = n
        self.fine = self._bands(self.size, FINE)
        self.coarse = self._bands(self.short, COARSE)
        self.taper = np.hanning(n)

    def _bands(self, size, per_octave):
        import numpy as np

        size = max(size, self.n) if per_octave == FINE else size
        hz = np.fft.rfftfreq(size, 1 / FIT_RATE)
        band = np.round(per_octave * np.log2(np.maximum(hz, 1) / BASE_HZ)).astype(int)
        good = np.flatnonzero((band >= 0) & (hz < 9000))
        return size, good, band[good], int(band[good].max()) + 1

    @staticmethod
    def _db(power):
        import numpy as np

        db = 10 * np.log10(power + 1e-20)
        return np.maximum(db - db.max(), FLOOR_DB)

    def __call__(self, x):
        import numpy as np
        from scipy.signal import stft

        size, good, band, count = self.fine
        fine = np.bincount(band, np.abs(np.fft.rfft(x * self.taper, size))[good] ** 2, count)
        size, good, band, count = self.coarse
        power = np.abs(stft(x, FIT_RATE, nperseg=size, noverlap=size // 2)[2]) ** 2
        coarse = np.zeros((count, power.shape[1]))
        np.add.at(coarse, band, power[good])
        return self._db(fine), self._db(coarse)

    def difference(self, a, b) -> float:
        """How far a is from b, the sound to copy: its spectrum, its bands over time, and how each band moves.

        The last one matters most to the ear in a pulsing sound: the low end can hold still while the buzz
        above it opens and closes. Averaged in with the levels, that movement would hardly count."""
        import numpy as np

        total = 0.0
        for one, other in zip(a, b):
            heard = np.maximum(one, other) > FLOOR_DB
            total += float(np.sqrt(np.mean((one - other)[heard] ** 2)))
        loud = b[1].max(axis=1) > MOVING_DB
        one, other = (x[1][loud] - x[1][loud].mean(axis=1, keepdims=True) for x in (a, b))
        return (total + 2 * float(np.sqrt(np.mean((one - other) ** 2)))) / 4


def pulse(y, rate: int, near: float) -> float | None:
    """Seconds between the hits of a part that repeats about every `near` seconds, or None when it does not."""
    import librosa
    import numpy as np

    hop = 256
    onsets = librosa.onset.onset_strength(y=np.asarray(y, dtype=np.float32), sr=rate, hop_length=hop)
    at, length = np.arange(len(onsets)), len(y) / rate
    if length < 4 * near:
        return None
    best = (0.0, near)                          # the median: one loud hit is not a pulse
    for every in np.linspace(.85 * near, 1.15 * near, 121):
        for phase in np.linspace(0, every, 24, endpoint=False):
            beats = np.arange(phase, length, every) * rate / hop
            best = max(best, (float(np.median(np.interp(beats, at, onsets))), float(every)))
    return best[1] if best[0] > 2 * onsets.mean() else None


def find_notes(y, rate: int) -> list[int]:
    """The notes sounding in y, lowest first: the fewest harmonic series that explain its spectrum."""
    import numpy as np
    from scipy.optimize import nnls

    size = 2 ** 16
    spectrum = np.abs(np.fft.rfft(y * np.hanning(len(y)), size))
    hz = np.fft.rfftfreq(size, 1 / rate)
    band = np.round(36 * np.log2(np.maximum(hz, 1) / BASE_HZ)).astype(int)
    good = (band >= 0) & (hz < 5000)
    count = int(band[good].max()) + 1
    seen = np.zeros(count)
    np.maximum.at(seen, band[good], spectrum[good])
    width = max(1.0, 36 * math.log2(1 + 2 * rate / len(y) / 150))     # a short sound blurs its low notes
    columns, notes = [], list(range(LOW_NOTE, HIGH_NOTE + 1))
    for note in notes:
        series = np.zeros(count)
        for k in range(1, 21):
            at = 36 * math.log2(440 * 2 ** ((note - 69) / 12) * k / BASE_HZ)
            if 0 <= at < count:
                series += np.exp(-.5 * ((np.arange(count) - at) / width) ** 2) / k
        columns.append(series)
    weights, _ = nnls(np.array(columns).T, seen / (seen.max() + 1e-12))
    found: list[int] = []
    for i in np.argsort(-weights):
        # A low or short sound smears over its neighbours, so two notes a semitone apart are one.
        if weights[i] > .2 * weights.max() and len(found) < MAX_NOTES and all(abs(notes[i] - n) > 1 for n in found):
            found.append(notes[i])
    return sorted(found)


def build(y, rate: int, notes: list[int], seconds: float, step=lambda text: None) -> tuple[list, list, float]:
    """(settings, note levels in dB, difference) of the closest sound found."""
    import librosa
    import numpy as np
    from scipy.optimize import differential_evolution

    target = np.asarray(librosa.resample(np.asarray(y[:int(FIT_S * rate)], dtype=np.float32), orig_sr=rate, target_sr=FIT_RATE), dtype=np.float64)
    length = len(target) / FIT_RATE
    picture = _Picture(len(target))
    goal = picture(target)
    levels = len(notes) if len(notes) > 1 else 0

    def loss(v):
        x = render(v[levels:], notes, v[:levels] if levels else [0], length, FIT_RATE)
        return picture.difference(picture(np.pad(x, (0, len(target) - len(x)))), goal)

    began = time.monotonic()

    def stop(*_, **__):
        spent = time.monotonic() - began
        step(f"Building the sound, {min(99, int(100 * spent / seconds))}%")
        return spent > seconds

    best = differential_evolution(loss, [(-24, 0)] * levels + SETTINGS, popsize=5, maxiter=10000, tol=0, seed=1,
                                  mutation=(.4, .9), recombination=.8, callback=stop, polish=False, init="sobol")
    return list(best.x[levels:]), list(best.x[:levels]) if levels else [0], float(best.fun)
