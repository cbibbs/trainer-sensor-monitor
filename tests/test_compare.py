"""Compare two simulated power meters with a known difference."""

import json
import math
import random

from sensor_probe import compare


def watts_at(second):
    return 0 if second < 0 else 180 + 60 * math.sin(second / 9) + 30 * math.sin(second / 41)


def write_ride(path, seconds=900, factor=0.95, lag=2, lost=(), stopped=(), asleep=()):
    """The crank meter (1000) shows `factor` times the trainer (2000), which is `lag` s behind."""
    events, totals, lines = {1000: 250, 2000: 7}, {1000: 65000, 2000: 100}, []
    for quarter in range(seconds * 4):
        now = quarter / 4
        for number, maker in ((1000, 29), (2000, 9)):
            crank = number == 1000
            if crank and int(now) in asleep:
                continue
            still = int(now) in stopped
            if not (crank and still) and quarter % 2 == 0:  # The crank meter repeats itself at rest.
                power = 0 if still else round(watts_at(now) * factor if crank else watts_at(now - lag))
                events[number] = (events[number] + 1) % 256
                totals[number] = (totals[number] + power) % 65536
            data = [16, events[number], 255, 90, *totals[number].to_bytes(2, "little"), 0, 0]
            if quarter % 120 == 0:
                data = [80, 255, 255, 1, maker, 0, 1, 0]
            if int(now) in lost and quarter % 8:
                continue
            lines.append({"time": 1_700_000_000 + now, "device": number, "type": 11,
                          "data": bytes(data).hex()})
    path.write_text("\n".join(json.dumps(line) for line in lines) + '\n{"time": 17')
    return path


def series(path):
    meters = compare.load(path)
    return [compare.per_second(meters[number]["messages"]) for number in (1000, 2000)]


def ratio(path):
    first, second = series(path)
    lag, _ = compare.best_lag(first, second)
    pairs = [p for p in compare._pairs(first, second, lag) if p[1] > 0 and p[2] > 0]
    return lag, sum(p[1] for p in pairs) / sum(p[2] for p in pairs)


def test_finds_the_known_difference_and_lag(tmp_path):
    lag, value = ratio(write_ride(tmp_path / "x-ride.jsonl"))
    assert lag == 2 and abs(value - 0.95) < 0.003


def test_lost_messages_do_not_change_the_result(tmp_path):
    lag, value = ratio(write_ride(tmp_path / "x-ride.jsonl", lost=range(100, 400)))
    assert lag == 2 and abs(value - 0.95) < 0.003


def test_standing_still_is_zero_but_sleep_is_missing(tmp_path):
    first, second = series(write_ride(tmp_path / "x-ride.jsonl", stopped=range(300, 400),
                                      asleep=range(350, 390)))
    start = 1_700_000_000
    assert first.get(start + 370) is None and second[start + 370] == 0
    first, _ = series(write_ride(tmp_path / "y-ride.jsonl", stopped=range(300, 400)))
    assert first[start + 350] == 0


def test_text(tmp_path):
    write_ride(tmp_path / "20260101-000000-ride.jsonl")
    text = compare.compare(compare.newest(tmp_path))
    assert "Saris is 2 s behind Saxonar (power2max)" in text
    assert "(-5.0%)" in text and "| 10 to 15 |" in text


def test_needs_two_meters(tmp_path):
    (tmp_path / "x-ride.jsonl").write_text("")
    assert "needs two" in compare.compare(tmp_path / "x-ride.jsonl")


def test_a_restless_meter_does_not_change_the_power_table():
    """Efforts at 80 W and 200 W, with a crank meter that is 3% low and much more restless."""
    noise = random.Random(1)
    pairs = [(second, watts * 0.97 + noise.gauss(0, 20), watts + noise.gauss(0, 3))
             for second in range(1800) for watts in [200 if second // 300 % 2 else 80]]

    def percent(rows, low, high):
        rows = [row for row in rows if low <= (row[1] + row[2]) / 2 < high]
        return 100 * (sum(row[1] for row in rows) / sum(row[2] for row in rows) - 1)

    assert percent(pairs, 150, 200) < -6 and percent(pairs, 200, 250) > 0  # the false result
    steady = compare.steady_blocks(pairs)
    assert abs(percent(steady, 150, 250) + 3) < 1 and abs(percent(steady, 0, 150) + 3) < 2.5
