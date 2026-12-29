"use strict";
// All the work happens here, in the browser. The Pi is slow, so it only sends files.

const NOW = 10;       // a device that sent data in this many seconds is here now
const LIVE_AGE = 60;  // an older live file means that the logger does not run
const REFRESH = 5;    // seconds between two updates of the devices page
const PATIENCE = 60000;  // milliseconds without an answer from the Pi
const STEP = 10;      // seconds in one point of a chart
const MAX_GAP = 600;  // a longer gap in a recording is a correction of the clock, not time that passed
const MAX_LINES = 8;  // lines in one chart; the table has all devices
const HEART_RATE = 120, POWER = 11;  // ANT+ device types, as in ant_pages.py
const TRAINER = 17;
const CRANK = "power2max";  // the crank meter comes first, as in ride-compare
const POWER_GAP = 5;      // seconds; a longer gap counts as missing data, as in compare.py
const SMOOTHING = [1, 5, 10, 30];
const DRIFT = 60;         // seconds in one average of the difference chart
const LOW_POWER = 60;     // below this, a difference in percent says little
const CHAIN_LOSS = [-4, -2];  // percent; DC Rainmaker's figure for a trainer against a crank meter
const EFFORTS = [1, 2, 3, 5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300, 480, 600, 900, 1200, 1800, 2700, 3600];  // seconds
const CHARTS = [["power", "Power", "W"], ["heart_rate", "Heart rate", "bpm"], ["cadence", "Cadence", "rpm"]];
const main = document.querySelector("main");

// --- Data -------------------------------------------------------------------

async function get(path, signal = AbortSignal.timeout(PATIENCE)) {
  const answer = await fetch(path, { signal });
  if (answer.status === 404) return null;
  if (!answer.ok) throw new Error(`The Pi answered ${answer.status}`);
  return answer;
}

function parse(text) {
  try { return JSON.parse(text); } catch { return null; }
}

// Return the live data, or the saved list if the logger does not run.
async function deviceData() {
  const live = await get("/live.json");
  if (live) {
    // Use the clock of the Pi for both times. The clock of this computer can differ.
    const now = Date.parse(live.headers.get("Date")) / 1000;
    const changed = Date.parse(live.headers.get("Last-Modified")) / 1000;
    const data = parse(await live.text());
    if (data && Math.abs(now - changed) <= LIVE_AGE) return { ...data, now, running: true };
  }
  const saved = await get("/devices.json");
  const now = saved ? Date.parse(saved.headers.get("Date")) / 1000 : 0;
  return { devices: [], ...(saved && parse(await saved.text())), now, running: false };
}

async function rideList() {
  const rides = await (await get("/rides.json")).json();
  return rides.map((ride) => ({ name: ride.name, summary: ride.summary && parse(ride.summary) }));
}

// Return the text of a file, and tell how much of it came in.
async function getWithProgress(path, report) {
  // A large file can be slow. Stop only if nothing comes in for some time.
  const stop = new AbortController();
  let timer = setTimeout(() => stop.abort(), PATIENCE);
  const answer = await get(path, stop.signal);
  if (!answer) return null;
  const size = +(answer.headers.get("X-Full-Size") || answer.headers.get("Content-Length"));
  const reader = answer.body.getReader(), decoder = new TextDecoder();
  let text = "", received = 0;
  for (;;) {
    const { done, value } = await reader.read();
    clearTimeout(timer);
    if (done) return text + decoder.decode();
    timer = setTimeout(() => stop.abort(), PATIENCE);
    received += value.length;
    text += decoder.decode(value, { stream: true });
    report(received, size);
  }
}

