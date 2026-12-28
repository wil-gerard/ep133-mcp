"""Empty one project: the bytes the device accepts as a project with nothing in it.

The result keeps the project's own member list and flavour - every `pads/<group>/pNN`, every
`patterns/*`, `scenes`, `settings`, `fx_settings`, with each member's original size - and only
changes contents: pad records keep every byte except the slot (0) and length (0) the device reads
as "empty", pattern files become their 4-byte header with zero events, every scene chunk's four
group indices go to 1 with the selected scene set to 1 (the 04 04 pair is kept), and `settings`
keeps everything but the BPM. Scenes are the fresh-project state, not zeros: a project the device
initialised itself (P6, 2026-09-09 backup) holds 01 01 01 01 in all 99 chunks, and no project the
device ever wrote has chunk 1 zeroed - eight projects blanked with zeroed chunks on 2026-09-12 all
errored on the device when selected.
"""

from __future__ import annotations

import struct

from . import patterns as enc
from .projects import pack_project, unpack_project


def blank_pad(record: bytes) -> bytes:
    """Slot 0 and length 0; every other byte of the device's record is kept."""
    out = bytearray(record)
    struct.pack_into("<H", out, 1, 0)
    struct.pack_into("<I", out, 8, 0)
    return bytes(out)


FRESH_CHUNK = bytes([1, 1, 1, 1])   # pattern 1 of every group: what the device writes in a new project
SELECTED_SCENE_OFFSET = enc.SCENES_HEAD + enc.SCENE_CHUNK * enc.SCENE_SLOTS   # big-endian u32, 1-based


def blank_scenes(scenes: bytes) -> bytes:
    """Every scene chunk to pattern 1 of each group and the selected scene to 1, leaving the head,
    the rest of the trailer and each chunk's 04 04 pair."""
    out = bytearray(scenes)
    for scene in range(1, enc.SCENE_SLOTS + 1):
        offset = enc.scene_chunk_offset(scene)
        out[offset:offset + 4] = FRESH_CHUNK
    struct.pack_into(">I", out, SELECTED_SCENE_OFFSET, 1)
    return bytes(out)


def blank_project(tar: bytes, bpm: float | None = None) -> tuple[bytes, dict]:
    files = unpack_project(tar)
    report = {"pads_cleared": 0, "patterns_emptied": 0, "scenes_cleared": 0}
    for name, data in list(files.items()):
        if name.startswith("pads/"):
            if struct.unpack_from("<I", data, 8)[0] or struct.unpack_from("<H", data, 1)[0]:
                report["pads_cleared"] += 1
            files[name] = blank_pad(data)
        elif name.startswith("patterns/"):
            if len(data) > 4:
                report["patterns_emptied"] += 1
            files[name] = bytes([data[0], data[1] or 1, 0, data[3]])
    if "scenes" in files:
        before = files["scenes"]
        files["scenes"] = blank_scenes(before)
        report["scenes_cleared"] = sum(1 for scene in range(1, enc.SCENE_SLOTS + 1)
                                       if before[enc.scene_chunk_offset(scene):][:4] != FRESH_CHUNK)
    if bpm is not None and "settings" in files:
        files["settings"] = enc.patch_bpm(files["settings"], bpm)
    return pack_project(files), report
