"""Everything the window's screens can ask for. Public methods are callable from the page."""

from __future__ import annotations

import fcntl
import os
import struct
import subprocess
import sys
import threading
from pathlib import Path

from ..device.session import PORT_NAME, lock_path
from ..safety import saved_projects

_FLOCK = "qqihh"  # macOS struct flock: start, length, pid, type, whence


class Api:
    def __init__(self) -> None:
        self._editing = threading.Lock()    # each page call runs on its own thread
        self._code = self._broken = _code()

    def connection(self) -> str:
        """'connected', 'busy' (another of our tools has it) or 'unplugged'. Never opens the device."""
        import mido

        # A port that is being removed is briefly listed with no name.
        if not all(any(PORT_NAME in (name or "") for name in names)
                   for names in (mido.get_output_names(), mido.get_input_names())):
            return "unplugged"
        return "busy" if _in_use() else "connected"

    def restart_if_changed(self, now: bool) -> bool:
        """Start the app again when its code has changed and loads. Not `now`: only say that it would."""
        code = _code()
        if code in (self._code, self._broken):
            return False
        if not now:
            return True
        if subprocess.run([sys.executable, "-c", "import ep133_mcp.app.__main__"], capture_output=True).returncode:
            self._broken = code             # do not try the same files again
            return False
        with self._editing:
            os.execv(sys.executable, [sys.executable, "-m", "ep133_mcp.app"])

    def songs(self) -> dict:
        """Every saved project, versions of one song together. Reads files only."""
        return saved_projects.list_songs()

    def playback(self, save: str) -> dict:
        """The notes, pad settings and sounds of one saved project."""
        return saved_projects.play_save(save)

    def import_backups(self) -> dict:
        """Copy projects from the old backups that the library does not have yet."""
        return saved_projects.import_backups()

    def rename(self, saves: list[str], name: str) -> None:
        """Name a song: every version of it gets the name."""
        with self._editing:
            for save in saves:
                saved_projects.edit_save(save, name=name.strip())

    def set_note(self, save: str, note: str) -> None:
        with self._editing:
            saved_projects.edit_save(save, note=note)


def _code() -> dict:
    """When each file of our code was last changed."""
    return {path: path.stat().st_mtime_ns for path in Path(__file__).parents[1].rglob("*")
            if path.suffix in {".py", ".html", ".js"}}


def _in_use() -> bool:
    """Ask who holds the lock instead of trying it: trying could make a tool's own open fail."""
    try:
        with lock_path().open() as f:
            query = struct.pack(_FLOCK, 0, 0, 0, fcntl.F_WRLCK, os.SEEK_SET)
            answer = fcntl.fcntl(f, fcntl.F_GETLK, query)
    except FileNotFoundError:
        return False
    return struct.unpack(_FLOCK, answer)[3] != fcntl.F_UNLCK