// Turn the raw messages of a ride into one average for each step and device.
function readRide(text) {
  const devices = new Map();
  let now = 0, previous = null, length = 0;
  for (const line of text.split("\n")) {
    const item = parse(line);  // The last line can be cut off.
    if (!item) continue;
    const passed = previous === null ? 0 : item.time - previous;
    previous = item.time;
    if (passed >= 0 && passed <= MAX_GAP) now += passed;
    const at = Math.floor(now / STEP);
    length = at + 1;
    const id = `${item.type}/${item.device}`;
    if (!devices.has(id)) {
      devices.set(id, { kind: item.type, device: item.device, messages: 0, sums: {}, totals: [], rpm: [] });
    }
    const device = devices.get(id);
    device.messages += 1;
    const data = item.data.match(/../g).map((byte) => parseInt(byte, 16));
    const add = (key, value) => {
      const sums = device.sums[key] ??= [];
      const sum = sums[at] ??= [0, 0];
      sum[0] += value;
      sum[1] += 1;
    };
    if (item.type === HEART_RATE && data[7]) add("heart_rate", data[7]);
    if (item.type === POWER && data[0] === 16) {
      add("power", data[6] + 256 * data[7]);
      device.totals.push([now, data[1], data[4] + 256 * data[5]]);
      if (data[3] !== 255) {
        add("cadence", data[3]);
        device.rpm[Math.floor(now)] = data[3];
      }
    }
  }
  for (const device of devices.values()) {
    for (const [key, sums] of Object.entries(device.sums)) {
      device[key] = Array.from({ length }, (_, at) => sums[at] ? Math.round(sums[at][0] / sums[at][1]) : null);
    }
  }
  for (const device of devices.values()) {
    if (!device.totals.length) continue;
    device.watts = perSecond(device.totals, Math.ceil(now) + 1);
    // A value holds until the next one, but not longer than a normal gap.
    let value = null, at = 0;
    device.rpm = Array.from({ length: device.watts.length }, (_, second) => {
      if (device.rpm[second] !== undefined) [value, at] = [device.rpm[second], second];
      return second - at > POWER_GAP ? null : value;
    });
  }
  return [...devices.values()].sort((a, b) => a.kind - b.kind || a.device - b.device);
}

// Work out the power in each second from the running total of the meter, as compare.py does.
// An average of the messages is not fair, because meters repeat and lose messages.
function perSecond(messages, length) {
  const energy = new Float64Array(length), covered = new Float64Array(length);
  const add = (start, end, watts) => {
    for (let second = Math.floor(start); second < end; second += 1) {
      const part = Math.min(end, second + 1) - Math.max(start, second);
      energy[second] += watts * part;
      covered[second] += part;
    }
  };
  let [start, events, total] = messages[0], previous = start, lost = false;
  for (const [now, newEvents, newTotal] of messages.slice(1)) {
    if (now - previous > POWER_GAP) lost = true;
    previous = now;
    if (newEvents === events) continue;
    // A meter that sends, but measures nothing new, has cranks that stand still.
    if (!lost) add(start, now, now - start > POWER_GAP ? 0 : ((newTotal - total + 65536) % 65536) / ((newEvents - events + 256) % 256));
    [start, events, total, lost] = [now, newEvents, newTotal, false];
  }
  if (!lost && previous - start > POWER_GAP) add(start, previous, 0);
  return Array.from({ length }, (_, at) => covered[at] >= 0.5 ? energy[at] / covered[at] : null);
}

function mean(values) {
  let sum = 0, count = 0;
  for (const value of values) if (value !== null) { sum += value; count += 1; }
  return count ? sum / count : null;
}

// Average each second with the seconds around it. A second without data stays empty.
function smoothed(values, size) {
  const before = Math.floor(size / 2), sums = [0], counts = [0];
  values.forEach((value, at) => {
    sums.push(sums[at] + (value ?? 0));
    counts.push(counts[at] + (value === null ? 0 : 1));
  });
  return values.map((value, at) => {
    if (value === null) return null;
    const from = Math.max(0, at - before), to = Math.min(values.length, at - before + size);
    return (sums[to] - sums[from]) / (counts[to] - counts[from]);
  });
}

// Return the highest average for each length of time, or null if the ride is too short.
function bestEfforts(values) {
  const sums = [0], counts = [0];
  values.forEach((value, at) => {
    sums.push(sums[at] + (value ?? 0));
    counts.push(counts[at] + (value === null ? 0 : 1));
  });
  return EFFORTS.map((size) => {
    let best = null;
    for (let end = size; end <= values.length; end += 1) {
      const count = counts[end] - counts[end - size];
      if (count < 0.95 * size) continue;  // Too much data is missing here.
      best = Math.max(best ?? 0, (sums[end] - sums[end - size]) / count);
    }
    return best;
  });
}

