"""Split a drums stem into kick, snare, hat, toms, ride and crash with DrumSep.

demucs gives one drums stem, where a hat lies under a kick and a clap under both,
so a slice of it is rarely one drum. DrumSep (MDX23C) separates that stem again.

It runs through the `audio-separator` command as its own uv tool, not as a
dependency: its pins would move numpy to 2.x and downgrade rotary-embedding-torch
under demucs and beat_this. The first run downloads the 438 MB model.

Parts are cached as drum_parts/*.wav beside the clip. Anything that goes wrong
raises AudioError; extract_kit then clusters the whole stem as before.
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import tempfile

from . import deps
from .errors import AudioToolsUnavailable, FetchFailed

TOOL = "audio-separator"
TOOL_INSTALL = "uv tool install 'audio-separator[cpu]' --with audioread"
MODEL = "MDX23C-DrumSep-aufr33-jarredou.ckpt"
TIMEOUT_S = 900
# The model's part name -> ours.
PARTS = {"kick": "kick", "snare": "snare", "hh": "hat", "toms": "toms", "ride": "ride", "crash": "crash"}


def model_dir() -> Path:
    return Path.home() / ".cache/ep133-mcp/models"


def _run(cmd: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)


def split_drums(stem: str | Path) -> dict[str, Path]:
    """{part: mono WAV} for a drums stem, at the stem's own rate."""
    stem = Path(stem)
    folder = stem.parent.parent / "drum_parts"
    parts = {name: folder / f"{name}.wav" for name in PARTS.values()}
    if all(p.is_file() and p.stat().st_mtime >= stem.stat().st_mtime for p in parts.values()):
        return parts
    tool = deps.which(TOOL)
    if tool is None:
        raise AudioToolsUnavailable(f"{TOOL} is not installed", observed={"missing_tool": TOOL},
                                    expected=f"{TOOL} on PATH or in ~/.local/bin",
                                    next_step=f"Run `{TOOL_INSTALL}` and retry.")
    import soundfile as sf

    with tempfile.TemporaryDirectory(prefix="ep133-drums-") as out:
        cmd = [tool, str(stem), "-m", MODEL, "--model_file_dir", str(model_dir()),
               "--output_dir", out, "--output_format", "WAV"]
        try:
            proc = _run(cmd, TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise FetchFailed("Drum separation did not finish", observed=str(e)[:300],
                              next_step="Retry; the first run also downloads the model.") from e
        found = {ours: next(Path(out).glob(f"*_({theirs})_*.wav"), None) for theirs, ours in PARTS.items()}
        if proc.returncode != 0 or None in found.values():
            raise FetchFailed("Drum separation failed", observed=proc.stderr.strip()[-300:],
                              next_step="Check the network for the first-time model download, then retry.")
        folder.mkdir(parents=True, exist_ok=True)
        for name, source in found.items():
            audio, sr = sf.read(str(source), dtype="float32", always_2d=True)
            sf.write(str(parts[name]), audio.mean(axis=1), sr, subtype="PCM_16")
    return parts
