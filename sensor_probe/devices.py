"""Remember every ANT+ device that the logger sees. No hardware access here."""

import json
from pathlib import Path

from . import ant_pages as pages
from .recording import write_json

LIVE_EVERY = 2    # seconds between two versions of the live file
SAVE_EVERY = 600  # seconds between two versions of the history on the SD card
FILE = "devices.json"
LATEST = ("power", "cadence", "heart_rate")


def read(path):
    """Return the content of a JSON file, or None if there is no good file."""
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


class DeviceList:
    """Write a history file, and a live file for the web page.

    `now` is a clock that never jumps, and `wall` is the time of day. The time of day can be
    wrong until the Pi gets it from the network. So devices of this run keep `now`, and each
    new version of a file calculates the time of day again.
    """

    def __init__(self, folder, live=None):
        self.path = Path(folder) / FILE
        self.live = Path(live) if live else Path(folder) / "live.json"
        self.problem = None
        self._devices = {(item["kind"], item["device"]): item
                         for item in (read(self.path) or {}).get("devices", [])}
        self._first, self._last = {}, {}
        self._next_live = self._next_save = None
        self._changed = False
        self._saved_offset = None

    def message(self, now, number, kind, data):
        key = kind, number
        if key not in self._devices:
            self._devices[key] = {"kind": kind, "type": pages.type_name(kind), "device": number,
                                  "made_by": None, "battery": None, "messages": 0, "pages": []}
            self._first[key] = now
            self._next_save = now  # Save a new device soon.
        device = self._devices[key]
        device["messages"] += 1
        page = pages.page_number(kind, data)
        if page not in device["pages"]:
            device["pages"] = sorted([*device["pages"], page])
        fields = pages.decode(kind, data)
        device["made_by"] = fields.get("manufacturer", device["made_by"])
        device["battery"] = fields.get("battery", device["battery"])
        device["latest"] = {**device.get("latest", {}),
                            **{name: fields[name] for name in LATEST if name in fields}}
        self._last[key] = now
        self._changed = True
        self.problem = None

    def _content(self, now, wall):
        for key, at in self._first.items():
            self._devices[key]["first_seen"] = wall - (now - at)
        for key, at in self._last.items():
            self._devices[key]["last_seen"] = wall - (now - at)
        return [device for _, device in sorted(self._devices.items())]

    def tick(self, now, wall, ride=None):
        """Call this often, also when no data comes in. `ride` is the name of the current ride."""
        if self._next_live is None or now >= self._next_live:
            self._next_live = now + LIVE_EVERY
            self._write(self.live, {"ride": ride, "problem": self.problem,
                                    "devices": self._content(now, wall)})
        self._check_clock(now, wall)
        if self._changed and (self._next_save is None or now >= self._next_save):
            self._save(now, wall)

    def _check_clock(self, now, wall):
        """Save again if the time of day was corrected after the last save."""
        if self._saved_offset is not None and abs(wall - now - self._saved_offset) > 60:
            self._changed = True
            self._next_save = now

    def _save(self, now, wall):
        self._saved_offset = wall - now
        self._next_save = now + SAVE_EVERY
        self._changed = False
        self._write(self.path, {"devices": self._content(now, wall)})

    def close(self, now, wall):
        self._check_clock(now, wall)
        if self._changed:
            self._save(now, wall)
        self.live.unlink(missing_ok=True)

    @staticmethod
    def _write(path, value):
        try:
            write_json(path, value)
        except OSError as error:
            print(f"Cannot write {path}: {error}")  # The rides are more important. Continue.
