"""Simulated rides. These do not show that the logger works with real sensors."""

import json
import logging

from openant.easy.exception import AntException

from sensor_probe import ant_pages, ant_probe, rides
from sensor_probe.rides import START_AFTER, STOP_AFTER, RideLogger

METER, STRAP = 1000, 2000
WALL = 1_700_000_000


class Simulation:
    """Send one power and one heart rate message each second."""

    def __init__(self, folder):
        self.logger = RideLogger(folder)
        self.now = self.events = 0

    def send(self, number, kind, data, wall=WALL):
        self.logger.message(self.now, wall + self.now, number, kind, data)

    def run(self, seconds, power, count=True, wall=WALL):
        for _ in range(seconds):
            self.now += 1
            self.events = (self.events + count) % 256
            self.send(METER, ant_pages.POWER,
                      [16, self.events, 255, 90 if power else 0, 0, 0, power & 255, power >> 8], wall)
            self.send(STRAP, ant_pages.HEART_RATE, [4, 0, 0, 0, 0, 0, 0, 120], wall)
            self.logger.tick(self.now)


def summaries(folder):
    return [json.loads(path.read_text()) for path in sorted(folder.glob("*-ride.json"))]


def test_ride_starts_and_stops_by_itself(tmp_path):
    ride = Simulation(tmp_path)
    ride.run(60, 0)
    assert not ride.logger.riding
    ride.run(START_AFTER, 200)
    assert not ride.logger.riding
    ride.run(1, 200)
    assert ride.logger.riding
    ride.send(METER, ant_pages.POWER, [82, 255, 255, 8, 7, 0, 0x80, 0xA2])
    ride.send(METER, ant_pages.POWER, [82, 255, 255, 8, 7, 0, 0xF0, 0x92])
    ride.send(STRAP, ant_pages.HEART_RATE, [7, 80, 255, 0x3F, 0, 0, 0, 120])
    ride.run(589, 200)
    ride.run(STOP_AFTER, 0)
    assert ride.logger.riding
    ride.run(1, 0)
    assert not ride.logger.riding

    (summary,) = summaries(tmp_path)
    assert summary["minutes"] == 10.0
    meter, strap = summary["sensors"]
    assert meter["power"] == {"average": 200, "max": 200}
    assert meter["battery"]["status"] == "new" and meter["volts_range"] == [2.5, 2.94]
    assert strap["heart_rate"]["average"] == 120 and strap["battery"]["percent"] == 80
    assert "200 W" in rides.table(tmp_path) and "80%, status ok" in rides.table(tmp_path)


def test_recording_keeps_the_data_from_before_the_start(tmp_path):
    ride = Simulation(tmp_path)
    ride.run(100, 0)
    ride.run(START_AFTER + 1, 200)
    ride.logger.finish()
    lines = [json.loads(line) for line in next(tmp_path.glob("*.jsonl")).read_text().splitlines()]
    assert lines[0]["time"] == WALL + ride.now - rides.KEEP_BEFORE


def test_short_movement_or_repeated_message_is_not_a_ride(tmp_path):
    ride = Simulation(tmp_path)
    for _ in range(5):
        ride.run(START_AFTER - 2, 100)
        ride.run(20, 0)
    ride.run(60, 100, count=False)
    assert not ride.logger.riding and not list(tmp_path.iterdir())


def test_short_break_stays_in_one_ride(tmp_path):
    ride = Simulation(tmp_path)
    for power in (150, 0, 150):
        ride.run(STOP_AFTER - 10, power)
    ride.run(STOP_AFTER + 1, 0)
    ride.run(60, 150)
    ride.logger.finish()
    assert sorted(item["minutes"] for item in summaries(tmp_path)) == [1.0, 14.5]


def test_clock_correction_during_a_ride(tmp_path):
    ride = Simulation(tmp_path)
    ride.run(60, 150, wall=0)
    ride.run(60, 150)
    ride.logger.finish()
    (summary,) = summaries(tmp_path)
    assert summary["minutes"] == 2.0 and summary["start"].startswith("2023-11")


def test_ride_continues_after_the_stick_fails(monkeypatch, tmp_path, capsys):
    """The first start fails, the second goes silent, and the third works."""
    starts, clock = [], [0.0]

    class Stick:
        def __enter__(self):
            starts.append(len(starts))
            if len(starts) == 1:
                raise AntException("no answer")
            return len(starts)

        def __exit__(self, *_):
            pass

    def open_scan(start, on_data):
        def ride(first, last):
            for second in range(first, last):
                clock[0] = second
                on_data([16, second % 256, 255, 90, 0, 0, 200, 0, 0x80, METER & 255, METER >> 8, 11, 5])
        ride(*((100, 200) if start == 2 else (300, 400)))

    class Queue(rides.queue.Queue):
        def get(self, timeout):
            if self.empty():
                clock[0] += timeout
                if len(starts) == 3:
                    raise KeyboardInterrupt
            return super().get(block=False)

    monkeypatch.setattr(rides.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(rides.time, "sleep", lambda _: None)
    monkeypatch.setattr(rides.signal, "signal", lambda *_: None)
    monkeypatch.setattr(rides.queue, "Queue", Queue)
    monkeypatch.setattr(ant_probe, "open_node", Stick)
    monkeypatch.setattr(ant_probe, "open_scan", open_scan)
    level = logging.getLogger("openant").level
    rides.log(tmp_path)
    logging.getLogger("openant").setLevel(level)
    assert len(starts) == 3 and "ANT+ stick problem: no answer" in capsys.readouterr().out
    (summary,) = summaries(tmp_path)
    assert summary["minutes"] == 5.0
