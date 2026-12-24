"use strict";
// The page "Agents": a camera for everyone who trains, checks or tests on this PC (server/crew.py). Only looks, changes nothing.
const crew = {info: null, pick: "", shots: {}, asked: {}, tape: null, still: false, timer: 0};     // tape: a kept moment is shown instead of the newest

const STATES = {work: "arbeitet", rest: "macht Pause", sleep: "schläft", failed: "angehalten"};
const THINGS = {firearm: "Schusswaffe", knife: "Messer", axe: "Axt", bat: "Schläger", scissors: "Schere", phone: "Handy", camera: "Kamera", tripod: "Stativ", umbrella: "Regenschirm",
  instrument: "Instrument", tool: "Werkzeug", stick: "Stock", small: "Kleinteil", face: "Gesicht", plate: "Kennzeichen",
  boat: "Boot", "fire hydrant": "Hydrant", "parking meter": "Parkuhr", sheep: "Schaf", cow: "Kuh", elephant: "Elefant", bear: "Bär", zebra: "Zebra", giraffe: "Giraffe", tie: "Krawatte", frisbee: "Frisbee",
  skis: "Ski", snowboard: "Snowboard", "sports ball": "Ball", "baseball bat": "Schläger", "baseball glove": "Handschuh", skateboard: "Skateboard", surfboard: "Surfbrett", "tennis racket": "Tennisschläger",
  bottle: "Flasche", "wine glass": "Weinglas", cup: "Becher", fork: "Gabel", spoon: "Löffel", bowl: "Schüssel", banana: "Banane", apple: "Apfel", sandwich: "Brot", broccoli: "Brokkoli", carrot: "Karotte",
  "hot dog": "Hotdog", pizza: "Pizza", donut: "Donut", cake: "Kuchen", chair: "Stuhl", couch: "Sofa", "potted plant": "Pflanze", bed: "Bett", "dining table": "Tisch", toilet: "Toilette", tv: "Bildschirm",
  laptop: "Laptop", mouse: "Maus", remote: "Fernbedienung", keyboard: "Tastatur", "cell phone": "Handy", microwave: "Mikrowelle", oven: "Ofen", toaster: "Toaster", sink: "Waschbecken", refrigerator: "Kühlschrank",
  book: "Buch", clock: "Uhr", vase: "Vase", "teddy bear": "Teddy", "hair drier": "Föhn", toothbrush: "Zahnbürste"};
const MARKS = {right: "richtig gefunden", missed: "übersehen", wrong: "falsch gemeldet", extra: "gefunden, aber von niemandem markiert", other: "als harmlos erkannt", mark: "von Menschen markiert"};
const HINTS = {
  fetch: "Er holt sich Bilder, die er noch nie gesehen hat. Die blauen Rahmen haben Menschen eingezeichnet. Das ist die Lösung, mit der er sich später vergleicht.",
  search: "Er schaut sich jedes neue Bild an und vergleicht sein Ergebnis mit der Lösung. Wo er etwas übersieht oder falsch meldet, wird das Bild zur Übung.",
  fill: "Menschen haben auf diesen Bildern nicht alles eingezeichnet. Damit er andere Dinge nicht verlernt oder verwechselt, trägt ein großes, genaueres Modell den Rest ein.",
  spoil: "Damit er auch mit schlechten Bildern klarkommt, wird die Hälfte absichtlich verwackelt, abgedunkelt oder verkleinert.",
  learn: "Er übt. Oft sind dabei mehrere Fotos zu einem Bild zusammengesetzt, damit er viele Dinge auf einmal sieht. Nach jedem Bild ändert er sich ein kleines Stück.",
  check: "Die Prüfung: Bilder, aus denen er nie gelernt hat. Nur wenn das neue Modell hier klar besser ist, ersetzt es das alte.",
  watch: ""};
const word = l => THINGS[l] || label(l);

/** One picture with its frames and, over it, the places that mattered most for the decision. */
function shot(v, words, small) {
  const img = h("img", {alt: v.title || "", src: "data:image/jpeg;base64," + v.jpeg}), box = h("div", {className: "shot" + (v.heat && !small && localStorage.gaze !== "0" ? " gaze" : "")}, img);
  box.style.aspectRatio = v.w + "/" + v.h;
  if (small) return box;
  if (v.heat) {
    const c = h("canvas", {width: v.heat.w, height: v.heat.h}), p = c.getContext("2d"), d = p.createImageData(v.heat.w, v.heat.h);
    v.heat.v.forEach((x, k) => d.data.set([255, 60 + 1.75 * x, 20, 2.3 * x], 4 * k));              // dark orange to yellow
    p.putImageData(d, 0, 0);
    box.append(c);
  }
  // Large things first, so that small ones on top of them can still be read.
  for (const [state, name, sure, x, y, w, hh] of [...v.boxes].sort((a, b) => b[5] * b[6] - a[5] * a[6])) {
    const b = h("div", {className: "find " + state + (y < .07 ? " low" : "") + (x > .6 ? " east" : "")}, w > .06 && h("span", {}, word(name) + (sure ? ` ${num(sure * 100)} %` : "")));
    Object.assign(b.style, {left: x * 100 + "%", top: y * 100 + "%", width: w * 100 + "%", height: hh * 100 + "%"});
    box.append(b);
  }
  return box;
}

