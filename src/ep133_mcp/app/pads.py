"""The Pads screen: read a project's pads and change one pad's own settings.

Only the pad is ever written. A sound's slot settings are shared by every pad that plays it.
"""

from __future__ import annotations

from ..protocol.payloads import PAD_LABELS
from ..safety.install import device_id

# What the screen shows and changes, with the value to show when neither pad nor slot holds one.
FIELDS = {"sample.start": 0, "sample.end": None, "sound.pitch": 0.0, "sound.amplitude": 100,
          "sound.pan": 0, "sound.playmode": "oneshot"}


def read_pads(device, project: int | None = None) -> dict:
    """Every pad of a project (default: the open one): {'project', 'pads': [...]}. Only reads."""
    listed = device.list_pads(project, fields=True)
    device.begin_read()
    slots = {sym: device.metadata(sym) for sym in {p["sym"] for p in listed["pads"]} if sym}
    return {"project": listed["project"],
            "pads": [_pad(p["group"], p["pad"], p["sym"], p["metadata"], slots.get(p["sym"]))
                     for p in listed["pads"]]}


def set_pad(writer, device, project, group, pad, changes: dict, confirm: str | None = None) -> dict:
    """Without `confirm`, write nothing: {'confirm', 'before', 'after'}. With it: {'saved', 'pad', 'different'}.

    A confirm that is too old, or for a pad that has changed since, gives the first answer again.
    """
    now = _read(device, project, group, pad)
    start, end = (changes.get(key, now["values"][key]) for key in ("sample.start", "sample.end"))
    if end is not None and start >= end:
        return {"problem": "The start must come before the end."}
    answer = writer.set_pad(project, group, pad, changes, "none", device, confirm)
    if answer["status"] == "needs_confirmation":
        impact = answer["impact"]
        return {"confirm": answer["confirm"], "before": {k: now["values"].get(k) for k in changes},
                "after": {k: impact["after"][k] for k in changes}}
    if answer["status"] == "failed":
        return {"problem": "The write stopped, so this pad may be only partly changed. Read the pads again."}
    return {"saved": True, "pad": _read(device, project, group, pad),
            "different": sorted([*answer["changed"], *answer["dropped"]])}


def undo(writer, device) -> dict:
    """Put back the last pad change: {'undone', 'project', 'pad', 'left'} or {'problem'}."""
    greeting = device.greet()
    identity = device_id({"sku": greeting.sku, "serial": greeting.serial})
    record = writer.journal.latest(identity, operation="set_pad")
    if record is None or record["status"] in ("undone", "partial"):
        return {"problem": "There is no pad change to undo."}
    entry = record["entries"][0]
    if entry["kind"] != "pad":
        return {"problem": "The last change was to a sound, not a pad. Ask Claude to undo it."}
    answer = writer.undo(device)
    if answer["status"] != "undone":
        return {"problem": "The undo did not fully work. Read the pads again to see what is there."}
    return {"undone": True, "project": entry["project"], "left": answer["not_restorable"],
            "pad": _read(device, entry["project"], entry["group"], entry["pad"])}


def _read(device, project, group, pad) -> dict:
    now = device.read_pad(project, group, pad)
    return _pad(group, pad, now["sym"], now["pad_metadata"], now["slot_metadata"])


def _pad(group, pad, sym, record, slot) -> dict:
    slot = slot or {}
    values = {key: record.get(key, slot.get(key, default)) for key, default in FIELDS.items()}
    return {"group": group, "pad": pad, "label": PAD_LABELS[pad], "slot": sym,
            "name": slot.get("name") or (f"Sound {sym}" if sym else ""),
            "frames": slot.get("sample.end"), "rate": slot.get("samplerate"), "values": values}
