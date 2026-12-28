"""Clear a saved project off the EP-133, together with the sounds only it uses.

Clearing is refused unless a library save holds the project exactly as it is now, with every one of
its sounds that is on the device, because deleting a sound cannot be undone. The project goes first
and its sounds after it, so a failure partway leaves spare sounds and never a pad without one.
"""

import hashlib
import json
import tarfile

from ..device import DeviceError
from ..protocol.blank import blank_project
from ..protocol.decode import decode_project
from ..protocol.projects import unpack_project
from .errors import InvalidDestination, VerificationFailed
from .install import device_id
from .library import references
from .saved_projects import matching_save

FAILURES = (DeviceError, OSError, ValueError, tarfile.TarError)


class RoomMaker:
    def __init__(self, deleter, journal):
        self.deleter = deleter      # it must not ask again: the owner has approved this exact list
        self.journal = journal

    def check(self, device, project):
        """Read only. {'refused': why, ...} or what would go, with a `confirm` that names exactly that.

        why: 'open', 'empty', or one of matching_save's."""
        if type(project) is not int or not 1 <= project <= 9:
            raise InvalidDestination('project must be 1..9', observed=project, next_step='Pick the project to clear.')
        greeting = device.greet()
        device.begin_read()
        active = device.active_project()
        if active == project:
            return {'refused': 'open'}
        others = {number: device.project_tar(number) for number in range(1, 10)}
        tar = others.pop(project)
        decoded = decode_project(tar)
        used = references({project: tar})
        if not used and not any(p['events'] or p['automation'] or p['other'] for p in decoded['patterns']):
            return {'refused': 'empty'}
        device.begin_read()
        sounds = {}
        for slot in sorted(used):
            if 1 <= slot <= 999 and device.slot_exists(slot):
                sounds[slot] = device.metadata(slot)
                if not sounds[slot] or 'crc' not in sounds[slot]:
                    raise VerificationFailed('Sound details could not be read', observed=slot, next_step='Try again.')
        save = matching_save(tar, sounds)
        if 'refused' in save:
            return save
        users = {}
        for slot, pads in references(others).items():
            users[slot] = {pad['project'] for pad in pads}
        # The open project's file can be behind what its pads play right now.
        for group in 'ABCD':
            for pad in range(1, 13):
                users.setdefault(int(device.pad_metadata(active, group, pad)['sym'] or 0), set()).add(active)
        remove = [slot for slot in sounds if slot not in users]
        kept = [slot for slot in sounds if slot in users]
        plan = {'project': project, 'save': save['id'], 'name': save['name'], 'saved_at': save['saved_at'],
                'remove': [{'slot': slot, 'name': sounds[slot].get('name'), 'crc': sounds[slot]['crc'],
                            'bytes': save['bytes'][slot]} for slot in remove],
                'kept': len(kept), 'kept_for': sorted(set().union(*(users[slot] for slot in kept)))}
        bound = [plan, greeting.serial, hashlib.sha256(tar).hexdigest()]
        plan['confirm'] = hashlib.sha256(json.dumps(bound, sort_keys=True).encode()).hexdigest()
        return plan

    def clear(self, device, project, confirm=None, progress=lambda done, total: None, keep_sounds=False):
        """Without the `confirm` of the check as it comes out now, only check. keep_sounds clears only the project.

        {'cleared': True, 'removed', 'freed', 'free'}, or {'stopped': 'project' or 'sounds'}: the project may
        be half-written, or it is cleared but not all of its sounds are gone."""
        plan = self.check(device, project)
        if 'refused' in plan or confirm != plan['confirm']:
            return plan
        greeting = device.greet()
        device.begin_read()
        if device.active_project() == project:
            return {'refused': 'open'}
        before = device.sample_root().free_space_in_bytes
        blank, _ = blank_project(device.project_tar(project))
        entry = {'kind': 'project', 'project': project, 'save': plan['save'], 'status': 'write_attempted'}
        record = self.journal.create(device_id({'sku': greeting.sku, 'serial': greeting.serial}), 'none', [entry],
                                     operation='clear_project')
        try:
            device.write_project(project, blank)
            device.begin_read()
            if unpack_project(device.project_tar(project)) != unpack_project(blank):
                raise VerificationFailed('Project read back differs from an empty one', next_step='Load the save again.')
            entry['status'] = record['status'] = 'cleared'
            self.journal.save(record)
        except FAILURES as e:
            return self._stopped(record, 'project', e)
        slots, freed = [] if keep_sounds else [sound['slot'] for sound in plan['remove']], 0
        free = before
        if slots:
            try:
                # It reads all nine projects again and refuses a sound that any pad still uses.
                result = self.deleter.delete(slots, 'none', device, progress=progress)
            except FAILURES as e:
                return self._stopped(record, 'sounds', e)
            if [e['status'] for e in result['entries']] != ['deleted'] * len(slots):
                return self._stopped(record, 'sounds', f"see journal {result['journal_id']}")
            free = result['free_bytes']
            freed = free - before
        return {'cleared': True, 'removed': len(slots), 'freed': freed, 'free': free}

    def _stopped(self, record, where, why):
        record['status'], record['failure'] = 'partial', f'{type(why).__name__}: {why}'
        try:
            self.journal.save(record)
        except DeviceError:
            pass                        # the answer below still says where it stopped
        return {'stopped': where, 'failure': record['failure']}
