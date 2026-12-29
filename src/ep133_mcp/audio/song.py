"""From a song: open one, split a section into parts, and get sounds like one spot in a part:
built from scratch, from the owner's library, or from Freesound.

Songs and sections live in the same folder as fetch_reference's. The page draws and plays the
song itself, so it gets audio (MP3) rather than drawings.

Parts: htdemucs on the stereo section gives drums, bass, vocals and the rest ("synth"); DrumSep
splits the drums. A low synth line can be torn between bass and synth, so "both" is the two joined
(docs/research/synth-separation-test.md).
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import subprocess
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..safety.preflight import RATE as DEVICE_RATE
from ..safety.project_library import library_root
from . import build, deps
from . import freesound as fs
from .analysis import DEMUCS_MODEL, track_beats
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
TEMPO_S = 60.0
MAX_SOUND_S = 4.0            # a pick, and every sound offered for it
OPTIONS = 6
RING_S = 0.3
MINE = "My sounds"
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


def _tempo(audio: Path, kept: Path) -> dict | None:
    """{'bpm', 'sure'} from a minute in the middle of a song, measured once; None when it has no beat."""
    import librosa
    import numpy as np
    import soundfile as sf

    try:
        return json.loads(kept.read_text())
    except (OSError, ValueError):
        pass
    try:
        rate, length = sf.info(str(audio)).samplerate, sf.info(str(audio)).duration
        y, _ = sf.read(str(audio), start=int(max(0.0, (length - TEMPO_S) / 2) * rate), frames=int(TEMPO_S * rate),
                       dtype="float32", always_2d=True)
    except RuntimeError:                # a format only ffmpeg reads: the MP3 made for the page is the same song
        y, rate = librosa.load(str(kept.with_name("play.mp3")), sr=22050, duration=TEMPO_S, mono=False)
        y = y.reshape(-1, y.shape[-1]).T
    method, beats, _ = track_beats(y.mean(axis=1), rate)
    tempo = None
    if len(beats) > 8:
        gaps = np.diff(beats)
        steady = gaps[np.abs(gaps - np.median(gaps)) <= .15 * np.median(gaps)]
        # librosa alone took a shuffled 77.5 for 118, so only the stronger tracker is trusted
        tempo = {"bpm": round(60 / float(steady.mean()), 1), "sure": method == "beat_this" and len(steady) >= .8 * len(gaps)}
    kept.write_text(json.dumps(tempo))
    return tempo


def open_song(link: str) -> dict:
    """Fetch a song, or find it again: {'id', 'title', 'tempo', 'audio'} with the whole song as MP3 bytes."""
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
    folder = _sources() / song
    mp3 = _mp3(audio, folder / "play.mp3")
    return {"id": song, "title": known[song], "tempo": _tempo(audio, folder / "tempo.json"), "audio": mp3}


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
            _measured[key] = fs.measure(sound, cls, fs.fetch_preview(sound), MAX_SOUND_S)
        except (AudioError, OSError, RuntimeError):     # one sound that does not arrive does not stop the rest
            return None
    return _measured[key]


def _target(section: str, part: str, start: float, end: float):
    """(samples, rate, class) of the spot the owner chose."""
    import numpy as np

    if part not in CLASS:
        raise InvalidReference("Sounds cannot be found for this part", observed=part, next_step="Pick another part.")
    y, sr = fs.load_mono(_part_file(section, part))
    end = min(end, start + MAX_SOUND_S, len(y) / sr)
    segment = y[int(max(0.0, start) * sr):int(end * sr)]
    if len(segment) < 0.03 * sr or not np.abs(segment).max() > 1e-4:
        raise InvalidReference("There is no sound there", observed=[start, end], next_step="Pick another spot.")
    return segment, sr, CLASS[part]


def _answer(segment, sr: int, **more) -> dict:
    return {"target": _flac(cut_slice(segment, sr, 0, len(segment) / sr)[0]), **more}


def _closest(segment, sr: int, cls: str, candidates: list[dict], step) -> dict:
    """{'note', 'target', 'searched', 'matches'}: the closest candidates that really differ, tuned to the target."""
    note = None
    if cls in PITCH_RANGES:
        found = pitched_onsets(segment, sr, [0.0], [min(len(segment) / sr, MAX_SLICE_S)], PITCH_RANGES[cls])
        note = found[0]["midi"] if found else None
    target = {"note": note, "audio": (segment, sr)}
    step("Comparing them\u2026")
    ranked = [(d, c) for d, c in fs.rank(candidates, cls, target) if d != float("inf")]
    matches = []
    for distance, c in fs.distinct(ranked, OPTIONS):
        shift = fs.retune(c, target)
        rate, a, b = fs.tuned_bounds(c, shift, MAX_SOUND_S)
        sound = c["sound"]
        matches.append({"id": sound["id"], "name": sound["name"], "about": sound["about"],
                        "distance": round(distance, 1), "retuned": shift or 0, "audio": _flac(cut_slice(c["y"], rate, a, b)[0])})
    return _answer(segment, sr, note=note, searched=len(candidates), matches=matches)


def find_matches(section: str, part: str, start: float, end: float, words: str = "",
                 step=lambda text: None) -> dict:
    """The free (CC0) Freesound sounds most like part[start:end]."""
    key = fs.api_key()
    if not key:
        raise fs.FreesoundUnavailable("No Freesound API key", observed={"env": fs.ENV_KEY},
                                      next_step=fs.status()["next_step"])
    segment, sr, cls = _target(section, part, start, end)
    step("Searching Freesound\u2026")
    words = words.strip()
    queries = (words, f"{words} one shot") if words else QUERIES[cls]
    sounds = {}
    with ThreadPoolExecutor(3) as pool:
        for rows in pool.map(lambda query: fs.search(query, ["cc0"], key, MAX_SOUND_S), queries):
            for sound in rows:
                if fs.classify_license(sound.get("license"))[0] == "cc0" and (sound.get("previews") or {}).get(fs.PREVIEW):
                    sounds[sound["id"]] = {**sound, "about": f"by {sound['username']}"}
    step(f"Listening to {len(sounds)} sounds\u2026")
    with _measuring, ThreadPoolExecutor(6) as pool:
        candidates = [c for c in pool.map(lambda sound: _measure(sound, cls), sounds.values()) if c]
    return _closest(segment, sr, cls, candidates, step)


def my_sounds() -> Path:
    """The folder of sounds the owner saved from a song."""
    return library_root().parent / MINE


def _library_sounds() -> dict[str, tuple[str, str, bytes]]:
    """{content: (name, where it is, WAV bytes)} for the exported sounds and those in saved projects, each once."""
    sounds: dict[str, tuple[str, str, bytes]] = {}

    def add(name, where, data):
        slot = re.match(r"(\d+) (.*)", name)
        if slot:
            name, where = slot[2], f"Sound {int(slot[1])} {where}"
        sounds.setdefault(hashlib.sha256(data).hexdigest()[:24], (name, where, data))
    for path in sorted(my_sounds().glob("*.wav")):              # first, so a sound also kept elsewhere is found here
        data = path.read_bytes()
        sounds[hashlib.sha256(data).hexdigest()[:24]] = (path.stem, MINE, data)
    for path in sorted(library_root().parent.glob("*.wav")):
        add(path.stem, "in your library", path.read_bytes())
    for path in sorted(library_root().glob("*/project.ppak"), reverse=True):
        try:
            project = json.loads((path.parent / "info.json").read_text())["name"]
            with zipfile.ZipFile(path) as pack:
                for entry in pack.namelist():
                    if entry.startswith("/sounds/") and entry.endswith(".wav"):
                        add(Path(entry).stem, f"in your project {project}", pack.read(entry))
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            continue                                    # one damaged save does not hide the rest
    return sounds


def find_in_library(section: str, part: str, start: float, end: float, step=lambda text: None) -> dict:
    """The owner's own sounds most like part[start:end]. The first search works out every note and keeps them."""
    import soundfile as sf

    segment, sr, cls = _target(section, part, start, end)
    step("Reading your library\u2026")
    sounds = _library_sounds()
    kept = references_dir() / "library-notes.json"
    try:
        notes = json.loads(kept.read_text())
    except (OSError, ValueError):
        notes = {}
    candidates, new = [], 0
    for i, (content, (name, where, data)) in enumerate(sounds.items()):
        try:
            y, rate = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
        except RuntimeError:
            continue
        y = y.mean(axis=1)
        bounds = fs.trim_bounds(y, rate, MAX_SOUND_S)
        if bounds is None:
            continue
        begin, stop = bounds
        note = None
        if cls in PITCH_RANGES:
            known = f"{content} {cls}"
            if known not in notes:
                step(f"Listening to your library, {i + 1} of {len(sounds)}. This is only slow the first time.")
                found = pitched_onsets(y, rate, [begin], [min(stop - begin, MAX_SLICE_S)], PITCH_RANGES[cls])
                notes[known] = found[0]["midi"] if found else None
                new += 1
            note = notes[known]
        candidates.append({"sound": {"id": content, "name": name, "username": content, "about": where},
                           "y": y, "sr": rate, "start": begin, "end": stop, "note": note})
    if new:
        kept.parent.mkdir(parents=True, exist_ok=True)
        partial = kept.with_suffix(".part")
        partial.write_text(json.dumps(notes))
        partial.replace(kept)
    return _closest(segment, sr, cls, candidates, step)


