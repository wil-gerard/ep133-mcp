#!/usr/bin/env python3
"""Write a .ppak that empties one project of a .pak backup.

    blank_project.py BACKUP.pak --project N --out OUT.ppak [--bpm 120]

`generate_ppak` patches a project: it can replace a pattern but not remove one, and it never
clears a pad. Emptying a project is the other operation, and it is a whole-file rewrite, so it
lives here.

What "empty" means, and why, is in src/ep133_mcp/protocol/blank.py. Sounds referenced by the
emptied project are not included and nothing in the sample library is touched: emptying a project
frees no sample space.

Reads only the backup; never opens MIDI. Import the result into the project it names, which must
not be the active project, exactly like any other .ppak.
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ep133_mcp.protocol import patterns as enc  # noqa: E402
from ep133_mcp.protocol.blank import blank_project  # noqa: E402
from ep133_mcp.protocol.projects import build_ppak, project_meta, read_pak  # noqa: E402


def scene_populated(scenes: bytes, scene: int) -> bool:
    """A scene chunk is 4 group pattern indices then a 04 04 pair; unpopulated means the four are 0."""
    offset = enc.scene_chunk_offset(scene)
    return offset + 4 <= len(scenes) and scenes[offset:offset + 4] != bytes(4)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("backup", type=Path)
    parser.add_argument("--project", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--bpm", type=float, default=None)
    args = parser.parse_args(argv)
    if not 1 <= args.project <= 9:
        parser.error("project must be 1..9")
    if args.out.suffix != ".ppak":
        parser.error("--out must end in .ppak")
    if args.out.exists():
        print(f"refusing to overwrite {args.out}")
        return 1
    meta, projects, _ = read_pak(args.backup.read_bytes())
    if args.project not in projects:
        print(f"backup holds no project P{args.project:02d}")
        return 2
    tar, report = blank_project(projects[args.project], args.bpm)
    args.out.write_bytes(build_ppak(args.project, tar, project_meta(meta)))
    print(f"wrote {args.out} ({args.out.stat().st_size} bytes): P{args.project:02d} "
          f"{len(tar)} bytes, {report['pads_cleared']} pads cleared, "
          f"{report['patterns_emptied']} patterns emptied, {report['scenes_cleared']} scenes cleared")
    print("Import into that project, which must not be the active project. No sample is deleted.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
