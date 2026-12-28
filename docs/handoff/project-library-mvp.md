# Handoff — project library MVP

Written 2026-12-21, updated the same day: saving and loading are built and proven
on the EP-133; the app is not started. The plan is dex epic `eyw9w6cp`;
run `dex show <id> --full` for each task. This note holds what the tasks do not.

## Start here

Start with [app-build-handoff.md](app-build-handoff.md): current status, next step and
decisions. This file keeps the details on saving, loading and the device.

This file is the running log for this epic: what the next agent needs that the
code and dex do not say. Dex holds what to do and what was done;
`docs/research/` holds what was proven on the device.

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
| 1 (done) | `d0q04b1g` load stereo / 44.1 kHz sounds | — |
| 2 (done) | `9uck3il2` save a project from the device | — |
| 3 (done) | `744tqky8` save, clear, load, compare | 1, 2, device and owner |
| 4 | `dnnvhkfb` app window, shows the EP-133 connection | — |
| 5 | `i881uaho` page: browse, name, note, import old backups | 2, 4 |
| 6 | `qvox5lkq` play a project on the page | 5 |
| 7 | `l2vqwzmp` save and load buttons | 3, 5 |
| 8 | `u6d0drom` make room on the device | 3 |
| 9 | `606muvna` sounds screen | 4 |

`uf8z6n6o` is the backlog: song mode, effects in the preview, tags, search.
It also holds `clsukvu3`, a chat with Claude inside the app.

The app is a desktop app using pywebview (decided 2026-12-21), not a page opened in
a browser; the reasons are in the epic. "Page" in the tasks means a screen in it.

## How saving and loading work now

- `save_project` (`safety/project_library.py`) reads the project and its sounds
  from the EP into a new folder under `~/Documents/ep133-library/projects/`:
  `project.ppak` and `info.json`. Audio in an earlier save is copied by CRC.
- `import_ppak` loads it back, stereo and original sample rate included. The
  upload header is `{"channels":N,"samplerate":R}`, read from Sample Tool's code
  (`docs/research/upload-capture.md`).
- A sound whose slot is taken reuses an identical one on the EP or moves to a free
  slot no project refers to; the pads are updated.
- `allow_missing_sounds=True` is needed for most old projects.
  `restore_project` still refuses missing sounds.
- `restore_samples` keeps original slots and never moves a sound.

## Learned the hard way

- **Do not trust backups for what is on the EP.** Project 8 was empty in the latest
  backup and in use on the device. Read the device before choosing a slot.
- Old projects point at slots that now hold other sounds. Loading one can make a
  pad play the wrong sound; `impact.sounds_not_in_file.uses_device_sound` lists
  them.
- With the MCP tools a `.ppak` loads only into the project number it was saved from; the app loads it into any.
- `clear_pads` leaves patterns and scenes in place. Writing an empty project's
  bytes clears everything.
- `set_active_project` works on hardware (5 to 2, 2026-12-21).
- The full device snapshot takes several seconds. The whole test (two loads, a
  save, a clear and a delete) took 6.5 minutes.
- An MCP server that is already running keeps the old code until reconnected.

## Not proven

- Mono at a rate other than 46875 Hz, and surviving a power cycle after a load.
- Moving a colliding sound to a free slot: tested offline only.
- By ear, the owner thought the test project sounded right but had no original
  to compare it with.

## Left on the EP

Project 5 holds the test project; slots 900-904 hold its sounds, named `rt-`. The
owner said not to clean them up. The library save "Round trip test" matches them.

## Facts about the owner's files (read-only checks, 2026-12-21)

- `~/Documents/ep133-backups/` has 57 `.pak`/`.ppak` files and 18 distinct
  project versions with patterns; eight are project 3.
- `keep/MASTER-2026-09-11-kit-installed.pak` holds about 227 non-empty patterns
  across nine projects. By `session-27.pak` (2026-11-29) only 45 remained, in
  projects 3 and 1. **Never delete or overwrite this file.**
- First backup: 106 sounds, 98 stereo 44.1 kHz, 6 mono 44.1 kHz, 2 mono 22.05 kHz.
- Some patterns are in no scene, so the page needs a way to reach them by group.

## Device rules

- Check the connection with `server_status`.
- One program at a time can hold it. The MCP server lets go after 5 s idle.
- Do not run `create_backup` unless the owner asks. Their setup has
  `EP133_REQUIRE_BACKUP=0` and `EP133_CONFIRM_DELETES=0`, so deletes happen on
  the first call: check the slot list before calling.
- Batch device work in one process rather than many MCP calls.
- An import cannot target the active project; switch away first.
- In the round-trip test, touch only the test project and sounds no other
  project uses.
- Never commit `.pak`, `.ppak`, audio, the device serial or `.env`.

## State of the repo

The save and load work is on branch `feat/project-library`, not merged or pushed:
574 tests passed on 2026-12-21 (`uv run pytest -q`). `main` was already ahead of
`origin/main`. There are 42
tools; the README still needs its refresh, tracked on `fseydiaq`.