// Find the sprints and the steady blocks. `watts` has one value for each second.
function findParts(watts) {
  const moving = watts.map((value, at) => [value, at]).filter(([value]) => value > 0);
  if (!moving.length) return [];
  const first = moving[0][1], last = moving.at(-1)[1];
  const parts = [{ name: "Whole ride", range: [first, last] }];
  if (last - first > 1200) parts.push({ name: "First 10 min", range: [first, first + 600] });

  const steady = [];
  let block = null;
  const close = () => {
    if (block && block.range[1] - block.range[0] >= 240) steady.push(block);
    block = null;
  };
  for (let at = first; at + 30 <= last + 1; at += 30) {
    const values = watts.slice(at, at + 30), power = mean(values);
    const good = power > LOW_POWER && values.filter((value) => value !== null).length >= 25;
    if (!good || (block && Math.abs(power - mean(block.powers)) > 0.08 * power)) close();
    if (!good) continue;
    block ??= { range: [at, at], powers: [] };
    block.powers.push(power);
    block.range[1] = at + 30;
  }
  close();
  steady.sort((a, b) => (b.range[1] - b.range[0]) - (a.range[1] - a.range[0])).slice(0, 4)
    .sort((a, b) => a.range[0] - b.range[0])
    .forEach((item, i) => parts.push({ name: `Steady ${i + 1} (${Math.round((item.range[1] - item.range[0]) / 60)} min)`, range: item.range }));

  const sorted = moving.map(([value]) => value).sort((a, b) => a - b);
  const limit = Math.max(250, 1.75 * sorted[Math.floor(sorted.length / 2)]);
  const short = smoothed(watts, 5), sprints = [];
  let run = null;
  short.forEach((value, at) => {
    if (value === null || value < limit) return;
    if (run && at - run.end <= 5) run.end = at;
    else sprints.push(run = { start: at, end: at, peak: 0 });
    run.peak = Math.max(run.peak, value);
  });
  sprints.filter(({ start, end }) => end - start >= 4 && end - start <= 60)
    .sort((a, b) => b.peak - a.peak).slice(0, 6).sort((a, b) => a.start - b.start)
    .forEach(({ start, end }, i) => parts.push({ name: `Sprint ${i + 1}`,
      range: [Math.max(first, start - 15), Math.min(last, end + 15)] }));
  return parts;
}

// --- Text -------------------------------------------------------------------

function batteryText(battery) {
  if (!battery) return "nothing received";
  const parts = [];
  if (battery.percent != null) parts.push(`${battery.percent}%`);
  if (battery.volts != null) parts.push(`${battery.volts} V`);
  if (battery.status) parts.push(`status ${battery.status}`);
  if (battery.operating_hours != null) parts.push(`${battery.operating_hours} h used`);
  return parts.join(", ") || "nothing received";
}

function nameOf(device) {
  return `${device.made_by || "Unknown maker"} ${device.type}`;
}

