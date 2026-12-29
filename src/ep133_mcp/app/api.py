"""Everything the window's screens can ask for. Public methods are callable from the page."""

from __future__ import annotations

import base64
import fcntl
import importlib
import logging
import os
import struct
import sys
import tarfile
import threading
import wave
import zipfile
from pathlib import Path

from ..device import DeviceError, DeviceSession
from ..device.session import PORT_NAME, DeviceTimeout, DeviceUnavailable, lock_path
from ..audio import song as _song
from ..audio.errors import AudioError
from ..safety import saved_projects
from ..safety.backup import BackupRegistry
from ..safety.delete import Deleter
from ..safety.errors import JournalError
from ..safety.import_project import Importer
from ..safety.install import Installer
from ..safety.journal import Journal, journal_root
from ..safety.make_room import RoomMaker
from ..safety.params import ParamWriter
from ..safety.project_library import save_project
from .put import put_on_pad
from . import sounds as _sounds
from . import pads

_FLOCK = "qqihh"  # macOS struct flock: start, length, pid, type, whence
_log = logging.getLogger(__name__)

UNPLUGGED = 'Your EP-133 is unplugged. Connect it by USB, switch it on and try again.'
BUSY = 'Claude or another tool is using your EP-133. Try again when it is done.'


class Api:
    def __init__(self) -> None:
        self._editing = threading.Lock()    # each page call runs on its own thread
        self._working = threading.Lock()    # held for a whole save, load or clear
        self._listening = threading.Lock()  # held while a song is fetched, split or matched
        self._song_step = ''
        self._step = {'text': '', 'done': 0, 'total': 0}
        # No backup is needed: a load asks first and keeps a private copy of the project it replaces.
        # A clear needs a matching save instead.
        backups, journal = BackupRegistry(required=False), Journal(journal_root())
        self._importer = Importer(backups, journal)
        self._installer = Installer(backups, journal)
        self._room = RoomMaker(Deleter(backups, journal, confirm_required=False), journal)
        self._params = ParamWriter(backups, journal)
        self._code = self._broken = _code()

    def connection(self) -> str:
        """'connected', 'working' (this app is saving, loading or clearing), 'busy' (another of our tools has it)
        or 'unplugged'. Never opens the device."""
        if not _plugged_in():
            return "unplugged"
        if self._working.locked():
            return "working"
        return "busy" if _in_use() else "connected"

    def update_if_changed(self, now: bool) -> str:
        """Switch to our newest code without closing the window: 'updated' (the page must reload),
        'waiting' (there is new code, but not `now`) or ''. Changes to __main__.py need a reopen."""
        code = _code()
        if code in (self._code, self._broken):
            return ''
        if not now:
            return 'waiting'
        if self._listening.locked():
            return 'waiting'
        working, editing = self._working, self._editing         # __init__ replaces them
        if not working.acquire(blocking=False):
            return ''                       # never in the middle of a save, load or clear
        try:
            with editing:
                self.__class__ = _newest_api()
                self.__init__()
                self._code = self._broken = code
        except Exception:                   # half-written code: do not try the same files again
            _log.exception('new code does not load')
            self._broken = code
            return ''
        finally:
            working.release()
        return 'updated'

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

    def progress(self) -> dict:
        """What the save, load or clear is doing now: {'text', 'done', 'total'}; total 0 when it cannot be counted."""
        return self._step

    def save_from_ep(self, project: int, name: str) -> dict:
        """Save one project from the EP-133: {'id', 'name', 'missing'} or {'problem'}. Only reads the device."""
        def work(device):
            self._show('Reading the project\u2026')
            saved = save_project(device, project, name, progress=self._count('Reading sounds', 'Saving\u2026'))
            return {'id': Path(saved['path']).parent.name, 'name': saved['name'], 'missing': len(saved['missing_slots'])}
        return self._on_device(work)

    def load_to_ep(self, save: str, project: int, confirm: str | None = None) -> dict:
        """Load a save into any project number. Without `confirm`, write nothing and say what would change.

        {'confirm', 'replaces', 'silent', 'different'}, {'loaded': True} or {'problem'}. A confirm that is
        too old, or for an EP-133 that has changed since, gives the first answer again.
        """
        def work(device):
            self._show('Checking your EP-133\u2026')
            device.greet()
            device.begin_read()
            if device.active_project() == project:
                return {'problem': f'Project {project} is open on your EP-133, so it cannot be replaced. '
                                   'Open another project on the EP-133, then try again.'}
            answer = self._importer.import_ppak(
                saved_projects.ppak_path(save), project, 'none', device, confirm, allow_missing_sounds=True,
                any_number=True, progress=self._count('Sending sounds', 'Writing the project and checking it\u2026'))
            if answer['status'] == 'needs_confirmation':
                gaps = answer['impact']['sounds_not_in_file']
                return {'confirm': answer['confirm'], 'replaces': answer['impact']['would_replace'],
                        'silent': len(gaps['absent_from_device']), 'different': len(gaps['uses_device_sound'])}
            if answer['status'] in ('imported', 'imported_with_differences'):
                return {'loaded': True}
            _log.error('load stopped: %s', answer.get('failure'))
            why = '' if _plugged_in() else ' Your EP-133 came unplugged.'
            if answer['entry_status'] == 'pending':     # stopped at the sounds, before the project
                return {'problem': f'The load stopped while sending sounds.{why} Project {project} was not '
                                   'changed, but some of the sounds may already be there.'}
            return {'problem': f'The load stopped while writing project {project}.{why} That project may be '
                               'incomplete on your EP-133. Load it again, or ask Claude to undo the load.'}
        return self._on_device(work)

    def clear_from_ep(self, project: int, confirm: str | None = None, keep_sounds: bool = False) -> dict:
        """Clear a saved project and, unless keep_sounds, the sounds only it uses. Without `confirm`, only say what would go.

        {'confirm', 'name', 'saved_at', 'remove', 'bytes', 'kept', 'kept_for'}, {'cleared': True, 'removed',
        'freed', 'free'}, {'cleared': True, 'left': words} when some of its sounds may remain, or {'problem'},
        with 'save': True and 'name' when saving the project first would help.
        """
        def work(device):
            self._show('Comparing it with your saved projects\u2026')
            count = self._count('Removing sounds', 'Checking\u2026')
            answer = self._room.clear(device, project, confirm, count, keep_sounds)
            if 'refused' in answer:
                return _refused(project, answer)
            if 'stopped' in answer:
                _log.error('clear stopped: %s', answer['failure'])
                why = '' if _plugged_in() else ' Your EP-133 came unplugged.'
                if answer['stopped'] == 'project':
                    return {'problem': f'The clearing stopped while emptying project {project}.{why} That project may be '
                                       'incomplete on your EP-133, but its sounds are still there. Load your save into it.'}
                return {'cleared': True, 'left': f'The clearing stopped while removing sounds.{why} Some sounds that only '
                                                 'this project used may still take up room. Ask Claude to remove them.'}
            if 'cleared' in answer:
                return answer
            return {'confirm': answer['confirm'], 'name': answer['name'], 'saved_at': answer['saved_at'],
                    'remove': len(answer['remove']), 'bytes': sum(sound['bytes'] for sound in answer['remove']),
                    'kept': answer['kept'], 'kept_for': answer['kept_for']}
        return self._on_device(work)

    def put_on_pad(self, sound: dict, project: int | None = None, group: str | None = None, pad: int | None = None,
                   confirm: str | None = None) -> dict:
        """Put {'name', 'audio' or 'slot'} on a pad. Without `confirm`, only say what each pad of a project holds.

        {'project', 'pads': {'A1': {'name', 'confirm'}}}, with 'changed' when `confirm` no longer fits,
        {'put': name, 'slot', 'project'} or {'problem'}. No project means the one open on the EP-133.
        """
        return self._on_device(lambda device: put_on_pad(
            self._installer, device, sound, project, group, pad, confirm, self._show))

    def sound_list(self) -> dict:
        """Every sound on this Mac, plus what the last check found on the EP-133. Never opens the device."""
        return _sounds.listing()

    def check_sounds(self) -> dict:
        """The same list after reading the EP-133's sounds, or {'problem'}. Only reads the device."""
        def work(device):
            self._show('Reading your sounds\u2026')
            _sounds.read_ep(device)
            return _sounds.listing()
        return self._on_device(work)

    def sound_audio(self, key: str) -> str:
        """One sound on this Mac as base64 WAV."""
        return _for_page(_sounds.audio(key))

    def read_pads(self, project: int | None = None) -> dict:
        return self._on_device(lambda device: pads.read_pads(device, project))

    def set_pad(self, project: int, group: str, pad: int, changes: dict, confirm: str | None = None) -> dict:
        return self._on_device(lambda device: pads.set_pad(self._params, device, project, group, pad, changes, confirm))

    def undo_pad(self) -> dict:
        return self._on_device(lambda device: pads.undo(self._params, device))

    def save_sound(self, name: str, sound: str) -> dict:
        """Keep a sound in My sounds on this Mac: {'name'} or {'problem'}."""
        try:
            return _sounds.save(name, sound)
        except Exception:
            _log.exception('saving a sound failed')
            return {'problem': 'The sound could not be saved. Check that your Mac has free space.'}

    def show_sound(self, name: str) -> None:
        """Show a sound from My sounds in Finder."""
        _sounds.show_in_finder(name)

    def recent_songs(self) -> list[dict]:
        """Songs already on this Mac: [{'id', 'title'}], newest first."""
        return _song.recent()

    def open_song(self, link: str) -> dict:
        """Fetch a YouTube or Spotify link, a file, or a recent song's id: {'id', 'title', 'audio'} or {'problem'}."""
        return self._on_song('Getting the song\u2026', lambda: _song.open_song(link.strip()))

    def split_song(self, song: str, start: float, end: float) -> dict:
        """Split a section into parts: {'section', 'parts', 'missing'} or {'problem'}."""
        return self._on_song('Cutting the section\u2026',
                             lambda: _song.split_section(song, start, end, step=self._show_song))

    def find_sounds(self, source: str, section: str, part: str, start: float, end: float, words: str) -> dict:
        """Sounds like one spot in a part, from 'build', 'library' or 'freesound':
        {'note', 'target', 'searched', 'matches'} or {'problem'}. Only Freesound uses the words."""
        spot = (section, part, start, end)
        work = {'build': lambda: _song.build_sound(*spot, step=self._show_song),
                'library': lambda: _song.find_in_library(*spot, step=self._show_song),
                'freesound': lambda: _song.find_matches(*spot, words, step=self._show_song)}[source]
        return self._on_song('Listening to the sound\u2026', work)

    def rate_sound(self, verdict: dict) -> None:
        """Keep whether a match was close, for tuning the matching."""
        with self._editing:
            _song.rate_match(verdict)

    def song_progress(self) -> str:
        return self._song_step

    def _show_song(self, text: str) -> None:
        self._song_step = text

    def _on_song(self, text, work) -> dict:
        """Run song work, one at a time, with audio as base64 and every failure as a plain {'problem'}."""
        if not self._listening.acquire(blocking=False):
            return {'problem': 'The app is still working on the last thing you asked for.'}
        try:
            self._show_song(text)
            return _for_page(work())
        except AudioError as e:
            _log.warning('song work failed: %s %s', e, e.detail)
            return {'problem': f"{e}. {e.detail.get('next_step') or ''}".strip()}
        except Exception as e:              # torch, ffmpeg and the network fail in many ways
            _log.exception('song work failed')
            return {'problem': f'That did not work. The reason, for Claude: {e}'}
        finally:
            self._listening.release()

    def _on_device(self, work) -> dict:
        """Run work(device), one at a time, and turn every failure into a plain {'problem'}."""
        if not self._working.acquire(blocking=False):
            return {'problem': 'This app is already working with your EP-133.'}
        try:
            self._show('Connecting\u2026')
            if not _plugged_in():
                return {'problem': UNPLUGGED}
            with DeviceSession() as device:
                return work(device)
        except DeviceUnavailable:
            return {'problem': BUSY if _plugged_in() else UNPLUGGED}
        except (DeviceError, OSError, ValueError, KeyError, EOFError, tarfile.TarError, wave.Error,
                zipfile.BadZipFile) as e:
            _log.exception('device work failed')
            return {'problem': _explain(e)}
        finally:
            self._working.release()

    def _show(self, text, done=0, total=0):
        self._step = {'text': text, 'done': done, 'total': total}

    def _count(self, text, after):
        """A progress callback: '<text> 3 of 12', then `after`."""
        def update(done, total):
            if done < total:
                self._show(f'{text}, {done + 1} of {total}', done, total)
            else:
                self._show(after)
        return update


