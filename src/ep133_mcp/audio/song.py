"""From a song: open one, split a section into parts, and find sounds like one spot in a part.

Songs and sections live in the same folder as fetch_reference's. The page draws and plays the
song itself, so it gets audio (MP3) rather than drawings.

Parts: htdemucs on the stereo section gives drums, bass, vocals and the rest ("synth"); DrumSep
splits the drums. A low synth line can be torn between bass and synth, so "both" is the two joined
(docs/research/synth-separation-test.md).
"""

from __future__ import annotations

import io
import json
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..safety.preflight import RATE as DEVICE_RATE
from . import deps
from . import freesound as fs
from .analysis import DEMUCS_MODEL
from .drums import split_drums
from .errors import AudioError, FetchFailed, InvalidReference
from .kit import MAX_SLICE_S, PITCH_RANGES, cut_slice, part_hits, pitched_onsets
from .reference import (_download_source, _file_path, _write_clip, cache_key, classify, clip_bounds, references_dir,
                        resolve_source, youtube_video_id)

PARTS = ("kick", "snare", "hat", "bass", "synth", "both", "vocals")
CLASS = {"kick": "kick", "snare": "snare", "hat": "hat", "bass": "bass", "synth": "melodic", "both": "melodic"}
QUERIES = {"kick": ("kick drum one shot", "808 kick", "house kick"),
           "snare": ("snare one shot", "clap one shot", "electronic snare"),
           "hat": ("closed hihat", "808 hihat", "electronic hihat"),
           "bass": ("synth bass note", "bass one shot", "sub bass note"),
           "melodic": ("synth stab", "synth one shot", "analog synth note")}
MAX_SECTION_S = 30.0
OPTIONS = 6
_measured: dict[tuple[int, str], dict | None] = {}      # working out a note takes a fifth of a second
_measuring = threading.Lock()


def _sources() -> Path:
    return references_dir() / "sources"


def _song_file(song: str) -> tuple[Path, dict]:
    folder = _sources() / song
    try:
        info = json.loads((folder / "song.json").read_text())
    except (OSError, ValueError):
        info = {}
    audio = Path(info.get("file") or folder / "audio.flac")
    if not song or Path(song).name != song or not audio.is_file():
        raise InvalidReference("Song not found", observed=song, next_step="Open the song again.")
    return audio, info


def _mp3(source: Path, dest: Path) -> bytes:
    if not dest.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        partial = dest.with_name("partial-" + dest.name)
        run = subprocess.run([deps.require_tool("ffmpeg"), "-v", "error", "-y", "-i", str(source), "-vn", "-b:a", "160k",
                              str(partial)], capture_output=True, text=True, check=False)
        if run.returncode:
            raise FetchFailed("The audio could not be read", observed=run.stderr[-300:], next_step="Try another song.")
        partial.replace(dest)
    return dest.read_bytes()


