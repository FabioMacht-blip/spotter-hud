"""Night training, step 3: one report (in German) about all specialists.  report.py <folder with one state per specialist>"""
import json
import sys
from pathlib import Path

NAME = {"weapons": "Waffen", "faces": "Gesichter (Verpixeln)", "plates": "Kennzeichen (Verpixeln)", "objects": "Personen und Fahrzeuge"}
PART = {"face": "Gesicht", "firearm": "Schusswaffe", "knife": "Messer", "plate": "Kennzeichen", "person": "Personen", "vehicle": "Autos, Lkw, Busse", "two-wheeler": "Zweiräder"}
root = Path(sys.argv[1])
states = {n: json.loads(p.read_text()) for n in NAME for p in root.glob(f"*-{n}/history.json")}
print("## Morgenbericht\n\n| Spezialist | Prüfer für | am Anfang | jetzt | Läufe | davon besser |\n|---|---|---|---|---|---|")
for n, h in states.items():
    best = next((x["each"] for x in reversed(h) if x["taken"]), None)
    for k, (t, (a, _)) in enumerate(h[0]["each"].items()):
        now = best[t][1] if best else a
        print(f"| {NAME[n] if k == 0 else ''} | {PART[t]} | {a:.1f} % | {now:.1f} % | {len(h) if k == 0 else ''} | {sum(x['taken'] for x in h) if k == 0 else ''} |")
print("\nAnteil der gefundenen Dinge, während Fehlalarme selten bleiben, auf Bildern, aus denen nie gelernt wird.\n")
for n in NAME:
    h = states.get(n)
    if not h:
        print(f"- **{NAME[n]}:** noch nicht gelaufen (erstes Training noch nicht fertig oder Fehler).")
    elif h[-1]["taken"]:
        print(f"- **{NAME[n]}:** im letzten Lauf besser geworden. Vor dem Einbau in die App: verschlossenen Test öffnen.")
    else:
        stuck = next((k for k, x in enumerate(reversed(h)) if x["taken"]), len(h))
        print(f"- **{NAME[n]}:** im letzten Lauf kein Fortschritt" + (f", seit {stuck} Läufen nicht mehr. Braucht andere Bilder oder ein größeres Modell." if stuck >= 5 else "."))
# Two ways of learning from the same pictures against each other (night.py with the setting WAYS).
for f in sorted(root.glob("*-objects/duel-*.json"))[-1:]:
    d = json.loads(f.read_text())
    low, high = d["all"][1]
    print(f"\n## Vergleich vom {d['date']}: Lernen wie bisher gegen Lernen mit Lehrer\n\nPersonen und Fahrzeuge, gleiche Bilder, gleicher Anfang, je {d['hours']:.1f} Stunden. "
          + ("**Der Lehrer hilft.**" if low > 0 else "**Der Lehrer schadet.**" if high < 0 else "**Kein klarer Unterschied.**")
          + "\n\n| geprüft auf | wie bisher | mit Lehrer | Unterschied (zu 95 % dazwischen) |\n|---|---|---|---|")
    for n, k in (("allen Bildern", "all"), ("scharfen Bildern", "sharp"), ("schlechten Bildern", "poor")):
        (a, b), (low, high) = d[k]
        print(f"| {n} | {a:.1f} % | {b:.1f} % | {low:+.1f} bis {high:+.1f} |")
    for k, (a, b) in d["each_poor"].items():
        print(f"| {PART[k]} auf schlechten Bildern | {a:.1f} % | {b:.1f} % | |")
# What a person has checked in the control room (own.py): the only measure that no model had a say in.
mine = {n: next((x["yours"] for x in reversed(h) if x.get("yours")), None) for n, h in states.items()}
if any(mine.values()):
    print("\n## Auf deinen eigenen Stichproben\n\n| Spezialist | Aufnahmen | Dinge | Modell in der App findet | neues Modell findet | Unterschied (zu 95 % dazwischen) | falsche Funde auf 100 Bildern |\n|---|---|---|---|---|---|---|")
    for n, y in mine.items():
        if y:
            a, b = y["found"] or (None, None)
            print(f"| {NAME[n]} | {y['recordings']}{'*' if y.get('near') else ''} | {y['things']} | {'–' if a is None else f'{a:.0f} %'} | {'–' if b is None else f'{b:.0f} %'} | "
                  + (f"{y['between'][0]:+.0f} bis {y['between'][1]:+.0f}" if y["between"] else "zu wenige Aufnahmen") + f" | {y['wrong'][0]:.0f} → {y['wrong'][1]:.0f} |")
    if any(y and y.get("near") for y in mine.values()):
        print("\n\\* Darunter sind Stichproben aus derselben Stunde wie Lernmaterial, das macht die Zahl eher zu gut.")
# How much a night still brings: the user wants to go on until it is next to nothing.
print("\n| Spezialist | Gewinn pro Lauf (Schnitt der letzten 7) | Stand |\n|---|---|---|")
for n, h in states.items():
    level = [h[0]["before"]]
    for x in h:
        level.append(x["after"] if x["taken"] else level[-1])
    last = level[-8:]
    gain = (last[-1] - last[0]) / (len(last) - 1)
    print(f"| {NAME[n]} | {gain:+.2f} Punkte | " + ("noch zu früh für ein Urteil" if len(h) < 7 else "ausgereizt: anderer Schritt nötig (neue Bilder, größeres Modell)" if gain < .1 else "lohnt sich weiter") + " |")
print("\nFür Gefahrensituationen (Sturz, Angriff) gibt es noch keinen Spezialisten: Dafür fehlen freie Beispielvideos mit Angaben von Menschen.")
