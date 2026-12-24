"use strict";
// The page "Prüfplatz": wind back recordings, correct every frame, and get figures that a person has counted (server/review.py).
const review = (() => {
  const NAMES = {person: "Person", car: "Pkw", truck: "Lkw", bus: "Bus", motorcycle: "Motorrad", bicycle: "Fahrrad", train: "Zug", weapon: "Waffe", other: "Etwas anderes"};
  const SRC = {phone: "iPhone", london: "London", finland: "Finnland"};
  const WHY = {random: "Stichprobe", mistake: "Fehler notiert", alarm: "Alarm", hand: "Von dir aufgehoben"};
  const DRAWN = {right: "erkannt", missed: "nicht erkannt", wrong: "falscher Rahmen", extra: "bitte entscheiden", other: "zählt nicht"};
  const R = {list: [], stats: null, source: {}, pick: "open", rec: null, objects: [], checked: [], done: false, score: null, at: 0, sel: null, note: null, playing: 0, speed: 1,
    mine: true, system: false, bright: false, last: "car", undo: [], seq: 0, sent: 0, timer: 0, zoom: {k: 1, x: 0, y: 0}, blobs: [], maps: new Map(), busy: false, early: 0, ok: false, back: "", doubts: [], looked: new Set(), asks: false, full: false, film: false};
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const sec = v => num(v, 1) + " s";
  const called = o => o.name && o.label === "other" ? (typeof word === "function" ? word(o.name) : label(o.name)) : NAMES[o.label] || label(o.label);
  const still = () => R.rec.still, last = () => R.rec.frames.length - 1, time = k => R.rec.frames[k].s;
  const object = id => R.objects.find(o => o.id === id);

  // ---- frames between two moments, as in review.py ------------------------------------------------------
  function boxAt(o, k) {
    if (k < o.from || k > o.to) return null;
    if (o.keys[k]) return o.keys[k];
    const ks = Object.keys(o.keys).map(Number), a = Math.max(...ks.filter(i => i < k)), b = Math.min(...ks.filter(i => i > k));
    if (!isFinite(a) || !isFinite(b)) return o.keys[isFinite(a) ? a : b];
    return o.keys[a].map((v, n) => v + (o.keys[b][n] - v) * (k - a) / (b - a));
  }
  const nearest = (o, k) => boxAt(o, clamp(k, o.from, o.to));
  function thin(boxes, tol = .05) {
    const ks = Object.keys(boxes).map(Number).sort((a, b) => a - b), keep = new Set([ks[0], ks[ks.length - 1]]), todo = [[0, ks.length - 1]];
    while (todo.length) {
      const [a, b] = todo.pop();
      let worst = tol, at = 0;
      for (let i = a + 1; i < b; i++) {
        const p = (ks[i] - ks[a]) / (ks[b] - ks[a]), box = boxes[ks[i]];
        const off = Math.max(...box.map((v, n) => Math.abs(v - boxes[ks[a]][n] * (1 - p) - boxes[ks[b]][n] * p) / Math.max(box[2 + n % 2], .01)));
        if (off > worst) { worst = off; at = i; }
      }
      if (at) { keep.add(ks[at]); todo.push([a, at], [at, b]); }
    }
    return Object.fromEntries([...keep].map(k => [k, boxes[k]]));
  }
  /** Sets the range of a thing; what lies outside is forgotten. */
  function range(o, from, to) {
    const a = nearest(o, from), b = nearest(o, to);
    for (const k of Object.keys(o.keys)) if (k < from || k > to) delete o.keys[k];
    Object.assign(o, {from, to});
    o.keys[from] = a;
    o.keys[to] = b;
  }
  function put(o, k, box) {
    o.keys[k] = box;
    o.from = Math.min(o.from, k);
    o.to = Math.max(o.to, k);
  }

  // ---- list and figures --------------------------------------------------------------------------------
  async function load() {
    const r = await api("review");
    Object.assign(R, {list: r.list, stats: r.stats, source: r.source});
    S.review = r.info;
    drawHome();
  }
  const open = r => !r.done, FILTER = [["open", "Offen", open], ["test", "Offen: Stichproben", r => open(r) && r.use === "test"], ["learn", "Offen: Fehler und Alarme", r => open(r) && r.use === "learn"], ["check", "Zu kontrollieren", r => r.done && !r.ok], ["ok", "Freigegeben", r => r.done && r.ok]];
  function drawSwitches() {
    const v = S.review;
    if (!v) return;
    const key = JSON.stringify([v.phone, v.roads, v.n, v.open]);
    if ($("revSwitches").dataset.key !== key) {
      $("revSwitches").dataset.key = key;
      const set = (data, text) => guard(async () => { S.review = await api("review", data); drawSwitches(); toast(text); });
      $("revSwitches").replaceChildren(
        h("button", {"aria-pressed": v.phone, onclick: set({phone: !v.phone}, v.phone ? "Vom iPhone wird nichts mehr aufgehoben" : "Vom iPhone werden jetzt kurze Stücke aufgehoben")}, v.phone ? "iPhone: Aufnahmen an" : "iPhone: Aufnahmen einschalten"),
        h("button", {"aria-pressed": v.roads, onclick: set({roads: !v.roads}, v.roads ? "Von den Teststraßen wird nichts mehr aufgehoben" : "Von den Teststraßen werden jetzt Clips aufgehoben")}, v.roads ? "Teststraßen: Aufnahmen an" : "Teststraßen: Aufnahmen einschalten"),
        v.open ? h("button", {onclick: clear}, "Ungeprüfte löschen") : "");
    }
    $("revHint").textContent = [v.phone ? (v.live ? "Das iPhone sendet gerade." : "Das iPhone sendet gerade nichts: Dort muss „Livebild an Leitstelle“ an sein.") : "",
      v.full ? "Der Speicherplatz für Aufnahmen ist voll, deshalb kommt nichts Neues dazu." : "", v.n ? `${num(v.n)} Aufnahmen, ${bytes(v.size)}.` : ""].filter(Boolean).join(" ");
  }
  function clear() {
    const n = S.review.open, yes = h("button", {onclick: guard(async () => { S.review = await api("review", {clear: "open"}); await load(); toast("Gelöscht"); })}, "Ja, löschen");
    $("revAsk").replaceChildren(h("span", {}, `Alle Aufnahmen löschen, an denen du noch nichts gemacht hast? Offen sind ${num(n)}. Das lässt sich nicht rückgängig machen.`), yes, h("button", {onclick: () => $("revAsk").replaceChildren()}, "Abbrechen"));
  }
  const share = v => v.n ? num(v.hit / v.n * 100) + " %" : "–";
  function drawStats() {
    const t = R.stats.test, both = ["vehicle", "person"], sum = k => both.reduce((n, g) => n + t[g][k], 0), tile = (v, ...n) => h("div", {}, h("b", {}, v), h("span", {}, ...n));
    const all = both.concat("weapon", "other").reduce((n, g) => n + t[g].false + t[g].double, 0);
    const figure = (g, name) => tile(share(t[g]), `der ${name} rechtzeitig erkannt`, t[g].n ? h("small", {}, `${num(t[g].hit)} von ${num(t[g].n)}, sicher zwischen ${t[g].likely[0]} und ${t[g].likely[1]} %`) : "");
    const shown = both.concat("weapon", "other").reduce((n, g) => n + t[g].frames, 0);
    const right = tile(shown ? num((shown - all) / shown * 100) + " %" : "–", "der Rahmen des Systems waren richtig", h("small", {}, `${num(shown - all)} von ${num(shown)}, aus ${num(t.recordings)} ${t.recordings === 1 ? "Stichprobe" : "Stichproben"}`));
    $("revFigures").replaceChildren(...(t.recordings && !t.whole ? [right, tile("–", "der Personen und Fahrzeuge erkannt", h("small", {}, "erst mit Stichproben, in denen auch alles Fehlende eingezeichnet ist"))] : t.recordings ? [
      tile(t.per15 == null || t.seconds < 120 ? "–" : num(t.per15), "Fehler in 15 Minuten Film", h("small", {}, t.seconds < 120 ? `erst ab 2 geprüften Minuten, bisher ${num(t.seconds)} Sekunden` : `gezählt in ${num(t.seconds / 60, 1)} Minuten`)),
      figure("vehicle", "Fahrzeuge"), figure("person", "Personen"),
      tile(num(sum("late")), "zu spät erkannt", h("small", {}, both.filter(g => t[g].delay).map(g => `${g === "person" ? "Personen" : "Fahrzeuge"} meist nach ${sec(t[g].delay)}`).join(", "))),
      tile(num(sum("missed")), "nie erkannt"), right]
      : [h("p", {className: "empty"}, h("b", {}, "Noch keine Stichprobe geprüft"), "Sobald du eine Aufnahme mit dem Schild „Stichprobe“ fertig geprüft hast, stehen hier echte Zahlen.")]));
    const rows = Object.entries(R.stats.sources), cell = v => `${share(v)}${v.n ? ` (${num(v.hit)} von ${num(v.n)})` : ""}`;
    $("revTable").hidden = !rows.length;
    $("revTable").replaceChildren(h("tr", {}, ...["Quelle", "Geprüft", "Fahrzeuge rechtzeitig", "Personen rechtzeitig", "Zu spät", "Nie", "Falscher Name", "Falsche Rahmen", "Rahmen saß, von der sichtbaren Zeit", "Das hatten die Modelle geschätzt"].map(x => h("th", {}, x))),
      ...rows.map(([src, p]) => {
        const add = k => p.vehicle[k] + p.person[k], [a, b] = p.vehicle.cover, g = p.guess;
        return h("tr", {}, ...[SRC[src], src === "finland" ? `${num(p.pictures)} Bilder` : `${num(p.recordings)} ${p.recordings === 1 ? "Clip" : "Clips"}`, cell(p.vehicle), cell(p.person), p.whole ? num(add("late")) : "–", p.whole ? num(add("missed")) : "–", num(add("misnamed")), num(["vehicle", "person", "weapon", "other"].reduce((n, x) => n + p[x].false + p[x].double, 0)),
          b ? `Fahrzeuge: ${num(a / b * 100)} %` : "–", g && g[0] >= 5 ? `Fahrzeuge: ${num(g[1] / g[0] * 100)} %` : "–"].map(x => h("td", {}, x)));
      }));
    const few = both.reduce((n, g) => n + t[g].n, 0);
    $("revFew").textContent = t.whole && few < 100 ? `Bisher ${num(few)} gezählte Fahrzeuge und Personen. Ab etwa 100 wird die Zahl brauchbar, ab etwa 400 genau genug, um kleine Fortschritte zu sehen.` : "";
    const l = R.stats.learn;
    $("revLearn").textContent = l.recordings ? `Dazu ${num(l.recordings)} geprüfte ${l.recordings === 1 ? "Aufnahme" : "Aufnahmen"} mit Fehlern oder Alarmen (${num(l.pictures)} Bilder). Sie zählen oben nicht mit, denn sie wurden ausgesucht, weil etwas schiefging. Sie sind das Material zum Lernen.` : "";
    const free = R.stats.released, wait = R.list.filter(r => r.done && !r.ok).length, many = ([n, p], one, more) => `${num(n)} ${n === 1 ? one : more} (${num(p)} Bilder)`;
    $("revUse").replaceChildren(...(t.recordings || l.recordings ? [
      h("p", {}, free.learn[0] || free.test[0] ? `Freigegeben: ${many(free.learn, "Aufnahme", "Aufnahmen")} zum Lernen, ${many(free.test, "Stichprobe", "Stichproben")} als Messlatte.` : "Noch ist nichts freigegeben, deshalb benutzt das Training noch nichts davon.",
        wait ? ` ${wait === 1 ? "Eine geprüfte Aufnahme wartet" : num(wait) + " geprüfte Aufnahmen warten"} auf die Kontrolle.` : ""),
      ...Object.entries(R.stats.trained).map(([who, x]) => {
        const m = x.measured, day = new Date(x.t * 1000).toLocaleDateString("de-DE", {day: "numeric", month: "numeric"});
        return h("p", {}, h("b", {}, `Training ${who === "weapons" ? "Waffen" : "Personen und Fahrzeuge"}, ${day}: `), x.learned.pictures ? `aus ${num(x.learned.pictures)} deiner Bilder gelernt. ` : "noch nichts von dir gelernt. ",
          m ? (m.found ? `Auf deinen Stichproben findet das Modell in der App ${num(m.found[0])} %, das neue ${num(m.found[1])} %` + (m.between ? ` (Unterschied zu 95 % zwischen ${num(m.between[0])} und ${num(m.between[1])} Punkten)` : " (zu wenige Aufnahmen für ein Urteil)") + ". " : "")
            + (m.near ? `${num(m.near)} von ${num(m.recordings)} Stichproben sind aus derselben Stunde wie Lernmaterial, das macht die Zahl eher zu gut. ` : "")
            + `Falsche Funde auf 100 Bildern: ${num(m.wrong[0])}, neu ${num(m.wrong[1])}.` : "");
      })] : []));
  }
  /** Waiting for the second look, those with the most doubtful places first. */
  const control = () => R.list.filter(r => r.done && !r.ok).sort((a, b) => b.doubts - a.doubts);
  function drawHome() {
    drawSwitches();
    drawStats();
    $("revFilter").replaceChildren(...FILTER.map(([id, name, ok]) => h("button", {"aria-pressed": R.pick === id, onclick: () => { R.pick = id; drawHome(); }}, `${name} (${num(R.list.filter(ok).length)})`)));
    const first = R.list.filter(open).sort((a, b) => !!b.back - !!a.back || (b.use === "test") - (a.use === "test") || b.begun - a.begun)[0], second = control()[0], go2 = second && (R.pick === "check" || !first);
    $("revFilter").append(first || second ? h("button", {className: "primary next", onclick: guard(() => show_((go2 ? second : first).id))}, go2 ? "Kontrolle anfangen" : "Prüfen anfangen") : "");
    $("revKept").style.order = R.list.length ? 1 : 0;           // the switches first as long as there is nothing to look at
    const list = R.list.filter(FILTER.find(f => f[0] === R.pick)[2]);
    $("revList").replaceChildren(...(list.length ? list.map(r => h("button", {onclick: guard(() => show_(r.id))},
      h("div", {className: "r1"}, h("b", {}, `${SRC[r.src]}${r.src === "london" ? ", " + r.place : ""}`), h("span", {className: "state"}, r.ok ? "freigegeben" : r.done ? (r.doubts ? `${num(r.doubts)} auffällige ${r.doubts === 1 ? "Stelle" : "Stellen"}` : "nichts auffällig") : r.back ? "zurückgegeben" : r.checked ? `${r.checked} von ${r.pictures} Bildern` : r.begun ? "angefangen" : "offen")),
      h("div", {className: "r2"}, h("span", {className: "tag " + r.use}, WHY[r.why]), [`${ymd(new Date(r.t * 1000)) === ymd(new Date()) ? "heute" : new Date(r.t * 1000).toLocaleDateString("de-DE", {day: "numeric", month: "numeric"})} ${hms(r.t)}`,
        r.still ? `${r.pictures} Bilder` : `${sec(r.seconds)} lang`, r.film ? "geschützter Film" : "", r.done && !r.full ? "nur Rahmen geprüft" : "", r.notes.length ? r.notes.map(t => KINDS[t] || t).join(", ") + (r.noted > r.notes.length ? " …" : "") : ""].filter(Boolean).join(" · "))))
      : [h("p", {className: "empty"}, h("b", {}, R.pick === "ok" ? "Noch nichts freigegeben" : R.pick === "check" ? "Nichts zu kontrollieren" : "Nichts offen"), R.pick === "ok" || R.pick === "check" ? "Hier landet, was du fertig geprüft hast." : S.review.phone || S.review.roads ? "Neue Aufnahmen erscheinen hier von selbst." : "Schalte ein, was aufgehoben werden soll.")]));
  }

  // ---- one recording ------------------------------------------------------------------------------------
  async function show_(id, note) {
    if (S.view !== "review") show("review");
    const [rec, raw] = await Promise.all([api("review/" + id), fetch(`/api/review/${id}/pictures`).then(r => { if (!r.ok) throw new Error("Die Bilder fehlen"); return r.arrayBuffer(); })]);
    leave(true);
    const m = rec.marks;
    Object.assign(R, {rec, objects: m.objects, checked: m.checked, done: !!m.done, at: 0, sel: null, note: null, undo: [], zoom: {k: 1, x: 0, y: 0}, early: 0, bright: false, ok: !!m.ok, full: !!m.full, film: !!m.film, back: m.back || "", doubts: m.doubts || [], looked: new Set(), asks: false,
      blobs: rec.frames.map(f => new Blob([raw.slice(f.at, f.at + f.len)], {type: "image/jpeg"}))});
    counted(m.score);
    $("revHome").hidden = true;
    $("revDesk").hidden = false;
    $("revTitle").replaceChildren(`${SRC[rec.src]}${rec.src === "london" ? ", " + rec.place : ""} `, h("span", {}, `${WHY[rec.why]}, ${hms(rec.t)} Uhr`));
    const src = R.source[rec.src];
    $("revSource").replaceChildren(...(src ? [src.text + " ", h("a", {href: src.url, target: "_blank", rel: "noreferrer"}, rec.still ? "Lizenz" : "Bedingungen")] : []));
    for (const e of document.querySelectorAll("#revDesk .film-only")) e.hidden = rec.still;
    $("revAt").max = last();
    size();
    if (note) { const n = rec.notes.find(x => x[note[0]] === note[1]); if (n) mean(n); } else if (rec.notes.length === 1) mean(rec.notes[0]);
    else if (rec.still) go(Math.max(0, rec.frames.findIndex((_, k) => !R.checked.includes(k))));
    draw();
    if (!rec.marks.changed && !rec.still) await earlier();
  }
  function leave(stay) {
    stop();
    if (R.timer) { clearTimeout(R.timer); save(); }
    for (const b of R.maps.values()) b.close();
    R.maps.clear();
    R.blobs = [];
    R.rec = null;
    if (!stay) { $("revHome").hidden = false; $("revDesk").hidden = true; }
  }
  function counted(score) {
    R.score = score;
    R.hits = Object.fromEntries(Object.entries(score.objects).map(([id, o]) => [id, new Set(o.hits)]));
  }

  // Everything that changes something goes through here: remembered for "Rückgängig", saved a moment later.
  function change(fn) {
    R.undo.push(JSON.stringify([R.objects, R.checked, R.done, R.full, R.film]));
    if (R.undo.length > 100) R.undo.shift();
    R.ok = false;               // whatever is changed has to be released again
    fn();
    keep();
  }
  function keep() {
    R.seq++;
    $("revSaved").textContent = "Speichert …";
    clearTimeout(R.timer);
    R.timer = setTimeout(save, 250);
    draw();
  }
  async function save() {
    clearTimeout(R.timer);
    R.timer = 0;
    const seq = R.seq, rec = R.rec, data = {objects: R.objects, checked: R.checked, done: R.done, ok: R.ok, back: R.back, full: R.full, film: R.film};
    try {
      const m = await api("review/" + rec.id, data);
      if (R.rec !== rec || R.seq !== seq) return;
      counted(m.score);
      R.doubts = m.doubts || [];
      $("revSaved").textContent = "Gespeichert";
      draw();
    } catch (e) {
      $("revSaved").textContent = "Nicht gespeichert";
      toast(e instanceof TypeError ? "Der Server ist nicht erreichbar, deine letzte Änderung ist noch nicht gespeichert" : e.message);
    }
  }
  function undo() {
    const old = R.undo.pop();
    if (!old) return;
    [R.objects, R.checked, R.done, R.full, R.film] = JSON.parse(old);
    R.ok = false;
    if (!object(R.sel)) R.sel = null;
    keep();
  }

  // ---- picture ----------------------------------------------------------------------------------------------
  const canvas = $("revCanvas"), ink = $("revInk"), film = $("revFilm"), stage = $("revStage"), shapes = {};
  function size() {
    const [w, hh] = R.rec.frames[R.at].size || R.rec.size;
    film.style.aspectRatio = `${w}/${hh}`;
    film.style.setProperty("--wide", w / hh);
  }
  async function picture(k) {
    if (R.maps.has(k)) return R.maps.get(k);
    const rec = R.rec, map = await createImageBitmap(R.blobs[k]);
    if (R.rec !== rec) { map.close(); return null; }
    R.maps.set(k, map);
    if (R.maps.size > 30) { const far = [...R.maps.keys()].sort((a, b) => Math.abs(b - R.at) - Math.abs(a - R.at))[0]; if (far !== k) { R.maps.get(far).close(); R.maps.delete(far); } }
    return map;
  }
  async function paint() {
    const k = R.at, map = await picture(k);
    if (!map || k !== R.at || !R.rec) return;
    if (canvas.width !== map.width || canvas.height !== map.height) Object.assign(canvas, {width: map.width, height: map.height});
    canvas.getContext("2d").drawImage(map, 0, 0);
    if (R.playing) for (const n of [k + 1, k + 2]) if (n <= last()) picture(n);
  }
  function go(k) {
    k = clamp(k, 0, last());
    if (still() && k !== R.at) { R.sel = null; R.zoom = {k: 1, x: 0, y: 0}; }
    R.at = k;
    if (still()) size();
    frames();
    clock();
    paint();
    if (still()) side();
  }
  function clock() {
    $("revAt").value = R.at;
    const f = R.rec.frames[R.at];
    $("revWhen").textContent = still() ? `Bild ${R.at + 1} von ${last() + 1}: ${f.place}${R.checked.includes(R.at) ? " (geprüft)" : ""}` : `${sec(f.s)} von ${sec(time(last()))}`;
    $("revPlay").textContent = R.playing ? "Anhalten" : "Abspielen";
    $("revLanes").style.setProperty("--now", last() ? R.at / last() : 0);
  }
  function play() {
    if (R.playing) return stop();
    if (still()) return;
    if (R.at >= last()) go(0);
    const next = () => {
      if (R.at >= last()) return stop();
      R.playing = setTimeout(() => { go(R.at + 1); next(); }, clamp((time(R.at + 1) - time(R.at)) * 1000, 40, 1000) / R.speed);
    };
    next();
    clock();
  }
  function stop() {
    clearTimeout(R.playing);
    R.playing = 0;
    if (R.rec) clock();
  }
  const jump = s => { stop(); const t = time(R.at) + s; let k = R.at; while (s > 0 ? k < last() && time(k) < t - .01 : k > 0 && time(k) > t + .01) k += Math.sign(s); go(k); };

  /** What a frame is at this moment: found by the system, overlooked, still to be decided, or left out. */
  const look = (o, k) => o.skip ? "other" : o.ask ? "extra" : R.hits[o.id]?.has(k) ? "right" : "missed";
  let drag = null;
  function frames() {
    const k = R.at, seen = new Set();
    const shape = (id, cls, box, text, own) => {
      seen.add(id);
      const e = shapes[id] || (shapes[id] = ink.appendChild(h("div", {}, h("span"))));
      e.className = `find ${cls}${box[1] < .06 ? " low" : ""}${box[0] + box[2] > .8 ? " east" : ""}`;
      e.dataset.o = own ?? "";
      Object.assign(e.style, {left: box[0] * 100 + "%", top: box[1] * 100 + "%", width: box[2] * 100 + "%", height: box[3] * 100 + "%", zIndex: Math.round(1000 - 900 * Math.min(1, box[2] * box[3]))});
      e.firstChild.textContent = text;
      e.firstChild.hidden = !text;
      return e;
    };
    if (R.mine) {
      for (const o of R.objects) {
        let box = drag?.o === o && drag.now ? drag.now : boxAt(o, k), ghost = false;
        if (!box && o.id === R.sel && !still()) { box = nearest(o, k); ghost = true; }
        if (!box) continue;
        const on = o.id === R.sel, e = shape("o" + o.id, look(o, k) + (on ? " on" : "") + (ghost ? " ghost" : ""), box, on || box[2] > .06 || R.zoom.k > 1.6 ? called(o) + (ghost ? " (hier nicht zu sehen)" : o.ask ? "?" : "") : "", o.id);
        const grips = e.querySelectorAll("i");
        if (on && !grips.length) for (const g of ["nw", "n", "ne", "e", "se", "s", "sw", "w"]) e.append(h("i", {className: "grip " + g, "data-grip": g}));
        else if (!on) grips.forEach(g => g.remove());
      }
      for (const n of R.score.wrong[k] || []) {
        const i = R.rec.frames[k].shown[n];
        shape("w" + (i.id ?? "a" + n), "wrong", i.box, (i.kind === "arm" ? "Waffe" : label(i.label)) + ": falsch");
      }
    }
    if (R.system) for (const [n, i] of R.rec.frames[k].shown.entries()) shape("y" + (i.id ?? "a" + n), "sys", i.box, i.kind === "arm" ? "Waffe" : label(i.label));
    if (drag?.mode === "new" && drag.now) shape("new", "missed on", drag.now, "");
    const m = R.note;
    if (m && m.box && Math.abs(m.at - k) <= (still() ? 0 : 3)) shape("meant", "meant", m.box, "gemeint");
    for (const id of Object.keys(shapes)) if (!seen.has(id)) { shapes[id].remove(); delete shapes[id]; }
    film.style.transform = `translate(${R.zoom.x}px,${R.zoom.y}px) scale(${R.zoom.k})`;
    film.style.setProperty("--z", R.zoom.k);
    canvas.classList.toggle("bright", R.bright);
    $("revWhole").hidden = R.zoom.k === 1;
  }

  // Drawing: drag on the picture for a new frame, click to choose one, drag the chosen one to move it or its corners to resize it.
  const spot = e => { const r = ink.getBoundingClientRect(); return [(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height]; };
  ink.addEventListener("pointerdown", e => {
    if (!R.rec || R.busy) return;
    e.preventDefault();
    stop();
    ink.setPointerCapture(e.pointerId);
    const p = spot(e), id = e.target.closest("[data-o]")?.dataset.o, o = object(R.sel), here = {p, x: e.clientX, y: e.clientY, id};
    if (e.button) drag = {...here, mode: "pan", zoom: {...R.zoom}};
    else if (e.target.dataset.grip) drag = {...here, mode: "size", grip: e.target.dataset.grip, o, box: nearest(o, R.at)};
    else if (id && id === R.sel && !e.shiftKey) drag = {...here, mode: "move", o, box: nearest(o, R.at)};
    else drag = {...here, mode: "new"};
  });
  ink.addEventListener("pointermove", e => {
    if (!drag) return;
    const far = Math.hypot(e.clientX - drag.x, e.clientY - drag.y) > 4;
    if (!far && !drag.now) return;
    const [x, y] = spot(e), dx = x - drag.p[0], dy = y - drag.p[1], b = drag.box;
    if (drag.mode === "pan") { R.zoom = {...drag.zoom, x: drag.zoom.x + e.clientX - drag.x, y: drag.zoom.y + e.clientY - drag.y}; drag.now = 1; hold(); frames(); drag.now = null; return; }
    if (drag.mode === "new") { const x0 = clamp(drag.p[0], 0, 1), y0 = clamp(drag.p[1], 0, 1), x1 = clamp(x, 0, 1), y1 = clamp(y, 0, 1); drag.now = [Math.min(x0, x1), Math.min(y0, y1), Math.abs(x1 - x0), Math.abs(y1 - y0)]; }
    if (drag.mode === "move") drag.now = [clamp(b[0] + dx, -b[2] * .8, 1 - b[2] * .2), clamp(b[1] + dy, -b[3] * .8, 1 - b[3] * .2), b[2], b[3]];
    if (drag.mode === "size") {
      let [l, t, r, u] = [b[0], b[1], b[0] + b[2], b[1] + b[3]];
      if (drag.grip.includes("w")) l = clamp(l + dx, 0, 1);
      if (drag.grip.includes("e")) r = clamp(r + dx, 0, 1);
      if (drag.grip.includes("n")) t = clamp(t + dy, 0, 1);
      if (drag.grip.includes("s")) u = clamp(u + dy, 0, 1);
      drag.now = [Math.min(l, r), Math.min(t, u), Math.max(.003, Math.abs(r - l)), Math.max(.003, Math.abs(u - t))];
    }
    frames();
  });
  const release = async e => {
    const d = drag;
    drag = null;
    if (!d || !R.rec) return;
    if (d.mode === "pan") return frames();
    if (e.type === "pointercancel" || !d.now) { if (e.type !== "pointercancel" && d.mode !== "size") choose(d.id && d.id !== R.sel ? d.id : d.mode === "new" ? null : R.sel); return frames(); }
    if (d.mode !== "new") return change(() => { put(d.o, R.at, d.now); delete d.o.ask; });
    const r = ink.getBoundingClientRect();
    if (d.now[2] * r.width < 6 || d.now[3] * r.height < 6) return frames();
    await enter(R.last, d.now, "hand");
  };
  /** A new thing in this picture, followed through the clip. */
  async function enter(label, box, by) {
    const n = Math.max(0, ...R.objects.map(o => +o.id.slice(1) || 0)) + 1, o = {id: "h" + n, label, from: R.at, to: R.at, keys: {[R.at]: box}, by};
    change(() => { R.objects.push(o); R.sel = o.id; });
    if (!still()) {
      await guard(follow)(o, [-1, 1], .75);
      toast(o.from === o.to ? "Verfolgen ging hier nicht. Zieh den Rahmen in ein paar Bildern nach, dazwischen läuft er von selbst mit." : `Verfolgt von ${sec(time(o.from))} bis ${sec(time(o.to))}. Ist es länger zu sehen? Dann geh ein Bild weiter und zieh den Rahmen dort nach.`);
    }
  }
  ink.addEventListener("pointerup", release);
  ink.addEventListener("pointercancel", release);
  ink.addEventListener("contextmenu", e => e.preventDefault());
  /** The enlarged picture never leaves its place completely. */
  const hold = () => { const z = R.zoom, w = film.offsetWidth, t = film.offsetHeight; z.x = clamp(z.x, w * (1 - z.k), 0); z.y = clamp(z.y, t * (1 - z.k), 0); };
  stage.addEventListener("wheel", e => {
    if (!R.rec) return;
    e.preventDefault();
    const r = film.getBoundingClientRect(), z = R.zoom, k = clamp(z.k * (e.deltaY < 0 ? 1.25 : .8), 1, 12), px = (e.clientX - r.left) / z.k, py = (e.clientY - r.top) / z.k;
    R.zoom = {k, x: z.x + px * (z.k - k), y: z.y + py * (z.k - k)};
    hold();
    frames();
  }, {passive: false});

  // ---- following a thing through the clip: the same patch is looked for near its last place ------------------------
  const T = 24, pad = document.createElement("canvas").getContext("2d", {willReadFrequently: true});
  function patch(map, cx, cy, w, hh, n) {         // grey picture of a region, n x n points
    pad.canvas.width = pad.canvas.height = n;
    pad.drawImage(map, (cx - w / 2) * map.width, (cy - hh / 2) * map.height, w * map.width, hh * map.height, 0, 0, n, n);
    const d = pad.getImageData(0, 0, n, n).data, out = new Float32Array(n * n);
    for (let i = 0; i < out.length; i++) out[i] = d[i * 4] * .3 + d[i * 4 + 1] * .59 + d[i * 4 + 2] * .11;
    return out;
  }
  function match(a, b, n, ox, oy) {               // how alike patch a and the part of b at (ox, oy) are, -1 to 1
    let sa = 0, sb = 0, aa = 0, bb = 0, ab = 0;
    for (let y = 0; y < T; y++) for (let x = 0; x < T; x++) {
      const p = a[y * T + x], q = b[(y + oy) * n + x + ox];
      sa += p; sb += q; aa += p * p; bb += q * q; ab += p * q;
    }
    const c = T * T, v = (aa - sa * sa / c) * (bb - sb * sb / c);
    return v > 1e-3 ? (ab - sa * sb / c) / Math.sqrt(v) : 0;
  }
  const COLS = 6, ROWS = 12;
  /** Does another scene begin with picture k where this box is? As in scenes.py, which found the places. */
  function cutAt(k, [x, y, w, t]) {
    const fresh = R.rec.cuts?.[k];
    if (!fresh) return false;
    let all = 0, gone = 0;
    for (let i = 0; i < COLS * ROWS; i++) {
      const cx = (i % COLS + .5) / COLS, cy = (Math.floor(i / COLS) + .5) / ROWS;
      if (cx > x - .5 / COLS && cx < x + w + .5 / COLS && cy > y - .5 / ROWS && cy < y + t + .5 / ROWS) { all++; gone += fresh.includes(i); }
    }
    return all > 0 && gone * 2 >= all;
  }
  // The limits were tried on 78 frames of the app that a person had confirmed: with .6 and .3 the frame had slid off in 17 % of the pictures, now in 5 %.
  // It stops earlier for that, but a frame that is missing is easier to see than one that sits on the wall.
  async function trace(o, dir, least, far = 1e9) {
    const rec = R.rec, start = dir < 0 ? o.from : o.to, found = {}, n = T * 2;
    let box = nearest(o, start).slice(), map = await picture(start), vx = 0, vy = 0;
    if (!map) return found;
    const first = patch(map, box[0] + box[2] / 2, box[1] + box[3] / 2, box[2], box[3], T);
    let now = first.slice();
    for (let k = start + dir; k >= 0 && k <= last() && Math.abs(k - start) <= far; k += dir) {
      if (cutAt(dir > 0 ? k : k + 1, box) || !(map = await picture(k)) || R.rec !== rec) break;
      const cx = box[0] + box[2] / 2 + vx, cy = box[1] + box[3] / 2 + vy;
      let best = [-1];
      for (const s of [1, .94, 1.06]) {
        const w = box[2] * s, t = box[3] * s, b = patch(map, cx, cy, w * 2, t * 2, n);
        for (let oy = 0; oy <= T; oy++) for (let ox = 0; ox <= T; ox++) {
          const q = match(now, b, n, ox, oy) - (s === 1 ? 0 : .01);
          if (q > best[0]) best = [q, cx + (ox - T / 2) / T * w, cy + (oy - T / 2) / T * t, w, t];
        }
      }
      const [q, x, y, w, t] = best;
      if (q < least || x < 0 || y < 0 || x > 1 || y > 1) break;
      const seen = patch(map, x, y, w, t, T);
      if (match(first, seen, T, 0, 0) < least - .2) break;       // it has slid onto something else
      vx = .5 * vx + .5 * (x - box[0] - box[2] / 2);
      vy = .5 * vy + .5 * (y - box[1] - box[3] / 2);
      box = found[k] = [x - w / 2, y - t / 2, w, t].map(v => Math.round(v * 1e4) / 1e4);
      for (let i = 0; i < now.length; i++) now[i] = .8 * now[i] + .2 * seen[i];
    }
    return found;
  }
  function join(o, found) {
    if (Object.keys(found).length) for (const [k, box] of Object.entries(thin(found))) put(o, +k, box);
  }
  /** Followed until the place where another frame of the same thing ends or begins: both become one. */
  function fuse(o) {
    for (const p of [...R.objects]) {
      if (p === o || p.label !== o.label || p.ask || p.skip) continue;
      const a = Math.max(o.from, p.from), b = Math.min(o.to, p.to);
      if (a > b || cover(boxAt(o, a), boxAt(p, a)) < .5 || cover(boxAt(o, b), boxAt(p, b)) < .5) continue;
      for (const [k, box] of Object.entries(p.keys)) if (k < o.from || k > o.to) o.keys[k] = box;
      const from = Math.min(o.from, p.from), to = Math.max(o.to, p.to);
      Object.assign(o, {from, to});
      R.objects.splice(R.objects.indexOf(p), 1);
      if (R.sel === p.id) R.sel = o.id;
    }
  }
  async function follow(o, dirs, least) {
    R.busy = true;
    $("revDesk").classList.add("busy");
    try {
      const rec = R.rec, found = [];
      for (const d of dirs) found.push(await trace(o, d, least));
      if (R.rec !== rec || !R.objects.includes(o)) return 0;
      const n = found.reduce((s, f) => s + Object.keys(f).length, 0);
      if (n) change(() => { found.forEach(f => join(o, f)); fuse(o); });
      return n;
    } finally {
      R.busy = false;
      $("revDesk").classList.remove("busy");
    }
  }
  /** The system's own frames start when it has recognised something. Whether it was there before is just what matters, so look back. */
  async function earlier() {
    R.busy = true;
    try {
      const rec = R.rec, inner = b => b[0] > .015 && b[1] > .015 && b[0] + b[2] < .985 && b[1] + b[3] < .985, got = [];
      for (const o of R.objects.filter(o => o.by === "system" && !o.ask && o.from > 0 && ["person", "car", "truck", "bus", "motorcycle", "bicycle"].includes(o.label) && inner(boxAt(o, o.from)))) {
        const f = await trace(o, -1, .75, 25);
        if (R.rec !== rec) return;
        if (Object.keys(f).length > 1) got.push([o, f]);
      }
      if (got.length) {
        got.forEach(([o, f]) => { if (R.objects.includes(o)) { join(o, f); fuse(o); } });
        const m = await api("review/" + rec.id, {objects: R.objects, checked: [], look: true});       // only counted, not saved: nobody has done anything yet
        if (R.rec !== rec) return;
        counted(m.score);
        R.early = got.length;
        draw();
      }
    } finally { R.busy = false; }
  }

  // ---- the side -----------------------------------------------------------------------------------------------
  const choose = id => { R.sel = id; if (R.rec) draw(); };
  function draw() {
    if (!R.rec) return;
    go(R.at);
    side();
  }
  function status(o) {
    const r = R.score.objects[o.id];
    if (o.skip) return ["zählt nicht", "other"];
    if (o.ask) return ["Ist hier wirklich etwas?", "extra"];
    if (!r) return ["", "other"];
    const more = [r.misnamed ? `aber ${label(r.called)} genannt` : "", r.state === "hit" && r.cover[1] && r.cover[0] / r.cover[1] < .9 ? `Rahmen saß nur ${num(r.cover[0] / r.cover[1] * 100)} % der Zeit` : ""].filter(Boolean);
    const main = {hit: still() ? "erkannt" : r.after ? `nach ${sec(r.after)} erkannt, zählt` : "sofort erkannt", late: `erst nach ${sec(r.after || 0)} erkannt, zu spät`, missed: "nie erkannt", short: "zu kurz zu sehen, zählt nicht"}[r.state];
    return [[main, ...more].join(", "), {hit: "right", late: "late", missed: "missed", short: "other"}[r.state]];
  }
  /** One line per thing: when it was to be seen, and when the system had a frame on it. */
  function lane(from, to, has, cls) {
    const n = last() + 1, e = h("div", {className: "lane"}), bar = (a, b, c) => e.append(h("i", {className: c, style: {left: a / n * 100 + "%", width: (b - a + 1) / n * 100 + "%"}}));
    if (cls) { bar(from, to, cls); return e; }
    for (let k = from; k <= to;) { const on = has.has(k); let j = k; while (j < to && has.has(j + 1) === on) j++; bar(k, j, on ? "in" : "out"); k = j + 1; }
    return e;
  }
  /** The night training uses nothing of it (as in `material`, review.py). Then nobody has to look at the doubtful places either. */
  const idle = () => R.rec.use === "learn" ? R.film : !R.full;
  /** The second look: what is doubtful, and the decision. */
  function second() {
    const p = $("revCheck"), left = R.doubts.filter(d => !R.looked.has(d.key)).length, learn = R.rec.use === "learn", was = p.querySelector(".rows")?.scrollTop || 0;
    p.hidden = !R.done && !R.back;
    if (p.hidden) return;
    if (!R.done) return p.replaceChildren(h("h2", {}, "Zurückgegeben"), h("p", {}, R.back), h("p", {className: "hint"}, "Bessere es nach und melde die Aufnahme dann wieder fertig."));
    if (R.ok) return p.replaceChildren(h("h2", {}, "Freigegeben"), h("p", {className: "hint"}, learn ? (R.film ? "Geschützter Film, deshalb lernt das Training nicht daraus." : R.full ? "Das nächste Training auf diesem PC lernt daraus." : "Das nächste Training auf diesem PC lernt aus den geprüften Rahmen, der Rest der Bilder wird zugedeckt.") + " Wenn du etwas änderst, muss die Aufnahme neu freigegeben werden." : (R.full ? "Neue Modelle werden daran gemessen, gelernt wird daraus nie." : "Als Messlatte für neue Modelle taugt sie erst, wenn auch alles Fehlende eingezeichnet ist.") + " Wenn du etwas änderst, muss die Aufnahme neu freigegeben werden."),
      h("div", {className: "actions"}, h("button", {onclick: () => change(() => {})}, "Freigabe zurücknehmen")));
    if (R.asks) {
      const text = h("input", {type: "text", maxLength: 300, placeholder: "Was fehlt oder stimmt nicht?", "aria-label": "Notiz", onkeydown: e => { if (e.key === "Enter") giveBack(text.value); }});
      if (!p.querySelector("input")) { p.replaceChildren(h("h2", {}, "Zurückgeben"), text, h("div", {className: "actions"}, h("button", {className: "primary", onclick: () => giveBack(text.value)}, "Zurückgeben"), h("button", {onclick: () => { R.asks = false; draw(); }}, "Abbrechen"))); text.focus(); }
      return;
    }
    if (idle()) return p.replaceChildren(h("h2", {}, "Kontrolle ", h("span", {}, "hier nicht nötig")),
      h("p", {className: "hint"}, learn ? "Aus einem geschützten Film lernt das Training nichts, deshalb musst du keine Stellen durchsehen." : "In dieser Stichprobe sind nur die Rahmen geprüft. Neue Modelle werden daran nicht gemessen, deshalb musst du keine Stellen durchsehen."),
      h("div", {className: "actions"}, h("button", {className: "primary", onclick: () => ready()}, "Freigeben"), h("button", {onclick: () => { R.asks = true; draw(); }}, "Zurückgeben")));
    p.replaceChildren(h("h2", {}, "Kontrolle ", h("span", {}, R.doubts.length ? `${num(R.doubts.length - left)} von ${num(R.doubts.length)} Stellen angesehen` : "nichts Auffälliges gefunden")),
      h("p", {className: "hint"}, R.doubts.length ? "Hier passen die Rahmen nicht zu dem, was das System oder das große Modell gesehen hat. Falsch muss davon nichts sein, schau nur hin." : (still() ? "Sieh dir jedes Bild einmal an." : "Spiel die Aufnahme einmal ab.") + " Was auch die Modelle übersehen, kann der PC nicht melden. Sitzen alle Rahmen, kannst du sie freigeben."),
      h("div", {className: "rows"}, ...R.doubts.map(d => h("button", {"aria-pressed": R.note?.key === d.key, className: R.looked.has(d.key) ? "looked" : "", onclick: () => inspect(d)}, h("div", {className: "r1"}, h("b", {}, d.text), h("time", {}, still() ? `Bild ${d.at + 1}` : sec(time(d.at))))))),
      h("div", {className: "actions"}, R.note?.label && R.note.box && R.doubts.some(d => d.key === R.note.key) ? h("button", {onclick: guard(() => { const d = R.note; R.note = null; return enter(d.label, d.box, d.kind === "weapon" ? "system" : "big"); })}, "Doch, das eintragen") : "",
        R.note?.kind === "film" && !R.film ? h("button", {onclick: () => { R.looked.add(R.note.key); change(() => { R.film = true; }); }}, "Ja, geschützter Film") : "",
        h("button", {className: "primary", onclick: () => ready()}, "Freigeben"), h("button", {onclick: () => { R.asks = true; draw(); }}, "Zurückgeben")));
    const rows = p.querySelector(".rows"), on = rows.querySelector("[aria-pressed=true]");      // the list keeps its place, and the chosen line stays in view
    rows.scrollTop = was;
    if (on) rows.scrollTop = Math.max(Math.min(rows.scrollTop, on.offsetTop), on.offsetTop + on.offsetHeight - rows.clientHeight);
  }
  function inspect(d) {
    stop();
    R.looked.add(d.key);
    R.note = d;
    R.sel = d.id && object(d.id) ? d.id : null;
    R.at = d.at;
    draw();
  }
  const giveBack = guard(async text => {
    if (!text.trim()) return toast("Schreib kurz dazu, was nachgebessert werden soll");
    const id = R.rec.id;
    change(() => { R.done = false; R.back = text.trim(); if (still()) R.checked = []; });
    await save();
    if ($("revSaved").textContent === "Gespeichert") await onward(id, control, "Zurückgegeben");
  });
  /** On to the next one of the same sort of work, or back to the list. */
  async function onward(id, which, said) {
    await load();
    const next = which().find(r => r.id !== id);
    if (next) { toast(said + ". Hier kommt die nächste."); return show_(next.id); }
    leave();
    drawHome();
    toast(said + ".");
  }
  /** What a person has to say about the whole recording, see "full" and "film" in review.py. */
  function how() {
    const learn = R.rec.use === "learn", flip = k => () => change(() => { R[k] = !R[k]; });
    $("revHow").replaceChildren(h("h2", {}, "Zu dieser Aufnahme"),
      h("div", {className: "actions"}, h("button", {"aria-pressed": R.film, onclick: flip("film")}, R.film ? "Geschützter Film: an" : "Geschützter Film: aus")),
      h("p", {className: "hint"}, !R.film ? "Einschalten bei Kinofilmen, Serien, YouTube und Werbung. Bei echten Szenen und freien Videos aus lassen." : learn ? "Nicht frei nutzbar: Daraus lernt das Training nie, auch wenn du die Aufnahme freigibst." : "Als Messlatte zählt die Stichprobe, gelernt wird daraus nie."),
      h("div", {className: "actions"}, h("button", {"aria-pressed": !R.full, onclick: () => R.full && flip("full")()}, "Nur die Rahmen geprüft"), h("button", {"aria-pressed": R.full, onclick: () => R.full || flip("full")()}, "Auch alles Fehlende eingezeichnet")),
      R.full ? h("p", {className: "hint"}, "Jede Person und jedes Fahrzeug hat in jedem Bild einen Rahmen. Nur dann zählt, wie viel das System übersieht.") : "");
  }
  function side() {
    second();
    how();
    const o = object(R.sel), here = still() ? R.objects.filter(x => x.from === R.at) : R.objects, bad = R.score.bad.filter(b => !still() || b.from === R.at);
    // the chosen one
    const kinds = Object.entries(NAMES).map(([id, name], n) => h("button", {"aria-pressed": o && o.label === id, title: `Taste ${n + 1}`, onclick: () => rename(id)}, name));
    $("revOne").replaceChildren(...(o ? [
      h("h2", {}, called(o) + " ", h("span", {}, status(o)[0])),
      ...(o.ask ? [h("div", {className: "actions"}, h("button", {className: "primary", onclick: () => decide(o, true)}, "Ja, das ist da"), h("button", {onclick: () => decide(o, false)}, "Nein, hier ist nichts"), h("button", {onclick: () => decide(o, null)}, "Nicht sicher")), h("p", {className: "hint"}, "Bei „Nicht sicher“ zählt die Stelle nicht, und das Training lernt nichts daraus.")] : [h("div", {className: "actions kinds"}, ...kinds)]),
      ...(still() || o.ask ? [] : [h("p", {className: "hint"}, `Zu sehen von ${sec(time(o.from))} bis ${sec(time(o.to))}.`), h("div", {className: "actions"},
        h("button", {onclick: () => change(() => R.at < o.from || R.at > o.to ? put(o, R.at, nearest(o, R.at)) : range(o, R.at, o.to))}, R.at > o.to ? "Bis hier noch da" : R.at < o.from ? "Schon ab hier da" : "Erst ab hier da"),
        h("button", {disabled: R.at <= o.from || R.at > o.to, onclick: () => change(() => range(o, o.from, R.at - 1))}, "Ab hier weg"),
        h("button", {disabled: !o.from, onclick: guard(() => more(o, -1))}, "Davor suchen"), h("button", {disabled: o.to >= last(), onclick: guard(() => more(o, 1))}, "Danach suchen"))]),
      ...(o.ask ? [] : [h("div", {className: "actions"}, h("button", {onclick: () => remove(o)}, "Entfernen, hier ist nichts"), h("button", {"aria-pressed": !!o.skip, onclick: () => change(() => { o.skip = !o.skip; })}, "Zählt nicht (zu weit weg, verdeckt)"))])]
      : [h("h2", {}, "Nichts ausgewählt"), h("p", {className: "hint"}, "Fehlt etwas? Zieh im Bild einen Rahmen darum. Klick auf einen Rahmen, um ihn zu ändern oder zu entfernen.")]));
    // what it is about
    $("revNotes").hidden = !R.rec.notes.length;
    $("revNoteList").replaceChildren(...R.rec.notes.map(n => h("button", {"aria-pressed": R.note === n, onclick: () => mean(n)}, h("div", {className: "r1"}, h("b", {}, n.kind === "alarm" ? KINDS[n.label] || n.label : n.text), h("time", {}, still() ? `Bild ${n.at + 1}` : sec(time(n.at)))),
      h("div", {className: "r2"}, n.kind === "alarm" ? n.text : n.kind === "hand" ? "Dein Knopfdruck" : n.box ? "Klick zeigt dir, was gemeint ist" : ""))));
    // everything in it
    const mark = c => h("i", {className: "swatch " + (c === "late" ? "missed late" : c)}), rank = x => x.ask ? 0 : {missed: 1, late: 2, hit: 3, short: 4}[R.score.objects[x.id]?.state] ?? 5;
    $("revLanes").replaceChildren(...[...here].sort((a, b) => rank(a) - rank(b) || a.from - b.from).map(x => {
      const [text, cls] = status(x);
      return h("button", {"aria-pressed": x.id === R.sel, onclick: () => { R.sel = x.id; if (R.at < x.from || R.at > x.to) R.at = x.from; stop(); draw(); }},
        h("div", {className: "r1"}, h("b", {}, mark(cls), called(x)), h("span", {className: "r2"}, text)), still() ? "" : lane(x.from, x.to, R.hits[x.id] || new Set(), x.ask ? "ask" : x.skip ? "off" : ""));
    }), ...bad.map(b => h("div", {}, h("div", {className: "r1"}, h("b", {}, mark("wrong"), b.group === "weapon" ? "Waffe" : label(b.label)), h("span", {className: "r2"}, (b.double ? "doppelter Rahmen" : "falscher Rahmen") + (still() ? "" : `, ${sec(b.seconds)} lang`)),
      still() ? "" : h("button", {onclick: () => { stop(); R.sel = null; R.at = b.from; draw(); }}, "Zeigen"), h("button", {onclick: () => restore(b)}, "Doch richtig")), still() ? "" : lane(b.from, b.to, null, "bad"))));
    if (!here.length && !bad.length) $("revLanes").replaceChildren(h("p", {className: "empty"}, h("b", {}, "Keine Rahmen"), still() ? "Ist wirklich nichts zu sehen, dann ist das Bild fertig." : "Ist wirklich nichts zu sehen, dann ist der Clip fertig."));
    const asks = here.filter(x => x.ask).length;
    $("revCount").textContent = [here.length ? num(here.length) : "", asks ? `${num(asks)} zu entscheiden` : ""].filter(Boolean).join(", ");
    $("revEarly").textContent = R.early ? `Bei ${num(R.early)} Rahmen hat der PC den Anfang nach vorn verlängert, weil dort wohl schon dasselbe zu sehen war. Schau dir den Anfang bitte an.` : "";
    // buttons
    $("revUndo").disabled = !R.undo.length;
    $("revMine").setAttribute("aria-pressed", R.mine);
    $("revSystem").setAttribute("aria-pressed", R.system);
    $("revBright").setAttribute("aria-pressed", R.bright);
    $("revSpeed").setAttribute("aria-pressed", R.speed < 1);
    $("revReady").textContent = still() ? (R.checked.length > last() || R.checked.length === last() && !R.checked.includes(R.at) ? "Alle Bilder stimmen, fertig" : "Bild stimmt, weiter") : R.full ? "Alles stimmt, fertig" : "Rahmen stimmen, fertig";
    if (R.done) $("revReady").textContent = R.ok ? "Nächste Kontrolle" : "Freigeben";
    $("revNoteMarks").replaceChildren(...(still() ? [] : R.rec.notes.map(n => h("button", {title: n.text, "aria-label": n.text, style: {left: n.at / Math.max(1, last()) * 100 + "%"}, onclick: () => mean(n)}))));
  }
  function mean(n) {
    stop();
    R.note = n;
    const box = n.box, hit = box && R.objects.map(o => [o, boxAt(o, n.at)]).filter(([, b]) => b).map(([o, b]) => [o, cover(b, box)]).sort((a, b) => b[1] - a[1])[0];
    R.sel = hit && hit[1] > .3 ? hit[0].id : null;
    R.at = n.at;
    draw();
  }
  const cover = (a, b) => { const i = Math.max(0, Math.min(a[0] + a[2], b[0] + b[2]) - Math.max(a[0], b[0])) * Math.max(0, Math.min(a[1] + a[3], b[1] + b[3]) - Math.max(a[1], b[1])); return i / (a[2] * a[3] + b[2] * b[3] - i); };
  function rename(id) { const o = object(R.sel); if (!o) return; R.last = id; change(() => { o.label = id; delete o.ask; delete o.name; }); }
  function remove(o) { change(() => { R.objects.splice(R.objects.indexOf(o), 1); R.sel = null; }); }
  /** Yes, no or not sure (null: counts neither way) to a suggestion, then on to the next one. */
  function decide(o, yes) {
    change(() => { if (yes === false) R.objects.splice(R.objects.indexOf(o), 1); else { delete o.ask; if (yes === null) o.skip = true; } R.sel = null; });
    ask();
  }
  function ask() {
    const next = R.objects.find(o => o.ask && (!still() || o.from === R.at));
    if (!next) return false;
    stop();
    R.sel = next.id;
    if (R.at < next.from || R.at > next.to) R.at = next.from;
    draw();
    return true;
  }
  /** A frame of the system that counts as wrong becomes a thing again. */
  function restore(b) {
    const boxes = {};
    for (let k = b.from; k <= b.to; k++) { const i = R.rec.frames[k].shown.find(x => b.id == null ? x.id == null && x.label === b.label : x.id === b.id); if (i) boxes[k] = i.box; }
    if (!Object.keys(boxes).length) return;
    const n = Math.max(0, ...R.objects.map(o => +o.id.slice(1) || 0)) + 1;
    change(() => { R.objects.push({id: "h" + n, label: b.group === "weapon" ? "weapon" : NAMES[b.label] ? b.label : "other", ...(NAMES[b.label] || b.group === "weapon" ? {} : {name: b.label}), from: b.from, to: b.to, keys: thin(boxes), by: "system"}); R.sel = "h" + n; if (R.at < b.from || R.at > b.to) R.at = b.from; });
  }
  async function more(o, dir) {
    const n = await follow(o, [dir], .7);
    toast(n ? `${n} Bilder dazu` : dir < 0 ? "Davor ist es nicht wiederzufinden. Geh ein Bild zurück und zieh den Rahmen selbst." : "Danach ist es nicht wiederzufinden. Geh ein Bild weiter und zieh den Rahmen selbst.");
    if (n) { R.at = dir < 0 ? o.from : o.to; draw(); }
  }
  const ready = guard(async () => {
    if (R.busy) return;
    if (R.done) {               // finished already, so this is the second look
      const id = R.rec.id, rest = idle() ? [] : R.doubts.filter(d => !R.looked.has(d.key));
      if (R.ok) return onward(id, control, "Schon freigegeben");
      if (R.timer) await save();
      if (rest.length) { inspect(rest[0]); return toast(rest.length === 1 ? "Schau dir bitte noch diese Stelle an" : `Schau dir bitte noch ${rest.length} Stellen an, das ist die erste`); }
      change(() => { R.ok = true; });
      await save();
      return $("revSaved").textContent === "Gespeichert" ? onward(id, control, "Freigegeben") : null;
    }
    const left = R.objects.filter(o => o.ask && (!still() || o.from === R.at)).length;
    if (left) { ask(); return toast(left === 1 ? "Ein Vorschlag ist noch offen: Ist hier wirklich etwas?" : `${left} Vorschläge sind noch offen: Ist hier wirklich etwas?`); }
    stop();
    if (still()) {
      const k = R.at;
      change(() => { if (!R.checked.includes(k)) R.checked.push(k); R.done = R.checked.length > last(); if (R.done) R.back = ""; });
      const next = R.rec.frames.findIndex((_, i) => !R.checked.includes(i));
      if (next >= 0) return go(next), draw();
    } else change(() => { R.done = true; R.back = ""; });
    const id = R.rec.id, use = R.rec.use;
    await save();
    if ($("revSaved").textContent !== "Gespeichert") return;
    await onward(id, () => R.list.filter(r => !r.done).sort((a, b) => (b.use === use) - (a.use === use)), "Fertig geprüft, jetzt kann jemand drüberschauen");
  });
  const drop = guard(async () => {
    const id = R.rec.id;
    clearTimeout(R.timer);
    R.timer = 0;
    await api("review/" + id, {delete: true});
    leave();
    await load();
    toast("Aufnahme gelöscht");
  });

  // ---- buttons and keys -------------------------------------------------------------------------------------------
  const press = {revPlay: play, revBack: () => jump(-1), revOn: () => jump(1), revPrev: () => { stop(); go(R.at - 1); side(); }, revNext: () => { stop(); go(R.at + 1); side(); }, revUndo: undo,
    revMine: () => { R.mine = !R.mine; draw(); }, revSystem: () => { R.system = !R.system; draw(); }, revBright: () => { R.bright = !R.bright; draw(); }, revSpeed: () => { R.speed = R.speed < 1 ? 1 : .4; draw(); },
    revWhole: () => { R.zoom = {k: 1, x: 0, y: 0}; frames(); }, revReady: ready, revList_: guard(async () => { leave(); await load(); })};
  for (const [id, fn] of Object.entries(press)) $(id).onclick = fn;
  $("revDrop").onclick = () => $("revDropAsk").replaceChildren(h("span", {}, "Diese Aufnahme endgültig löschen, auch deine Rahmen?"), h("button", {onclick: () => { $("revDropAsk").replaceChildren(); drop(); }}, "Ja, löschen"), h("button", {onclick: () => $("revDropAsk").replaceChildren()}, "Abbrechen"));
  $("revAt").oninput = e => { stop(); go(+e.target.value); side(); };
  addEventListener("keydown", e => {
    if (S.view !== "review" || !R.rec || e.target.matches?.("input:not([type=range]),textarea,select")) return;
    const o = object(R.sel), step = n => { stop(); go(R.at + n); side(); };
    const keys = {" ": play, ArrowLeft: () => e.shiftKey ? jump(-1) : step(-1), ArrowRight: () => e.shiftKey ? jump(1) : step(1), Escape: () => choose(null), Delete: () => o && remove(o), Backspace: () => o && remove(o),
      h: press.revMine, s: press.revSystem, b: press.revBright, z: () => e.ctrlKey && undo(), j: () => o && o.ask && decide(o, true), n: () => o && o.ask && decide(o, false), u: () => o && o.ask && decide(o, null), Enter: ready};
    const kind = Object.keys(NAMES)[+e.key - 1];
    const act = kind && o ? () => rename(kind) : keys[e.key];
    if (!act || (e.ctrlKey || e.metaKey || e.altKey) && e.key !== "z" || R.busy && e.key !== " ") return;
    e.preventDefault();
    act();
  });
  addEventListener("beforeunload", e => { if (R.timer) { save(); e.preventDefault(); } });

  return {
    load: () => R.rec ? draw() : load(),
    open: (id, note) => guard(show_)(id, note),
    state: () => { if (S.view === "review" && !R.rec) { drawSwitches(); if (S.review.n !== R.n) { R.n = S.review.n; guard(load)(); } } },
    leave: () => stop(),
    button: (m, key) => m.rec ? h("button", {onclick: () => review.open(m.rec, [key, m.id])}, "Zurückspulen und prüfen") : "",
  };
})();
