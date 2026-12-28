# Handoff: build the EP-133 desktop app

Written 2026-12-21, updated 2026-12-28. Read this first, then run `dex list`. Dex is the owner's running
log: start tasks, add findings and complete them as you go, not at the end.
Saving, loading and device facts are in [project-library-mvp.md](project-library-mvp.md).

## Where things stand

- **Design:** approved. Pictures and sources of the five screens are on the owner's Mac in
  `docs/design/app-screens`, left out of Git on purpose: the GitHub repository is public and the
  designs were private. Do not commit them unless the owner says so. They come from round 3 of https://claude.ai/artifact/QExtMmq3dfgVLFjNSgEoq2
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

`dnnvhkfb` (the window) and `i881uaho` (saved projects) are done. `qvox5lkq` (play one) is built,
and the owner is happy enough to move on; leave it open until they say they recognize a few
projects. `l2vqwzmp` (save and load buttons) is done.
`u6d0drom` (make room) is done.
**Next is `606muvna`** (sounds screen). After those, epic `jdxzlq8g`: find an instrument from a song. The pad
editor, sound picker and patterns (`a2h7vntp`) come last.

## Make room (`u6d0drom`): done

On 2026-12-28 the owner cleared project 1 from the page on their real EP-133: 10 sounds removed in one go,
then loaded back from "Project 1, 29 Nov". Read back afterwards, the project and all its sounds match the
save, in the same places, with the same free space as before. That was before the tick box existed; clearing
with it off is tested only on a pretend EP-133, and the owner does not need to try it. Unplugging partway
is also tested only there.

- **On the page:** "Clear project N" at the right end of the bottom strip, following the numbers 1 to 9.
  The owner approved the place and the steps on 2026-12-28. Same dialog as save and load.
- **Code:** `Api.clear_from_ep` (without `confirm` it only checks), `RoomMaker` in `safety/make_room.py`,
  `matching_save` in `safety/saved_projects.py`, `Deleter` for the sounds, and `protocol/blank.py`, the
  proven recipe for an empty project, moved out of `tools/blank_project.py`.
- **A save matches** when every file of the project is the same, apart from pads' slot numbers (a load
  moves sounds), and each sound on the EP-133 has the same audio and settings as in the save. A sound
  already gone from the EP-133 does not block. Changing only a fader or the tempo counts as changed.
- **Refused:** open, already empty, not saved, changed, or a sound the save lacks. The last three offer to save.
- **What it removes:** the project first, then sounds no other project's pads use. For the open project it
  also reads what the pads hold live, because its file can be behind.
- **`confirm` names exactly what would go.** If anything differs at the second look, it asks again.
- **Removing the sounds is optional** (owner, 2026-12-28): a tick box in the dialog, on by default. With it
  off, only the project goes (`keep_sounds`). The page cannot remove those sounds later, except by loading
  the save back and clearing it again.
- **If it stops partway:** the project may be incomplete with all its sounds still there, or it is cleared
  with spare sounds left. The page has no way to remove those; `delete_samples` does.
- An emptied project keeps its tempo, faders and effect settings.
- **Tested** in `tests/test_app.py` and in a hidden window with a pretend EP-133 holding two real saves.
- **Read-only check on the real EP-133, 2026-12-28:** about 13 s per check, nearly all of it reading nine
  projects; clearing reads them three times more. Project 5 was open. Project 1 matches "Project 1,
  29 Nov": 10 sounds of its own, 0.3 MB. Project 2 is empty. Project 3 has changed since its save.
  Project 4 is saved but all 16 of its sounds are used elsewhere, so clearing it frees nothing.
  Projects 5 to 9 were not checked. 40.3 MB was free.

## Save and load buttons (`l2vqwzmp`): done

On 2026-12-28 the owner saved project 4 and loaded it into project 5 from the page, on their real
EP-133, and said both work pretty well. The load was read back and matched. The owner chose to keep
Save at the top right, as designed, although it is far from the numbers.

- **On the page:** the numbers 1 to 9 in the bottom strip choose the project for both buttons. One
  dialog asks, shows progress and says how it went.
