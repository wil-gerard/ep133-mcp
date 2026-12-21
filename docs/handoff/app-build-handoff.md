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
  the icon again with `uv run --extra app python tools/make_mac_app.py`. Unplugging the
  real EP-133 with the window open is still to be tried by the owner.

## Do next

Finish `dnnvhkfb` (the real unplug test), then `i881uaho` (saved projects), `qvox5lkq`
(play one), `l2vqwzmp` (save and load buttons), `u6d0drom` (make room) and `606muvna`
(sounds screen). After those, epic `jdxzlq8g`: find an instrument from a song. The pad
editor, sound picker and patterns (`a2h7vntp`) come last.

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

583 tests passed on 2026-12-21. The suite is quicker split into parts and run at once.
`audio-separator` is installed as a uv tool, with its model in
`~/.cache/ep133-mcp/models`. A running ep133 server keeps old code until `/mcp`
reconnects it. Branch: `feat/project-library`, not merged or pushed.
