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

`dnnvhkfb` (the window) is done and `i881uaho` (saved projects) is built. Next is
`qvox5lkq` (play one), then `l2vqwzmp` (save and load buttons), `u6d0drom` (make room) and
`606muvna` (sounds screen). After those, epic `jdxzlq8g`: find an instrument from a song. The pad
editor, sound picker and patterns (`a2h7vntp`) come last.

## Next chunk: play a saved project (`qvox5lkq`)

Done when the owner recognizes a few projects by ear. Not started. No device needed.

- **Page:** the round play button at the left of the bottom bar in `E3Projects`, plus a way
  to step through scenes and to pick a group's pattern that is in no scene. The design
  does not show the last two; pick the simplest way and show the owner.
- **Sound:** Web Audio in the page. One new `Api` method returns a save's patterns, scenes,
  pads and WAVs (base64; about 5 MB per project). Create or resume the `AudioContext`
  inside the click itself, before waiting for the data, or it may stay silent.
- **Timing:** 384 ticks a bar, 96 a beat, at the project's bpm. A pattern may hold notes past
  its last bar; skip them. A scene's groups often differ in length: loop each on its own
  length. That is the assumption, not proven on the EP-133.
- **Events:** `decode_project` gives pad 1..12, tick, duration, note and velocity.
- **Pad settings** are in each pad's `raw` record. `decode_pad_record` returns only the slot
  and length, so extend it. Offsets, confirmed by comparing `session-08` to `session-12`
  before and after known edits (`docs/research/pad-params-proof.md`):

| Byte | Setting |
|---|---|
| 1-2 | slot, u16 |
| 4-6 | trim start in frames (always 0 in byte 7) |
| 8-11 | trimmed length in frames, u32 |
| 16 | level, 0-200, 100 is normal |
| 17 | pitch in semitones, signed; bytes 25-26 may be the fraction, not proven |
| 18 | pan, signed, -16 to 16 |
| 19, 20 | attack, release |
| 21 | time mode, 0 off, 2 bar |
| 22 | mute group, 0 or 1 |
| 23 | 0 one-shot, 1 key, 2 legato |
| 24 | root note; probably the note that plays at original pitch |

- Trim is in frames of the sound's own rate (44.1 kHz, 46.875 kHz or 22.05 kHz); the browser
  resamples, so divide by the WAV's rate, not the context's.
- One-shots ignore note length; key and legato sounds stop at it. Level curve, velocity
  curve and the units of attack and release are not known: start simple, tune by ear.
- **Many old projects are partly silent.** Notes whose sound is saved: Project 7 has 1 of
  376, Project 8 159 of 772, Project 9 274 of 1182; Project 1 of 29 Nov has all 58,
  Project 2 62 of 63, Project 3 of 13 Sep 612 of 809. Tell the owner before they test, and
  test with the last three. Say so on the page when a scene has nothing to play.
- **Which scene first:** dex says the first with notes, but Project 2's scene 1 is a single
  note. Suggest starting on the scene with the most notes that can be heard.
- **Left out:** effects, time-stretch, song mode, and Save and Load buttons (`l2vqwzmp`).
- 99 scenes in Project 1 (29 Nov) and Project 6 (10 Sep) repeat the same patterns: show
  each different scene once.

## The Projects page (`i881uaho`): built, owner has not renamed anything yet

The owner opened it on 2026-12-21 and the import ran on their real library: 18 added,
backups unchanged. They have not said whether it works for them. Ask, then complete it.


- **Code:** `safety/saved_projects.py` lists, names and imports; `Api` has `songs`,
  `import_backups`, `rename` and `set_note`; the page is `app/index.html`.
- **Import runs each time the app opens.** The first run takes about 8 seconds and 100 MB.
  `.backups-read.json` in the library lists the backup files already read, so later runs
  are instant. `EP133_BACKUPS_DIR` overrides the folder, which is only ever read.
- **What is copied:** one save per project number and set of notes, the copy with the most
  sounds, then the oldest. That gives 18 from 36 different copies. Projects without
  notes are skipped. A deleted import does not come back unless a new backup holds it.
- **Versions:** saves sharing over half their notes are one card, whatever their project
  number. The owner approved this. The 18 versions make 10 cards; "Round trip test"
  shares a card with the old project 1 it was copied from.
- **Names and notes:** renaming names every version of the song; each version has its own
  note. The picture is each group's busiest bar, 16 steps.
- `20261221-153215-P05-round-trip-test` is a test save. Do not delete it unasked.
- **Testing the page:** run it with `EP133_LIBRARY_DIR` set to a scratch copy, so the
  owner's names stay as they are. Typing into the window by remote control does not
  arrive; drive it with pywebview's `evaluate_js` instead.
- Do not redraw cards when the window comes to the front unless something changed: it
  swallows the click that brought it there.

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

600 tests passed on 2026-12-21. Split the suite into parts and run them at once: about 30
seconds in six parts.
`audio-separator` is installed as a uv tool, with its model in
`~/.cache/ep133-mcp/models`. A running ep133 server keeps old code until `/mcp`
reconnects it. Branch: `feat/project-library`, not merged or pushed.