function ago(seconds) {
  if (seconds < 90) return `${Math.max(0, Math.round(seconds))} s ago`;
  if (seconds < 5400) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 129600) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86400)} days ago`;
}

function clock(seconds) {
  return `${Math.floor(seconds / 60)}:${String(Math.round(seconds % 60)).padStart(2, "0")}`;
}

function duration(seconds) {
  if (seconds < 60) return `${seconds} s`;
  return seconds % 60 ? `${Math.floor(seconds / 60)} min ${seconds % 60} s` : `${seconds / 60} min`;
}

function signed(value, digits = 1) {
  return `${value > 0 ? "+" : ""}${value.toFixed(digits)}`;
}

function date(seconds) {
  return new Date(seconds * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });
}

// --- Elements ---------------------------------------------------------------

function html(parent, name, className, text) {
  const node = document.createElement(name);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  parent.append(node);
  return node;
}

// A cell is text, or a list of [text, small text] lines, or an element.
function table(parent, head, rows) {
  const node = html(html(parent, "div", "scroll"), "table");
  const top = html(html(node, "thead"), "tr");
  for (const name of head) html(top, "th", "", name);
  const body = html(node, "tbody");
  for (const row of rows) {
    const line = html(body, "tr");
    for (const cell of row) {
      const td = html(line, "td");
      if (Array.isArray(cell)) {
        if (!cell.length) td.textContent = "-";
        for (const [text, small] of cell) {
          const part = html(td, "div", "", text);
          if (small) html(part, "small", "", ` ${small}`);
        }
      } else td.append(cell);
    }
  }
}

// --- Charts -----------------------------------------------------------------

function svg(parent, name, attributes, text) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  parent.append(node);
  return node;
}

function key(parent, index) {
  html(parent, "i", "key").style.background = `var(--s${index + 1})`;
}

function roundStep(size, options) {
  const power = 10 ** Math.floor(Math.log10(size));
  return options.map((n) => n * power).find((n) => n >= size);
}

// Draw box.chart: { label, unit, step, lines: [{ name, color, values }] }, and if wanted
// { range (in seconds), height, percent, zone, onZoom }. With { lengths }, each value belongs to a
// length of time, on an axis that gives short lengths more space.
function draw(box) {
  const { label, unit, step, lines, range, zone, onZoom, percent = false, height = 220, lengths } = box.chart;
  box.replaceChildren();
  const count = lines[0].values.length;
  const [first, last] = lengths ? [0, Math.log(lengths.at(-1))] : range ?? [0, Math.max(1, count - 1) * step];
  const from = lengths ? 0 : Math.max(0, Math.floor(first / step));
  const to = lengths ? count - 1 : Math.min(count - 1, Math.ceil(last / step));
  const placeOf = (at) => lengths ? Math.log(lengths[at]) : at * step;
  const nameOfPlace = (at) => lengths ? duration(lengths[at]) : clock(at * step);
  const width = box.clientWidth;
  if (!width) return;  // The page is not on the screen.
  const left = 44, right = width - 12, top = 10, bottom = height - 26;

  const all = lines.flatMap((line) => line.values.slice(from, to + 1)).filter((value) => value !== null);
  if (!all.length) {
    html(box, "p", "seen", "No data in this part.");
    return;
  }
  let low = Math.min(...minmax(all)), high = Math.max(...minmax(all));
  if (percent) [low, high] = [Math.max(-20, Math.min(low, zone ? zone[0] : 0, 0)) - 1, Math.min(20, Math.max(high, 0)) + 1];
  // Heart rate never comes near zero, so its axis starts at the data.
  else low = unit === "bpm" ? Math.max(0, low - 5) : 0;
  const tick = roundStep((high - low || 1) / 4, [1, 2, 5, 10]);
  const base = Math.floor(low / tick) * tick;
  const limit = Math.max(base + tick, Math.ceil(high / tick) * tick);
  const x = (seconds) => left + (seconds - first) / (last - first) * (right - left);
  const y = (value) => bottom - (Math.min(limit, Math.max(base, value)) - base) / (limit - base) * (bottom - top);
  const say = (value) => percent ? signed(value) : Math.round(value);

  const root = svg(box, "svg", { viewBox: `0 0 ${width} ${height}`, height, role: "img", tabindex: 0,
    "aria-label": `${label} during the ride. The table for each minute has numbers.` });
  if (onZoom) root.classList.add("zoom");
  if (zone) svg(root, "rect", { x: left, width: right - left, y: y(zone[1]), height: y(zone[0]) - y(zone[1]), class: "zone" });
  for (let i = 0; i <= Math.round((limit - base) / tick); i += 1) {
    const value = base + i * tick;
    svg(root, "line", { x1: left, x2: right, y1: y(value), y2: y(value), class: value === (percent ? 0 : base) ? "axis" : "grid" });
    svg(root, "text", { x: left - 8, y: y(value) + 4, "text-anchor": "end" }, percent ? signed(value, 0) : value);
  }
  if (lengths) {
    for (const size of [1, 5, 20, 60, 300, 1200, 3600]) {
      if (size > lengths.at(-1) || (size === 300 && width < 420)) continue;
      const place = x(Math.log(size));
      svg(root, "text", { x: place, y: bottom + 18, "text-anchor": place > right - 24 ? "end" : "middle" }, duration(size));
    }
  }
  const every = lengths ? Infinity : [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]
    .find((seconds) => (last - first) / seconds <= (right - left) / 70) || 7200;
  for (let at = Math.ceil(first / every) * every; !lengths && at <= last; at += every) {
    svg(root, "text", { x: x(at), y: bottom + 18, "text-anchor": x(at) > right - 16 ? "end" : "middle" }, clock(at));
  }

  lines.forEach((line) => {
    let path = "", pen = false;
    for (let at = from; at <= to; at += 1) {
      const value = line.values[at];
      if (value === null) { pen = false; continue; }
      const place = Math.min(right, Math.max(left, x(placeOf(at))));
      // The extra "h0" makes a single point between two gaps visible.
      path += `${pen ? "L" : "M"}${place.toFixed(1)} ${y(value).toFixed(1)}${pen ? "" : "h0"}`;
      pen = true;
    }
    svg(root, "path", { d: path, class: "line" }).style.stroke = `var(--s${line.color + 1})`;
  });

  const cross = svg(root, "line", { y1: top, y2: bottom, class: "cross", visibility: "hidden" });
  const marked = svg(root, "rect", { y: top, height: bottom - top, class: "marked", visibility: "hidden" });
  const tip = html(box, "div", "tip");
  tip.hidden = true;
  let current = from, start = null;
  function show(next) {
    current = Math.min(to, Math.max(from, next));
    const place = Math.min(right, Math.max(left, x(placeOf(current))));
    cross.setAttribute("x1", place);
    cross.setAttribute("x2", place);
    cross.setAttribute("visibility", "visible");
    tip.replaceChildren();
    html(tip, "span", "", nameOfPlace(current));
    for (const line of lines) {
      const row = html(tip, "div");
      key(row, line.color);
      html(row, "b", "", line.values[current] === null ? "no data" : `${say(line.values[current])} ${unit}`);
      html(row, "span", "", ` ${line.name}`);
    }
    tip.hidden = false;
    const space = width - tip.offsetWidth;
    const side = place + 10 > space ? place - tip.offsetWidth - 10 : place + 10;
    tip.style.left = `${Math.max(0, Math.min(space, side))}px`;
  }
  function hide() {
    tip.hidden = true;
    cross.setAttribute("visibility", "hidden");
  }
  const seconds = (event) => {
    const place = event.clientX - root.getBoundingClientRect().left;
    return Math.min(last, Math.max(first, first + (place - left) / (right - left) * (last - first)));
  };
  root.addEventListener("pointermove", (event) => {
    const at = seconds(event);
    if (lengths) show(lengths.reduce((near, size, i) =>
      Math.abs(Math.log(size) - at) < Math.abs(Math.log(lengths[near]) - at) ? i : near, 0));
    else show(Math.round(at / step));
    if (start === null) return;
    marked.setAttribute("x", x(Math.min(start, at)));
    marked.setAttribute("width", Math.abs(x(at) - x(start)));
    marked.setAttribute("visibility", "visible");
  });
  root.addEventListener("pointerleave", () => { if (start === null) hide(); });
  if (onZoom) {
    const stop = () => { start = null; marked.setAttribute("visibility", "hidden"); };
    root.addEventListener("pointerdown", (event) => { start = seconds(event); root.setPointerCapture(event.pointerId); });
    root.addEventListener("pointerup", (event) => {
      const ends = [start, seconds(event)].sort((a, b) => a - b).map(Math.round);
      stop();
      if (ends[1] - ends[0] >= 5) onZoom(ends);
    });
    root.addEventListener("pointercancel", () => { stop(); hide(); });
    root.addEventListener("dblclick", () => onZoom(null));
  }
  root.addEventListener("focus", () => { if (root.matches(":focus-visible")) show(current); });
  root.addEventListener("blur", hide);
  root.addEventListener("keydown", (event) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (move) { event.preventDefault(); show(current + move); }
  });
}

// Math.min(...values) fails for a very long ride.
function minmax(values) {
  let low = Infinity, high = -Infinity;
  for (const value of values) { low = Math.min(low, value); high = Math.max(high, value); }
  return [low, high];
}

function legend(parent, lines) {
  if (lines.length < 2) return;
  const node = html(parent, "div", "legend");
  for (const line of lines) {
    const item = html(node, "span");
    key(item, line.color);
    item.append(line.name);
  }
}

// --- Power comparison -------------------------------------------------------

// Draw the comparison. The charts of `followers` always show the same part of the ride as the power.
function showPower(page, meters, devices, followers) {
  meters = meters.slice(0, MAX_LINES);
  const lines = meters.map((meter, color) => ({ name: meter.name, color, values: meter.watts }));
  const [one, two] = lines;
  const middle = one.values.map((value, at) => mean(lines.slice(0, 2).map((line) => line.values[at])));
  const parts = findParts(middle);
  if (!parts.length) return;
  let range = parts[0].range, smoothing = 10;

  const card = html(page, "section", "card");
  const head = html(card, "div", "head");
  html(head, "h2", "", "Power (W)");
  const choices = html(head, "div", "buttons");
  html(choices, "small", "", "Smoothing");
  const button = (parent, text, click) => {
    const node = html(parent, "button", "", text);
    node.type = "button";
    node.addEventListener("click", click);
    return node;
  };
  const sizes = SMOOTHING.map((size) => button(choices, `${size} s`, () => { smoothing = size; update(); }));
  legend(card, lines);
  const chart = html(card, "div", "chart");
  const jumps = html(card, "div", "buttons");
  const jump = parts.map((part) => button(jumps, part.name, () => { range = part.range; update(); }));
  html(card, "small", "", "Drag across the chart to zoom. Double-click to see the whole ride again.");
  const stats = html(card, "div", "stats");

  function stat(value, text) {
    const node = html(stats, "div");
    html(node, "b", "", value);
    html(node, "span", "", text);
  }
  function update() {
    chart.chart = { label: "Power", unit: "W", step: 1, range, height: 320,
      lines: lines.map((line) => ({ ...line, values: smoothed(line.values, smoothing) })),
      onZoom: (next) => { range = next ?? parts[0].range; update(); } };
    draw(chart);
    for (const box of followers) {
      box.chart.range = range;
      if (box.source) box.chart.lines = box.source.map((line) => ({ ...line, values: smoothed(line.values, smoothing) }));
      draw(box);
    }
    const visible = lines.map((line) => line.values.slice(range[0], range[1] + 1));
    const both = visible[0].map((_, at) => visible.slice(0, 2).every((values) => values[at] !== null));
    stats.replaceChildren();
    const averages = visible.map((values, i) => {
      // The first two meters count only the seconds in which both sent data.
      const average = mean(i < 2 ? values.filter((_, at) => both[at]) : values);
      const highest = minmax(values.filter((value) => value !== null))[1];
      stat(average === null ? "-" : `${average.toFixed(0)} W`, average === null ? `${lines[i].name}: no data`
        : `${lines[i].name} average, max ${highest.toFixed(0)} W`);
      return average;
    });
    if (two && averages[0] !== null && averages[1] !== null) {
      const difference = averages[1] - averages[0];
      stat(`${signed(difference)} W`, `${two.name} minus ${one.name}`);
      if (averages[0]) stat(`${signed(100 * difference / averages[0])}%`, "Difference");
    }
    const part = parts.findIndex((item) => item.range[0] === range[0] && item.range[1] === range[1]);
    stat(clock(range[1] - range[0]), part < 0 ? "Selected part" : parts[part].name);
    jump.forEach((node, i) => node.setAttribute("aria-pressed", i === part));
    sizes.forEach((node, i) => node.setAttribute("aria-pressed", SMOOTHING[i] === smoothing));
  }
  page.ready.push(update);
  if (meters.some((meter) => meter.rpm.some((value) => value))) {
    const cadence = html(page, "section", "card");
    html(cadence, "h2", "", "Cadence (rpm)");
    html(cadence, "p", "seen", "This follows the zoom of the power chart. If power drops but cadence does not, look at the power meter.");
    const measured = meters.map((meter, color) => ({ name: meter.name, color, values: meter.rpm }))
      .filter((line) => line.values.some((value) => value));
    legend(cadence, measured);
    const box = html(cadence, "div", "chart");
    box.source = measured;
    box.chart = { label: "Cadence", unit: "rpm", step: 1, lines: measured };
    followers.push(box);
  }

  const efforts = lines.map((line) => ({ ...line, values: bestEfforts(line.values) }));
  const count = EFFORTS.filter((_, i) => efforts.some((line) => line.values[i] !== null)).length;
  const showEfforts = () => {
    const best = html(page, "section", "card");
    html(best, "h2", "", "Best effort for each length (W)");
    html(best, "p", "seen", "The highest average power for each length of time.");
    legend(best, efforts);
    html(best, "div", "chart").chart = { label: "Best effort", unit: "W", lengths: EFFORTS.slice(0, count),
      lines: efforts.map((line) => ({ ...line, values: line.values.slice(0, count) })) };
  };
  showDrift(page, lines, meters, devices, parts[0].range);
  showEfforts();
}

function showDrift(page, [one, two], meters, devices, range) {
  if (!two) return;
  const pair = [one, two].map((line, i, both) => smoothed(
    line.values.map((value, at) => both[1 - i].values[at] === null ? null : value), DRIFT));
  const difference = pair[0].map((value, at) => value === null || value < LOW_POWER ? null
    : 100 * (pair[1][at] - value) / value);
  if (!difference.some((value) => value !== null)) return;
  const isTrainer = devices.some((device) => device.kind === TRAINER && device.device === meters[1].device);
  const zone = isTrainer && one.name.includes(CRANK) ? CHAIN_LOSS : null;
  const drift = html(page, "section", "card");
  html(drift, "h2", "", `${two.name} compared with ${one.name} (%)`);
  html(drift, "p", "seen", `Average of ${DRIFT} seconds, without parts below ${LOW_POWER} W.` + (zone
    ? ` The green area is ${-zone[1]} to ${-zone[0]}% below the crank meter, because the chain takes some power.`
      + " A trainer that corrects for this loss should be near 0%." : ""));
  html(drift, "div", "chart").chart = { label: "Difference", unit: "%", step: 1, range,
    percent: true, zone, lines: [{ name: two.name, color: 1, values: difference }] };
}

// --- Pages ------------------------------------------------------------------

function showDevices(page, data) {
  html(page, "h1", "", "Devices");
  const [good, text] = !data.running ? [false, "The ride logger is not running. This is the last saved list."]
    : data.problem ? [false, data.problem]
    : [true, data.ride ? "The logger is recording a ride." : "The logger is listening. No ride at the moment."];
  html(page, "p", good ? "status" : "status bad", text);
  if (!data.devices.length) html(page, "p", "", "No devices yet.");
  const cards = html(page, "div", "cards");
  const isHere = (device) => data.running && data.now - device.last_seen <= NOW;
  for (const device of data.devices.sort((a, b) => isHere(b) - isHere(a))) {
    const here = isHere(device);
    const card = html(cards, "section", here ? "card here" : "card");
    html(card, "h2", "", nameOf(device));
    html(card, "p", "seen", here ? "● Here now" : `○ ${ago(data.now - device.last_seen)}`);
    const values = CHARTS.filter(([key]) => here && device.latest?.[key] != null);
    if (values.length) {
      const line = html(card, "p", "values");
      for (const [key, , unit] of values) {
        const value = html(line, "span");
        html(value, "b", "", device.latest[key]);
        value.append(` ${unit}`);
      }
    }
    const facts = html(card, "dl");
    for (const [name, fact] of [
      ["Device number", device.device], ["Battery", batteryText(device.battery)],
      ["First seen", date(device.first_seen)], ["Last seen", date(device.last_seen)],
      ["Messages", device.messages.toLocaleString()], ["ANT+ pages", device.pages.join(", ")]]) {
      html(facts, "dt", "", name);
      html(facts, "dd", "", fact);
    }
  }
}

function showRides(page, rides, live) {
  html(page, "h1", "", "Rides");
  if (!rides.length) {
    html(page, "p", "", "No rides yet. A ride starts after 10 seconds of pedalling.");
    return;
  }
  table(page, ["Start", "Length", "Average power", "Average heart rate", "Devices"], rides.map((ride) => {
    const link = document.createElement("a");
    link.href = `#${ride.name}`;
    link.textContent = ride.summary ? ride.summary.start.slice(0, 16) : ride.name.replace("-ride", "");
    if (!ride.summary) return [link, live.ride === ride.name ? "recording now" : "no summary", "-", "-", "-"];
    const average = (key, unit) => ride.summary.sensors.filter((sensor) => sensor[key])
      .map((sensor) => [`${sensor[key].average} ${unit}`, sensor.made_by || "?"]);
    return [link, `${ride.summary.minutes} min`, average("power", "W"), average("heart_rate", "bpm"),
      ride.summary.sensors.length];
  }));
}