- **Any number (owner's choice, 2026-12-28):** a save loads into any project number:
  `import_ppak(any_number=True)`. Only the app uses it; the MCP tools still want the number it was
  saved from. Proven on the EP-133: project 4 into 5.
- **Code:** `Api.save_from_ep`, `load_to_ep` (without `confirm` it only checks) and `progress`, which
  the page asks for every 0.3 s. Every failure comes back as `{'problem': plain words}`.
- **While working:** `Api._working` is held, so the app does not update, close, quit or start a second
  save or load. The strip says Working.
- **Before a load** the app needs no backup; it keeps a private copy of the replaced project.
  `undo_last_import` puts it back; the page has no undo button.
- **The EP-133's open project** cannot be replaced; the owner opens another one on it first.
- **Slot 20** is the factory "afterparty kick", but it was already gone in the first backup. It has held a
  synth since our kit install for project 7 on 2026-11-29. The app changed nothing there.
- All 19 saves in the library load into project 5 of a pretend EP-133 with room for them.

## Playing a saved project (`qvox5lkq`): built

The owner compared Project 4's drum loop by ear and said the fixed version sounds about right.

Done when the owner recognizes a few projects by ear. No device needed.

- **Code:** `safety/playback.py` lists what can be played (`parts`) and collects the notes, pads
  and WAVs (`playback`); `app/player.js` makes the sound; the controls are in `app/index.html`.
- **Controls:** play or pause, previous, a menu, next. Double-clicking a card plays it. The menu holds each different scene once,
  then the patterns with notes that are in no scene. It starts on the scene with the most notes
  that can be heard. "(silent)" marks parts with nothing to hear, and a line says why.
- **Timing:** 384 ticks a bar, 96 a beat. Notes past a pattern's last bar are skipped. Each group
  loops on its own length: an assumption, not proven on the EP-133.
- **Guesses to tune by ear, in `player.js`, and the pitch fader's range in `playback.py`:** level and velocity are linear with 100 as normal;
  attack and release are (value/255) squared seconds; one-shot and legato pads cut their own last
  note; the mute group works within one group; root note plays at original pitch. No pad with
  an attack has its sound saved, so attack is unheard.
- A stored length of 0 plays the whole sound. A pad at level 0 counts as silent: in Project 3
  of 13 Sep that is 125 bass notes, so 684 of its 809 notes can be heard.
- Behind other windows, page timers run once a second. Notes are planned 3 seconds ahead.
- Checked muted in real windows on a copy of the library: all ten songs, scene steps, pause,
  quick switching between projects. That shows sound comes out, not that it is right.
- **Pad settings** are in each pad's `raw` record. `decode_pad_record` reads them.
  Offsets, confirmed by comparing `session-08` to `session-12`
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
| 12-15 | the sound's own tempo, float, used by time mode 1 |
| 21 | time mode, 0 off, 1 BPM, 2 bar |
| 22 | mute group, 0 or 1 |
| 23 | 0 one-shot, 1 key, 2 legato |
| 24 | root note; probably the note that plays at original pitch |
| 25 | bars for time mode 2, as a signed power of two: 0 is 1 bar, 1 is 2, -1 is a half |

- **Factory sounds fill the gaps (2026-12-28).** Many old projects use sounds that were gone
  from the EP-133 before the first backup; no backup holds them. The owner had
  `~/Documents/ep133-library/factory-sounds.pak` downloaded from Teenage Engineering's sample
  tool (`/apps/ep-sample-tool/assets/ep-133-factory-content-DRyE_DHC.pak`, 27 MB, SHA-256 starts
  `036afe24`). The app reads it only when a save lacks a sound, matches by slot number, and names
  the filled-in sounds above the player. Saves and the EP-133 are not changed; without the file
  the gaps are silent. Never commit it.
- **How sure the matches are:** 12 sounds have exactly the length the pads saved. 19, 214 and 321
  (Projects 7 and 9) do not, so they may be wrong. The other matches have no saved length to compare.
  33, 35 and 612 are not in the pack: still missing. Notes with a sound now, before level 0:
  Project 7 360 of 376, Project 8 765 of 772, Project 9 and Project 3 of 13 Sep all.
- **Group faders:** `settings.params[12 * group + function]`, 0 to 1, -1 when never moved. Function 0
  is level and 1 is pitch. The player follows both, and recorded pitch moves as they stand when each
  note starts. The owner found this by ear: Project 4's drum loop ran fast because its pitch fader
  is all the way down. The range, 5 semitones each way, is a guess: it makes that loop last 3.93 s
  in two bars of 3.90 s, and the owner said it sounds about right.
- **Time-stretch:** `stretch` in `player.js` keeps the pitch and changes the length.
- **Left out:** the other fader functions (filters, attack, release, pan and so on), effects and song mode.

## The Projects page (`i881uaho`): done

The owner confirmed on 2026-12-21 that it works, renaming and notes included. The import added
18 versions to their real library and left the backups unchanged.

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
- **Checking the page without disturbing the owner:** open a test window with `hidden=True`, mute it
  by routing `player.out` to a gain of 0, and take pictures with WKWebView's
  `takeSnapshotWithConfiguration_completionHandler_`. Use a visible window only when it matters.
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
- After a code change, the app switches to the new code within about a second and stays in the same
  window (`Api.update_if_changed`): it imports our Python again, gives the running `Api` the new
  class, and the page reloads. It waits while a project plays, a dialog is open or a save or load
  runs, and keeps the old code if the new code does not load. Restarting the process instead left a
  black screen behind when the owner had it in full screen. Only changes to `app/__main__.py` need
  the app reopened. `Api.__init__` runs again on every update, so keep it free of side effects.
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
- For the app, commit and update dex at sensible points without asking (2026-12-21), and push `feat/project-library`. `.claude/` is untracked and not part of this work.

## Checks

Run the tests for what changed, not everything (owner, 2026-12-28). For the app and saved projects,
under a second: `uv run --no-sync python -m pytest -q tests/test_app.py tests/test_saved_playback.py
tests/test_saved_projects.py tests/test_project_library.py tests/test_decode.py`.
Run the whole suite once, in one plain run of about a minute, before merging to `main` or after
changing shared code (`protocol/`, `device/`, code that writes to the EP-133). Most of that minute is
song analysis and drum matching. 632 passed on 2026-12-28.
`audio-separator` is installed as a uv tool, with its model in
`~/.cache/ep133-mcp/models`. A running ep133 server keeps old code until `/mcp`
reconnects it. Branch: `feat/project-library`, pushed, not merged.