def build_sound(section: str, part: str, start: float, end: float, step=lambda text: None) -> dict:
    """A synth sound made to measure like part[start:end]: as it is in the song, and one note of it for a pad.

    A pick ends where the next note begins, not where its sound would. So both go on as they were going, until
    they die away or for MAX_SOUND_S, and then ring out."""
    import librosa

    segment, sr, cls = _target(section, part, start, end)
    if cls not in PITCH_RANGES:
        raise InvalidReference("Only bass and synth sounds can be built", observed=part,
                               next_step="Use your library or Freesound for drums.")
    step("Finding the notes\u2026")
    notes = build.find_notes(segment, sr)
    if cls == "bass":
        notes = notes[:1]               # one note at a time; the ones above it are its overtones
    settings, levels, _ = build.build(segment, sr, notes, build.BUILD_S, step)
    names = [librosa.midi_to_note(note, unicode=False) for note in notes]
    loudest = notes[levels.index(max(levels))]
    made = [("Built sound", f"Plays {', '.join(names)}", notes, levels, None)]
    whole, _ = fs.load_mono(_part_file(section, part))
    every = build.pulse(whole, sr, len(segment) / sr) if len(segment) < sr else None
    if every:
        made.append(("Pulses by itself", f"{', '.join(names)}, hit {1 / every:.1f} times a second like the song", notes, levels, every))
    if len(notes) > 1:
        made.append(("One note of it", f"{librosa.midi_to_note(loudest, unicode=False)}, to play your own notes with", [loudest], [0], None))
    matches = []
    for i, (name, about, play, loud, again) in enumerate(made):
        y = build.render(settings, play, loud, MAX_SOUND_S, ring=RING_S, every=again)
        y = y[:int(fs.trim_bounds(y, build.RATE, MAX_SOUND_S)[1] * build.RATE)]
        matches.append({"id": f"built {i}", "name": name, "about": about, "retuned": 0,
                        "distance": round(fs.tone_distance(segment, sr, y, build.RATE), 1),
                        "audio": _flac(cut_slice(y, build.RATE, 0, len(y) / build.RATE)[0])})
    return _answer(segment, sr, note=None, searched=1, matches=matches)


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
