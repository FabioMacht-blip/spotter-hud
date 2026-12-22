"""Night training, step 3: one report (in German) about all specialists.  report.py <folder with one state per specialist>"""
import json
import sys
from pathlib import Path

NAME = {"weapons": "Waffen", "faces": "Gesichter (Verpixeln)", "plates": "Kennzeichen (Verpixeln)", "objects": "Personen und Fahrzeuge"}
PART = {"face": "Gesicht", "firearm": "Schusswaffe", "knife": "Messer", "plate": "Kennzeichen", "person": "Personen", "vehicle": "Autos, Lkw, Busse", "two-wheeler": "Zweiräder"}
root = Path(sys.argv[1])
states = {n: json.loads(p.read_text()) for n in NAME for p in root.glob(f"*-{n}/history.json")}
print("## Morgenbericht\n\n| Spezialist | Prüfer für | am Anfang | jetzt | Nächte | davon besser |\n|---|---|---|---|---|---|")
for n, h in states.items():
    best = next((x["each"] for x in reversed(h) if x["taken"]), None)
    for k, (t, (a, _)) in enumerate(h[0]["each"].items()):
        now = best[t][1] if best else a
        print(f"| {NAME[n] if k == 0 else ''} | {PART[t]} | {a:.1f} % | {now:.1f} % | {len(h) if k == 0 else ''} | {sum(x['taken'] for x in h) if k == 0 else ''} |")
print("\nAnteil der gefundenen Dinge, während Fehlalarme selten bleiben, auf Bildern, aus denen nie gelernt wird.\n")
for n in NAME:
    h = states.get(n)
    if not h:
        print(f"- **{NAME[n]}:** in dieser Nacht nicht gelaufen (erstes Training noch nicht fertig oder Fehler).")
    elif h[-1]["taken"]:
        print(f"- **{NAME[n]}:** heute Nacht besser geworden. Vor dem Einbau in die App: verschlossenen Test öffnen.")
    else:
        stuck = next((k for k, x in enumerate(reversed(h)) if x["taken"]), len(h))
        print(f"- **{NAME[n]}:** heute Nacht kein Fortschritt" + (f", seit {stuck} Nächten nicht mehr. Braucht andere Bilder oder ein größeres Modell." if stuck >= 5 else "."))
print("\nFür Gefahrensituationen (Sturz, Angriff) gibt es noch keinen Spezialisten: Dafür fehlen freie Beispielvideos mit Angaben von Menschen.")