function showRide(page, name, summary, devices, live, speed) {
  page.ready = [];  // work that needs the size of the page on the screen
  html(page, "h1", "", `Ride ${summary ? summary.start.slice(0, 16) : name.replace("-ride", "")}`);
  html(page, "p", "", summary ? `${summary.minutes} minutes`
    : live.ride === name ? "The logger is recording this ride now. Load the page again for newer data."
    : "This ride has no summary, because the logger stopped before the ride ended.");

  // The summary has the names and the batteries. Without it, use the list of known devices.
  for (const device of devices) {
    const known = live.devices.find((item) => item.kind === device.kind && item.device === device.device);
    const sensor = summary?.sensors.find((item) => item.device === device.device
      && (!known || item.type === known.type)) || {};
    device.type = sensor.type || known?.type || `type ${device.kind}`;
    device.made_by = sensor.made_by || known?.made_by;
    device.summary = sensor;
  }
  const columns = [], followers = [];
  for (const [key, label, unit] of CHARTS) {
    const shown = devices.filter((device) => device[key]?.some((value) => value));
    const makers = shown.map((device) => device.made_by || "Unknown maker");
    for (const [i, device] of shown.entries()) {
      const same = makers.filter((maker) => maker === makers[i]).length > 1;
      device.name = same ? `${makers[i]} ${device.device}` : makers[i];
    }
    // Put the crank meter first, so that the difference is always "trainer against crank".
    shown.sort((a, b) => b.name.includes(CRANK) - a.name.includes(CRANK));
    const lines = shown.map((device, color) => ({ name: device.name, color, values: device[key] }));
    if (!lines.length) continue;
    if (key === "power") showPower(page, shown, devices, followers);
    else if (key === "heart_rate" || !shown.every((device) => device.watts)) {
      const card = html(page, "section", "card");
      html(card, "h2", "", `${label} (${unit})`);
      const drawn = lines.slice(0, MAX_LINES);
      legend(card, drawn);
      const box = html(card, "div", "chart");
      box.chart = { label, unit, step: STEP, lines: drawn };
      followers.push(box);
    }
    for (const line of lines) columns.push([`${line.name}, ${unit}`, line.values]);
  }
  html(html(page, "p"), "small", "", "The recording also has up to 30 seconds before the ride and 5 minutes "
    + `after it. ${speed}`);

  html(page, "h2", "", "Devices in this ride");
  table(page, ["Device", "Number", "Average", "Battery", "Messages"], devices.map((device) => [
    nameOf(device), device.device,
    CHARTS.filter(([key]) => device.summary[key]).map(([key, , unit]) =>
      [`${device.summary[key].average} ${unit}`, `max ${device.summary[key].max}`]),
    [[batteryText(device.summary.battery)],
      ...(device.summary.volts_range && device.summary.volts_range[0] !== device.summary.volts_range[1]
        ? [["", `${device.summary.volts_range.join(" to ")} V in this ride`]] : [])],
    device.messages.toLocaleString()]));

  if (!columns.length) return;
  const details = html(page, "details");
  html(details, "summary", "", "Numbers for each minute");
  const size = 60 / STEP, rows = [];
  for (let at = 0; at < columns[0][1].length; at += size) {
    rows.push([at / size, ...columns.map(([, values]) => {
      const part = values.slice(at, at + size).filter((value) => value !== null);
      return part.length ? Math.round(part.reduce((a, b) => a + b) / part.length) : "-";
    })]);
  }
  table(details, ["Minute", ...columns.map(([name]) => name)], rows);
}