const chosen = () => {
  const all = crew.info.agents;
  return all.find(a => a.id === crew.pick) || all.find(a => a.learns && (a.state === "work" || a.state === "rest")) || all.filter(a => a.seen && a.learns).sort((a, b) => b.t - a.t)[0] || all.find(a => a.state === "work") || all[0];
};

async function loadAgents() {
  crew.info = await api("agents");
  drawCrew();
  // The newest picture of everyone who has a new one. A moment that somebody is just looking at stays.
  await Promise.all(crew.info.agents.filter(a => a.seen && crew.asked[a.id] !== a.seen).map(async a => {
    crew.asked[a.id] = a.seen;
    try {
      crew.shots[a.id] = await api("agents/moment?agent=" + a.id);
    } catch (e) { crew.asked[a.id] = 0; return; }
    drawThumb(a.id);
    if (chosen().id === a.id && !crew.tape) drawCamera();
  }));
}

const lamps = {};
function drawCrew() {
  const now = chosen(), n = crew.info.next;
  $("crewNext").textContent = crew.info.agents.some(a => a.learns && (a.state === "work" || a.state === "rest")) ? "" : n ? `Gerade trainiert niemand. Das nächste Training beginnt am ${n.slice(0, 6)} um ${n.slice(11)} Uhr. Bis dahin siehst du Aufzeichnungen vom letzten Mal.` : "Gerade trainiert niemand.";
  for (const a of crew.info.agents) {
    const t = lamps[a.id] || (lamps[a.id] = newLamp(a));
    t.el.setAttribute("aria-pressed", a.id === now.id);
    t.el.className = "lamp " + a.state;
    t.state.textContent = STATES[a.state];
    t.text.textContent = a.rests || (a.learns && a.state === "sleep" ? a.last ? `Zuletzt trainiert am ${day(a.last)}` : "Hat noch nicht trainiert" : a.text || "");
    if (!crew.shots[a.id]) t.pic.textContent = "kein Bild";
    t.bar.hidden = !(a.state === "work" && a.of);
    t.bar.firstChild.style.width = Math.min(100, a.of ? a.n / a.of * 100 : 0) + "%";
  }
  if (!crew.tape) drawCamera(true);
  drawFacts(now);
}
const day = d => `${d.slice(8)}.${d.slice(5, 7)}.`;
function newLamp(a) {
  const t = {pic: h("div", {className: "thumb"}), state: h("span"), text: h("p"), bar: h("div", {className: "bar2"}, h("i"))};
  t.el = h("button", {onclick: () => { crew.pick = a.id; crew.tape = null; stopTape(); drawCrew(); drawCamera(); }}, t.pic, h("div", {className: "who"}, h("b", {}, a.name), t.state), t.text, t.bar);
  $("crew").append(t.el);
  return t;
}
function drawThumb(id) {
  const m = crew.shots[id], v = m && m.views && m.views[m.views.length - 1];
  if (v && lamps[id]) lamps[id].pic.replaceChildren(shot(v, null, true));
}

