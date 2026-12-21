"""Everything the window's screens can ask for. Public methods are callable from the page."""

from __future__ import annotations

import fcntl
import os
import struct

from ..device.session import PORT_NAME, lock_path

_FLOCK = "qqihh"  # macOS struct flock: start, length, pid, type, whence


class Api:
    def connection(self) -> str:
        """'connected', 'busy' (another of our tools has it) or 'unplugged'. Never opens the device."""
        import mido

        # A port that is being removed is briefly listed with no name.
        if not all(any(PORT_NAME in (name or "") for name in names)
                   for names in (mido.get_output_names(), mido.get_input_names())):
            return "unplugged"
        return "busy" if _in_use() else "connected"


def _in_use() -> bool:
    """Ask who holds the lock instead of trying it: trying could make a tool's own open fail."""
    try:
        with lock_path().open() as f:
            query = struct.pack(_FLOCK, 0, 0, 0, fcntl.F_WRLCK, os.SEEK_SET)
            answer = fcntl.fcntl(f, fcntl.F_GETLK, query)
    except FileNotFoundError:
        return False
    return struct.unpack(_FLOCK, answer)[3] != fcntl.F_UNLCK
