"""Record rides. A ride starts and stops by itself, from the power meter data."""

import json
import logging
import queue
import signal
import time
from collections import deque
from pathlib import Path

from . import ant_pages as pages
from .devices import DeviceList
from .recording import Recording, battery_text

START_AFTER = 10    # seconds of pedalling before a ride starts
PEDAL_GAP = 5       # a longer pause than this restarts that count
STOP_AFTER = 300    # seconds without pedalling before a ride ends
KEEP_BEFORE = 30    # seconds of data to keep from before the start
SILENT_RIDING = 30  # seconds without any data before the stick is restarted
SILENT_IDLE = 120
RETRY_WAIT = 10


class RideLogger:
    """Decide when a ride starts and ends, and write it. No hardware access here.

    `now` is a clock that never jumps. `wall` is the time of day, which can jump
    when the Pi gets the correct time from the network.
    """

    def __init__(self, folder):
        self.folder = folder
        self.recording = None
        self._recent = deque()
        self._events = {}
        self._pedal_start = self._last_pedal = None

    @property
    def riding(self):
        return self.recording is not None

    def message(self, now, wall, number, kind, data):
        item = (now, wall, number, kind, bytes(data[:8]))
        if self._is_pedalling(number, kind, data):
            if self._last_pedal is None or now - self._last_pedal > PEDAL_GAP:
                self._pedal_start = now
            self._last_pedal = now
        if self.riding:
            self._write(item)
            return
        self._recent.append(item)
        while now - self._recent[0][0] > KEEP_BEFORE:
            self._recent.popleft()
        if self._last_pedal == now and now - self._pedal_start >= START_AFTER:
            self._start()

    def tick(self, now):
        """Call this often, also when no data comes in."""
        if self.riding and now - self._last_pedal > STOP_AFTER:
            self.finish()

    def _is_pedalling(self, number, kind, data):
        if kind != pages.POWER or data[0] != 16:
            return False
        # A sensor can repeat its last message after the cranks stop.
        # The event count in byte 1 goes up only when there is a new measurement.
        previous, self._events[number] = self._events.get(number), data[1]
        fields = pages.decode(kind, data)
        return previous not in (None, data[1]) and bool(fields["power"] or fields["cadence"])

    def _start(self):
        self.recording = Recording(self.folder, "ride")
        self._ride_start = self._pedal_start
        self._sensors = {}
        print(f"Ride started: {self.recording.path}")
        for item in self._recent:
            self._write(item)
        self._recent.clear()

    def _write(self, item):
        now, wall, number, kind, data = item
        self.recording.add(time=wall, device=number, type=kind, data=data.hex())
        self._offset = wall - now
        sensor = self._sensors.setdefault((kind, number), {"totals": {}})
        for key, value in pages.decode(kind, data).items():
            if key in ("power", "cadence", "heart_rate"):
                # Averages are for the ride only, not for the time around it.
                if value is not None and now >= self._ride_start:
                    sensor["totals"].setdefault(key, []).append((now, value))
            elif value is not None:
                sensor[key] = value
                if key == "battery" and value.get("volts") is not None:
                    low, high = sensor.get("volts_range", (value["volts"],) * 2)
                    sensor["volts_range"] = min(low, value["volts"]), max(high, value["volts"])

    def finish(self):
        """End the ride, if there is one, and write its summary."""
        if not self.riding:
            return
        sensors = []
        for (kind, number), sensor in sorted(self._sensors.items()):
            out = {"type": pages.type_name(kind), "device": number,
                   "made_by": sensor.get("manufacturer"), "battery": sensor.get("battery"),
                   "volts_range": sensor.get("volts_range")}
            for key, pairs in sensor["totals"].items():
                values = [value for now, value in pairs if now <= self._last_pedal]
                if values:
                    out[key] = {"average": round(sum(values) / len(values)), "max": max(values)}
            sensors.append(out)
        # Use the newest clock offset: the Pi can start with a wrong time of day.
        start = time.localtime(self._ride_start + self._offset)
        path = self.recording.path.with_suffix(".json")
        path.write_text(json.dumps({
            "start": time.strftime("%Y-%m-%d %H:%M:%S", start),
            "minutes": round((self._last_pedal - self._ride_start) / 60, 1),
            "sensors": sensors}, indent=2) + "\n")
        self.recording.close()
        self.recording = None
        self._pedal_start = self._last_pedal = None
        print(f"Ride saved: {path}")


def _listen(node, logger, devices):
    """Pass data to the logger until the stick goes silent."""
    from .ant_probe import open_scan
    messages = queue.Queue()

    def on_data(data):
        if len(data) >= 13:
            messages.put((time.monotonic(), time.time(), data[9] | data[10] << 8,
                          data[11] & 0x7F, data))  # The top bit only says "pairing".

    open_scan(node, on_data)
    last = time.monotonic()

    def tick(now):
        logger.tick(now)
        devices.tick(now, time.time(), logger.recording.path.stem if logger.riding else None)

    while True:
        try:
            item = messages.get(timeout=1)
        except queue.Empty:
            now = time.monotonic()
            tick(now)
            if now - last > (SILENT_RIDING if logger.riding else SILENT_IDLE):
                return
        else:
            last = item[0]
            logger.message(*item)
            now, _, number, kind, data = item
            devices.message(now, number, kind, data)
            tick(last)


def log(folder, live=None):
    """Record rides until the program is stopped. `live` is the file for the web page."""
    from openant.base.driver import DriverNotFound
    from openant.easy.exception import AntException
    from usb.core import USBError

    from .ant_probe import open_node

    def stop(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    # Without this, openant writes a line for each failed read when the stick is unplugged.
    logging.getLogger("openant").setLevel(logging.ERROR)
    logger = RideLogger(folder)
    devices = DeviceList(folder, live)
    print("Waiting for a ride. Start to pedal.")
    try:
        while True:
            try:
                with open_node() as node:
                    _listen(node, logger, devices)
            except (AntException, DriverNotFound, USBError) as error:
                devices.problem = f"ANT+ stick problem: {str(error) or type(error).__name__}."
                print(f"{devices.problem} Trying again in {RETRY_WAIT} s.")
                logger.tick(time.monotonic())
                devices.tick(time.monotonic(), time.time(),
                             logger.recording.path.stem if logger.riding else None)
                time.sleep(RETRY_WAIT)
    except KeyboardInterrupt:
        print("Stopped.")
    finally:
        logger.finish()
        devices.close(time.monotonic(), time.time())


def table(folder):
    """Return a Markdown table with one row for each ride."""
    rows = ["| Start | Minutes | Sensor | Power | Heart rate | Battery |", "|---|---|---|---|---|---|"]
    for path in sorted(Path(folder).glob("*-ride.json")):
        ride = json.loads(path.read_text())
        for sensor in ride["sensors"]:
            def average(key, unit):
                return f"{sensor[key]['average']} {unit}" if key in sensor else "-"
            rows.append(f"| {ride['start']} | {ride['minutes']} | {sensor['made_by'] or '?'} "
                        f"({sensor['type']}) | {average('power', 'W')} | "
                        f"{average('heart_rate', 'bpm')} | {battery_text(sensor['battery'])} |")
    return "\n".join(rows) if len(rows) > 2 else f"No rides in {folder}."
