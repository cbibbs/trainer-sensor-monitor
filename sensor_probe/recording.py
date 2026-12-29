"""Write recordings to disk and compare them."""

import json
import time
from pathlib import Path


class Recording:
    """One JSON-lines file of raw messages, plus an optional summary file."""

    def __init__(self, folder, name):
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        # The clock of the Pi can go back after a restart. Never overwrite a recording.
        stamp, extra = time.strftime("%Y%m%d-%H%M%S"), 1
        self.path = folder / f"{stamp}-{name}.jsonl"
        while self.path.exists():
            extra += 1
            self.path = folder / f"{stamp}-{extra}-{name}.jsonl"
        self._file = self.path.open("x")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        self._file.close()

    def add(self, **fields):
        self._file.write(json.dumps({"time": time.time(), **fields}) + "\n")

    def summary(self, **fields):
        path = self.path.with_suffix(".summary.json")
        path.write_text(json.dumps(fields, indent=2) + "\n")
        print(f"\nSaved {self.path} and {path.name}")


def write_json(path, value):
    """Replace a file in one step, so that a reader never sees half of it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value) + "\n")
    temporary.replace(path)


def battery_text(battery):
    if not battery:
        return "nothing received"
    parts = []
    if battery.get("percent") is not None:
        parts.append(f"{battery['percent']}%")
    if battery.get("volts") is not None:
        parts.append(f"{battery['volts']} V")
    if battery.get("status"):
        parts.append(f"status {battery['status']}")
    if battery.get("operating_hours") is not None:
        parts.append(f"{battery['operating_hours']} h used")
    return ", ".join(parts) or "nothing received"


def report(folder):
    """Return a Markdown table with one row for each summary."""
    rows = ["| Device | Protocol | Battery | Other data |", "|---|---|---|---|"]
    for path in sorted(Path(folder).glob("*.summary.json")):
        item = json.loads(path.read_text())
        rows.append(f"| {item['device']} | {item['protocol']} | "
                    f"{battery_text(item.get('battery'))} | {', '.join(item['seen']) or '-'} |")
    if len(rows) == 2:
        return f"No results in {folder}. Run ant-read or ble-read first."
    return "\n".join(rows)
