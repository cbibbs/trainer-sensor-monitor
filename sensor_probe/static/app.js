"use strict";
// All the work happens here, in the browser. The Pi is slow, so it only sends files.

const NOW = 10;       // a device that sent data in this many seconds is here now
const LIVE_AGE = 60;  // an older live file means that the logger does not run
const REFRESH = 5;    // seconds between two updates of the devices page
const STEP = 10;      // seconds in one point of a chart
const MAX_GAP = 600;  // a longer gap in a recording is a correction of the clock, not time that passed
const MAX_LINES = 8;  // lines in one chart; the table has all devices
const HEART_RATE = 120, POWER = 11;  // ANT+ device types, as in ant_pages.py
const CHARTS = [["power", "Power", "W"], ["heart_rate", "Heart rate", "bpm"], ["cadence", "Cadence", "rpm"]];
const main = document.querySelector("main");

// --- Data -------------------------------------------------------------------

async function get(path) {
  const answer = await fetch(path, { signal: AbortSignal.timeout(60000) });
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
      devices.set(id, { kind: item.type, device: item.device, messages: 0, sums: {} });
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
      if (data[3] !== 255) add("cadence", data[3]);
    }
  }
  for (const device of devices.values()) {
    for (const [key, sums] of Object.entries(device.sums)) {
      device[key] = Array.from({ length }, (_, at) => sums[at] ? Math.round(sums[at][0] / sums[at][1]) : null);
    }
  }
  return [...devices.values()].sort((a, b) => a.kind - b.kind || a.device - b.device);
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

function draw(box) {
  const { unit, label, lines } = box.chart;
  box.replaceChildren();
  if (lines.length > 1) {
    const legend = html(box, "div", "legend");
    lines.forEach((line, i) => {
      const item = html(legend, "span");
      key(item, i);
      item.append(line.name);
    });
  }
  const width = box.clientWidth, height = 220;
  const left = 40, right = width - 12, top = 10, bottom = height - 36;
  const count = lines[0].values.length;
  const all = lines.flatMap((line) => line.values).filter((v) => v !== null);
  const highest = Math.max(...all);
  // Heart rate never comes near zero, so its axis starts at the data.
  const base = unit === "bpm" ? Math.max(0, Math.floor((Math.min(...all) - 5) / 20) * 20) : 0;
  const tick = roundStep((highest - base || 1) / 4, [1, 2, 5, 10]);
  const limit = base + Math.max(1, Math.ceil((highest - base) / tick)) * tick;
  const x = (i) => left + (count > 1 ? i / (count - 1) : 0) * (right - left);
  const y = (v) => bottom - (v - base) / (limit - base) * (bottom - top);

  const root = svg(box, "svg", { viewBox: `0 0 ${width} ${height}`, height, role: "img", tabindex: 0,
    "aria-label": `${label} during the ride. The table for each minute has the numbers.` });
  for (let v = base; v <= limit; v += tick) {
    svg(root, "line", { x1: left, x2: right, y1: y(v), y2: y(v), class: v === base ? "axis" : "grid" });
    svg(root, "text", { x: left - 6, y: y(v) + 4, "text-anchor": "end" }, v);
  }
  const minutes = (count - 1) * STEP / 60;
  const every = [1, 2, 5, 10, 15, 30, 60, 120].find((n) => minutes / n <= (right - left) / 50) || 240;
  for (let m = 0; m <= minutes; m += every) {
    svg(root, "text", { x: x(m * 60 / STEP), y: bottom + 16, "text-anchor": "middle" }, m);
  }
  svg(root, "text", { x: right, y: height - 4, "text-anchor": "end" }, "minutes");

  lines.forEach((line, i) => {
    let path = "", pen = false;
    line.values.forEach((v, at) => {
      if (v === null) { pen = false; return; }
      // The extra "h0" makes a single point between two gaps visible.
      path += `${pen ? "L" : "M"}${x(at).toFixed(1)} ${y(v).toFixed(1)}${pen ? "" : "h0"}`;
      pen = true;
    });
    svg(root, "path", { d: path, class: "line" }).style.stroke = `var(--s${i + 1})`;
  });

  const cross = svg(root, "line", { y1: top, y2: bottom, class: "cross", visibility: "hidden" });
  const tip = html(box, "div", "tip");
  tip.hidden = true;
  let at = 0;
  function show(next) {
    at = Math.min(count - 1, Math.max(0, next));
    cross.setAttribute("x1", x(at));
    cross.setAttribute("x2", x(at));
    cross.setAttribute("visibility", "visible");
    tip.replaceChildren();
    const seconds = at * STEP;
    html(tip, "span", "", `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`);
    lines.forEach((line, i) => {
      const row = html(tip, "div");
      key(row, i);
      html(row, "b", "", line.values[at] === null ? "no data" : `${line.values[at]} ${unit}`);
      html(row, "span", "", ` ${line.name}`);
    });
    tip.hidden = false;
    const space = width - tip.offsetWidth;
    const place = x(at) + 10 > space ? x(at) - tip.offsetWidth - 10 : x(at) + 10;
    tip.style.left = `${Math.max(0, Math.min(space, place))}px`;
  }
  function hide() {
    tip.hidden = true;
    cross.setAttribute("visibility", "hidden");
  }
  root.addEventListener("pointermove", (event) => {
    const place = event.clientX - root.getBoundingClientRect().left;
    show(Math.round((place - left) / (right - left) * (count - 1)));
  });
  root.addEventListener("pointerleave", hide);
  root.addEventListener("focus", () => show(at));
  root.addEventListener("blur", hide);
  root.addEventListener("keydown", (event) => {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (move) { event.preventDefault(); show(at + move); }
  });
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

function showRide(page, name, summary, devices, live) {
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
  const columns = [];
  for (const [key, label, unit] of CHARTS) {
    const lines = devices.filter((device) => device[key]?.some((value) => value))
      .map((device) => ({ name: `${device.made_by || "Unknown maker"} ${device.device}`, values: device[key] }));
    if (!lines.length) continue;
    const card = html(page, "section", "card");
    html(card, "h2", "", `${label} (${unit})`);
    html(card, "div", "chart").chart = { unit, label, lines: lines.slice(0, MAX_LINES) };
    for (const line of lines) columns.push([`${line.name}, ${unit}`, line.values]);
  }
  html(html(page, "p"), "small", "", "Each point is the average of 10 seconds. The recording also has up to "
    + "30 seconds before the ride and 5 minutes after it.");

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
    html(main, "p", "", "Loading…");
  }
  try {
    const page = document.createElement("div");
    const live = await deviceData();
    if (name === "devices") showDevices(page, live);
    else if (name === "rides") showRides(page, await rideList(), live);
    else {
      const recording = /^[0-9-]+-ride$/.test(name) && await get(`/rides/${name}.jsonl`);
      if (recording) {
        const text = await recording.text();
        const ride = (await rideList()).find((item) => item.name === name);
        showRide(page, name, ride?.summary, readRide(text), live);
      } else html(page, "h1", "", "There is no such ride");
    }
    if (mine !== turn) return;  // The user went to another page.
    main.replaceChildren(page);
    page.querySelectorAll(".chart").forEach(draw);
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
  document.querySelectorAll(".chart").forEach(draw);
});
load();