def _for_page(value):
    if isinstance(value, bytes):
        return base64.b64encode(value).decode()
    if isinstance(value, dict):
        return {key: _for_page(item) for key, item in value.items()}
    return [_for_page(item) for item in value] if isinstance(value, list) else value


def _refused(project, answer) -> dict:
    """Why a project was not cleared, in plain words."""
    why, name = answer['refused'], answer.get('name', '')
    if why == 'open':
        return {'problem': f'Project {project} is open on your EP-133, so it cannot be cleared. '
                           'Open another project on the EP-133, then try again.'}
    if why == 'empty':
        return {'problem': f'Project {project} on your EP-133 is already empty.'}
    if why == 'unsaved':
        said = f'Project {project} is not in your library.'
    elif why == 'changed':
        said = f'Project {project} is not the same as your save \u201c{name}\u201d.'
    else:
        said = f'Your save \u201c{name}\u201d does not have these sounds as they are on your EP-133: {", ".join(answer["sounds"])}.'
    return {'problem': f'{said} Save it first, then clear it. Nothing was changed.', 'save': True, 'name': name}


def _newest_api() -> type:
    """Import our code again. When that fails, everything stays as it was."""
    ours = {name: module for name, module in sys.modules.items() if name.split(".")[0] == "ep133_mcp"}
    for name in ours:
        del sys.modules[name]
    try:
        return importlib.import_module("ep133_mcp.app.api").Api
    except BaseException:
        sys.modules.update(ours)
        raise


