"""Compare two power meters in one recorded ride. No hardware access here.

A plain average of the received messages is not fair: meters send at different
moments, go to sleep, and lose messages. So this uses the running total that
each meter sends, works out the power in each second, and compares only the
seconds in which both meters sent data.
"""

import json
from pathlib import Path

from . import ant_pages as pages

MAX_GAP = 5      # seconds; a longer gap counts as missing data
MAX_LAG = 10     # seconds that one meter can be behind the other
BLOCK = 300      # seconds in one row of the drift table
STEADY = 30      # seconds in one block of the power table
STEADY_CHANGE = 0.15  # leave out blocks in which the power changes more than this
RANGES = ((0, 125), (125, 175), (175, 225), (225, 275), (275, 10_000))


def load(path):
    """Return {device number: {"name", "messages": [(time, events, total)]}} for power meters."""
    meters = {}
    for line in Path(path).open():
        try:
            item = json.loads(line)
        except ValueError:
            continue  # The last line can be cut off if the power failed.
        if item["type"] != pages.POWER:
            continue
        data = bytes.fromhex(item["data"])
        meter = meters.setdefault(item["device"], {"name": "unknown meter", "messages": []})
        meter["name"] = pages.decode(pages.POWER, data).get("manufacturer", meter["name"])
        if data[0] == 16:
            meter["messages"].append((item["time"], data[1], int.from_bytes(data[4:6], "little")))
    return {number: meter for number, meter in meters.items() if meter["messages"]}


def _spans(messages):
    """Yield (start, end, watts). Watts is None if data is missing."""
    start, events, total = messages[0]
    previous, lost = start, False
    for now, new_events, new_total in messages[1:]:
        lost = lost or not 0 <= now - previous <= MAX_GAP
        previous = now
        if new_events == events:
            continue
        if lost:
            watts = None
        elif now - start > MAX_GAP:
            watts = 0  # The meter kept sending, but measured nothing new: the cranks stood still.
        else:
            watts = (new_total - total) % 65536 / ((new_events - events) % 256)
        yield start, now, watts
        start, events, total, lost = now, new_events, new_total, False
    if previous > start:
        yield start, previous, 0 if previous - start > MAX_GAP and not lost else None


def per_second(messages):
    """Return {second: average watts}, without the seconds that have too little data."""
    energy, covered = {}, {}
    for start, end, watts in _spans(messages):
        if watts is None:
            continue
        second = int(start)
        while second < end:
            part = min(end, second + 1) - max(start, second)
            energy[second] = energy.get(second, 0) + watts * part
            covered[second] = covered.get(second, 0) + part
            second += 1
    return {second: energy[second] / covered[second] for second in energy if covered[second] >= 0.5}


def _pairs(first, second, lag):
    return [(at, first[at], second[at + lag]) for at in sorted(first) if at + lag in second]


def _correlation(pairs):
    count = len(pairs)
    if count < 60:
        return -1
    mean_a = sum(a for _, a, _ in pairs) / count
    mean_b = sum(b for _, _, b in pairs) / count
    var_a = sum((a - mean_a) ** 2 for _, a, _ in pairs)
    var_b = sum((b - mean_b) ** 2 for _, _, b in pairs)
    both = sum((a - mean_a) * (b - mean_b) for _, a, b in pairs)
    return both / (var_a * var_b) ** 0.5 if var_a and var_b else -1


def best_lag(first, second):
    """Return how many seconds the second meter is behind the first, and how well they agree."""
    score, lag = max(((_correlation(_pairs(first, second, lag)), -abs(lag), lag)
                      for lag in range(-MAX_LAG, MAX_LAG + 1)))[::2]
    return (lag, score) if score > 0 else (0, score)


def _row(label, pairs):
    if not pairs:
        return f"| {label} | 0 | - | - | - |"
    a = sum(a for _, a, _ in pairs) / len(pairs)
    b = sum(b for _, _, b in pairs) / len(pairs)
    percent = f" ({100 * (a - b) / b:+.1f}%)" if b else ""
    return f"| {label} | {len(pairs)} | {a:.1f} W | {b:.1f} W | {a - b:+.1f} W{percent} |"


def steady_blocks(pairs):
    """Return the average of each 30-second block with an even effort.

    Sorting single seconds by power gives false differences. If one meter is more
    restless, its high seconds land in the high range and its low seconds in the low range.
    """
    blocks = {}
    for pair in pairs:
        blocks.setdefault(pair[0] // STEADY, []).append(pair)
    out = []
    for block in blocks.values():
        if len(block) < STEADY:
            continue
        parts = [sum(a + b for _, a, b in block[at:at + 10]) for at in range(0, STEADY, 10)]
        if max(parts) - min(parts) <= STEADY_CHANGE * max(parts):
            out.append((block[0][0], sum(a for _, a, _ in block) / STEADY,
                        sum(b for _, _, b in block) / STEADY))
    return out


def compare(path):
    """Return a Markdown text that compares the two power meters in a ride."""
    meters = load(path)
    if len(meters) != 2:
        return f"{path} has {len(meters)} power meters. The comparison needs two."
    # Put the crank meter first, so that the difference is always "crank minus trainer".
    ordered = sorted(meters.values(), key=lambda meter: ("power2max" not in meter["name"], meter["name"]))
    (name_a, a), (name_b, b) = [(meter["name"], per_second(meter["messages"])) for meter in ordered]
    moving = [at for series in (a, b) for at, watts in series.items() if watts > 0]
    if not moving:
        return f"{path} has no power data."
    first, last = min(moving), max(moving)
    a, b = [{at: w for at, w in series.items() if first <= at <= last} for series in (a, b)]
    lag, score = best_lag(a, b)
    pairs = _pairs(a, b, lag)
    both = [pair for pair in pairs if pair[1] > 0 and pair[2] > 0]
    steady = steady_blocks(both)
    length = last - first + 1

    out = [f"Ride: {Path(path).name}, {length / 60:.1f} minutes", ""]
    for name, series in ((name_a, a), (name_b, b)):
        zeros = sum(1 for watts in series.values() if watts == 0)
        out.append(f"{name}: no data in {length - len(series)} s, zero power in {zeros} s")
    out += [f"{name_b} is {lag} s behind {name_a} (agreement {score:.3f}; 1 is perfect). This is corrected below.", ""]
    head = f"| Seconds | {name_a} | {name_b} | Difference |"
    line = "|---|---|---|---|---|"
    out += ["| Part of the ride " + head, line,
            _row("All, with zeros", pairs), _row("Both above zero", both), ""]
    out += ["Drift, both above zero:", "", "| Minutes " + head, line]
    for start in range(first, last + 1, BLOCK):
        block = [pair for pair in both if start <= pair[0] < start + BLOCK]
        out.append(_row(f"{(start - first) // 60} to {(start - first + BLOCK) // 60}", block))
    out += ["", f"By power, {STEADY}-second blocks with an even effort:", "",
            "| Watts " + head.replace("Seconds", "Blocks"), line]
    for low, high in RANGES:
        part = [pair for pair in steady if low <= (pair[1] + pair[2]) / 2 < high]
        out.append(_row(f"{low} to {high}" if high < 10_000 else f"above {low}", part))
    return "\n".join(out)


def newest(folder):
    rides = sorted(Path(folder).glob("*-ride.jsonl"))
    return rides[-1] if rides else None