def recent() -> list[dict]:
    """Songs already on this Mac, newest first."""
    titles = {}
    for path in references_dir().glob("*/source.json"):
        try:
            source = json.loads(path.read_text())["source"]
            titles[source["media_id"]] = source["title"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
    songs = []
    for folder in _sources().glob("*"):
        try:
            audio, info = _song_file(folder.name)
        except InvalidReference:
            continue
        songs.append((audio.stat().st_mtime, {"id": folder.name,
                                              "title": info.get("title") or titles.get(folder.name) or folder.name}))
    return [song for _, song in sorted(songs, key=lambda item: -item[0])]


def open_song(link: str) -> dict:
    """Fetch a song, or find it again: {'id', 'title', 'audio'} with the whole song as MP3 bytes."""
    known = {song["id"]: song["title"] for song in recent()}
    song = link if link in known else youtube_video_id(link) if classify(link) == "youtube" else None
    if song not in known:
        source = resolve_source(link)
        song = source.media_id
        info = {"title": source.title, "url": source.webpage_url}
        if source.kind == "file":
            info["file"] = str(_file_path(link))
        else:
            _download_source(deps.require_tool("yt-dlp"), source)
        (_sources() / song).mkdir(parents=True, exist_ok=True)
        (_sources() / song / "song.json").write_text(json.dumps(info, indent=2) + "\n")
        known[song] = source.title
    audio, _ = _song_file(song)
    return {"id": song, "title": known[song], "audio": _mp3(audio, _sources() / song / "play.mp3")}


def _separate(clip: Path, folder: Path) -> None:
    import numpy as np
    import soundfile as sf
    import torch
    from demucs.api import Separator

    audio, sr = sf.read(str(clip), dtype="float32", always_2d=True)
    if audio.shape[1] == 1:
        audio = np.repeat(audio, 2, axis=1)
    _, stems = Separator(model=DEMUCS_MODEL, device="cpu", progress=False).separate_tensor(
        torch.from_numpy(audio.T.copy()), sr)
    parts = {name: stems[name].cpu().numpy().mean(axis=0) for name in ("drums", "bass", "other", "vocals")}
    parts["both"] = parts["bass"] + parts["other"]
    folder.mkdir(parents=True, exist_ok=True)
    for name, y in parts.items():
        sf.write(str(folder / f"{name}.wav"), np.clip(y, -1, 1), sr, subtype="PCM_16")
    (folder / "done").touch()


def _part_file(section: str, part: str) -> Path:
    if part not in PARTS or not section or Path(section).name != section:
        raise InvalidReference("Unknown part", observed=[section, part], next_step="Split the section again.")
    folder = references_dir() / section / "song"
    path = (folder / "drum_parts" / f"{part}.wav" if part in ("kick", "snare", "hat")
            else folder / "stems" / f"{'other' if part == 'synth' else part}.wav")
    if not path.is_file():
        raise InvalidReference("That section is not split yet", observed=section, next_step="Split the section again.")
    return path


def split_section(song: str, start: float, end: float, step=lambda text: None) -> dict:
    """{'section', 'parts': [{'part', 'audio', 'suggest': [start, end]}], 'missing': drums that could not be split}."""
    if end - start > MAX_SECTION_S:
        raise InvalidReference("Section is too long", observed=end - start, expected=f"<= {MAX_SECTION_S:.0f} s",
                               next_step="Pick a shorter section.")
    audio, _ = _song_file(song)
    start, end = clip_bounds(start, end, None)
    section = cache_key("song", song, start, end)
    clip, folder = references_dir() / section / "clip.wav", references_dir() / section / "song"
    if not clip.is_file():
        _write_clip(audio, start, end, clip)
    if not (folder / "stems/done").is_file():
        step("Splitting drums, bass, synths and vocals\u2026")
        _separate(clip, folder / "stems")
    drums = True
    try:
        step("Splitting the kick, snare and hat\u2026")
        split_drums(folder / "stems/drums.wav")
    except AudioError:
        drums = False
    parts = []
    for part in PARTS:
        if not drums and part in ("kick", "snare", "hat"):
            continue
        path = _part_file(section, part)
        y, sr = fs.load_mono(path)
        parts.append({"part": part, "audio": _flac(y, sr), "suggest": _suggest(y, sr)})
    return {"section": section, "parts": parts, "missing": not drums}


def _suggest(y, sr: int) -> list[float] | None:
    """One clear hit or note to start with: loud, with room before the next."""
    hits = part_hits(y, sr, len(y) / sr)
    if hits is None:
        return None
    best = max(range(len(hits["starts_s"])), key=lambda i: hits["strength"][i] * min(float(hits["gaps"][i]), MAX_SLICE_S))
    begin = hits["starts_s"][best]
    return [begin, min(begin + min(float(hits["gaps"][best]), MAX_SLICE_S), len(y) / sr)]


def _measure(sound: dict, cls: str) -> dict | None:
    key = (sound["id"], cls)
    if key not in _measured:
        try:
            _measured[key] = fs.measure(sound, cls, fs.fetch_preview(sound))
        except (AudioError, OSError, RuntimeError):     # one sound that does not arrive does not stop the rest
            return None
    return _measured[key]


def find_matches(section: str, part: str, start: float, end: float, words: str = "",
                 step=lambda text: None) -> dict:
    """Free (CC0) Freesound sounds most like part[start:end]: {'note', 'target', 'searched', 'matches'}."""
    import numpy as np

    if part not in CLASS:
        raise InvalidReference("Sounds cannot be found for this part", observed=part, next_step="Pick another part.")
    key = fs.api_key()
    if not key:
        raise fs.FreesoundUnavailable("No Freesound API key", observed={"env": fs.ENV_KEY},
                                      next_step=fs.status()["next_step"])
    cls = CLASS[part]
    y, sr = fs.load_mono(_part_file(section, part))
    end = min(end, start + MAX_SLICE_S, len(y) / sr)
    segment = y[int(max(0.0, start) * sr):int(end * sr)]
    if len(segment) < 0.03 * sr or not np.abs(segment).max() > 1e-4:
        raise InvalidReference("There is no sound there", observed=[start, end], next_step="Pick another spot.")
    note = None
    if cls in PITCH_RANGES:
        found = pitched_onsets(segment, sr, [0.0], [len(segment) / sr], PITCH_RANGES[cls])
        note = found[0]["midi"] if found else None
    step("Searching Freesound\u2026")
    words = words.strip()
    queries = (words, f"{words} one shot") if words else QUERIES[cls]
    sounds = {}
    with ThreadPoolExecutor(3) as pool:
        for rows in pool.map(lambda query: fs.search(query, ["cc0"], key), queries):
            for sound in rows:
                if fs.classify_license(sound.get("license"))[0] == "cc0" and (sound.get("previews") or {}).get(fs.PREVIEW):
                    sounds[sound["id"]] = sound
    step(f"Listening to {len(sounds)} sounds\u2026")
    with _measuring, ThreadPoolExecutor(6) as pool:
        candidates = [c for c in pool.map(lambda sound: _measure(sound, cls), sounds.values()) if c]
    target = {"note": note, "audio": (segment, sr)}
    step("Comparing them\u2026")
    ranked = [(d, c) for d, c in fs.rank(candidates, cls, target) if d != float("inf")]
    matches = []
    for distance, c in fs.distinct(ranked, OPTIONS):
        shift = fs.retune(c, target)
        rate, a, b = fs.tuned_bounds(c, shift)
        sound = c["sound"]
        matches.append({"id": sound["id"], "name": sound["name"], "author": sound["username"], "url": sound["url"],
                        "distance": round(distance, 1), "retuned": shift or 0, "audio": _flac(cut_slice(c["y"], rate, a, b)[0])})
    return {"note": note, "target": _flac(cut_slice(segment, sr, 0, len(segment) / sr)[0]), "searched": len(candidates),
            "matches": matches}


def _flac(audio, sr: int = DEVICE_RATE) -> bytes:
    """FLAC, because MP3 shifts the start a little, and the page sends back exact times."""
    import soundfile as sf

    out = io.BytesIO()
    sf.write(out, audio, sr, format="FLAC", subtype="PCM_16")
    return out.getvalue()


def rate_match(verdict: dict) -> None:
    """Keep the owner's judgement of one match, to tune the matching with."""
    path = references_dir() / "ratings.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as f:
        f.write(json.dumps({**verdict, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}) + "\n")
