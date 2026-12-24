"use strict";
const $ = id => document.getElementById(id);

/** Builds an element. Text always goes in as text, never as markup. */
function h(tag, props = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "style") Object.assign(e.style, v);
    else if (k in e) e[k] = v;
    else e.setAttribute(k, v);
  }
  e.append(...kids.filter(k => k != null && k !== false));
  return e;
}
function s(tag, attrs = {}, text) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text != null) e.textContent = text;
  return e;
}

// ---- words -----------------------------------------------------------------
const KINDS = {WEAPON: "Möglicher gefährlicher Gegenstand", FALL: "Person gestürzt", TAMPER: "Kamera gestört",
  EMERG: "Einsatzfahrzeug", UNATTENDED: "Abgestellter Gegenstand", TAIL: "Möglicher Verfolger",
  ZONE: "Zone oder Linie überschritten", LOITER: "Langer Aufenthalt in einer Zone", UFO: "Unbekanntes Flugobjekt"};
const ADVICE = {WEAPON: "Das ist nur ein Hinweis der Bilderkennung. Immer selbst hinschauen.",
  FALL: "Bitte sofort prüfen, ob jemand Hilfe braucht.", TAMPER: "Linse verdeckt, verstellt oder Bild unscharf.",
  TAIL: "Gleicher Fahrzeugtyp mehrfach gesehen. Das kann auch Zufall sein."};
const SEV = {3: "Kritisch", 2: "Hoch", 1: "Hinweis"};
const STATE = {new: "Neu", progress: "In Bearbeitung", hold: "Zurückgestellt", closed: "Geschlossen"};
const RESULT = {real: "Echter Alarm", false: "Fehlalarm", test: "Test"};
const LABEL = {car: "Pkw", truck: "Lkw", bus: "Bus", motorcycle: "Motorrad", bicycle: "Fahrrad", train: "Zug",
  person: "Person", dog: "Hund", cat: "Katze", bird: "Vogel", horse: "Pferd", airplane: "Flugzeug", kite: "Flugobjekt",
  backpack: "Rucksack", handbag: "Tasche", suitcase: "Koffer", bench: "Bank", "traffic light": "Ampel", "stop sign": "Stoppschild"};
const COLOR = {black: "Schwarz", white: "Weiß", gray: "Grau", grey: "Grau", silver: "Silber", red: "Rot", blue: "Blau",
  green: "Grün", yellow: "Gelb", orange: "Orange", brown: "Braun", beige: "Beige", gold: "Gold"};