def _code() -> dict:
    """When each file of our code was last changed."""
    return {path: path.stat().st_mtime_ns for path in Path(__file__).parents[1].rglob("*")
            if path.suffix in {".py", ".html", ".js"}}


def _plugged_in() -> bool:
    import mido

    # A port that is being removed is briefly listed with no name.
    return all(any(PORT_NAME in (name or "") for name in names)
               for names in (mido.get_output_names(), mido.get_input_names()))


def _explain(error) -> str:
    """Why a save, load or clear stopped. All but a journal failure come before anything is written."""
    if isinstance(error, JournalError):
        return 'The app could not keep its own record of this, so it stopped. Check that your Mac has free space.'
    if not _plugged_in():
        return 'Your EP-133 came unplugged. Nothing was changed. Connect it and try again.'
    if isinstance(error, DeviceTimeout):
        return 'Your EP-133 stopped answering. Nothing was changed. Switch it off and on, then try again.'
    observed = getattr(error, 'detail', {}).get('observed')
    reasons = f'{error} {observed}'
    if 'Insufficient free sample memory' in reasons:
        return 'There is not enough room on your EP-133 for the sounds in this project. Nothing was changed.'
    if 'No free library slot' in reasons:
        return 'Every sound place on your EP-133 is taken. Nothing was changed.'
    return f'That did not work, and nothing was changed. The reason, for Claude: {error}' + (
        f' ({observed})' if observed else '')


def _in_use() -> bool:
    """Ask who holds the lock instead of trying it: trying could make a tool's own open fail."""
    try:
        with lock_path().open() as f:
            query = struct.pack(_FLOCK, 0, 0, 0, fcntl.F_WRLCK, os.SEEK_SET)
            answer = fcntl.fcntl(f, fcntl.F_GETLK, query)
    except FileNotFoundError:
        return False
    return struct.unpack(_FLOCK, answer)[3] != fcntl.F_UNLCK