/** The big screen. frameOnly: just the words around it, the picture is still the same. */
function drawCamera(frameOnly) {
  const a = chosen(), m = crew.tape || crew.shots[a.id], live = !crew.tape && (a.state === "work" || a.state === "rest") && !!m;
  $("camName").replaceChildren(a.name + " ", h("span", {}, a.job));
  $("camLive").className = "live" + (live ? " on" : "");
  $("camLive").textContent = !m ? "" : live ? a.trial ? "LIVE, Probelauf" : "LIVE" : `Aufzeichnung${m.trial ? " eines Probelaufs" : ""}, ${typeof m.seen === "number" ? stamp(m.seen) : ""}`;
  const same = frameOnly && $("camScreen").dataset.key === key(a, m);
  if (!same) {
    $("camScreen").dataset.key = key(a, m);
    $("camScreen").className = m && m.views.length > 1 ? "two" : "";
    $("camScreen").replaceChildren(...(m && m.views.length ? m.views.map(v => h("figure", {}, shot(v, m.words), h("figcaption", {}, v.title)))
      : [h("p", {className: "empty"}, h("b", {}, a.learns ? "Noch keine Bilder" : a.text), a.learns ? "Sobald dieser Agent das nächste Mal trainiert, siehst du hier jedes Bild, an dem er arbeitet." : a.id === "watch" ? "Schalte unter „Fehler“ den Wächter ein und am iPhone „Livebild an Leitstelle“. Dann siehst du hier, was er prüft." : "Hier erscheinen die Bilder der Straßenkameras, sobald der Dauertest läuft.")]));
    const used = new Set((m ? m.views : []).flatMap(v => v.boxes.map(b => b[0]))), heat = m && m.views.some(v => v.heat);
    $("camLegend").replaceChildren(...Object.keys(MARKS).filter(k => used.has(k)).map(k => h("span", {}, h("i", {className: "swatch " + k}), (m.words || MARKS)[k] || MARKS[k])),
      ...(heat ? [h("button", {"aria-pressed": localStorage.gaze !== "0", onclick: () => { localStorage.gaze = localStorage.gaze === "0" ? "1" : "0"; $("camScreen").dataset.key = ""; drawCamera(); }}, "Blick zeigen")] : []));
    $("camHint").textContent = m ? [HINTS[m.step] || "", heat && localStorage.gaze !== "0" ? "Gelb leuchten die Stellen, die bei seiner Entscheidung am meisten gezählt haben." : ""].filter(Boolean).join(" ") : "";
  }
  drawTape(a);
}
const key = (a, m) => a.id + (m ? m.seen : "") + (crew.tape ? "tape" : "");
const stamp = t => { const d = new Date(t * 1000); return (ymd(d) === ymd(new Date()) ? "" : `${two(d.getDate())}.${two(d.getMonth() + 1)}. `) + hm(t) + " Uhr"; };

// The kept moments of the last training, to look through or to play.
function drawTape(a) {
  const kept = a.kept || [], r = $("tapeAt");
  $("camTape").hidden = kept.length < 2;
  if (kept.length < 2) return;
  r.max = kept.length - 1;
  const at = crew.tape ? kept.indexOf(crew.tape.kept) : kept.length - 1;
  if (document.activeElement !== r || crew.timer) r.value = at < 0 ? kept.length - 1 : at;
  $("tapeWhen").textContent = crew.tape ? `${stamp(crew.tape.kept)}: ${crew.tape.text}` : `${kept.length} Momente seit ${stamp(kept[0])}`;
  $("tapePlay").textContent = crew.timer ? "Anhalten" : "Abspielen";
  $("tapeNow").hidden = !crew.tape;
  $("tapeNow").textContent = a.state === "work" ? "Zurück zu Live" : "Neuestes Bild";
}
async function showKept(at) {
  const a = chosen(), kept = a.kept[at];
  if (kept == null) return;
  const m = await api(`agents/moment?agent=${a.id}&kept=${kept}`);
  if (chosen().id !== a.id) return;
  crew.tape = {...m, kept};
  drawCamera();
}
function stopTape() { clearInterval(crew.timer); crew.timer = 0; }
$("tapeAt").oninput = guard(async e => { stopTape(); await showKept(+e.target.value); });
$("tapeNow").onclick = () => { stopTape(); crew.tape = null; drawCamera(); };
$("tapePlay").onclick = guard(async () => {
  if (crew.timer) { stopTape(); drawTape(chosen()); return; }
  const last = chosen().kept.length - 1, from = crew.tape ? chosen().kept.indexOf(crew.tape.kept) : last;
  crew.timer = setInterval(guard(async () => {
    const at = chosen().kept.indexOf(crew.tape && crew.tape.kept) + 1;
    if (at >= chosen().kept.length || S.view !== "agents") { stopTape(); drawTape(chosen()); return; }
    await showKept(at);
  }), 2500);
  await showKept(from >= last ? 0 : from);
});