function drawAll() {
  for (const box of document.querySelectorAll(".chart")) if (box.chart) draw(box);
}

function megabytes(bytes) {
  return (bytes / 1e6).toFixed(1);
}

function showProgress(received, size) {
  let bar = main.querySelector("progress");
  if (!bar) {
    main.replaceChildren();
    html(main, "p");
    bar = html(main, "progress");
  }
  bar.max = size;
  bar.value = received;
  main.querySelector("p").textContent = received < size
    ? `Loading the ride: ${megabytes(received)} of ${megabytes(size)} MB` : "Calculating…";
}

let turn = 0, timer;

async function load(first = true) {
  const mine = ++turn;
  clearTimeout(timer);
  const name = location.hash.slice(1) || "devices";
  for (const link of document.querySelectorAll("nav a")) {
    const current = link.hash === (name === "devices" ? "#devices" : "#rides");
    current ? link.setAttribute("aria-current", "page") : link.removeAttribute("aria-current");
  }
  if (first) {
    main.replaceChildren();
    html(main, "p", "", "Waiting for the Pi…");
    html(main, "progress");
  }
  try {
    const page = document.createElement("div");
    const live = await deviceData();
    if (name === "devices") showDevices(page, live);
    else if (name === "rides") showRides(page, await rideList(), live);
    else {
      const begin = performance.now();
      let started = null;
      const report = (received, size) => {
        started ??= performance.now();
        if (mine === turn) showProgress(received, size);
      };
      const text = /^[0-9-]+-ride$/.test(name) && await getWithProgress(`/rides/${name}.jsonl`, report);
      if (text) {
        const loaded = performance.now();
        const ride = (await rideList()).find((item) => item.name === name);
        const decode = performance.now(), devices = readRide(text);
        const time = (from, to) => `${((to - from) / 1000).toFixed(1)} s`;
        showRide(page, name, ride?.summary, devices, live, `Loading time for ${megabytes(text.length)} MB: `
          + `${time(begin, started)} until the Pi answered, ${time(started, loaded)} to receive, `
          + `${time(decode, performance.now())} to calculate.`);
      } else html(page, "h1", "", "There is no such ride");
    }
    if (mine !== turn) return;  // The user went to another page.
    main.replaceChildren(page);
    page.ready?.forEach((work) => work());
    drawAll();
  } catch (error) {
    if (mine !== turn) return;
    console.error(error);
    if (first) main.replaceChildren();
    const status = main.querySelector(".status") || html(main, "p", "status");
    status.className = "status bad";
    status.textContent = first ? "Cannot load the data from the Pi." : "No connection to the Pi. This data is old.";
  }
  if (name === "devices") timer = setTimeout(update, REFRESH * 1000);
}

// Update the devices page only while somebody looks at it.
function update() {
  if (!document.hidden) load(false);
}

addEventListener("hashchange", () => load());
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && (location.hash.slice(1) || "devices") === "devices") load(false);
});
let shownWidth = innerWidth;
addEventListener("resize", () => {
  if (innerWidth === shownWidth) return;
  shownWidth = innerWidth;
  drawAll();
});
load();
