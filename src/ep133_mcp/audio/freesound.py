"""freesound_kit: up to 12 one-shots from Freesound, in the shape extract_kit writes.

Search: one APIv2 text search per pad class (or per pad, when a query is given
for that pad), token auth from FREESOUND_API_KEY, filtered server-side to the
licenses the owner allows (CC0 only unless told otherwise) and to sources of at
most MAX_SOURCE_S. Every result is screened again here from its license URL
before anything is downloaded: a license outside the policy, or one this module
cannot name (Sampling+, missing), is never downloaded and is reported under
`rejected`, so no obligation is dropped silently.

Download: the HQ Ogg preview (originals need OAuth2), cached per sound id under
<references>/freesound/previews/. Previews are lossy ~192 kbps; the result says so.

Choice: with a reference kit (kit.json from extract_kit, or the clip it was cut
from), each drum pad takes the candidate whose whole sound is nearest the
reference slice of the same class - spectral centroid, flatness and low-band
energy, z-scored over the candidates and the reference - and each bass/melodic
pad the candidate that sounds most like the reference slice once both play the
same note (tone_distance). The chosen slice is written already tuned to that
note, up to MAX_RETUNE semitones away. A reference without audio compares the
notes alone. Without a reference,
Freesound's own relevance order stands, voiced candidates first for pitched
pads. A sound is used once per kit.

Slices: leading silence trimmed to TRIM_LEAD_DB under the peak, tail trimmed at
TRIM_TAIL_DB, at most kit.MAX_SLICE_S, then kit.write_slice (levelled by loudness, peak-capped,
faded, 46875 Hz mono 16-bit, read back with the preflight's reader). Beside
each WAV: a sidecar JSON with source URL, author, license, its obligations and
the attribution text; ATTRIBUTION.txt lists every credit the kit owes.

The result is a kit.json install_kit and transcribe_groove (detector 'bands')
read unchanged. Network access goes through _http_get so tests replace it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import Request, urlopen

from ..safety.preflight import RATE as DEVICE_RATE
from .errors import AudioError, FetchFailed, InvalidReference
from .kit import (CLASSES, DEFAULT_WANT, DRUM_CLASSES, LOW_BAND_HZ, MAX_SLICE_S, PITCH_RANGES,
                  _validate_want, _zscore, kit_paths, pitched_onsets, write_slice)
from .reference import references_dir

log = logging.getLogger(__name__)

API_ROOT = "https://freesound.org/apiv2"
USER_AGENT = "ep133-mcp"
HTTP_TIMEOUT_S = 20
ENV_KEY = "FREESOUND_API_KEY"
SEARCH_PAGE = 30
DEFAULT_CANDIDATES = 6
MAX_CANDIDATES = 15
MAX_SOURCE_S = 3.0
TRIM_LEAD_DB = -40.0
TRIM_TAIL_DB = -50.0
PRE_ROLL_S = 0.002
MAX_RETUNE = 12                # semitones, the EP-133's own pad range; further sounds like another instrument
TONE_BANDS = 32
TONE_TOP_HZ = 10000.0
TONE_HOP_S = 0.01
TONE_FLOOR_DB = -50.0          # quieter than this under the sound's loudest band counts as silence
PREVIEW = "preview-hq-ogg"
FIELDS = "id,name,username,license,url,duration,previews"
DEFAULT_QUERY = {"kick": "kick drum", "snare": "snare drum", "hat": "closed hihat", "perc": "percussion hit",
                 "bass": "bass one shot", "melodic": "synth stab"}

# Policy key -> Freesound's filter name, a readable name, and what using the sound obliges.
LICENSES = {
    "cc0": {"filter": "Creative Commons 0", "name": "CC0 1.0",
            "obligations": []},
    "by": {"filter": "Attribution", "name": "CC BY",
           "obligations": ["credit the author, name the sound, link it and the license"]},
    "by-nc": {"filter": "Attribution NonCommercial", "name": "CC BY-NC",
              "obligations": ["credit the author, name the sound, link it and the license",
                              "no commercial use"]},
}
DEFAULT_LICENSES = ("cc0",)


class FreesoundUnavailable(AudioError):
    """No API key, or Freesound refused it."""


def api_key() -> str | None:
    return os.environ.get(ENV_KEY) or None


def status() -> dict:
    """What server_status reports. Never the key."""
    if api_key():
        return {"configured": True}
    return {"configured": False,
            "next_step": f"Set {ENV_KEY} in the MCP server's env, or in .env in the server checkout."}


# --- licenses -------------------------------------------------------------------------

def classify_license(url: str | None) -> tuple[str | None, str]:
    """Policy key ('cc0', 'by', 'by-nc') and a readable name for a license URL; key None if unknown."""
    path = urlparse(url or "").path.lower().strip("/")
    parts = path.split("/")
    version = next((p for p in parts if p[:1].isdigit()), "")
    if path.startswith("publicdomain/zero"):
        return "cc0", f"CC0 {version or '1.0'}"
    if len(parts) >= 2 and parts[0] == "licenses" and parts[1] in ("by", "by-nc"):
        key = parts[1]
        return key, f"{LICENSES[key]['name']} {version}".strip()
    return None, (url or "missing")


def _validate_licenses(licenses) -> list[str]:
    if licenses is None:
        return list(DEFAULT_LICENSES)
    if isinstance(licenses, str):
        licenses = [p.strip() for p in licenses.split(",") if p.strip()]
    unknown = [p for p in licenses or [] if p not in LICENSES]
    if not licenses or unknown:
        raise InvalidReference("Unknown license policy", observed=licenses, expected=", ".join(LICENSES),
                               next_step="Omit licenses for CC0 only; add 'by' to allow attribution-required sounds.")
    return list(dict.fromkeys(licenses))


def license_filter(policy: list[str]) -> str:
    names = [f'"{LICENSES[p]["filter"]}"' for p in policy]
    return f"license:{names[0]}" if len(names) == 1 else f"license:({' OR '.join(names)})"


def attribution_text(sound: dict, license_name: str, license_url: str) -> str:
    return f'"{sound["name"]}" by {sound["username"]} ({sound["url"]}), {license_name} ({license_url})'


# --- network seam ------------------------------------------------------------------------

def _http_get(url: str, headers: dict[str, str]) -> bytes:
    request = Request(url, headers={"User-Agent": USER_AGENT, **headers})
    with urlopen(request, timeout=HTTP_TIMEOUT_S) as response:
        return response.read()


def _get(url: str, headers: dict[str, str], what: str) -> bytes:
    try:
        return _http_get(url, headers)
    except HTTPError as e:
        if e.code in (401, 403):
            raise FreesoundUnavailable("Freesound refused the API key", observed={"status": e.code},
                                       next_step=f"Check {ENV_KEY}; a new key is at freesound.org/apiv2/apply.") from e
        if e.code == 429:
            raise FetchFailed("Freesound rate limit reached", observed={"status": 429},
                              next_step="Wait a minute (or until tomorrow for the daily limit) and retry.") from e
        raise FetchFailed(f"Freesound {what} failed", observed={"status": e.code},
                          next_step="Retry; if it persists, check freesound.org status.") from e
    except (URLError, TimeoutError, OSError) as e:
        raise FetchFailed(f"Freesound {what} failed", observed=str(e)[:200],
                          next_step="Check the network connection and retry.") from e


def search(query: str, policy: list[str], key: str) -> list[dict]:
    params = {"query": query, "filter": f"{license_filter(policy)} duration:[* TO {MAX_SOURCE_S:g}]",
              "fields": FIELDS, "page_size": SEARCH_PAGE}
    body = _get(f"{API_ROOT}/search/?{urlencode(params)}", {"Authorization": f"Token {key}"}, "search")
    try:
        return list(json.loads(body)["results"])
    except (ValueError, KeyError, TypeError) as e:
        raise FetchFailed("Freesound search returned something unreadable", observed=body[:200].decode("latin-1"),
                          next_step="Retry; the API may have changed shape.") from e


def preview_path(sound_id: int) -> Path:
    return references_dir() / "freesound" / "previews" / f"{int(sound_id)}.ogg"


def fetch_preview(sound: dict) -> Path:
    path = preview_path(sound["id"])
    if path.is_file() and path.stat().st_size > 0:
        return path
    data = _get(sound["previews"][PREVIEW], {}, "preview download")
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    partial.write_bytes(data)
    partial.replace(path)
    return path


# --- audio -------------------------------------------------------------------------------

def load_mono(path: Path):
    import numpy as np
    import soundfile as sf

    audio, sr = sf.read(str(path), dtype="float32")
    mono = audio.mean(axis=1) if audio.ndim > 1 else audio
    return np.ascontiguousarray(mono), int(sr)


def trim_bounds(y, sr: int) -> tuple[float, float] | None:
    """(start_s, end_s) of the sound: lead silence and tail cut, at most MAX_SLICE_S. None if silent."""
    import numpy as np

    level = np.abs(y)
    peak = float(level.max()) if len(level) else 0.0
    if peak <= 0:
        return None
    lead = np.flatnonzero(level >= peak * 10 ** (TRIM_LEAD_DB / 20))
    tail = np.flatnonzero(level >= peak * 10 ** (TRIM_TAIL_DB / 20))
    start = max(0, int(lead[0]) - int(PRE_ROLL_S * sr))
    end = min(int(tail[-1]) + 1, start + int(MAX_SLICE_S * sr))
    return start / sr, end / sr


def sound_features(y, sr: int) -> tuple[float, float, float]:
    """Whole-sound log2 spectral centroid, spectral flatness and low-band energy ratio - what the pad plays."""
    import numpy as np

    if len(y) < 2:
        return 0.0, 0.0, 0.0
    magnitude = np.abs(np.fft.rfft(y * np.hanning(len(y))))
    power = np.square(magnitude)
    freqs = np.fft.rfftfreq(len(y), 1 / sr)
    total = float(power.sum()) + 1e-12
    centroid = float((freqs * power).sum() / total)
    flatness = float(np.exp(np.mean(np.log(magnitude + 1e-12))) / (magnitude.mean() + 1e-12))
    low = float(power[freqs < LOW_BAND_HZ].sum() / total)
    return math.log2(max(centroid, 1.0)), flatness, low


def _tone_picture(y, sr: float, seconds: float):
    """Bands over time in dB under the loudest, from the attack on; silence after the sound ends."""
    import librosa
    import numpy as np

    level = np.abs(y)
    first = int(np.argmax(level >= 0.1 * level.max())) if len(y) else 0
    y = np.asarray(y[first:first + int(seconds * sr)], dtype=np.float32)
    y = np.pad(y, (0, max(0, int(seconds * sr) - len(y))))
    power = librosa.feature.melspectrogram(y=y, sr=sr, n_fft=int(0.046 * sr), hop_length=int(TONE_HOP_S * sr),
                                           n_mels=TONE_BANDS, fmin=30.0, fmax=TONE_TOP_HZ)
    db = 10 * np.log10(power / max(float(power.max()), 1e-20) + 1e-20)
    return np.maximum(db, TONE_FLOOR_DB)


def tone_distance(target, target_sr: float, y, sr: float) -> float:
    """How different two sounds are in tone, attack and fade: RMS dB over bands and time, 0 is the same.

    Loudness is ignored, and the scale does not depend on the other candidates. Only the target's
    own length is compared, because a slice from a song is cut at the next note. A sound to be
    judged at another pitch is passed with a scaled sample rate, as a sampler would play it."""
    import numpy as np

    seconds = min(max(len(target) / target_sr, 0.05), MAX_SLICE_S)
    a, b = _tone_picture(target, target_sr, seconds), _tone_picture(y, sr, seconds)
    n = min(a.shape[1], b.shape[1])
    heard = np.maximum(a[:, :n], b[:, :n]) > TONE_FLOOR_DB      # silence in both says nothing
    return float(np.sqrt(np.mean(np.square(a[:, :n] - b[:, :n])[heard]))) if heard.any() else 0.0


def retune(candidate: dict, target: dict | None) -> int | None:
    """Semitones from the candidate's note to the target's; None when unknown or out of reach."""
    if not target or target.get("note") is None or candidate["note"] is None:
        return None
    shift = target["note"] - candidate["note"]
    return shift if abs(shift) <= MAX_RETUNE else None


def measure(sound: dict, cls: str, path: Path) -> dict | None:
    y, sr = load_mono(path)
    bounds = trim_bounds(y, sr)
    if bounds is None:
        return None
    start, end = bounds
    segment = y[int(start * sr):int(end * sr)]
    measured = {"sound": sound, "path": path, "y": y, "sr": sr, "start": start, "end": end,
                "features": sound_features(segment, sr), "note": None}
    if cls in PITCH_RANGES:
        import numpy as np

        notes = pitched_onsets(y, sr, [start], np.asarray([end - start]), PITCH_RANGES[cls])
        if notes:
            measured["note"], measured["pitch_confidence"] = notes[0]["midi"], notes[0]["confidence"]
    return measured


# --- reference kit -----------------------------------------------------------------------

def load_reference(clip: str | None, kit: str | None) -> dict | None:
    if not clip and not kit:
        return None
    path = Path(kit).expanduser() if kit else kit_paths(clip)[1]
    if not path.is_file():
        raise InvalidReference("Reference kit not found", observed=str(path), expected="kit.json from extract_kit",
                               next_step="Run extract_kit on the clip first, or omit clip/kit to use relevance order.")
    try:
        record = json.loads(path.read_text())
        slices = list(record["slices"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise InvalidReference("Reference kit is not readable", observed=str(e)[:200],
                               next_step="Re-run extract_kit.") from e
    reference: dict[str, list[dict]] = {}
    for s in slices:
        if s.get("class") not in CLASSES:
            continue
        entry = {"pad": s.get("pad"), "note": s.get("note"), "path": s.get("path")}
        if s["class"] in DRUM_CLASSES + ("perc",) and s.get("path") and Path(s["path"]).is_file():
            y, sr = load_mono(Path(s["path"]))
            entry["features"] = sound_features(y, sr)
        elif s["class"] in PITCH_RANGES and s.get("path") and Path(s["path"]).is_file():
            entry["audio"] = load_mono(Path(s["path"]))
        reference.setdefault(s["class"], []).append(entry)
    return {"kit": str(path), "clip": record.get("clip"), "bpm": record.get("bpm"), "key": record.get("key"),
            "classes": reference}


def rank(candidates: list[dict], cls: str, target: dict | None) -> list[tuple[float | None, dict]]:
    """Candidates best first with their distance to the target (None without one)."""
    import numpy as np

    if target and cls in PITCH_RANGES and target.get("audio") is not None:
        y, sr = target["audio"]
        scored = []
        for c in candidates:
            shift = retune(c, target)
            if shift is None and target.get("note") is not None:
                scored.append((math.inf, c))
                continue
            sound = c["y"][int(c["start"] * c["sr"]):int(c["end"] * c["sr"])]
            scored.append((tone_distance(y, sr, sound, c["sr"] * 2 ** ((shift or 0) / 12)), c))
        return sorted(scored, key=lambda item: item[0])
    if target and cls in PITCH_RANGES and target.get("note") is not None:
        scored = [(abs(c["note"] - target["note"]) if c["note"] is not None else math.inf, c) for c in candidates]
        return sorted(scored, key=lambda item: item[0])
    if target and target.get("features") is not None and candidates:
        z = _zscore(np.asarray([target["features"]] + [c["features"] for c in candidates], dtype=np.float64))
        scored = [(float(np.linalg.norm(z[i + 1] - z[0])), c) for i, c in enumerate(candidates)]
        return sorted(scored, key=lambda item: item[0])
    if cls in PITCH_RANGES:
        return [(None, c) for c in sorted(candidates, key=lambda c: c["note"] is None)]
    return [(None, c) for c in candidates]


# --- entry point -------------------------------------------------------------------------

def _validate_queries(queries) -> dict[str, str]:
    if not queries:
        return {}
    if not isinstance(queries, dict):
        raise InvalidReference("queries must map a class or pad number to a search", observed=queries,
                               next_step='Pass e.g. {"kick": "808 kick", "4": "rimshot"}.')
    out = {}
    for name, query in queries.items():
        name = str(name)
        valid = name in CLASSES or (name.isdigit() and 1 <= int(name) <= 12)
        if not valid or not isinstance(query, str) or not query.strip():
            raise InvalidReference("Bad queries entry", observed={name: query},
                                   expected=f"class ({', '.join(CLASSES)}) or pad 1..12 -> non-empty text",
                                   next_step="Fix or drop that entry.")
        out[name] = query.strip()
    return out


def output_folder(out: str | None, clip: str | None, request: dict) -> Path:
    if out:
        return Path(out).expanduser()
    if clip:
        return kit_paths(clip)[0].parent / "kit-freesound"
    digest = hashlib.sha256(json.dumps(request, sort_keys=True).encode()).hexdigest()[:16]
    return references_dir() / "freesound" / digest


def freesound_kit(want=None, vibe: str = "", queries=None, licenses=None, clip: str | None = None,
                  kit: str | None = None, out: str | None = None,
                  candidates: int = DEFAULT_CANDIDATES) -> dict:
    want = _validate_want(want) if want is not None else list(DEFAULT_WANT)
    policy = _validate_licenses(licenses)
    queries = _validate_queries(queries)
    if not isinstance(candidates, int) or not 1 <= candidates <= MAX_CANDIDATES:
        raise InvalidReference("candidates must be 1..15", observed=candidates,
                               next_step=f"Omit it for {DEFAULT_CANDIDATES} per search.")
    key = api_key()
    if not key:
        raise FreesoundUnavailable("No Freesound API key", observed={"env": ENV_KEY},
                                   next_step=status()["next_step"])
    from . import deps
    deps.require_modules("numpy", "soundfile", "librosa")
    import soundfile as sf

    reference = load_reference(clip, kit)
    vibe = (vibe or "").strip()

    # One search per distinct query; pads that share a query share its candidates.
    pad_query = {pad: queries.get(str(pad)) or queries.get(cls) or f"{vibe} {DEFAULT_QUERY[cls]}".strip()
                 for pad, cls in enumerate(want, start=1)}
    pools: dict[tuple[str, str], list[dict]] = {}
    rejected: list[dict] = []
    for pad, cls in enumerate(want, start=1):
        pool_key = (pad_query[pad], cls)
        if pool_key in pools:
            continue
        accepted = []
        for sound in search(pad_query[pad], policy, key):
            license_key, license_name = classify_license(sound.get("license"))
            reason = ("license not recognised" if license_key is None
                      else f"license {license_name} not allowed by policy" if license_key not in policy
                      else "no HQ preview" if not (sound.get("previews") or {}).get(PREVIEW)
                      else None)
            if reason:
                rejected.append({"id": sound.get("id"), "name": sound.get("name"), "license": sound.get("license"),
                                 "query": pad_query[pad], "reason": reason})
                continue
            accepted.append({**sound, "license_key": license_key, "license_name": license_name})
            if len(accepted) == candidates:
                break
        measured = []
        for sound in accepted:
            m = measure(sound, cls, fetch_preview(sound))
            if m is None:
                rejected.append({"id": sound["id"], "name": sound["name"], "license": sound["license"],
                                 "query": pad_query[pad], "reason": "silent preview"})
            else:
                measured.append(m)
        pools[pool_key] = measured

    folder = output_folder(out, clip, {"want": want, "queries": pad_query, "licenses": policy,
                                       "reference": reference and reference["kit"]})
    folder.mkdir(parents=True, exist_ok=True)
    for stale in [*folder.glob("*.wav"), *folder.glob("[0-9][0-9]_*.json")]:
        stale.unlink()

    used: set[int] = set()
    slices, unfilled, credits = [], [], []
    taken: dict[str, int] = {}
    for pad, cls in enumerate(want, start=1):
        targets = (reference or {}).get("classes", {}).get(cls, [])
        target = targets[taken.get(cls, 0)] if taken.get(cls, 0) < len(targets) else (targets[0] if targets else None)
        taken[cls] = taken.get(cls, 0) + 1
        choice = next(((d, c) for d, c in rank(pools[(pad_query[pad], cls)], cls, target)
                       if c["sound"]["id"] not in used), None)
        if choice is None:
            unfilled.append({"pad": pad, "class": cls, "query": pad_query[pad],
                             "reason": "no unused candidate under the license policy"})
            continue
        distance, c = choice
        sound = c["sound"]
        used.add(sound["id"])
        stem = f"{pad:02d}_{cls}"
        shift = retune(c, target) if cls in PITCH_RANGES else None
        rate = c["sr"] * 2 ** ((shift or 0) / 12)        # playing it faster or slower is what tunes it
        start, end = c["start"] * c["sr"] / rate, c["end"] * c["sr"] / rate
        written = write_slice(c["y"], rate, start, min(end, start + MAX_SLICE_S), folder / f"{stem}.wav")
        written["source_s"] = [round(t * rate / c["sr"], 4) for t in written["source_s"]]
        license_url = sound["license"]
        attribution = attribution_text(sound, sound["license_name"], license_url)
        obligations = LICENSES[sound["license_key"]]["obligations"]
        sidecar = {
            "source": "freesound", "freesound_id": sound["id"], "name": sound["name"], "author": sound["username"],
            "url": sound["url"], "license": sound["license_name"], "license_url": license_url,
            "license_policy_key": sound["license_key"], "obligations": obligations, "attribution": attribution,
            "preview_url": sound["previews"][PREVIEW], "processed_from": "HQ Ogg preview (lossy), trimmed, "
            f"levelled by loudness (peak-capped), {DEVICE_RATE} Hz mono 16-bit"
            + (f", retuned {shift:+d} semitones" if shift else ""), "source_s": written["source_s"],
            "query": pad_query[pad], "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        sidecar_path = folder / f"{stem}.json"
        sidecar_path.write_text(json.dumps(sidecar, indent=2) + "\n")
        if obligations:
            credits.append(attribution)
        slices.append({"pad": pad, "class": cls, "note": c["note"] + (shift or 0) if c["note"] is not None else None,
                       **written, **({"retuned_semitones": shift} if shift else {}),
                       "source": "freesound", "freesound_id": sound["id"], "name": sound["name"],
                       "author": sound["username"], "url": sound["url"], "license": sound["license_name"],
                       "attribution": attribution, "sidecar": str(sidecar_path), "query": pad_query[pad],
                       **({"pitch_confidence": c["pitch_confidence"]} if "pitch_confidence" in c else {}),
                       **({"distance_from_reference": round(distance, 2)}
                          if distance is not None and math.isfinite(distance) else {})})

    attribution_file = folder / "ATTRIBUTION.txt"
    if credits:
        attribution_file.write_text("Sounds from freesound.org used in this kit:\n\n" + "\n".join(credits) + "\n")
    elif attribution_file.exists():
        attribution_file.unlink()

    kit_file = folder / "kit.json"
    required = sum(s["pcm_bytes"] for s in slices)
    record = {
        "source": "freesound", "clip": reference and reference["clip"], "reference_kit": reference and reference["kit"],
        "kit_dir": str(folder), "kit": str(kit_file), "sample_rate": DEVICE_RATE, "want": want,
        "licenses": policy, "slices": slices, "unfilled": unfilled,
        "install_mapping": [{"pad": s["pad"], "path": s["path"]} for s in slices],
        "required_pcm_bytes": required, "required_seconds": round(required / (2 * DEVICE_RATE), 3),
        "attribution_required": bool(credits), "attribution_file": str(attribution_file) if credits else None,
        "rejected": rejected, "bpm": reference and reference["bpm"], "key": reference and reference["key"],
        "lossy_previews": True, "probable": True,
    }
    kit_file.write_text(json.dumps(record, indent=2) + "\n")
    return {**record, "status": "built"}