const MOTION = {MOVING: "bewegt sich", STATIONARY: "steht"};
const THERMAL = {NOMINAL: "Normal", FAIR: "Warm", HOT: "Heiß", CRITICAL: "Kritisch heiß"};
const cap = t => t ? t[0].toUpperCase() + t.slice(1) : "";
const label = l => LABEL[l] || cap(l);
const color = c => COLOR[c] || cap(c);
const kind = a => KINDS[a.kind] || a.kind;
const two = n => String(n).padStart(2, "0");
const hm = t => { const d = new Date(t * 1000); return two(d.getHours()) + ":" + two(d.getMinutes()); };
const hms = t => hm(t) + ":" + two(new Date(t * 1000).getSeconds());
const ymd = d => `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`;
const num = (n, f = 0) => n.toLocaleString("de-DE", {maximumFractionDigits: f});
const bytes = b => b > 1e9 ? num(b / 1e9, 1) + " GB" : num(b / 1e6, 1) + " MB";
const span = sec => { const m = Math.round(sec / 60); return m >= 60 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`; };

const S = {view: "live", day: ymd(new Date()), units: [], uid: null, tracks: {}, alarms: [], alarmDay: "",
  filter: "open", sel: null, live: null, ws: null, seen: {}, sound: localStorage.sound === "1"};

// ---- server ----------------------------------------------------------------
async function api(path, data) {
  const res = await fetch("/api/" + path, data === undefined ? {} :
    {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)});
  if (res.status === 401 && path !== "login") { showLogin(); throw new Error("Bitte neu anmelden"); }
  const out = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(out.detail || `Der Server meldet Fehler ${res.status}`);
  return out;
}
let toastTimer;
function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").hidden = true; }, 5000);
}
/** Runs an action and shows a failure instead of swallowing it. */
const guard = fn => async (...a) => {
  try { return await fn(...a); }
  catch (e) { toast(e instanceof TypeError ? "Der Server ist nicht erreichbar" : e.message); }
};

function showLogin() {
  if (S.ws) { S.ws.onclose = null; S.ws.close(); S.ws = null; }
  $("app").hidden = true;
  $("login").hidden = false;
  $("token").focus();
}
async function login(token) {
  await api("login", {token});
  $("login").hidden = true;
  $("token").value = "";
  start();
}
$("login").onsubmit = async e => {
  e.preventDefault();
  $("loginError").textContent = "";
  try { await login($("token").value.trim()); }
  catch (err) { $("loginError").textContent = err.message; }
};
$("logout").onclick = guard(async () => { await api("logout", {}); showLogin(); });

function connect() {
  const ws = S.ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/console-ws");
  ws.binaryType = "arraybuffer";
  ws.onopen = () => { watch(); loadLive(); };
  ws.onclose = () => {
    S.units = [];
    drawLink(false);
    drawWall();
    setTimeout(async () => {
      // A restarted server wants a new login; a missing one is tried again.
      try { await api("alarms"); } catch (e) { /* showLogin() has cleared S.ws, otherwise retry */ }
      if (S.ws === ws) connect();
    }, 2000);
  };
  ws.onmessage = ev => {
    if (ev.data instanceof ArrayBuffer) return frame(ev.data);
    const m = JSON.parse(ev.data);
    if (m.type === "state") {
      S.units = m.units;
      S.watch = m.watch;
      S.road = m.roads;
      S.review = m.review;
      review.state();
      if (S.view === "mistakes") {
        drawWatch();
        if (m.watch.counted !== S.counted) { S.counted = m.watch.counted; guard(loadHits)(); }
      }
      if (S.view === "roads") drawRoads();
      badge(m.open);
      drawLink(true);
      drawWall();
      drawUnit();
      if (S.view === "system") drawDevices();
    } else if (m.type === "tracks") {
      S.tracks[m.uid] = {t: Date.now(), items: m.items, heading: m.heading ?? 0, north: m.north, fov: m.fov ?? 45};
      place(m.uid);
      drawBoxes(m.uid);
      if (m.uid === S.uid) { drawInView(); drawPlan(); }
    } else if (m.type === "alarm") onAlarm(m.alarm, m.fresh);
    else if (m.type === "mistake") onMistake(m.uid, m.mistake);
    else if (m.type === "road" && S.view === "roads") guard(loadRoads)();
  };
}
/** Only ask for pictures while the live view is really visible. */
function watch() {
  if (S.ws && S.ws.readyState === 1) S.ws.send(JSON.stringify({type: "watch", on: S.view === "live" && !document.hidden}));
}
document.addEventListener("visibilitychange", watch);

// ---- live view ---------------------------------------------------------------
const tiles = {};
function drawLink(up) {
  const on = S.units.filter(u => u.online);
  $("link").className = "status " + (!up ? "bad" : on.length ? "on" : "");
  $("link").textContent = !up ? "Server nicht erreichbar" : on.length === 1 ? on[0].name + " verbunden"
    : on.length ? on.length + " Einheiten verbunden" : "Keine Einheit verbunden";
}
function badge(n) {
  $("badge").hidden = !n;
  $("badge").textContent = n;
  document.title = (n ? `(${n}) ` : "") + "Spotter Leitstelle";
}
const dashed = {stroke: "#fff", "stroke-dasharray": "6 4", "vector-effect": "non-scaling-stroke"};
const zoneShape = q => q.shape === "line"
  ? s("line", {x1: q.ax * 100, y1: q.ay * 100, x2: q.bx * 100, y2: q.by * 100, "stroke-width": 2, ...dashed})
  : s("rect", {x: Math.min(q.ax, q.bx) * 100, y: Math.min(q.ay, q.by) * 100, width: Math.abs(q.ax - q.bx) * 100,
      height: Math.abs(q.ay - q.by) * 100, fill: "#ffffff14", "stroke-width": 1.5, ...dashed});

function newTile(uid) {
  const t = {img: h("img", {alt: "", hidden: true}), svg: s("svg", {viewBox: "0 0 100 100", preserveAspectRatio: "none"}),
    boxes: h("div"), name: h("b"), info: h("span"), note: h("span", {className: "note"}), map: {}, at: 0};
  t.el = h("button", {className: "tile", onclick: () => { S.uid = uid; drawWall(); drawUnit(); drawInView(); drawPlan(); }},
    t.img, t.svg, t.boxes, h("span", {className: "bar"}, t.name, t.info), t.note);
  $("wall").append(t.el);
  return t;
}
function drawWall() {
  const wall = $("wall"), ids = new Set(S.units.map(u => u.uid));
  for (const id of Object.keys(tiles)) if (!ids.has(+id)) {
    tiles[id].el.remove();
    if (tiles[id].url) URL.revokeObjectURL(tiles[id].url);
    delete tiles[id];
    delete S.tracks[id];
    delete S.seen[id];
  }
  if (!ids.has(S.uid)) { S.uid = S.units.length ? S.units[0].uid : null; drawUnit(); drawInView(); drawPlan(); }
  const empty = wall.querySelector(".empty");
  if (!S.units.length && !empty) wall.append(h("p", {className: "empty"}, h("b", {}, "Keine Kamera verbunden"),
    "Öffne die Spotter-App auf dem iPhone. Sie verbindet sich von selbst mit diesem PC."));
  if (S.units.length && empty) empty.remove();
  wall.classList.toggle("multi", S.units.length > 1);
  for (const u of S.units) {
    const t = tiles[u.uid] || (tiles[u.uid] = newTile(u.uid)), picture = Date.now() - t.at < 4000;
    t.el.setAttribute("aria-pressed", u.uid === S.uid);
    t.name.textContent = u.name;
    t.info.textContent = !u.online ? "Keine Daten" : picture ? "● Live" : "Nur Daten";
    t.info.className = u.online && picture ? "rec" : "off";
    if (!picture) t.img.hidden = true;
    t.note.hidden = picture;
    t.note.textContent = !u.online ? `Seit ${Math.round(u.age)} s keine Daten vom iPhone`
      : u.live ? "Warte auf das Livebild …" : "Das Livebild ist aus. Schalte am iPhone in den Einstellungen „Livebild an Leitstelle“ ein.";
    const z = JSON.stringify(u.zones);
    if (t.zones !== z) { t.zones = z; t.svg.replaceChildren(...u.zones.map(zoneShape)); }
  }
}
function frame(buf) {
  const t = tiles[new DataView(buf).getUint32(0)];
  if (!t) return;
  const url = URL.createObjectURL(new Blob([new Uint8Array(buf, 4)], {type: "image/jpeg"})), old = t.url;
  const first = Date.now() - t.at > 4000;
  t.url = url;
  t.at = Date.now();
  t.img.onload = t.img.onerror = () => { if (old) URL.revokeObjectURL(old); };
  t.img.src = url;
  t.img.hidden = false;
  if (first) drawWall();
}
const current = uid => { const d = S.tracks[uid]; return d && Date.now() - d.t < 1600 ? d.items : []; };
const meet = (a, b) => a[0] < b[0] + b[2] && b[0] < a[0] + a[2] && a[1] < b[1] + b[3] && b[1] < a[1] + a[3];
function drawBoxes(uid) {
  const t = tiles[uid], seen = new Set(), {clientWidth: W, clientHeight: H} = t ? t.boxes.parentElement : {}, named = [];
  if (!t) return;
  for (const it of current(uid)) {
    seen.add(String(it.id));
    const b = t.map[it.id] || (t.map[it.id] = t.boxes.appendChild(h("div", {}, h("span"))));
    const [x, y, w, hh] = it.box;
    b.className = `box ${it.kind}${y < .07 ? " low" : ""}${it.sure ? "" : " unsure"}`;
    Object.assign(b.style, {left: x * 100 + "%", top: y * 100 + "%", width: w * 100 + "%", height: hh * 100 + "%"});
    const text = label(it.label) + (it.dist != null ? ` ${num(it.dist)} m` : "");
    b.firstChild.textContent = text;
    named.push({tag: b.firstChild, at: [x * W, y * H - (y < .07 ? -4 : 22), text.length * 7 + 14, 20],
      // Near and certain first; who has a label keeps it, so labels do not change hands all the time.
      rank: (it.dist ?? 99) * (it.sure ? 1 : 2) * (b.firstChild.hidden ? 1.4 : 1)});
  }
  const taken = [];         // a label that would lie on another one is left out: the plan and the list have it, too
  for (const n of named.sort((a, b) => a.rank - b.rank)) if (!(n.tag.hidden = taken.some(a => meet(a, n.at)))) taken.push(n.at);
  for (const id of Object.keys(t.map)) if (!seen.has(id)) { t.map[id].remove(); delete t.map[id]; }
}
setInterval(() => { for (const id of Object.keys(tiles)) drawBoxes(id); drawInView(); drawPlan(); }, 1000);

// ---- plan view: everything in the picture from above, and for ten seconds what was in it before (only in this window) ----
const EXPIRY = 10000, SCALES = [10, 20, 50, 100, 200, 400], rad = d => d * Math.PI / 180;
function place(uid) {
  const d = S.tracks[uid], seen = S.seen[uid] || (S.seen[uid] = {});
  for (const it of d.items) if (it.dist != null && it.az != null)
    seen[it.id] = {...it, t: d.t, n: it.dist * Math.cos(rad(it.az)), e: it.dist * Math.sin(rad(it.az))};
  for (const [id, x] of Object.entries(seen)) if (d.t - x.t > EXPIRY) delete seen[id];
}
/** Frame of the symbol: clover = unknown (person), square = neutral. */
function symbol(kind, x, y, r, cls) {
  if (kind !== "person") return s("rect", {x: x - r * .85, y: y - r * .85, width: r * 1.7, height: r * 1.7, class: cls});
  const q = r / 2, a = `A${q} ${q} 0 0 1`;
  return s("path", {class: cls, d: `M${x + q} ${y - q}${a} ${x + q} ${y + q}${a} ${x - q} ${y + q}${a} ${x - q} ${y - q}${a} ${x + q} ${y - q}Z`});
}
function drawPlan() {
  const d = S.tracks[S.uid], list = Object.values(S.seen[S.uid] || {}).filter(x => Date.now() - x.t < EXPIRY);
  $("planPanel").hidden = !S.units.length;
  if (!S.units.length) return;
  const far = Math.max(0, ...list.map(x => x.dist)), range = SCALES.find(r => r >= far * 1.1) || 400;
  const heading = d ? d.heading : 0, fov = d ? Math.min(d.fov, 160) : 45, C = 120, D = 172, R = 150;
  const at = (deg, r) => [C + Math.sin(rad(deg - heading)) * r, D - Math.cos(rad(deg - heading)) * r];
  const svg = s("svg", {viewBox: "0 0 240 210", role: "img", "aria-label": `Lageplan, ${list.length} Objekte`});
  const [x1, y1] = at(heading - fov / 2, R), [x2, y2] = at(heading + fov / 2, R);
  svg.append(s("path", {class: "cone", d: `M${C} ${D}L${x1} ${y1}A${R} ${R} 0 0 1 ${x2} ${y2}Z`}));
  for (const i of [1, 2]) {   // the distances stand beside the field of view, where they cover nothing
    const [x, y] = at(heading - fov / 2 - 4, R * i / 2);
    svg.append(s("circle", {class: "ring", cx: C, cy: D, r: R * i / 2}), s("text", {x, y: y + 10, "text-anchor": "end"}, `${num(range * i / 2)} m`));
  }
  if (d && d.north) for (const [deg, name] of [[0, "N"], [90, "O"], [180, "S"], [270, "W"]]) {
    const [x, y] = at(deg, R + 9);
    svg.append(s("text", {x, y: y + 3, "text-anchor": "middle"}, name));
  }
  const marks = [];
  for (const it of list.sort((a, b) => a.t - b.t)) {
    const [x, y] = at(it.az, it.dist / range * R), gone = Date.now() - it.t > 1600;
    const cls = `e ${it.kind}${gone ? " gone" : it.sure ? "" : " unsure"}`, along = (it.sd || 0) / range * R;
    if (!gone && along > 3) svg.append(s("ellipse", {class: cls + " sd", cx: x, cy: y, rx: 3, ry: along, transform: `rotate(${it.az - heading} ${x} ${y})`}));
    const g = symbol(it.kind, x, y, 6, cls);
    g.append(s("title", {}, `${label(it.label)} ${it.code}: ${num(it.dist)} m, Richtung ${num(it.az)}°${gone ? ", zuletzt gesehen" : ""}`));
    svg.append(g);
    marks.push({x, y, dist: it.dist, code: it.code.replace(/^\w+ 0*/, m => m[0])});
  }
  const taken = marks.map(m => [m.x - 6, m.y - 6, 12, 12]);         // codes beside the symbols, never on top of something
  for (const m of marks.sort((a, b) => a.dist - b.dist)) {
    const w = m.code.length * 6 + 2, own = taken.findIndex(t => t[0] === m.x - 6 && t[1] === m.y - 6);
    const spot = [[m.x + 8, m.y - 5], [m.x - 8 - w, m.y - 5], [m.x + 5, m.y - 15], [m.x + 5, m.y + 5]].map(([x, y]) => [x, y, w, 10])
      .find(b => !taken.some((t, i) => i !== own && meet(t, b)));
    if (!spot) continue;
    taken.push(spot);
    svg.append(s("text", {class: "code", x: spot[0] + 1, y: spot[1] + 8}, m.code));
  }
  svg.append(s("circle", {class: "own", cx: C, cy: D, r: 4.5}));
  const key = (kind, name) => { const i = s("svg", {viewBox: "0 0 16 16"}); i.append(symbol(kind, 8, 8, 6, "e " + kind)); return h("span", {}, i, name); };
  $("plan").replaceChildren(svg, h("div", {className: "legendRow"}, key("person", "Person"), key("vehicle", "Fahrzeug"), key("object", "Gegenstand")));
  $("planScale").textContent = `${num(range)} m`;
}

function drawInView() {
  const items = [...current(S.uid)].sort((a, b) => (a.dist ?? 1e9) - (b.dist ?? 1e9));
  $("inViewCount").textContent = items.length || "";
  $("inView").replaceChildren(...(items.length ? items.map(i => h("div", {},
    h("div", {className: "r1"}, h("span", {}, h("i", {className: "key " + i.kind}), h("b", {}, label(i.label))),
      h("span", {className: "num"}, i.dist != null ? `ca. ${num(i.dist)} m` : "–")),
    h("div", {className: "r2"}, [i.code, i.kind === "vehicle" && i.kmh != null ? `ca. ${num(i.kmh)} km/h` : MOTION[i.motion],
      i.conf != null && `${num(i.conf * 100)} % sicher`].filter(Boolean).join(" · "))))
    : [h("p", {className: "empty"}, "Gerade nichts erkannt")]));
}
const dl = rows => rows.filter(Boolean).flatMap(([k, v]) => [h("dt", {}, k), h("dd", {}, v)]);
function drawUnit() {
  const u = S.units.find(x => x.uid === S.uid);
  $("unitPanel").hidden = !u;
  $("keepMoment").hidden = !(u && S.review && S.review.phone && u.live);
  if (u) $("unitInfo").replaceChildren(...dl([
    ["Status", u.online ? "Verbunden" : "Keine Daten"], ["Wachmodus", u.armed ? "Scharf" : "Unscharf"],
    ["Akku", u.battery != null ? num(u.battery * 100) + " %" : "–"], ["Temperatur", THERMAL[u.thermal] || "–"],
    ["Bildrate", u.fps != null ? num(u.fps) + " Bilder/s" + (u.power === "eco" ? " (spart)" : "") : "–"],
    ["Ort", [u.place.road, u.place.place].filter(Boolean).join(", ") || "–"],
    u.speed != null && u.speed > 1 && ["Tempo", num(u.speed * 3.6) + " km/h"],
    u.place.temp_c != null && ["Wetter", num(u.place.temp_c) + " °C"]]));
}

$("keepMoment").onclick = guard(async () => { S.review = await api("review", {keep: true, uid: S.uid}); toast("Aufgehoben: die letzten 10 Sekunden und die nächsten 10. Du findest sie gleich im Prüfplatz."); });

// ---- alarms --------------------------------------------------------------------
let audio;
function beep() {
  if (!S.sound) return;
  audio = audio || new AudioContext();
  for (const at of [0, .22, .44]) {
    const o = audio.createOscillator(), g = audio.createGain(), t = audio.currentTime + at;
    o.frequency.value = 880;
    g.gain.setValueAtTime(.12, t);
    g.gain.exponentialRampToValueAtTime(.001, t + .16);
    o.connect(g).connect(audio.destination);
    o.start(t);
    o.stop(t + .17);
  }
}
function drawSound() { $("sound").textContent = S.sound ? "Alarmton an" : "Alarmton aus"; $("sound").setAttribute("aria-pressed", S.sound); }
$("sound").onclick = () => { S.sound = !S.sound; localStorage.sound = S.sound ? "1" : "0"; drawSound(); beep(); };

function alarmRow(a, pick) {
  return h("button", {onclick: pick, "aria-pressed": S.view === "alarms" && a.id === S.sel},
    h("span", {className: "r1"}, h("span", {}, h("i", {className: "sev s" + a.severity, title: SEV[a.severity]}), h("b", {}, kind(a))),
      h("time", {}, hm(a.t))),
    h("span", {className: "r1"}, h("span", {className: "r2"}, a.text + (a.count > 1 ? ` (${a.count} ×)` : "")),
      h("span", {className: "state " + a.state}, a.state === "closed" && a.result ? RESULT[a.result] : STATE[a.state])));
}
function onAlarm(a, fresh) {
  const put = list => { const i = list.findIndex(x => x.id === a.id); if (i >= 0) list[i] = a; else list.unshift(a); };
  const day = ymd(new Date(a.t * 1000));
  if (S.live && day === ymd(new Date())) { put(S.live.alarms); drawLiveDay(); }
  if (S.alarmDay === day) { put(S.alarms); if (S.view === "alarms") drawAlarms(fresh); }
  if (fresh && a.count === 1) {
    if (a.severity === 3) beep();
    if (S.view !== "live") toast(`${kind(a)}, ${hm(a.t)} Uhr`);
  }
}
const FILTERS = [["open", "Offen", a => a.state !== "closed"], ["new", "Neu", a => a.state === "new"],
  ["progress", "In Bearbeitung", a => a.state === "progress"], ["hold", "Zurückgestellt", a => a.state === "hold"],
  ["closed", "Geschlossen", a => a.state === "closed"], ["all", "Alle", () => true]];
async function loadAlarms() {
  const day = S.day, r = await api("alarms?day=" + day);
  S.alarms = r.alarms;
  S.alarmDay = day;
  const others = r.new_days.filter(d => d.day !== day);
  $("others").hidden = !others.length;
  $("others").replaceChildren("Neue Alarme an anderen Tagen:", ...others.map(d => h("button", {onclick: () => { S.filter = "open"; setDay(d.day); }},
    `${new Date(d.day + "T12:00").toLocaleDateString("de-DE", {day: "numeric", month: "short"})} (${d.n})`)));
  drawAlarms();
}
function drawAlarms(keepDetail) {
  $("alarmFilter").replaceChildren(
    ...FILTERS.map(([k, name, f]) => h("button", {"aria-pressed": S.filter === k, onclick: () => { S.filter = k; drawAlarms(); }},
      `${name} ${S.alarms.filter(f).length}`)),
    h("button", {onclick: () => location.assign("/api/export/alarms.csv?day=" + S.day), disabled: !S.alarms.length}, "Als Tabelle speichern"));
  const list = S.alarms.filter(FILTERS.find(f => f[0] === S.filter)[2]);
  $("alarmList").replaceChildren(...(list.length ? list.map(a => alarmRow(a, () => { S.sel = a.id; drawAlarms(); }))
    : [h("p", {className: "empty"}, h("b", {}, S.alarms.length ? "Keine Alarme mit diesem Status" : "Keine Alarme an diesem Tag"),
        S.alarms.length ? "" : "Alarme entstehen, wenn das iPhone etwas meldet, zum Beispiel eine betretene Zone im Wachmodus.")]));
  const a = S.alarms.find(x => x.id === S.sel);
  if (!keepDetail || !a) drawDetail(a);   // a note being typed survives new alarms
}
function drawDetail(a) {
  const box = $("alarmDetail");
  if (!a) return box.replaceChildren(h("p", {className: "empty"}, "Wähle links einen Alarm aus."));
  const note = h("textarea", {id: "note", value: a.note, maxLength: 1000});
  const btn = (text, state, result = "", main = false) => h("button", {className: main ? "primary" : "", onclick: guard(async () => {
    onAlarm(await api("alarms/" + a.id, {state, result, note: note.value}), false);
    toast("Gespeichert");
  })}, text);
  box.replaceChildren(
    h("h2", {}, h("i", {className: "sev s" + a.severity}), kind(a)),
    h("p", {className: "hint"}, ADVICE[a.kind] || ""),
    h("dl", {}, ...dl([["Nummer", a.id], ["Stufe", SEV[a.severity]], ["Beginn", hms(a.t)],
      a.count > 1 && ["Zuletzt", `${hms(a.last_t)} (${a.count} ×)`], ["Meldung", a.text],
      a.lat != null && ["Position", `${a.lat.toFixed(5)}, ${a.lon.toFixed(5)}`],
      ["Status", STATE[a.state] + (a.result ? ", " + RESULT[a.result] : "")]])),
    a.rec ? h("div", {className: "actions"}, review.button(a, "aid")) : "",
    h("label", {htmlFor: "note"}, "Notiz"), note,
    ...(a.state === "closed"
      ? [h("div", {className: "actions"}, btn("Notiz speichern", "closed", a.result, true), btn("Wieder öffnen", "progress"))]
      : [h("div", {className: "actions"},
          a.state === "progress" ? btn("Notiz speichern", "progress", "", true) : btn("Übernehmen", "progress", "", true),
          a.state !== "hold" && btn("Zurückstellen", "hold")),
        h("div", {className: "actions"}, btn("Schließen: echter Alarm", "closed", "real"),
          btn("Schließen: Fehlalarm", "closed", "false"), btn("Schließen: Test", "closed", "test"))]));
}
function openAlarm(a) {
  S.sel = a.id;
  S.filter = a.state === "closed" ? "all" : "open";
  setDay(ymd(new Date(a.t * 1000)), false);
  show("alarms");
}

// ---- mistakes the watchdog has found ---------------------------------------------------
const WATCHING = {off: "aus", wait: "wartet auf das Livebild", load: "lädt die großen Modelle …", watch: "schaut mit", error: "angehalten"};
function drawWatch() {
  const w = S.watch;
  if (!w) return;
  $("watchState").textContent = w.possible ? "nicht möglich" : WATCHING[w.state] || "";
  $("watchState").className = w.state === "watch" ? "good" : w.state === "error" ? "bad" : "";
  drawHitNow();
  const set = (data, text) => guard(async () => { S.watch = await api("watch", data); drawWatch(); toast(text); });
  const key = JSON.stringify([w.on, w.pictures, w.possible]);
  if ($("watchSwitches").dataset.key !== key) {       // not rebuilt every second, or a click could get lost
    $("watchSwitches").dataset.key = key;
    $("watchSwitches").replaceChildren(
      h("button", {"aria-pressed": w.on, disabled: !!w.possible, onclick: set({on: !w.on}, w.on ? "Wächter ausgeschaltet" : "Wächter eingeschaltet")}, w.on ? "Wächter ist an" : "Wächter einschalten"),
      h("button", {"aria-pressed": w.pictures, disabled: !!w.possible, onclick: set({pictures: !w.pictures}, w.pictures ? "Fehlerbilder werden nicht mehr behalten" : "Fehlerbilder werden behalten")},
        w.pictures ? "Fehlerbilder werden behalten" : "Fehlerbilder behalten"));
  }
  $("watchHint").textContent = w.possible || w.error || [w.on && w.checked ? `${num(w.checked)} Bilder geprüft, zuletzt ${num(w.ms)} ms pro Bild${w.card ? "" : " (ohne Grafikkarte, deshalb langsam)"}.` : "",
    w.pictures ? `Fehlerbilder bleiben ${w.picture_days} Tage auf diesem PC. Köpfe und Kennzeichen werden darin noch einmal verpixelt.` : "Es werden keine Bilder gespeichert, nur Text.",
    w.on && S.units.some(u => u.online && !u.live) ? "Am iPhone ist „Livebild an Leitstelle“ aus, deshalb gibt es nichts zu prüfen." : ""].filter(Boolean).join(" ");
}
// ---- hit rate: how much of what is there the phone frames (quality.py) ----------------------
const HIT_KINDS = [["person", "Personen"], ["vehicle", "Fahrzeuge"]];
const HIT_SIZES = [["large", "Nah, groß"], ["medium", "Mittel"], ["small", "Klein, nur grob"]];
const hitRate = ([there, framed]) => there >= 30 ? num(framed / there * 100) + " %" : "–";     // fewer say nothing
const hitBar = (name, kind, v) => h("div", {className: "hbar rate"}, h("span", {}, name),
  h("div", {className: "track"}, h("i", {className: kind, style: {width: (v[0] >= 30 ? v[1] / v[0] * 100 : 0) + "%"}})), h("span", {className: "num"}, `${hitRate(v)} von ${num(v[0])}`));
function drawHitNow() {
  const w = S.watch, n = w && w.on && w.now;
  $("hitNow").textContent = n ? "Letzte Minute: " + HIT_KINDS.map(([k, name]) => `${name} ${n.all[k][0] >= 10 ? num(n.all[k][1] / n.all[k][0] * 100) + " % gefunden" : "kaum zu sehen"}`).join(", ") + "." : "";
}
async function loadHits() {
  const day = S.day, r = await api("quality?day=" + day);
  if (day !== S.day) return;
  const d = r.day, today = day === ymd(new Date());
  $("hitInfo").textContent = d.n ? `${today ? "heute" : `am ${day.slice(8)}.${day.slice(5, 7)}.`} aus ${num(d.n)} Bildern${HIT_KINDS.some(([k]) => d.all[k][0] >= 30) ? "" : ", das ist noch zu wenig für eine Zahl"}` : "";
  $("hitFigures").replaceChildren(...(d.n ? HIT_KINDS.flatMap(([k, name]) => [[hitRate(d.all[k]), `der ${name} gefunden`], [hitRate([d[k].frames[0], d[k].frames[1]]), `der Rahmen für ${name} sind falsch`]])
    .map(([v, n]) => h("div", {}, h("b", {}, v), h("span", {}, n)))
    : [h("p", {className: "empty"}, h("b", {}, today ? "Heute noch nicht gemessen" : "An diesem Tag nicht gemessen"), "Wächter einschalten, am iPhone „Livebild an Leitstelle“ einschalten und ein paar Minuten filmen.")]));
  $("hitNote").hidden = !r.all.n;
  const mode = {eco: "Sparmodus", normal: "Normal"}, group = (title, list, k, least = 2) => list.length >= least ? [h("h3", {}, title), ...list.map(([name, x]) => hitBar(name, k, x.all[k]))] : [];
  $("hitParts").replaceChildren(...(r.all.n ? HIT_KINDS.map(([k, name]) => h("div", {},
    h("h3", {}, `${name} nach Größe, letzte 14 Tage`), ...HIT_SIZES.map(([s, text]) => hitBar(text, k, r.all[k][s])),
    ...group("Nach Licht", ["hell", "dämmrig", "dunkel"].flatMap(l => r.light.filter(x => x.name === l)).map(x => [cap(x.name), x]), k),
    ...group("Nach Modus der App", r.mode.map(x => [mode[x.name], x]), k),
    ...group("Nach App-Version", r.build.map(x => [x.name || "ältere", x]).reverse(), k),
    ...group("Nach Tag", r.days.map(x => [`${x.name.slice(8)}.${x.name.slice(5, 7)}.`, x]).reverse(), k, 1))) : []));
}
async function loadMistakes() {
  guard(loadHits)();
  const day = S.day, r = await api("mistakes?day=" + day);
  S.mistakes = r.mistakes;
  S.mistakeDay = day;
  S.watch = r.watch;
  drawWatch();
  drawMistakes();
}
function drawMistakes() {
  const list = S.mistakes || [], sums = {};
  for (const m of list) if (m.verdict !== "wrong") sums[m.title] = (sums[m.title] || 0) + 1;
  $("mistakeSums").replaceChildren(...Object.entries(sums).sort((a, b) => b[1] - a[1]).map(([t, n]) => h("div", {}, h("b", {}, num(n)), h("span", {}, t))));
  $("mistakeCount").textContent = list.length || "";
  const answer = (m, verdict, text) => h("button", {"aria-pressed": m.verdict === verdict, onclick: guard(async () => {
    Object.assign(m, await api("mistakes/" + m.id, {verdict: m.verdict === verdict ? "" : verdict}));
    drawMistakes();
  })}, text);
  $("mistakeList").replaceChildren(...(list.length ? list.map(m => h("div", {className: "mistake" + (m.verdict === "wrong" ? " off" : "")},
    m.picture ? h("a", {href: `/api/mistakes/${m.id}/picture`, target: "_blank", rel: "noopener"},
      h("img", {src: `/api/mistakes/${m.id}/picture`, alt: "Fehlerbild, verpixelt", loading: "lazy"})) : null,
    h("div", {}, h("div", {className: "r1"}, h("b", {}, m.title), h("time", {}, hms(m.t))), h("div", {}, m.text),
      h("div", {className: "r2"}, mistakeFacts(m))),
    h("div", {className: "actions"}, review.button(m, "mid"), answer(m, "right", "Stimmt"), answer(m, "wrong", "Stimmt nicht"))))
    : [h("p", {className: "empty"}, h("b", {}, "Keine Fehler notiert"), S.watch && S.watch.on ? "Der Wächter meldet sich hier, sobald ihm im Livebild etwas auffällt." : "Schalte oben den Wächter ein und am iPhone das Livebild.")]));
}
function onMistake(uid, m) {
  if (S.mistakes && S.mistakeDay === ymd(new Date(m.t * 1000))) { S.mistakes.unshift(m); if (S.view === "mistakes") drawMistakes(); }
  const t = tiles[uid];
  if (!t) return;
  const [x, y, w, hh] = m.box, e = h("div", {className: "miss" + (y < .07 ? " low" : "")}, h("span", {}, m.title + (m.kind === "plate" ? "" : ": " + label(m.label))));
  Object.assign(e.style, {left: x * 100 + "%", top: y * 100 + "%", width: w * 100 + "%", height: hh * 100 + "%"});
  t.el.append(e);
  setTimeout(() => e.remove(), 4000);
}

// ---- street test: public traffic cameras (roads.py) ------------------------------------------
const ROAD = {off: "aus", wait: "startet gleich", load: "lädt die großen Modelle …", watch: "läuft", rest: "macht Pause", offline: "keine Verbindung", error: "angehalten"};
const ROAD_NAMES = {london: "London", finland: "Finnland"};
let roadSource = {}, roadSums = [];
const rate = ([a, b]) => b >= 10 ? num(a / b * 100) + " %" : "–";         // a handful says nothing
function drawRoads() {
  const r = S.road;
  if (!r) return;
  $("roadState").textContent = r.possible ? "nicht möglich" : ROAD[r.state] || "";
  $("roadState").className = r.state === "watch" ? "good" : r.state === "error" ? "bad" : "";
  $("roadSetup").hidden = r.key || !!r.possible;
  const key = JSON.stringify([r.on, r.key, r.use, r.active, r.possible]);
  if ($("roadSwitches").dataset.key !== key) {        // not rebuilt every second, or a click could get lost
    $("roadSwitches").dataset.key = key;
    $("roadSwitches").replaceChildren(...(r.active.length || r.key ? [h("button", {"aria-pressed": r.on, disabled: !!r.possible, onclick: guard(async () => {
      S.road = await api("roads", {on: !r.on});
      drawRoads();
      toast(r.on ? "Dauertest ausgeschaltet" : "Dauertest eingeschaltet");
    })}, r.on ? "Dauertest ist an" : "Dauertest einschalten"), h("span", {className: "say"}, "Geprüft wird:"), ...Object.entries(ROAD_NAMES).map(([src, name]) => h("button", {
      "aria-pressed": r.active.includes(src), disabled: !!r.possible || src === "london" && !r.key, onclick: guard(async () => {
        S.road = await api("roads", {use: {[src]: !r.use.includes(src)}});
        drawRoads();
        toast(name + (S.road.use.includes(src) ? " ist dabei" : " wird ausgelassen"));
      })}, name))] : []));
  }
  $("roadHint").textContent = r.possible || (r.error ? r.error + " " : "") + (r.on ? [r.why ? r.why + "." : "", r.n ? `${num(r.n)} ${r.n === 1 ? "Durchgang" : "Durchgänge"} seit dem Start des Servers, zuletzt ${num(r.ms / 1000, 1)} s Rechenzeit.` : ""].filter(Boolean).join(" ") : "");
  for (const c of Object.values(roadCams)) if (c.road && !r.clips[c.src]) c.set(null);
  drawRoadView();
}
// Both sources side by side, or one alone and larger. What is left out here is still being tested.
function drawRoadView() {
  const r = S.road, here = r.on ? r.active : [], both = here.length > 1;
  const view = both && here.includes(localStorage.roadView) ? localStorage.roadView : both ? "both" : here[0];
  $("roadView").hidden = !both;
  const key = JSON.stringify([view, here]);
  if ($("roadView").dataset.key !== key) {
    $("roadView").dataset.key = key;
    $("roadView").replaceChildren(h("span", {className: "say"}, "Anzeigen:"), ...[["both", "Beide"], ["london", "Nur London"], ["finland", "Nur Finnland"]].map(([v, name]) =>
      h("button", {"aria-pressed": v === view, onclick: () => { localStorage.roadView = v; drawRoadView(); }}, name)));
    $("roadNow").className = view === "both" ? "both" : "";
    $("roadNow").hidden = !here.length;
    for (const c of Object.values(roadCams)) {
      c.el.hidden = !here.includes(c.src) || view !== "both" && view !== c.src;
      c.frame();
    }
    drawRoadSums();
  }
}
const roadBar = (name, v) => h("div", {className: "hbar rate"}, h("span", {}, name),
  h("div", {className: "track"}, h("i", {style: {width: (v[1] >= 10 ? v[0] / v[1] * 100 : 0) + "%"}})), h("span", {className: "num"}, `${rate(v)} von ${num(v[1])}`));
function drawRoadSums() {
  const alone = Object.values(roadCams).filter(c => !c.el.hidden), shown = roadSums.filter(s => alone.length !== 1 || !S.road.on || S.road.active.length < 2 || alone[0].src === s.src);
  $("roadSources").className = shown.length > 1 ? "split even" : "";
  $("roadSources").replaceChildren(...shown.map(s => h("section", {className: "panel"},
    h("h2", {}, s.name + " ", h("span", {}, s.src === "london" ? "bewegt, aber nur 352 × 288 Punkte" : "scharf mit 1280 × 720 Punkten, Einzelbilder")),
    h("h3", {}, "Nach Größe, letzte 14 Tage"), roadBar("Fahrzeuge groß", s.all.large), roadBar("Fahrzeuge klein", s.all.small), roadBar("Personen", s.all.person),
    h("h3", {}, "Alle Fahrzeuge nach Licht"), ...s.light.map(d => roadBar(cap(d.light), d.vehicle)),
    h("h3", {}, "Alle Fahrzeuge nach Tag"), ...s.days.map(d => roadBar(`${d.day.slice(8)}.${d.day.slice(5, 7)}.`, d.vehicle)).reverse())));
  $("roadSizes").hidden = !shown.length;
}
async function loadRoads() {
  const r = await api("roads");
  S.road = r.info;
  drawRoads();
  const t = r.today;
  $("roadFigures").replaceChildren(...(t.clips ? [...r.sources.filter(s => s.today.clips).map(s => [rate(s.today.vehicle), `der Fahrzeuge heute in ${s.name} erkannt (geschätzt)`]),
    [num(t.clips), "Clips und Bilder heute geprüft"], [num(t.found), "Fehler heute notiert"]].map(([v, n]) => h("div", {}, h("b", {}, v), h("span", {}, n))) : []));
  roadSums = r.sources;
  drawRoadSums();
  $("roadLogPanel").hidden = !r.mistakes.length;
  $("roadCount").textContent = r.mistakes.length || "";
  $("roadLog").replaceChildren(...r.mistakes.map(m => roadRow(m, `${m.place} · ${mistakeFacts(m)}`, m.rec ? h("div", {className: "actions"}, review.button(m, "mid")) : "")));
  roadSource = r.source;
  await Promise.all(Object.values(roadCams).filter(c => S.road.on && S.road.clips[c.src] && (!c.road || c.road.n !== S.road.clips[c.src])).map(async c => c.set(await api("roads/clip?src=" + c.src))));
}
const mistakeFacts = m => [`${num(m.conf * 100)} % sicher`, m.seconds == null ? "Einzelbild" : `${num(m.seconds, 1)} s lang gesehen`, `${m.px[0]} × ${m.px[1]} Punkte groß`, m.light < .22 ? "dunkel" : m.light < .35 ? "dämmrig" : "hell"].join(" · ");
const roadRow = (m, more, ...kids) => h("div", {}, h("div", {className: "r1"}, h("b", {}, m.text), h("time", {}, hm(m.t))), h("div", {className: "r2"}, more), ...kids);
// One source: its newest clip or pictures with the frames of both opinions, and what was missed there.
function roadCam(src) {
  const still = src === "finland", boxes = {}, c = {src, road: null, at: 0, paused: false, tick: 0};
  const place = h("h2"), img = h("img", {alt: "Verkehrskamera, Personen verpixelt"}), layer = h("div", {className: "roadBoxes"}), screen = h("div", {className: "roadScreen"}, img, layer);
  const play = h("button", {onclick: () => { c.paused = !c.paused; c.frame(); }}), source = h("p", {className: "hint"}), sums = h("dl"), found = h("div", {className: "rows"});
  const next = h("button", {onclick: guard(async () => {
    if (still && c.road && c.at < c.road.frames.length - 1) { c.at++; c.tick = 0; c.frame(); return; }
    S.road = await api("roads", {next: src});
    toast(`${ROAD_NAMES[src]}: Die nächste Kamera kommt gleich`);
  })}, "Nächste Kamera");
  const wait = h("p", {className: "empty"}, h("b", {}, ROAD_NAMES[src]), "Die ersten Bilder kommen gleich.");
  const now = h("section", {className: "panel"}, place, screen, h("div", {className: "legendRow"}, h("span", {}, h("i", {className: "key found"}), "vom schnellen Modell erkannt"), h("span", {}, h("i", {className: "key lost"}), "übersehen"),
      h("span", {}, h("i", {className: "key maybe"}), "vielleicht übersehen")),
    h("div", {className: "actions"}, play, next), source);
  const facts = h("section", {className: "panel"}, h("h2", {}, still ? "In diesen Bildern" : "In diesem Clip"), sums, found);
  c.el = h("div", {className: "roadCam"}, h("section", {className: "panel"}, wait), now, facts);
  const said = ([seen, hit]) => seen >= .5 ? `etwa ${num(hit)} von ${num(seen)} ${still ? "" : "Mal "}erkannt` : "keine zu sehen";
  c.set = clip => {
    c.road = clip;
    c.at = 0;
    c.draw();
  };
  c.draw = () => {
    const road = c.road, s = roadSource[src];
    c.el.firstChild.hidden = !!road;
    now.hidden = facts.hidden = !road;
    if (!road) return;
    source.replaceChildren(...(s ? [s.text + " ", h("a", {href: s.url, target: "_blank", rel: "noreferrer"}, still ? "Lizenz" : "Bedingungen")] : []));
    sums.replaceChildren(...dl([...(still ? [["Kameras", `${num(road.pics)} geprüft`]] : []), ["Fahrzeuge", said(road.sums.vehicle)], ["davon groß", said(road.big.vehicle)], ["Personen", said(road.sums.person)],
      ...(still ? [] : [["Licht", road.light < .22 ? "dunkel" : road.light < .35 ? "dämmrig" : "hell"]])]));
    const answer = (m, verdict, text) => h("button", {"aria-pressed": m.verdict === verdict, onclick: guard(async () => {
      Object.assign(m, await api("mistakes/" + m.id, {verdict: m.verdict === verdict ? "" : verdict}));
      if (c.road === road) c.draw();
    })}, text);
    found.replaceChildren(...(road.found.length ? road.found.map(m => roadRow(m, (still ? m.place + " · " : "") + mistakeFacts(m), h("div", {className: "actions"},
      h("button", {onclick: () => { c.at = m.at; c.paused = true; c.frame(); screen.scrollIntoView({block: "nearest"}); }}, "Zeigen"), answer(m, "right", "Stimmt"), answer(m, "wrong", "Stimmt nicht"))))
      : [h("p", {className: "empty"}, h("b", {}, "Kein sicherer Fehler"), "Hier stehen nur Fehler, bei denen beide großen Modelle sicher sind" + (still ? "" : " und die länger dauern") + ". Rahmen, die nur wahrscheinlich stimmen, siehst du im Bild, und sie zählen oben mit.")]));
    c.frame();
  };
  c.frame = () => {
    const road = c.road;
    play.textContent = c.paused ? "Abspielen" : "Anhalten";
    if (!road || c.el.hidden) return;
    const f = road.frames[c.at % road.frames.length], seen = new Set(), size = f.size || road.size;
    place.replaceChildren((f.place || road.place) + " ", h("span", {}, still ? `Finnland, Bild ${c.at % road.frames.length + 1} von ${road.frames.length}, geladen um ${hm(road.t)} Uhr` : `London, geladen um ${hm(road.t)} Uhr`));
    Object.assign(screen.style, {aspectRatio: size.join("/"), maxWidth: `calc(var(--tall)*${size[0] / size[1]})`});
    img.src = "data:image/jpeg;base64," + f.jpeg;
    const put = (id, cls, [x, y, w, hh], text) => {
      seen.add(id);
      const b = boxes[id] || (boxes[id] = layer.appendChild(h("div", {}, h("span"))));
      b.className = cls + (y < .07 ? " low" : "");
      Object.assign(b.style, {left: x * 100 + "%", top: y * 100 + "%", width: w * 100 + "%", height: hh * 100 + "%"});
      b.firstChild.textContent = text;
      b.firstChild.hidden = w < .07;                    // far away: the frame alone says enough
    };
    for (const i of f.shown) put(`${road.n}-${still ? c.at : ""}-${i.id}`, "box " + i.kind, i.box, label(i.label));
    f.missed.forEach((m, k) => put("miss" + k, m.sure ? "miss" : "miss maybe", m.box, label(m.label) + (m.sure ? " übersehen" : "?")));
    for (const id of Object.keys(boxes)) if (!seen.has(id)) { boxes[id].remove(); delete boxes[id]; }
  };
  c.step = () => {
    if (!c.road || c.paused || c.el.hidden || still && ++c.tick % 15) return;           // single pictures stay for three seconds
    c.at = (c.at + 1) % c.road.frames.length;
    c.frame();
  };
  c.draw();
  return c;
}
const roadCams = Object.fromEntries(Object.keys(ROAD_NAMES).map(src => [src, roadCam(src)]));
$("roadNow").append(...Object.values(roadCams).map(c => c.el));
setInterval(() => {
  if (S.view === "roads" && !document.hidden) for (const c of Object.values(roadCams)) c.step();
}, 200);
$("roadKey").onsubmit = ev => {
  ev.preventDefault();
  guard(async () => {
    S.road = await api("roads", {key: $("roadSecret").value, agreed: $("roadAgreed").checked, on: true});
    $("roadSecret").value = "";
    drawRoads();
    toast("Dauertest eingeschaltet");
  })();
};

// ---- day strip ---------------------------------------------------------------------
const tip = $("tip");
function tipOn(el, text) {
  el.addEventListener("pointermove", e => {
    tip.textContent = text;
    tip.hidden = false;
    tip.style.left = Math.min(e.clientX + 12, innerWidth - tip.offsetWidth - 8) + "px";
    tip.style.top = Math.max(4, e.clientY - tip.offsetHeight - 10) + "px";
  });
  el.addEventListener("pointerleave", () => { tip.hidden = true; });
  return el;
}
function drawStrip(box, d) {
  const W = box.clientWidth, base = 52, sum = Array(96).fill(0), now = Date.now() / 1000;
  if (!W) return;
  for (const r of d.slots) if (r.kind !== "object" && r.slot >= 0 && r.slot < 96) sum[r.slot] += r.n;
  const max = Math.max(4, ...sum), w = W / 96, x = t => (t - d.start) / (d.end - d.start) * W;
  const svg = s("svg", {viewBox: `0 0 ${W} 74`, role: "img", "aria-label": "Aktivität und Alarme über den Tag"});
  sum.forEach((n, i) => {
    const hh = n / max * 32;
    if (n) svg.append(s("rect", {x: i * w + 1, y: base - hh, width: Math.max(1, w - 2), height: hh, class: "fa"}));
    svg.append(tipOn(s("rect", {x: i * w, y: 0, width: w, height: base, class: "hit"}),
      `${two(Math.floor(i / 4))}:${two(i % 4 * 15)} Uhr\n${n} neu erkannt`));
  });
  svg.append(s("line", {x1: 0, x2: W, y1: base, y2: base, class: "axis"}));
  for (let i = 0; i <= 24; i += W < 500 ? 6 : 3)
    svg.append(s("text", {x: i / 24 * W, y: 70, "text-anchor": i === 0 ? "start" : i === 24 ? "end" : "middle"}, two(i) + ":00"));
  if (now < d.end) svg.append(s("line", {x1: x(now), x2: x(now), y1: 0, y2: base, class: "now"}));
  for (const a of d.alarms) {
    const m = s("rect", {x: x(a.t) - 4, y: 2, width: 8, height: 13, rx: 2, class: "mark s" + a.severity});
    m.addEventListener("click", () => openAlarm(a));
    svg.append(tipOn(m, `${hm(a.t)} Uhr, ${kind(a)}`));
  }
  box.replaceChildren(svg);
}
const loadLive = guard(async () => { S.live = await api("day"); drawLiveDay(); });
function drawLiveDay() {
  if (!S.live || S.view !== "live") return;
  drawStrip($("liveTimeline"), S.live);
  $("liveAlarms").replaceChildren(...(S.live.alarms.length ? S.live.alarms.slice(0, 12).map(a => alarmRow(a, () => openAlarm(a)))
    : [h("p", {className: "empty"}, "Heute noch keine Alarme")]));
}
setInterval(() => { if (S.view === "live" && S.ws && S.ws.readyState === 1) loadLive(); }, 30000);

// ---- search --------------------------------------------------------------------------
function options(sel, values, name) {
  const keep = sel.value;
  sel.replaceChildren(h("option", {value: ""}, "Alle"), ...values.map(v => h("option", {value: v}, name(v))));
  sel.value = values.includes(keep) ? keep : "";
}
let searchNo = 0;
async function loadSearch() {
  const no = ++searchNo;
  const r = await api("search?" + new URLSearchParams({day: S.day, kind: $("sKind").value, label: $("sLabel").value,
    color: $("sColor").value, q: $("sText").value, start: $("sStart").value, end: $("sEnd").value}));
  if (no !== searchNo) return;
  options($("sLabel"), r.labels, label);
  options($("sColor"), r.colors, color);
  $("sColor").disabled = $("sKind").value !== "vehicle";
  $("searchInfo").textContent = `${r.total} Treffer${r.total > r.hits.length ? `, gezeigt werden die neuesten ${r.hits.length}` : ""}. Die Suche gilt immer für einen Tag. Personen und Kennzeichen sind nicht durchsuchbar.`;
  $("results").replaceChildren(...r.hits.map(x => {
    const i = x.info || {}, c = (i.color || "").toLowerCase();
    const name = [i.make, i.model].filter(v => v && v.toLowerCase() !== "unknown").join(" ");
    return h("article", {className: "card"},
      x.crop ? h("img", {src: `/api/crop/${encodeURIComponent(x.session)}/${x.track}`, alt: "Fahrzeugbild, verpixelt", loading: "lazy"})
        : h("div", {className: "noimg"}, "Kein Bild"),
      h("div", {}, h("b", {}, name || label(x.label)),
        h("p", {}, [x.code, name && label(x.label), c && c !== "unknown" && color(c)].filter(Boolean).join(" · ")),
        h("p", {}, `${hms(x.first_seen)} bis ${hms(x.last_seen)}${x.min_dist_m != null ? `, ab ca. ${num(x.min_dist_m)} m` : ""}`)));
  }));
}
let typing;
$("searchForm").onsubmit = e => { e.preventDefault(); guard(loadSearch)(); };
$("searchForm").addEventListener("change", guard(loadSearch));
$("searchForm").addEventListener("reset", () => setTimeout(guard(loadSearch)));
$("sText").oninput = () => { clearTimeout(typing); typing = setTimeout(guard(loadSearch), 300); };

// ---- statistics ------------------------------------------------------------------------
let stats;
async function loadStats() { stats = await api("day?day=" + S.day); drawStats(); }
function bars(el, rows, none) {
  const max = Math.max(1, ...rows.map(r => r[1]));
  el.replaceChildren(...(rows.length ? rows.map(([n, v]) => h("div", {className: "hbar"}, h("span", {}, n),
    h("i", {style: {width: v / max * 100 + "%"}}), h("span", {className: "num"}, num(v)))) : [h("p", {className: "empty"}, none)]));
}
function drawStats() {
  const d = stats, hours = Array.from({length: 24}, () => ({vehicle: 0, person: 0})), kinds = {};
  let objects = 0;
  for (const r of d.slots) {
    const b = hours[Math.floor(r.slot / 4)];
    if (r.kind === "object") objects += r.n; else if (b && r.kind in b) b[r.kind] += r.n;
  }
  for (const a of d.alarms) kinds[kind(a)] = (kinds[kind(a)] || 0) + 1;
  const total = k => hours.reduce((n, b) => n + b[k], 0);
  const closed = d.alarms.filter(a => a.result === "real" || a.result === "false"), wrong = closed.filter(a => a.result === "false").length;
  $("figures").replaceChildren(...[[num(total("vehicle")), "Fahrzeuge"], [num(total("person")), "Personen (nur gezählt)"],
    [num(objects), "Objekte"], [num(d.alarms.length), "Alarme"], [closed.length ? num(wrong / closed.length * 100) + " %" : "–", "davon Fehlalarme (bewertet)"],
    [span(d.active_s), "Kamera aktiv"]].map(([v, t]) => h("div", {}, h("b", {}, v), h("span", {}, t))));
  $("legend").replaceChildren(h("span", {}, h("i", {className: "key vehicle"}), "Fahrzeuge"), h("span", {}, h("i", {className: "key person"}), "Personen"));
  drawHours(hours);
  bars($("classes"), d.labels.map(l => [label(l.label), l.n]), "Keine Fahrzeuge an diesem Tag");
  bars($("kinds"), Object.entries(kinds).sort((a, b) => b[1] - a[1]), "Keine Alarme an diesem Tag");
  $("hourTable").replaceChildren(h("tr", {}, ...["Stunde", "Fahrzeuge", "Personen"].map(t => h("th", {}, t))),
    ...hours.map((b, i) => h("tr", {}, h("td", {}, two(i) + ":00"), h("td", {}, num(b.vehicle)), h("td", {}, num(b.person)))));
}
function drawHours(hours) {
  const box = $("hours"), W = box.clientWidth, H = 230, L = 34, floor = H - 24, w = (W - L) / 24;
  const top = Math.max(4, ...hours.map(b => Math.max(b.vehicle, b.person))), raw = top / 4, mag = 10 ** Math.floor(Math.log10(raw));
  const step = Math.max(1, [1, 2, 5, 10].map(m => m * mag).find(v => v >= raw)), max = Math.ceil(top / step) * step;
  const y = v => floor - v / max * (floor - 10), bw = Math.min(14, w / 2 - 2);
  const svg = s("svg", {viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Neu erkannte Fahrzeuge und Personen pro Stunde"});
  for (let v = 0; v <= max; v += step)
    svg.append(s("line", {x1: L, x2: W, y1: y(v), y2: y(v), class: "axis"}), s("text", {x: L - 8, y: y(v) + 4, "text-anchor": "end"}, num(v)));
  hours.forEach((b, i) => {
    const mid = L + i * w + w / 2;
    for (const [v, c, x] of [[b.vehicle, "fv", mid - bw - 1], [b.person, "fp", mid + 1]]) if (v) {
      const r = Math.min(4, bw / 2, floor - y(v));
      svg.append(s("path", {class: c, d: `M${x} ${floor}V${y(v) + r}q0 ${-r} ${r} ${-r}h${bw - 2 * r}q${r} 0 ${r} ${r}V${floor}z`}));
    }
    svg.append(tipOn(s("rect", {x: L + i * w, y: 0, width: w, height: floor, class: "hit"}),
      `${two(i)} bis ${two(i + 1)} Uhr\n${b.vehicle} Fahrzeuge\n${b.person} Personen`));
    if (i % (W < 600 ? 6 : 2) === 0) svg.append(s("text", {x: mid, y: H - 6, "text-anchor": "middle"}, two(i)));
  });
  box.replaceChildren(svg);
}

// ---- system ------------------------------------------------------------------------------
function drawDevices() {
  $("devices").replaceChildren(...(S.units.length ? S.units.map(u => h("div", {},
    h("div", {className: "r1"}, h("b", {}, u.name), h("span", {className: "status" + (u.online ? " on" : "")}, u.online ? "Verbunden" : "Keine Daten")),
    h("div", {className: "r2"}, [u.device, "seit " + hm(u.since) + " Uhr", u.battery != null && `Akku ${num(u.battery * 100)} %`,
      THERMAL[u.thermal] && "Temperatur " + THERMAL[u.thermal].toLowerCase(), u.live ? "Livebild erlaubt" : "Livebild aus"].filter(Boolean).join(" · "))))
    : [h("p", {className: "empty"}, "Kein iPhone verbunden")]));
}
const KEEP = {0: "Nie", 24: "Nach 24 Stunden", 72: "Nach 72 Stunden", 168: "Nach 7 Tagen", 720: "Nach 30 Tagen"};
async function loadSystem() {
  const d = await api("system"), when = (t, timeStyle) => new Date(t * 1000).toLocaleString("de-DE", {dateStyle: "short", timeStyle});
  drawDevices();
  $("server").replaceChildren(...dl([["Läuft seit", when(d.started, "short")], ["Datenbank", bytes(d.db_bytes)],
    ["Fahrzeugbilder", `${num(d.crops)} (${bytes(d.crops_bytes)})`], ["Freier Speicher", bytes(d.disk_free)],
    ["Älteste Daten", d.oldest ? when(d.oldest, "short") : "–"],
    ["Fahrzeugerkennung über Claude", d.vision ? `an, heute ${d.vision_calls} von ${d.vision_max}` : "aus"],
    ["Wetter, Ort und Himmel", d.lookups ? "an" : "aus"]]));
  $("retentionAsk").replaceChildren();
  $("retention").replaceChildren(...d.retention_choices.map(hrs => h("button", {"aria-pressed": hrs === d.retention_h,
    onclick: guard(() => askRetention(hrs, d.retention_h))}, KEEP[hrs])));
  $("auditState").textContent = d.audit_ok ? "unverändert" : "wurde nachträglich verändert";
  $("auditState").className = d.audit_ok ? "good" : "bad";
  $("audit").replaceChildren(h("tr", {}, ...["Zeit", "Wer", "Was", "Details"].map(t => h("th", {}, t))),
    ...d.audit.map(a => h("tr", {}, h("td", {}, when(a.t, "medium")), h("td", {}, a.actor), h("td", {}, a.action), h("td", {}, a.detail))));
}
async function askRetention(hours, now) {
  const ask = $("retentionAsk");
  if (hours === now) return ask.replaceChildren();
  const save = guard(async () => {
    const r = await api("retention", {hours});
    toast(r.deleted ? `${num(r.deleted)} Einträge gelöscht` : "Gespeichert");
    await loadSystem();
  });
  const {affected} = await api("retention?hours=" + hours);
  if (!affected) return save();
  ask.replaceChildren(h("b", {}, `Dabei werden sofort ${num(affected)} Einträge endgültig gelöscht.`),
    h("button", {className: "primary", onclick: save}, "Löschen und speichern"), h("button", {onclick: () => ask.replaceChildren()}, "Abbrechen"));
}

// ---- app frame -------------------------------------------------------------------------------
const TITLES = {live: "Live", alarms: "Alarme", review: "Prüfplatz", agents: "Agents", mistakes: "Fehler", roads: "Teststraßen", search: "Suche", stats: "Auswertung", system: "System"};
const LOAD = {live: loadLive, alarms: guard(loadAlarms), review: guard(() => review.load()), agents: guard(() => loadAgents()), mistakes: guard(loadMistakes), roads: guard(loadRoads), search: guard(loadSearch), stats: guard(loadStats), system: guard(loadSystem)};
const navButtons = document.querySelectorAll("nav [data-view]");
function show(view) {
  S.view = view;
  tip.hidden = true;
  for (const v of Object.keys(TITLES)) $(v).hidden = v !== view;
  for (const b of navButtons) if (b.dataset.view === view) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  $("title").textContent = TITLES[view];
  if (view !== "review") review.leave();
  $("dayPick").hidden = ["live", "system", "roads", "agents", "review"].includes(view);
  watch();
  LOAD[view]();
}
function setDay(day, load = true) {
  const today = ymd(new Date());
  S.day = day;
  $("day").value = day;
  $("day").max = today;
  $("dayNext").disabled = day >= today;
  if (load) LOAD[S.view]();
}
const shift = n => { const d = new Date(S.day + "T12:00"); d.setDate(d.getDate() + n); setDay(ymd(d)); };
$("dayPrev").onclick = () => shift(-1);
$("dayNext").onclick = () => shift(1);
$("day").onchange = e => { if (e.target.value) setDay(e.target.value); };
for (const b of navButtons) b.onclick = () => show(b.dataset.view);
let sizing;
addEventListener("resize", () => {
  clearTimeout(sizing);
  sizing = setTimeout(() => { drawLiveDay(); if (S.view === "stats" && stats) drawStats(); }, 120);
});
const tick = () => {
  const d = new Date();
  $("clock").textContent = d.toLocaleDateString("de-DE", {weekday: "short", day: "numeric", month: "short"}) + ", " + d.toLocaleTimeString("de-DE");
};
setInterval(tick, 1000);

function start() {
  $("app").hidden = false;
  tick();
  drawSound();
  setDay(S.day, false);
  drawInView();
  connect();
  show(S.view);
}
(async () => {
  const asked = new URLSearchParams(location.hash.slice(1)), code = asked.get("k"), rec = asked.get("rec") || "";      // #k= one-time code, #v= area, #rec= recording
  if (location.hash) history.replaceState(null, "", "/");
  if (code) try { return await login(code); } catch (e) { /* used or expired code: normal login below */ }
  const res = await fetch("/api/alarms");
  if (!res.ok) return showLogin();
  start();
  if (/^[\w-]+$/.test(rec)) review.open(rec); else if (Object.hasOwn(TITLES, asked.get("v"))) show(asked.get("v"));
})();