/** Beside the screen: what he is doing, what he learns from, how good he is. */
function drawFacts(a) {
  const f = a.facts || {}, part = (title, ...kids) => h("section", {}, h("h3", {}, title), ...kids), out = [];
  const works = a.state === "work" || a.state === "rest";
  out.push(part(works || !a.learns ? "Was er gerade macht" : "Was er zuletzt gemacht hat", h("p", {className: "doing"}, a.rests || a.text || (a.last ? `Hat am ${day(a.last)} trainiert. Bilder gibt es ab dem nächsten Mal.` : "Hat noch nicht trainiert.")),
    works && a.of ? h("div", {className: "bar2"}, Object.assign(h("i"), {style: `width:${Math.min(100, a.n / a.of * 100)}%`})) : null,
    works && a.of ? h("p", {className: "hint"}, a.step === "learn" ? `Runde ${a.round || 1}${a.rounds ? " von etwa " + a.rounds : ""}, Schritt ${num(a.n)} von ${num(a.of)}` : `${num(a.n)} von ${num(a.of)} Bildern`) : null,
    !a.learns ? h("p", {className: "hint"}, `${num(a.checked)} ${a.id === "watch" ? "Bilder" : "Durchgänge"} geprüft, seit der Server läuft`) : null));
  if (!a.learns) out.push(h("div", {className: "actions"}, h("button", {onclick: () => show(a.open)}, a.id === "watch" ? "Zu den Fehlern" : "Zu den Teststraßen")));
  if (f.new) {
    const sorts = Object.entries(a.kinds), missed = f.missed || {};
    out.push(part("Womit er übt", h("dl", {}, ...dl([["Neue Bilder angesehen", num(f.new)], f.without && ["davon ohne gesuchte Dinge", num(f.without)], f.mistakes != null && ["Bilder mit eigenen Fehlern", num(f.mistakes)],
        ...sorts.filter(([k]) => missed[k] && missed[k][1]).map(([k, name]) => [name + " übersehen", `${num(missed[k][0])} von ${num(missed[k][1])}`]),
        f.learn && ["Lernt aus", num(f.learn) + " Bildern"], f.learn && ["davon mit Fehlern", num(f.own)], f.yours && ["davon von dir im Prüfplatz geprüft", num(f.yours)], f.learn && ["davon absichtlich verschlechtert", "etwa die Hälfte"],
        ...sorts.filter(([k]) => f.things && f.things[k]).map(([k, name]) => [name + " darauf", num(f.things[k])]), f.checked && ["Prüfbilder", num(f.checked)]])),
      h("p", {className: "hint"}, f.yours ? "Freie Fotos aus der Sammlung Open Images, von Menschen markiert, dazu verpixelte Bilder, die du im Prüfplatz geprüft und freigegeben hast. Nach dem Training werden die Übungsbilder gelöscht." : "Freie Fotos aus der Sammlung Open Images, von Menschen markiert. Nach dem Training werden die Übungsbilder gelöscht.")));
  }
  const ways = Object.entries(a.marks || {}).filter(([, v]) => v.length);
  if (ways.length) out.push(part("Übungsnote nach jeder Runde", ...ways.map(([way, v]) => h("div", {className: "marks"}, h("span", {}, ways.length > 1 || way !== "plain" ? way === "teacher" ? "Mit Lehrer" : "Normal" : ""), curve(v), h("b", {}, num(v[v.length - 1], 1)))),
    h("p", {className: "hint"}, "Von 0 bis 100, auf einigen zurückgelegten Übungsbildern. Was wirklich zählt, ist die Prüfung danach.")));
  if (a.learns && a.nights) out.push(part("Wie gut er ist", ...Object.entries(a.levels).map(([k, v]) => h("div", {className: "hbar rate"}, h("span", {}, a.kinds[k]), h("div", {className: "track"}, Object.assign(h("i"), {style: `width:${v[v.length - 1]}%`})), h("span", {className: "num"}, `${num(v[0])} → ${num(v[v.length - 1])} %`))),
    h("p", {className: "hint"}, `Anteil gefunden in der Prüfung, am Anfang und jetzt, nach ${a.nights} ${a.nights === 1 ? "Training" : "Trainings"}. Das sind Fotos, keine Zahlen von deinem iPhone. Die stehen unter „Fehler“.`)));
  if (a.log && a.log.length) out.push(part(a.trial ? "Ablauf des Probelaufs" : "Ablauf", h("ol", {className: "steps"}, ...a.log.slice(-9).reverse().map(([t, text]) => h("li", {}, h("time", {}, hm(t)), text)))));
  // Not rebuilt when nothing has changed, or a selection and the scroll position would get lost.
  const k = a.id + JSON.stringify([a.state, a.text, a.n, a.rests, f, a.marks, a.log && a.log.length, a.checked]);
  if ($("camFacts").dataset.key !== k) { $("camFacts").dataset.key = k; $("camFacts").replaceChildren(...out); }
}
function curve(v) {
  const lo = Math.min(...v), hi = Math.max(...v), x = k => v.length > 1 ? 3 + k / (v.length - 1) * 114 : 60, y = n => hi > lo ? 25 - (n - lo) / (hi - lo) * 20 : 15;
  return s("svg", {viewBox: "0 0 120 30", preserveAspectRatio: "none", role: "img", "aria-label": `von ${num(v[0], 1)} auf ${num(v[v.length - 1], 1)}`}).appendChild(s("polyline", {points: v.map((n, k) => x(k) + "," + y(n)).join(" ")})).parentNode;
}
setInterval(() => { if (S.view === "agents" && !document.hidden && !$("app").hidden) loadAgents().catch(() => {}); }, 2000);
