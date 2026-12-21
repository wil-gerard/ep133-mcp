# Handoff — project library MVP

Written 2026-12-21. Nothing is built yet. The plan is dex epic `eyw9w6cp`;
run `dex show <id> --full` for each task. This note holds what the tasks do not.

## Start here

Do `d0q04b1g` (load stereo sounds) and `9uck3il2` (save a project) first. Both
can be coded offline. Then ask the owner to plug in the EP-133 for the quick
round-trip test, `744tqky8`. The page comes after that.

## What the owner wants

Fill the device with new sounds, make a project, save it completely, clear the
device for the next set of sounds, and later find the old project by how it
sounds and load it back as it was. Free and local.

- MVP, done quickly. A few useful tests, not an exhaustive matrix.
- The design was approved in chat and lives in the epic. There is no separate
  spec, and the owner does not need another round of design questions.
- The computer preview does not need effects or a recording of the device.
- Saving should be one click. Missing sounds in old projects are fine.
- Explain things in plain words. Say which direction data moves (EP to
  computer, or computer to EP), and avoid code terms.

## Order

| # | Task | Needs |
|---|---|---|
| 1 | `d0q04b1g` load stereo / 44.1 kHz sounds | — |
| 2 | `9uck3il2` save a project from the device | — |
| 3 | `744tqky8` save, clear, load, compare | 1, 2, device and owner |
| 4 | `i881uaho` page: browse, name, note, import old backups | 2 |
| 5 | `qvox5lkq` play a project on the page | 4 |
| 6 | `l2vqwzmp` save and load buttons | 3, 4 |
| 7 | `u6d0drom` make room on the device | 3 |

`uf8z6n6o` is the backlog: song mode, effects in the preview, tags, search.

## Task 1: what is known

- `file_put_meta` (`src/ep133_mcp/protocol/payloads.py`) hardcodes
  `{"channels":1}`. Upstream's `build_file_put_meta`
  (`.upstream/ep133-ppak/ep133/payloads.py`) sends `{"channels":N}` with 1 or 2.
  Upstream's own audio code only ever used mono, so stereo is untested.
- **Open question: how the sample rate is declared.** Our upload sends none and
  the device stored 46875. The device does store 44100 for existing sounds, so
  some field sets it. Sample Tool's bundle is the reference; see
  `docs/research/protocol-audit.md` and `project-write.md` for how it was read.
  Settle this before a hardware write. A wrong rate would play at the wrong
  pitch and speed even though the CRC matches, so compare `channels` and
  `samplerate` on read-back.
- `parse_sound` (`src/ep133_mcp/safety/recovery.py`) refuses anything but mono
  46875 Hz and checks `len(pcm) == frames * 2`.
- `DeviceSession.upload_sample` is shared with `install.py` and `chop.py`. Keep
  mono 46875 as its default so those paths do not change.
- `upload_sounds` takes a full device snapshot per sound and reads each sound
  back in full. Commit `a1aedea` removed the same cost from kit installs: one
  snapshot, then a CRC check per sound.

## Task 2: what is known

- `export_project` (`safety/library.py`) reads a backup file, not the device.
  The live pieces exist: `device.project_tar(n)`, `device.slot_pcm(slot)`,
  `capture.wav_bytes(pcm, meta)` and `projects.build_ppak(...)`.
- `library.references` gives the slots a project points to. Many can be stale:
  in the September 11 backup about 63% of recorded hits use sounds that are in
  no backup, including the earliest. List them and carry on.
- Reads run at about 25 KiB/s. Reuse saved sounds by CRC.

## Facts about the owner's files (read-only checks, 2026-12-21)

- `~/Documents/ep133-backups/` has 57 `.pak`/`.ppak` files and 18 distinct
  project versions with patterns; eight are project 3.
- `keep/MASTER-2026-09-11-kit-installed.pak` holds about 227 non-empty patterns
  across nine projects. By `session-27.pak` (2026-11-29) only 45 remained, in
  projects 3 and 1. **Never delete or overwrite this file.**
- First backup: 106 sounds, 98 stereo 44.1 kHz, 6 mono 44.1 kHz, 2 mono 22.05 kHz.
- Some patterns are in no scene, so the page needs a way to reach them by group.

## Device rules

- The device was not connected on 2026-12-21. Check with `server_status`.
- One program at a time can hold it. The MCP server lets go after 5 s idle.
- Do not run `create_backup` unless the owner asks. Their setup has
  `EP133_REQUIRE_BACKUP=0` and `EP133_CONFIRM_DELETES=0`, so deletes happen on
  the first call: check the slot list before calling.
- Batch device work in one process rather than many MCP calls.
- An import cannot target the active project; switch away first.
  `set_active_project` has no recorded hardware proof yet.
- In the round-trip test, touch only the test project and sounds no other
  project uses.
- Never commit `.pak`, `.ppak`, audio, the device serial or `.env`.

## State of the repo

`main` is ahead of `origin/main`; nothing from 2026-12-21 is pushed. No source
code changed that day. The suite last ran then: 554 passed in 39 s
(`uv run pytest -q`). The README is out of date (says 40 tools, there are 41);
that is tracked on `fseydiaq`, not here.
