# Handoff: build the EP-133 desktop app

Written 2026-12-21. Read this first, then run `dex list`. Dex is the owner's running
log: start tasks, add findings and complete them as you go, not at the end.
Saving, loading and device facts are in [project-library-mvp.md](project-library-mvp.md).

## Where things stand

- **Design:** approved. Round 3 of https://claude.ai/artifact/QExtMmq3dfgVLFjNSgEoq2
  (private to the owner), screens `E3Song`, `E3Match`, `E3Sounds`, `E3Projects`,
  `E3Pattern`. Rounds 1 and 2 are rejected versions. Read the `E3*.dc.html` files
  with the claude-artifacts tools for exact colors and sizes. The project details, song
  and matches in them are made up.
- **Save and load:** built and proven on the EP-133.
- **Drums from a song:** `extract_kit` uses DrumSep since cae6cb0. The owner heard a test
  page and said the single sounds are "waaaay better". They have not yet commented on the
  final tool's cuts from three songs.
- **The app:** the window opens from `~/Applications/EP-133.app` and shows Connected, Busy
  or Unplugged. Code is in `src/ep133_mcp/app`; the page calls `Api` in `api.py`. Make
  the icon again with `uv run --extra app python tools/make_mac_app.py`. The owner
  confirmed it follows the real EP-133 being unplugged and plugged back in.

## Do next

`dnnvhkfb` (the window) is done. Next is `i881uaho` (saved projects), `qvox5lkq`
(play one), `l2vqwzmp` (save and load buttons), `u6d0drom` (make room) and `606muvna`
(sounds screen). After those, epic `jdxzlq8g`: find an instrument from a song. The pad
editor, sound picker and patterns (`a2h7vntp`) come last.

## Next chunk: the Projects page (`i881uaho`)

Done when the owner opens the app, sees their old backups plus new saves as cards, and
can rename one and add a note. Not started.

- **Page:** `E3Projects`: title, search over names and notes, a four-column grid of cards,
  and a bar below for the picked card's name and note. A card shows a pattern picture
  (four rows, one per group), name, bpm, date and number of sounds, plus any missing.
- **Left out for now:** Play (`qvox5lkq`), and Save slot and Load into slot (`l2vqwzmp`).
  In the left list, show only Projects.
- **Data:** each save is a folder under `library_root()` in `safety/project_library.py`,
  with `project.ppak` and `info.json`. A rename or note changes only `info.json`, never
  the folder name. `safety/import_project.py:inspect_ppak` and `protocol/decode.py` read
  the contents, including the patterns for the picture.
- **Old backups:** `~/Documents/ep133-backups` has 31 `.pak` and 26 `.ppak` files, some in
  subfolders. An earlier count found 18 distinct projects with patterns; count again.
  A `.pak` holds several projects, so split it. Only read this folder. Skip empty
  projects, and duplicates by `content_sha256`, worked out the same way as `save_project`
  does. Importing twice must add nothing.
- **Names:** a backup's file name is no project name, so imports need a plain default the
  owner can change. Show versions of one project together; the design does not say how, so
  pick the simplest way and show the owner.
- `20261221-153215-P05-round-trip-test` is a test save. Do not delete it unasked.

How the app works, learned the hard way:

- The page calls `pywebview.api.<method>()`, each on a new short-lived thread, so shared
  state in `Api` needs a lock. Names starting with `_` stay private.
- MIDI must first be asked about on the main thread (`app/__main__.py`), or the window
  never sees the EP-133 come and go.
- `Api.connection()` never opens the device or takes its lock. Keep it that way. This
  page needs no device at all.
- After a code change, quit and reopen the app; no need to make the icon again.
- A screenshot can be blank when the window is on another desktop. Bring it over first.
- A pretend device or a script is not the last word: ask the owner to try the real thing.

## Decisions not to reopen

- pywebview, with the screens calling one small Python API and nothing else. Not
  Electron, Tauri or a browser page.
- The EP-133 strip stays along the bottom. Edits wait there until **Send to EP**.
- Leave buttons for unbuilt features out of the app.
- For a sound from a song, offer three sources: the original cut, the owner's library
  only when something is close, and Freesound.
- Finding one instrument matters most among the song features. Using a section as a
  sample and recreating patterns are high backlog; rebuilding a whole section is low.
- Personal use first. Before any public release, check model licenses: Demucs's weights
  are unclear, DrumSep's license was not found.

## Still open

- The approved screens need two changes when built: `E3Match` has no "original" choice,
  and the Guitar and Keys rows may become "synths and samples" (`wwd2gjxa`). The owner
  makes hip hop, trip hop, IDM, house and acid house.
- Chopped breaks are untested, and so is where synths and acid lines land.
- Bass and melodic matching compares only the note, not the tone (`e0zjmpx4`).
- There is no fixed similarity scale, so a cut-off such as 80% means nothing yet. Set it
  from pairs the owner judges by ear (`2kgg0ldf`).

## Working with the owner

- Not a programmer by vocabulary: use plain words, short answers and few code terms.
- A question is not a go-ahead. "Is there anything to test first?" was a question.
- Test on copies. `extract_kit` deletes the WAVs in the clip's `kit/` folder first.
- Never run `create_backup` unless asked, and never overwrite the MASTER backup.
- For the app, commit and update dex at sensible points without asking (2026-12-21). Do
  not push. `.claude/` is untracked and not part of this work.

## Checks

583 tests passed on 2026-12-21. Split the suite into parts and run them at once: about 30
seconds in six parts.
`audio-separator` is installed as a uv tool, with its model in
`~/.cache/ep133-mcp/models`. A running ep133 server keeps old code until `/mcp`
reconnects it. Branch: `feat/project-library`, not merged or pushed.
