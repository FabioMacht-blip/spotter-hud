# Spotter HUD

Live-HUD fürs iPhone: Die App erkennt und verfolgt Fahrzeuge, Personen und Objekte in Echtzeit, verpixelt Kennzeichen und Gesichter und zeigt alles in einem HUD an. Ein Server auf deinem PC ergänzt die Daten (Marke und Modell über Claude, Wetter, Ort, Sonne, Tempolimit), speichert sie und zeigt alles in einer Leitstelle im Browser: Livebild, Alarme, Suche und Auswertung.

```
iPhone-App (Sideloadly)                        PC (Windows)
Kamera → YOLO26 (Core ML)  → Tracker      ──►  server.py
       → Prüfung → Verpixeln → HUD             ├─ Claude: Marke/Modell/Details, eigenes Auto, Websuche
GPS, Tempo, Kompass, Akku, Temperatur          ├─ Wetter, Ort, Sonne, Tempolimit
       ◄── Fahrzeugdaten, Umgebung ───         ├─ SQLite (server/data/spotter.db)
       ─── verpixeltes Livebild (Option) ──►   ├─ Leitstelle im Browser (http://localhost:8765)
                                               └─ monitor.py (Live-Terminal, optional)
              Verbindung: WLAN oder Tailscale (auch unterwegs)
```

## Was erfasst wird

| Bereich | Daten |
|---|---|
| Auf dem Handy, live | Box und ID je Objekt (VEH / PED / OBJ), Klasse, Konfidenz, geschätzte Entfernung, Annäherung in m/s, bewegt oder steht, Szene-Labels (Apple Vision), Anzahl verpixelter Kennzeichen und Gesichter |
| Personen, nur live auf dem Handy | Box, Entfernung, Haltung (steht / geht / sitzt), Farbe von Oberteil, Hose und Schuhen, mitgeführte Dinge (Rucksack, Tasche, Schirm, Handy …). Gesicht bleibt verpixelt; nichts davon wird gespeichert oder gesendet. |
| Fahrzeuge, live | Tempo fremder Fahrzeuge (aus Entfernung, Annäherung und Seitwärtsbewegung, mit deinem GPS-Tempo verrechnet), Marktwert-Schätzung (Claude) |
| Verfolger-Erkennung | Taucht dasselbe Modell in derselben Farbe mehrmals auf, während du fährst und abbiegst, kommt „POSSIBLE TAIL“. Nur für die laufende Sitzung. |
| Personen-Extras | Strichmännchen-Skelett, Aktion (läuft, rennt, winkt, telefoniert, sitzt, Arme hoch), Laufrichtungs-Pfeil für 2 s, Warnung „CROSSING AHEAD“, Menschenmenge mit Zählung, Hauptlaufrichtung und Heatmap |
| Einsatzfahrzeuge | Sirene über das Mikrofon, blinkendes Blaulicht über die Kamera (nur zusammen mit einem Fahrzeug oder einer Sirene), gemeinsame Warnung |
| Geräusch-Radar | Hupen, Sirenen, Motorräder, Hunde, Glas usw. (Apple-Klassifikator auf dem Handy, Sprache wird ignoriert, nichts wird aufgenommen) |
| Himmel | Flugzeuge mit Flugnummer, Typ, Kennung, Flughöhe, Tempo, Entfernung und Route aus öffentlichen ADS-B-Daten; ISS und helle Satelliten inkl. Starlink. Wird über Kompass und Lagesensor direkt im Kamerabild eingeblendet. |
| Websuche (Antippen) | Für Fahrzeuge und Objekte: Steckbrief aus dem Internet (Motoren, Leistung, Preise, Schwachstellen …) mit Quellen |
| Über Claude (pro Fahrzeug, einmal) | Marke, Modell, Generation, Baujahre, Farbe, Karosserie, Fahrzeugklasse, Antrieb, Zustand, Ansicht, Ausstattung (Dachreling, Anhängerkupplung …), Parkt/Fährt-Schätzung, Sicherheit der Erkennung |
| Eigenes Auto (Host-Scan) | Hinweise aus dem Innenraum (Lenkradlogo, Tacho, Display …) bis zur sicheren Erkennung |
| Umgebung | Temperatur, gefühlte Temperatur, Wetter, Regenwahrscheinlichkeit, Wind, Feuchte, Bewölkung, Sonnenhöhe und -richtung, Sonnenuntergang, Restlicht, Straße, Ortsteil, PLZ, Tempolimit, Straßentyp, Spuren, Belag |
| Sicherheit (Beta) | Wachmodus, Stolperdraht-Linien und Zonen mit Zählern, Herumlungern (> 60 s in einer Zone), abgestellte Taschen, gestürzte Person, Kamera-Manipulation (Linse abgedeckt, Bild unscharf), Gegenstände in der Hand mit Gefahrenstufe, Ziel-Verfolgung mit Zoom-Fenster, Flugobjekt ohne Transponder |
| Ansichten | Wärmebild-Simulation (kein echtes Wärmebild), Kanten-Ansicht, Nachtsicht, LiDAR-Tiefenbild (nur Pro-Modelle) |
| Handy | Position, Genauigkeit, Tempo, Fahrtrichtung, Kompass, Höhe, Akku, Temperaturzustand |

## Rechtliches und Datenschutz (fest eingebaut)

- **Kennzeichen werden nie ausgelesen oder gespeichert.** Ein eigenes kleines Kennzeichen-Modell sucht auf dem Handy reihum auf jedem Fahrzeug nach dem Schild, dazu kommt Apples Texterkennung. Nur das Schild selbst wird verpixelt, bevor etwas angezeigt, gesendet oder gespeichert wird. Ein Fahrzeugbild geht erst an den PC, wenn das Fahrzeug mindestens zweimal nach einem Schild abgesucht wurde. Einzelne Schilder können trotzdem verfehlt werden.
- **Keine Gesichtserkennung.** Gesichter und Köpfe von Personen werden verpixelt: eng um das erkannte Gesicht, sonst um den geschätzten Kopf. Der Rest des Bildes bleibt scharf. Einzelne Köpfe können verfehlt werden. Personen werden nur live beschrieben (Kleidungsfarben, Haltung). Alter, Geschlecht oder Identität werden nicht geschätzt. Der Server nimmt für Personen keine Bilder an und sucht nicht nach ihnen.
- Die Websuche recherchiert nur den Fahrzeug- oder Objekttyp, nie Halter, Fahrer, Kennzeichen oder Standort.
- Claude bekommt nur die bereits verpixelten Ausschnitte und die Anweisung, keine Kennzeichen und keine Personen zu beschreiben.
- Wenn du Videos veröffentlichst: Verpixelung prüfen, und auf Privatgelände und bei erkennbaren Personen die DSGVO beachten.
- Das Geräusch-Radar ordnet Geräusche nur auf dem Handy ein. Es wird nichts aufgenommen, gespeichert oder gesendet; Sprach-Klassen werden verworfen.
- Die Verfolger-Erkennung merkt sich Marke, Modell und Farbe nur im Arbeitsspeicher der laufenden Sitzung. Fahrzeuge werden nicht über Tage hinweg verfolgt.
- Für den Himmel sendet der Server deine auf ca. 1 km gerundete Position an adsb.lol bzw. airplanes.live. Satellitenbahnen kommen von CelesTrak und werden lokal berechnet.
- Sicherheits-Alarme entstehen auf dem Handy. An den PC geht davon eine kurze Textzeile mit Art, Uhrzeit und Position des Handys (z. B. „THREAT // POSSIBLE KNIFE“), die in der Alarmliste gespeichert wird. Bilder oder Beschreibungen von Personen werden nicht gespeichert und nicht an Claude gesendet. Ein „POSSIBLE WEAPON“ ist ein Hinweis zum Hinschauen, keine Feststellung.
- **Livebild zum PC:** standardmäßig aus. Eingeschaltet sendet das Handy nur, solange in der Leitstelle die Live-Ansicht offen ist, dort der Fehler-Wächter läuft oder der Prüfplatz iPhone-Aufnahmen sammelt, und nur das bereits verpixelte Bild. Der Server hält es nur im Arbeitsspeicher und speichert es nicht. Es gibt zwei Ausnahmen, beide sind aus, bis du sie selbst einschaltest. **Fehlerbilder behalten** (unter **Fehler**): Einzelne Bilder, auf denen etwas schiefging, bleiben höchstens 7 Tage auf dem PC; Köpfe und Kennzeichen werden darin noch einmal verpixelt. **iPhone: Aufnahmen** (im **Prüfplatz**): Kurze verpixelte Stücke bleiben auf dem PC, unbearbeitete 3 Tage, von dir bearbeitete, bis du sie löschst. Auf dem Handy steht dann „LIVE AN PC“. Die Verpixelung kann einzelne Köpfe oder Kennzeichen verfehlen.
- Die Suche in der Leitstelle gilt für Fahrzeuge und Objekte an einem Tag. Personen werden nur gezählt, Kennzeichen gibt es nicht.
- Anmeldungen, Live-Zugriffe, bearbeitete Alarme, Exporte und Löschungen stehen in einem Protokoll. Nachträgliche Änderungen einzelner Einträge fallen auf.
- Automatisches Löschen ist einstellbar (24 Stunden bis 30 Tage), steht am Anfang aber auf „Nie“. Für Videoaufnahmen nennt die [Orientierungshilfe der DSK](https://datenschutzkonferenz-online.de/media/oh/20200903_oh_vü_dsk.pdf) 72 Stunden als Richtwert.
- Die Verbindung zwischen Handy, PC und Browser ist nicht selbst verschlüsselt (http). Nur im eigenen WLAN oder über Tailscale nutzen, nie per Portfreigabe ins Internet stellen.
- Wetter, Ort und Tempolimit fragt der Server bei Open-Meteo, Nominatim und Overpass (OpenStreetMap) ab. Diese Dienste sehen dabei deine Position. Abschalten mit `SPOTTER_LOOKUPS=0`.

## 1. PC-Server einrichten

Voraussetzung: Python 3.11 oder neuer.

```powershell
cd server
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

Zugang zu Claude (für Marke und Modell):

```powershell
ant auth login
```

Alternativ eine Umgebungsvariable `ANTHROPIC_API_KEY` mit einem Key von console.anthropic.com setzen. Ohne Zugang läuft alles andere trotzdem.

Starten:

```powershell
.venv\Scripts\python server.py
```

Oder einfach `start_pc.cmd` im Hauptordner doppelklicken (oder eine Desktop-Verknüpfung darauf legen): Es holt die neueste Version, startet den Server und öffnet die Leitstelle im Browser. Läuft der Server schon, öffnet sich nur die Leitstelle.

Der Server zeigt beim Start seine Adressen und den **Token**, den du in der App einträgst. Wenn Windows nach der Firewall fragt: privates Netzwerk erlauben.

Live-Terminal (optional, zweites Fenster):

```powershell
.venv\Scripts\python monitor.py
```

### Einstellungen (Umgebungsvariablen)

| Variable | Standard | Bedeutung |
|---|---|---|
| `SPOTTER_PORT` | 8765 | Port |
| `SPOTTER_MODEL` | claude-opus-5-5 | Claude-Modell. `claude-haiku-5-5` ist deutlich günstiger und schneller, erkennt aber weniger genau. |
| `SPOTTER_EFFORT` | low | Denkaufwand pro Erkennung (low / medium / high) |
| `SPOTTER_MAX_CALLS_PER_DAY` | 300 | Tageslimit für Claude-Aufrufe (Kostenschutz) |
| `SPOTTER_VISION` | 1 | `0` schaltet Claude ganz ab |
| `SPOTTER_LOOKUPS` | 1 | `0` schaltet Wetter-, Orts- und Tempolimit-Abfragen ab |
| `SPOTTER_SEARCH` | 1 | `0` schaltet die Websuche ab |
| `SPOTTER_SEARCH_EFFORT` | medium | Denkaufwand pro Websuche |
| `SPOTTER_MAX_SEARCHES_PER_DAY` | 40 | Tageslimit für Websuchen. Jede Suche kostet zusätzlich zu den Tokens eine kleine Suchgebühr. |

Ohne Handy testen:

```powershell
.venv\Scripts\python ..\tools\fake_phone.py --host 127.0.0.1:8765 --token DEIN_TOKEN --alarms
```

## 2. Verbindung Handy ↔ PC

- **Zuhause im WLAN:** In der App die lokale Adresse eintragen, die der Server anzeigt (z. B. `192.168.1.20`).
- **Unterwegs:** [Tailscale](https://tailscale.com) auf PC und iPhone installieren und mit demselben Konto anmelden. In der App die Tailscale-Adresse des PCs eintragen (beginnt mit `100.`). Das läuft auch über Mobilfunk.

## 3. App bauen und installieren (ohne Mac)

Die `.ipa` wird kostenlos auf einem Mac-Server von GitHub gebaut:

1. Dieses Projekt in ein GitHub-Repository hochladen.
2. Unter **Actions → iOS build (unsigned IPA)** startet der Build bei jedem Push automatisch, oder du startest ihn mit **Run workflow**. Er lädt dabei die Modelle und wandelt sie für Core ML um.
3. Danach unter dem Lauf eines der Artefakte **SpotterHUD-ipa-…** herunterladen und entpacken. Gebaut wird auf fünf Arten von Macs, weil oft nicht jede frei ist; alle Dateien sind gleichwertig. Hat GitHub stundenlang gar keinen Mac frei („The job was not acquired by Runner …“), baut [Codemagic](https://codemagic.io) dieselbe App: dort anmelden, das Projekt über seine öffentliche Adresse hinzufügen (Zugriff auf das GitHub-Konto ist nicht nötig), den Ablauf **Spotter HUD** aus `codemagic.yaml` starten und `SpotterHUD.ipa` von der Seite des Laufs laden (250 Minuten im Monat sind kostenlos).
4. `SpotterHUD.ipa` mit **Sideloadly** und deiner Apple-ID aufs iPhone spielen. Mit einer kostenlosen Apple-ID läuft die App 7 Tage und muss dann neu signiert werden.
5. Auf dem iPhone den Entwicklermodus aktivieren und dem Entwickler vertrauen (Einstellungen → Allgemein → VPN & Geräteverwaltung).

Hinweis: Bei privaten Repositories zählen Mac-Builds gegen das kostenlose Actions-Kontingent von GitHub, bei öffentlichen nicht.

## 4. Leitstelle am PC

Im Browser `http://localhost:8765` öffnen und mit dem Token anmelden (`start_pc.cmd` und `server.py --open` melden dich selbst an).

- **Live:** Kamerabild mit Boxen und Zonen, Gerätedaten, Liste der Objekte, letzte Alarme und Tagesverlauf. Für das Bild am iPhone in den Einstellungen **Livebild an Leitstelle** einschalten, sonst siehst du nur Boxen und Daten.
- **Alarme:** neu, in Bearbeitung, zurückgestellt, geschlossen (echter Alarm, Fehlalarm, Test), mit Notiz und Export als CSV-Tabelle. Gleiche Meldungen kurz hintereinander werden zusammengefasst.
- **Prüfplatz:** Aufnahmen zurückspulen, Rahmen selbst zeichnen, ändern und löschen, und Zahlen, die ein Mensch gezählt hat (siehe unten).
- **Fehler:** der Fehler-Wächter, die Trefferquote am iPhone (beides siehe unten) und was heute schiefging, zum Bestätigen mit „Stimmt“ oder „Stimmt nicht“.
- **Teststraßen:** Dauertest mit öffentlichen Straßenkameras aus London und Finnland (siehe unten).
- **Suche:** Fahrzeuge und Objekte eines Tages nach Klasse, Farbe, Uhrzeit, Marke und Modell.
- **Auswertung:** Zahlen pro Stunde, Fahrzeugklassen, Alarmarten, Anteil der Fehlalarme.
- **System:** Geräte, Speicher, automatisches Löschen, Protokoll.

### Prüfplatz

Alle anderen Zahlen in diesem Projekt schätzen Modelle. Was sie alle übersehen, fehlt auch in der Statistik. Im Prüfplatz sagst du, was wirklich zu sehen war.

- **Einschalten:** Beides ist am Anfang aus. **iPhone: Aufnahmen** hebt die 10 Sekunden vor und nach einem Alarm oder notierten Fehler auf, dazu ab und zu ein zufälliges Stück von 20 Sekunden. Am iPhone muss dafür **Livebild an Leitstelle** an sein. **Teststraßen: Aufnahmen** hebt etwa alle 20 Minuten einen Clip oder ein paar Bilder auf. Der Knopf **Diesen Moment aufheben** in der Live-Ansicht sichert die letzten und die nächsten 10 Sekunden.
- **Ansehen:** abspielen, bildweise oder sekundenweise zurück und vor, langsam, heller, vergrößern mit dem Mausrad. „Darum geht es“ springt zu dem Bild, in dem etwas notiert wurde, und markiert, welches Fahrzeug oder welcher Gegenstand gemeint war. Von Alarmen, Fehlern und Teststraßen führt **Zurückspulen und prüfen** direkt dorthin.
- **Verbessern:** Fehlt etwas, ziehst du einen Rahmen darum. Der PC verfolgt es durch den Clip und hört auf, sobald das Bild wechselt (Filmschnitt) oder er es nicht mehr sicher wiedererkennt (`server/scenes.py`). Ist es länger zu sehen, ziehst du den Rahmen dort nach. Jeder Rahmen lässt sich verschieben, umbenennen, entfernen oder als „zählt nicht“ kennzeichnen (zu weit weg, verdeckt). Vorschläge der großen Modelle musst du mit Ja oder Nein beantworten. Alles speichert sich von selbst und lässt sich rückgängig machen.
- **Nur die Rahmen prüfen oder alles?** Am Anfang gilt **Nur die Rahmen**: Du beantwortest die offenen Fragen und entfernst falsche Rahmen, Fehlendes darfst du weglassen. Dann zählt, wie viele Rahmen richtig waren. Wie viel übersehen wurde, weiß in so einer Aufnahme niemand. Erst mit **Auch alles Fehlende eingezeichnet** zählt sie auch dafür. Der Schalter **Geschützter Film** ist für Kinofilme, Serien, YouTube und Werbung: Sie gehören jemandem, deshalb lernt das Training nie daraus. Bei echten Szenen und Videos mit freier Lizenz bleibt er aus. Geprüfte freie Videos zum Abfilmen stehen in [FREIE-VIDEOS.md](FREIE-VIDEOS.md).
- **Vorgezeichnet heißt nicht richtig:** Die Rahmen des Systems sind schon da, damit du weniger zeichnen musst. Das kann beeinflussen. Mit der Taste H blendest du sie aus und schaust zuerst selbst. Bist du dir bei einem weißen Rahmen nicht sicher, nimm **Nicht sicher**: Dann zählt die Stelle nicht, und das Training lernt nichts daraus.

So wird gezählt, für Fahrzeuge und Personen getrennt:

| | Bedeutung |
|---|---|
| rechtzeitig erkannt | Der Rahmen sitzt spätestens 1 Sekunde, nachdem etwas zu sehen war, und bleibt mindestens 0,4 Sekunden. Nur das ist ein Treffer. |
| zu spät | Der Rahmen kommt später als nach 1 Sekunde. Kein Treffer, wird aber mit den Sekunden extra gezählt. |
| nie erkannt | Es kommt kein Rahmen. Was kürzer als 1 Sekunde zu sehen war, zählt dann nicht. |
| falscher Rahmen | Dort ist nichts, und der Rahmen bleibt länger als 0,4 Sekunden. |
| Fehler in 15 Minuten | Zu spät, nie erkannt, falsche und doppelte Rahmen und falsche Namen, hochgerechnet auf 15 Minuten. Erst ab 2 geprüften Minuten. |

- **Zwei Stapel, die sich nie mischen:** **Stichproben** wählt der Zufall. Nur sie ergeben die Zahlen, und aus ihnen darf nie gelernt werden. Aufnahmen mit **Fehlern und Alarmen** sind Material zum Lernen und zählen nicht mit, weil sie ausgesucht wurden. Bei den Teststraßen entscheidet die Kamera über den Stapel, damit dieselbe Straße nie in beiden liegt.
- **Kontrolle vor dem Benutzen:** Was fertig geprüft ist, steht unter **Zu kontrollieren**. Der PC sucht darin Stellen, die nicht zusammenpassen: Ein Modell sah etwas, wo nichts eingetragen ist, ein Rahmen hört auf, obwohl das Bild gleich bleibt, läuft über einen Filmschnitt weiter, springt oder sitzt daneben, zwei liegen übereinander, der Name weicht ab, eine gemeldete Waffe war keine, oder die Aufnahme sieht nach einem Film aus. Jemand schaut sie an, verbessert sie und gibt die Aufnahme **frei** oder gibt sie mit einer Notiz **zurück**. Am besten ist das ein anderer Mensch, denn eigene Fehler übersieht man leicht zweimal. Wer nichts Auffälliges sieht, sollte trotzdem einmal abspielen: Was auch die Modelle übersehen, kann der PC nicht melden. Wird danach etwas geändert, muss neu freigegeben werden. Bei geschützten Filmen und bei Stichproben, in denen nur die Rahmen geprüft sind, entfällt dieses Durchsehen, denn das Training benutzt sie nicht.
- **Letzter Blick (freiwillig):** Mit `tools/last_look.py` kann noch jemand alle Antworten als kleine Bilder durchsehen und jeder Aufnahme ein Go geben. Sobald es dafür die Datei `review_go.json` gibt, lernt das Training nur noch aus Aufnahmen mit Go. Wird eine danach geändert, braucht sie ein neues.
- **Was mit Freigegebenem passiert** (`tools/nightly/own.py`, nur auf diesem PC): Aus **Fehlern und Alarmen** lernt das nächste Training Personen und Fahrzeuge, und der Waffen-Agent bekommt gemeldete Waffen, die keine waren, als Warnung. Wurden nur die Rahmen geprüft, bleiben nur diese Stellen sichtbar und der Rest wird zugedeckt, sonst würde es dort „hier ist niemand“ lernen. Es nimmt höchstens ein Bild pro Sekunde und 20 pro Aufnahme, und eigene Bilder machen nur etwa ein Zehntel aus. An **Stichproben** wird nach dem Training das neue Modell neben dem aus der App gemessen; das steht im Prüfplatz und im Morgenbericht, entscheidet aber nichts allein. Dafür taugen nur Stichproben, in denen alles eingezeichnet ist. Was zeitlich an eine Stichprobe grenzt, wird nicht gelernt; Stichproben aus derselben Stunde wie Lernmaterial zählen mit, stehen aber extra dabei, weil sie die Zahl eher zu gut machen. Personen auf Straßenbildern und alles, was nicht zählt, wird vorher übermalt. Gesichter, Kennzeichen und echte Waffen werden aus eigenen Aufnahmen nicht gelernt. Die Bilder bleiben auf dem PC; ein Modell, das daraus gelernt hat, kann später in die App und damit ins öffentliche Projekt kommen.
- **Wie viele es braucht:** Neben jeder Quote steht, zwischen welchen Werten sie mit 95 % Sicherheit liegt. Ab etwa 100 gezählten Fahrzeugen und Personen wird sie brauchbar, ab etwa 400 zeigt sie kleine Fortschritte.
- **Speicher:** `server/data/review`, nur auf diesem PC, höchstens 6 GB. Unbearbeitetes wird nach 3 Tagen (iPhone) oder 7 Tagen (Teststraßen) gelöscht, Bearbeitetes bleibt, bis du es löschst. Alle Bilder sind verpixelt; einzelne Köpfe oder Kennzeichen kann die Verpixelung verfehlen.
- **Prüfen:** `python tools/review_cases.py` testet Zählregel, Speichern, Löschen und die Trennung der Stapel mit erfundenen Szenen, `python tools/own_cases.py` den Weg von der Freigabe bis ins Training.

### Fehler-Wächter

Zwei viel größere Modelle auf dem PC (YOLO26x und RT-DETR-x) sehen das Livebild mit an und vergleichen es mit dem, was das iPhone anzeigt. Fällt ihnen über mehrere Bilder dasselbe auf, notieren sie es: Person oder Fahrzeug übersehen, Rahmen im Leeren, verwechselt, doppelt, Rahmen sitzt falsch, Waffe gemeldet, wo nur ein Handy zu sehen ist, Kennzeichen noch lesbar.

- **Einschalten:** in der Leitstelle unter **Fehler**. Am iPhone muss **Livebild an Leitstelle** an sein. Er braucht die Python-Umgebung des Nachttrainings (`training/venv`) und die Modelle in `training/watch/models`.
- **Protokoll:** `server/data/fehlerbericht.md` fasst die letzten sieben Tage zusammen (Art, Größe, Licht, Dauer) und ist als Vorlage für die nächste Verbesserung gedacht.
- **Er kann irren.** Er ist eine zweite Meinung, kein Maßstab. Das Nachttraining lernt deshalb weiter nur aus Angaben von Menschen, nie direkt aus seinen Funden (was er findet, kannst du im Prüfplatz bestätigen). „Stimmt nicht“ macht ihn strenger.
- **Gemessen** an 14 öffentlichen Videoausschnitten mit dichtem Fußgängerverkehr (MOT17, von Menschen beschriftet, `tools/watch/video.py`): Von 39 Meldungen „Person übersehen“ waren 32 richtig, auf den sechs Ausschnitten, die nicht zum Einstellen dienten, 6 von 6. Von den länger dauernden Aussetzern bemerkt er dort aber nur etwa jeden vierzehnten; die übrigen sind meist kleine, halb verdeckte Menschen, bei denen auch die großen Modelle unsicher sind. Keine Meldung heißt also nicht, dass alles stimmt. Auf einem einzelnen Alltagsfoto stimmt ein starker Verdacht nur gut jedes zweite Mal (COCO, 29 von 53); deshalb wartet er immer mehrere Bilder ab.

### Trefferquote am iPhone

Solange der Fehler-Wächter mitschaut, zählt er in jedem geprüften Bild: Wie viele Personen und Fahrzeuge sind da, wie viele davon hat das iPhone eingerahmt, und wie viele seiner Rahmen sind falsch? Unter **Fehler** steht das für den gewählten Tag und für die letzten 14 Tage nach Größe, Licht, Modus (Normal oder Sparmodus), App-Version und Tag. Die App nennt ihre Version ab dem ersten Update nach dem 23. Dezember 2026.

- **Gespeichert** wird eine Zeile Zahlen pro Minute, keine Bilder und keine Orte.
- **Groß, mittel, klein:** im Livebild (540 × 960 Punkte) mindestens 160, mindestens 60 und mindestens 20 Punkte hoch. Kleineres zählt nicht.
- **Geschätzt, nicht gezählt:** Niemand hat eingetragen, was wirklich im Bild ist. Jeder Rahmen des iPhones und jeder Verdacht der großen Modelle zählt mit der Wahrscheinlichkeit, dass er stimmt. Für das, was alle übersehen, gibt es einen Zuschlag nach Größe.
- **Geprüft** an MOT17-Videos und Fotos aus Open Images V7, in denen Menschen alles eingezeichnet haben (`tools/watch/quality.py`). Die eine Hälfte diente zum Einstellen, die andere nur zur Kontrolle. Dort lag die Quote ohne kleine Dinge bei Personen im Schnitt 6,7 Punkte daneben, in Videos meist zu streng, bei Fahrzeugen 2,8 Punkte zu streng (nur Fotos). Der Anteil falscher Rahmen lag bei Personen 3,4 Punkte daneben, in einzelnen Videos bis zu 12 Punkte zu freundlich, bei Fahrzeugen 0,2 Punkte.

  | Nur zur Kontrolle, normales Modell | wirklich gefunden | Leitstelle zeigt |
  |---|---|---|
  | Personen auf Fotos | 71 % von 1.389 | 77 % |
  | Personen in sechs Videoausschnitten | 70 bis 94 % | 60 bis 84 % |
  | Fahrzeuge auf Fotos | 76 % von 380 | 73 % |

  Zählt man nur, was beide großen Modelle sicher sehen, käme bei denselben Bildern fast immer über 90 % heraus. Diese Zahl ist viel zu schön.
- **Kleines nur grob:** Weit entfernte Menschen haben auch die Leute oft weggelassen, die die Videos beschriftet haben. Deshalb steht „klein“ für sich und zählt in den großen Zahlen nicht mit.

### Teststraßen

Jede Minute prüft der PC Bilder von öffentlichen Straßenkameras. Das schnelle Modell des iPhones (YOLO26s) sucht darin Fahrzeuge und Personen, die beiden großen Modelle des Wächters prüfen nach. Die Leitstelle zeigt die Bilder mit Rahmen, was übersehen wurde, und den Anteil der erkannten Fahrzeuge nach Größe, Licht und Tag. Zwei Quellen wechseln sich ab und werden getrennt gezählt. In der Ansicht stehen sie nebeneinander (am Handy untereinander), oder du zeigst nur eine an:

| | London | Finnland |
|---|---|---|
| Was kommt | ein Clip von etwa zehn Sekunden, mit vereinfachter Verfolgung | 20 Einzelbilder von 20 Kameras |
| Größe | 352 × 288 Punkte | 1280 × 720 Punkte |
| Herausgeber | [Transport for London](https://tfl.gov.uk/corporate/terms-and-conditions/transport-data-service), Powered by TfL Open Data | [Fintraffic / digitraffic.fi](https://www.digitraffic.fi/en/terms-of-service/), Lizenz [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) |
| Schlüssel | eigener Schlüssel von [api-portal.tfl.gov.uk](https://api-portal.tfl.gov.uk/), ohne ihn und ohne Zustimmung zu den Bedingungen wird dort nichts geladen | keiner |

- **Groß und klein getrennt:** Groß heißt mindestens 40 Punkte hoch im Kamerabild. Auf 320 freien Fotos fand das schnelle Modell Autos ab 80 Punkten Höhe in Londoner Bildgröße zu 86 % und in voller Größe zu 89 %, Autos von 10 bis 20 Punkten dagegen zu 24 % und 76 % (nur 29 Autos). Was bei kleinen Fahrzeugen in London fehlt, liegt also oft an der Kamera, bei großen eher am Modell. Auf den Einzelbildern zählt alles mit, einzeln notiert wird ein Fehler erst ab 30 Punkten Höhe.
- **Datenschutz:** Gespeichert werden nur Zahlen und Text, außer du schaltest im Prüfplatz **Teststraßen: Aufnahmen** ein. Zum Öffnen liegt ein Clip kurz als Zwischendatei auf der Festplatte und wird sofort gelöscht, die Einzelbilder bleiben im Arbeitsspeicher. Dort bleiben die neuesten Bilder bis zu den nächsten, Personen und Kennzeichen, die eines der Modelle findet, sind darin verpixelt. Niemand wird über mehrere Kameras verfolgt. Der Schlüssel von TfL liegt in `server/data/tfl_key.txt` und geht nur an TfL. Finnland erfährt den Namen des Programms, sonst nichts über dich außer deiner Internetadresse, wie bei jedem Seitenaufruf.
- **Nur ein Test, kein Training:** Solange niemand eingetragen hat, was auf diesen Bildern wirklich zu sehen ist, lernt ein Modell daraus nur seine eigenen Fehler. Eintragen kannst du es im Prüfplatz.
- **Pausen:** solange ein Training läuft, solange der Wächter das Livebild prüft, und von 22 bis 7 Uhr. Ein Durchgang kostet eine RX 6600 etwa 5 bis 14 Sekunden Rechenzeit.
- **Die Zahlen sind geschätzt:** Niemand zählt nach, und bei Nebel und Bewegung übersehen auch die großen Modelle viel. Deshalb zählt alles, was eines von ihnen vermutet, mit der Wahrscheinlichkeit, dass es stimmt (`tools/roads/chance.py`, eingestellt auf der einen Hälfte von 320 Fotos mit Angaben von Menschen, geprüft auf der anderen). Bis zum 23. Dezember 2026 zählte nur, was beide sicher sahen, das war viel zu freundlich:

  | Vom iPhone-Modell gefundene Fahrzeuge | wirklich | früher angezeigt | jetzt angezeigt |
  |---|---|---|---|
  | Fotos, wie sie sind | 85 % | 92 % | 82 % |
  | dieselben Fotos mit Nebel, Bewegung, Unschärfe | 54 % | 87 % | 66 % |
  | klein und gestaucht wie in London | 52 % | 70 % | 58 % |

  Gegenprobe an 39 finnischen Bildern, Fahrzeug für Fahrzeug von der KI Claude am Bild abgeglichen: Das iPhone-Modell fand 21 von 37 Fahrzeugen, die mindestens 20 Punkte breit sind (57 %), angezeigt würden 64 %. Die Anzeige ist also weiterhin etwas zu freundlich, bei schlechtem Wetter am meisten, und was weit weg und winzig ist, zählt sie kaum mit. Für Personen gab es nur wenige Fotos.
- **Rahmen:** grün hat das iPhone-Modell gefunden, orange gestrichelt hat es wahrscheinlich übersehen, fein gepunktet ist nur eine Vermutung.
- **Prüfen:** `python tools/roads/cases.py` testet Ablauf, Pausen, beide Quellen und den Umgang mit dem Schlüssel ohne Netz und ohne Grafikkarte.

### Agents: die Kamera für das Training

Der Bereich „Agents“ zeigt für jeden, der auf dem PC lernt, prüft oder testet, einen kleinen Bildschirm, und für den ausgewählten einen großen. Wer gerade arbeitet, kommt von allein nach vorn.

- **Woran er arbeitet:** das Bild, mit dem er in diesem Moment beschäftigt ist, mit dem Schritt (neue Bilder holen, eigene Fehler suchen, Bilder absichtlich verschlechtern, üben, Prüfung) und wie weit er ist. In der Prüfung stehen das bisherige und das neue Modell nebeneinander, beim Lernen mit Lehrer das scharfe Bild des Lehrers neben dem schlechten des Schülers.
- **Worauf er achtet:** Mit „Blick zeigen“ leuchten die Stellen gelb, die bei seiner Entscheidung am meisten gezählt haben (Verfahren: LayerCAM, Jiang u. a. 2021). Das erklärt diese eine Entscheidung und ist kein Beweis, dass er immer dorthin schaut.
- **Womit er übt:** wie viele neue Bilder, wie viele eigene Fehler, was darauf zu sehen ist, die Übungsnote nach jeder Runde und das Ergebnis der Prüfungen.
- **Aufzeichnung:** Alle paar Minuten bleibt ein Moment aufbewahrt (höchstens 60 je Agent). Mit „Abspielen“ siehst du später, was tagsüber lief. Beim nächsten Training desselben Agents werden sie gelöscht.
- **Kostet das Training fast nichts:** Neue Bilder gibt es alle drei Sekunden, solange die Seite offen ist, sonst einmal in der Minute; jedes hält das Training höchstens rund 0,1 Sekunden auf (gemessen auf dem Prozessor, der Wert steht im Protokoll jedes Laufs). Der Blick wird auf dem Prozessor mit einer Kopie des Modells ausgerechnet. Dafür braucht er rund 2 GB Arbeitsspeicher; sind weniger als 6 GB frei, gibt es Bilder ohne Blick. Geht etwas schief, läuft das Training ohne Bilder weiter. Mit und ohne Kamera kommt genau dasselbe Modell heraus (nachgeprüft auf dem Prozessor, alle Gewichte gleich).
- **Datenschutz:** Zu sehen sind freie Fotos aus der Sammlung Open Images und verpixelte Bilder, die du im Prüfplatz freigegeben hast; bei den Agents für Gesichter und Kennzeichen sind diese verpixelt. Beim Wächter erscheint das verpixelte Livebild vom iPhone. Es kommt nur aus dem Arbeitsspeicher, und das Ansehen steht im Protokoll.
- **Prüfen:** `python tools/agents_cases.py` testet die Anzeige mit erfundenen Zuständen.

Dasselbe kurz im Terminal: `agenten.cmd` doppelklicken. Ein Fenster zeigt, welcher Spezialist gerade lernt, wie weit er ist, was der Prüfer gemessen hat, was der Wächter gefunden hat und wie die Teststraßen laufen. Es liest nur mit; Schließen beendet nichts.

## 5. App benutzen

- Beim ersten Start öffnen sich die Einstellungen: Server-Adresse und Token eintragen und auf **Verbinden** tippen. Später geht das über das Zahnrad unten links.
- Kamera, Standort und „Lokales Netzwerk“ erlauben.
- **Detailansicht und Websuche:** Auf eine Box oder ein Bild unter „Recent Reads“ tippen. Es öffnet sich alles, was die App über das Objekt weiß. Mit **Im Internet nachschlagen** sucht der Server im Netz (braucht Claude-Zugang).
- **Himmel:** Handy in den Himmel halten. Flugzeuge erscheinen als Raute, die ISS mit Fadenkreuz, Satelliten als Kreis. Der Kompass sollte kalibriert sein (einmal eine Acht in die Luft zeichnen). Die Satellitenbahnen lädt der Server beim ersten Mal im Hintergrund, das kann 1–2 Minuten dauern.
- **Geräusch-Radar und Himmel** lassen sich in den Einstellungen unter „Extras“ abschalten.
- **Wachmodus:** Handy ruhig hinstellen (Stativ, Halterung). Nach etwa 8 Sekunden ohne Bewegung steht oben rechts **GUARD // ARMED**. Erst dann sind Zonen, Herumlungern, abgestellte Taschen und Kamera-Manipulation scharf. Sobald du das Handy bewegst, ist der Wachmodus wieder aus.
- **Zonen:** Unten auf **ZONE** tippen, **LINE** (Stolperdraht) oder **ZONE** (Rechteck) wählen und mit dem Finger ziehen. **CLEAR** löscht alle, **DONE** beendet das Zeichnen.
- **Ziel verfolgen:** Doppelt auf eine Box tippen. Oben rechts erscheint ein Zoom-Fenster (**TARGET LOCKED**). Nochmal doppelt tippen oder auf ✕ beendet es.
- **Ansicht:** **VIEW** schaltet durch Normal, Wärmebild-Simulation, Kanten und Nachtsicht (mit LiDAR auch Tiefenbild).
- **LiDAR** (iPhone Pro): in den Einstellungen einschalten und die App neu starten. Dann misst die App die Entfernung bis ca. 5 m genau („LIDAR“ hinter der Zahl).
- **Host-Scan:** Auf **SCAN** tippen und Lenkrad, Tacho, Display und Schaltknauf filmen. Die Hinweise sammeln sich, bis das Auto sicher erkannt ist.
- **Aufnehmen fürs Video:** Die iOS-Bildschirmaufnahme (Kontrollzentrum) nimmt das HUD mit verpixeltem Bild auf.

## Projektstruktur

```
server/     server.py (WebSocket-Server), console.py und web/ (Leitstelle), review.py und scenes.py (Prüfplatz), monitor.py (Terminal), enrich.py (Claude),
            environment.py (Wetter/Sonne/Ort/Tempolimit), sky.py (Flugzeuge/Satelliten),
            db.py (SQLite), config.py
ios/        SpotterHUD/ (Swift-Quellcode), project.yml (XcodeGen)
.github/    workflows/ios.yml (baut die .ipa)
tools/      fake_phone.py (simuliert die App), Trainings- und Messprogramme für Modelle, Tracker und Entfernungen
house/      Hausmodell (Simulation)
```

## Bausteine und Lizenzen

Dieses Projekt steht unter der [GNU Affero General Public License 3.0](LICENSE): Jeder darf es nutzen, ändern und weitergeben, muss den Quellcode dann aber unter derselben Lizenz offenlegen. Das gilt auch, wenn er es nur als Dienst im Netz anbietet.

- Waffen und Gegenstände in der Hand: Ultralytics YOLOE-26 (AGPL-3.0) mit fester Wortliste (`tools/weapons/export.py`).
- Objekterkennung: Ultralytics YOLO26 (AGPL-3.0). Für private Nutzung oder ein offenes Projekt passt das. Wer die App verkaufen will, braucht eine Ultralytics-Lizenz oder ein anderes Modell.
- Apple Vision (Gesichter, Text, Personen, Szene, Gegenprüfung), Core ML, AVFoundation.
- Apple SoundAnalysis (Geräusch-Klassifikator), CoreMotion (Lage im Raum).
- Claude API (Anthropic), Open-Meteo, OpenStreetMap (Nominatim, Overpass), astral.
- adsb.lol und airplanes.live (ADS-B, ODbL), CelesTrak (Satellitenbahnen), sgp4.

## Erkennung

- Das Modell sieht das Kamerabild im Hochformat mit 1024×576 Pixeln, also unverzerrt. Standard ist YOLO26l (genau). Ist das iPhone dafür zu langsam oder spart es Energie, schaltet die App automatisch auf YOLO26s um. Unten rechts steht, welches Modell läuft und wie viele Millisekunden es braucht.
- Jedes zweite Bild wird zusätzlich die Bildmitte vergrößert untersucht. So werden weit entfernte Autos und Personen am Horizont etwa 1,7-mal größer gesehen.
- Ein Kalman-Filter glättet Boxen, Entfernung und Tempo. Kurz verdeckte Objekte behalten ihre ID bis zu 2 Sekunden; danach erkennt die App sie bis zu 10 Sekunden lang an Farbe, Größe und Position wieder (nur im Arbeitsspeicher).

## Gegen Fehlerkennungen

Ein Treffer wird erst angezeigt, wenn er mehrere Bilder lang stabil ist und bestätigt wurde:

- Große Fahrzeuge und Objekte: Apples Bildklassifizierung muss im Ausschnitt etwas Passendes sehen (z. B. Auto, Reifen, Straße). Sonst bleibt der Treffer verborgen.
- Große Personen: Apples Personen- oder Skeletterkennung muss zustimmen. Eine Hand oder ein Arm allein reicht nicht.
- Kleine, weit entfernte Objekte: Hier funktionieren Apples Prüfungen nicht zuverlässig. Sie werden deshalb angezeigt, wenn sie in den meisten Bildern mit guter Sicherheit gefunden werden (Personen zusätzlich nur aufrecht).
- Seltene Klassen wie Zug brauchen eine deutlich höhere Sicherheit, und das zweite Modell muss beim vergrößerten Hinsehen zustimmen. Lange Häuser hält manchmal eines der beiden für einen Zug, auf 594 Bildern von Häusern, Kirchen, Schreibtischen und Landschaften aber nie beide (`tools/opinions`).
- **Bildwechsel:** Springt ein Film auf einem Bildschirm zur nächsten Szene, verschwinden Rahmen, Masken, Alarme und Kartenpunkte der alten Szene sofort, und das neue Bild wird im selben Moment ganz abgesucht (`SceneCut.swift`, geprüft mit `tools/street/cuts.py`).
- **Größe und Blickwinkel:** Ein „Auto“, für das das Handy über 15 m hoch hängen müsste, ist ein Spielzeug oder ein Flaschendeckel und bleibt verborgen, außer mehrere Fahrzeuge zeigen dieselbe Höhe (Blick vom Turm).
- **Eigenes Tempo:** GPS meldet auch am Schreibtisch oft 3 bis 8 km/h. Ein Tempo zählt nur, wenn es deutlich über der eigenen Ungenauigkeit liegt und die Orte der letzten Sekunden dazu passen. Die Warnung vor kreuzenden Fußgängern gibt es erst ab 11 km/h.
- Eine Schusswaffe ohne Person meldet die App nur, wenn beide Waffenmodelle sie gesehen haben.
- Sagt Claude später „kein Fahrzeug“, verschwindet die Box.
- Sicherheits-Alarme brauchen den Wachmodus (Handy steht still) und müssen mehrere Sekunden bestehen. Mit „Strenge Alarm-Prüfung“ (Standard: an) dauert jede Bestätigung etwa 1,5-mal so lange.
- Waffen: Jede bestätigte Person wird zusätzlich vergrößert untersucht, mit einem eigenen Modell mit mehreren Namen je Waffe. Jeder Blick zählt als Hinweis dafür oder dagegen, je nachdem, wie oft so ein Ergebnis mit und ohne Waffe vorkommt (sequenzieller Test nach Wald, gemessen auf freien Bildern mit `tools/weapons`). Erst wenn mehrere Blicke zusammen reichen, bekommt die Person ein rotes Gefahrenfeld mit „THREAT // POSSIBLE …“, und das Handy vibriert. Das ist immer ein Hinweis zum Hinschauen, keine Feststellung.
- Ein Sturz zählt nur, wenn die Person vorher aufrecht war, innerhalb von 1,5 s kippt und mindestens 2 s liegen bleibt.
- „NO TRANSPONDER“ erscheint erst, wenn ein erkanntes Flugzeug über 5 s keinem ADS-B-Flugzeug in der Nähe zugeordnet werden kann. Kleine Flugzeuge, Segelflieger und Drohnen senden oft kein ADS-B; das ist also kein Beweis für etwas Ungewöhnliches.

## Eigenes Waffenmodell

Die App schaut abwechselnd mit zwei verschiedenen Modellen nach Waffen: eines sucht nach Wörtern (YOLOE-26), eines hat selbst gelernt (`tools/models/weapons.pt`). Beide machen verschiedene Fehler, deshalb sind sie zusammen besser als jedes allein.

- **Gelernt** hat es in vier Stunden auf einer Radeon RX 6600 (`tools/weapons/data.py` und `train_pc.py`): YOLO26s, 14 000 Bilder von Open Images V7 (Annotationen CC BY 4.0) mit Pistolen, Gewehren, Messern und harmlosen Verwechslungs-Kandidaten wie Handys, Stativen und Gitarren.
- **Gemessen** auf 818 fremden Ausschnitten, 8 Sekunden wie in der App (nachgerechnet, nicht am Handy): Bewaffnete erkannt 77 → 89 %, falscher Alarm bei Unbewaffneten 2,7 → 1,4 %. Mit künstlich verwackelten Bildern: erkannt 56 → 55 %, falscher Alarm 5,4 → 1,3 %.
- **Nachgelernt** am 23. Dezember 2026 aus den eigenen Fehlern, vor allem mit schlechten Bildern. Dieselbe Rechnung mit dem Modell davor und jetzt: auf verwackelten Bildern Bewaffnete erkannt 54 → 75 %, auf scharfen 89 → 83 %; falscher Alarm 1,2 → 1,2 % und 1,3 → 1,1 %. Im strengen verschlossenen Test (1668 Bilder, fast kein Fehlalarm erlaubt, ein einziger Blick): 38 → 47 % gefunden.
- **Schwäche:** Baseballschläger erkennt es seitdem viel seltener (die hatte das Training nicht als Ziel). Die suchen weiter das Wort-Modell und das normale Modell.
- `+WPN` unten rechts heißt: Das Modell ist im Build enthalten. Fehlt es, arbeitet die App nur mit dem anderen.

## Gemessen statt geschätzt

Einstellungen werden auf zwei verschiedenen Sammlungen gewählt und auf Szenen geprüft, die dabei nie benutzt wurden (`tools/mot/score.py`, läuft bei jeder Änderung am Tracker auf GitHub). Stand Dezember 2026, vorher → jetzt:

| Nur zum Prüfen, nie zum Einstellen benutzt | vorher | jetzt |
|---|---|---|
| MOT17: Gesamtnote HOTA (Finden und Wiedererkennen) | 44,2 | 46,7 |
| MOT17: falsche Rahmen in dichten Menschenmengen (hier schlechter) | 22,4 % | 25,7 % |
| Straßenvideos: gefundene Personen | 77,9 % | 84,0 % |
| Straßenvideos: falsche Personen-Rahmen | 3,5 % | 2,4 % |
| Straßenvideos: gefundene Fahrzeuge | 94,5 % | 96,3 % |
| Straßenvideos: falsche Fahrzeug-Rahmen | 2,6 % | 2,7 % |
| KITTI: Entfernung zu Personen in 15–30 m, mittlerer Fehler | 5,5 % | 4,6 % |
| KITTI: Entfernung zu Lkw in 3–15 m, mittlerer Fehler | 11,9 % | 3,7 % |
| Schusswaffe in der Hand: Alarm innerhalb von 8 s (198 freie Bilder, nachgerechnet) | 67 % | 77 % |
| Fehlalarm bei ähnlichen Dingen wie Stativ oder Gitarre (620 Bilder, nachgerechnet) | 2,0 % | 2,7 % |

Die ersten sechs Zeilen vergleichen YOLO11m mit YOLO26l, jedes mit eigenen Einstellungen des Trackers. Fünf Modelle standen zur Wahl; die Regel, welches gewinnt, stand vor dem Ergebnis fest (`.github/workflows/tracker-search.yml`).

Ideen aus öffentlichen Arbeiten: [ByteTrack](https://arxiv.org/abs/2110.06864), [BoT-SORT](https://arxiv.org/abs/2206.14651), [Deep OC-SORT](https://arxiv.org/abs/2302.11813), [HOTA](https://arxiv.org/abs/2009.07736). Prüfdaten: [MOT17](https://motchallenge.net/data/MOT17/) und [KITTI](https://www.cvlibs.net/datasets/kitti/) (beide CC BY-NC-SA 3.0, nur zum Messen benutzt, nichts davon steckt in der App), Straßenvideos von Wikimedia Commons.

## Nachtlauf: das System lernt aus seinen Fehlern

`.github/workflows/nightly.yml` läuft jede Nacht auf GitHub, auch wenn der PC aus ist. Es gibt Spezialisten für Waffen, für Gesichter und Kennzeichen (beide nur zum Verpixeln, erkennt niemanden) und für Personen und Fahrzeuge (gemeinsames Modell, getrennt geprüft):

1. **Sammeln:** neue freie Bilder von Open Images V7 (Bilder CC BY 2.0, Angaben CC BY 4.0), jede Nacht andere. Die Hälfte (bei Personen und Fahrzeugen ein Fünftel) sind Verwechslungs-Kandidaten, bei denen Menschen bestätigt haben: „keine Waffe“ oder „kein Gesicht“. Viele davon fehlen im Bilderspeicher von Open Images, bei Personen und Fahrzeugen 96 von 100. Sie kommen deshalb seit dem 23. Dezember 2026 von der Adresse, die das offizielle Verzeichnis nennt (Flickr, CC BY 2.0). Die Hälfte der Bilder wird absichtlich verschlechtert (`tools/weapons/rough.py`): verwackelt, unscharf, weit weg, dunkel oder wie von einem Bildschirm abgefilmt, bei Fahrzeugen auch mit Nebel, blendenden Lichtern und Fahrbewegung. Freie Bilder sind fast alle scharf, Kamerabilder nicht. Die andere Hälfte bleibt scharf, sonst würde das Modell auf guten Bildern schlechter. Geprüft wird auf beidem getrennt.
2. **Fehler suchen:** Was wurde übersehen, was fälschlich gemeldet? Maßstab sind immer die Angaben von Menschen, nie die Meinung eines anderen Modells.
3. **Lernen:** aus diesen Fehlern, denen der letzten Nächte und dreimal so vielen gewöhnlichen Bildern, höchstens zehn Runden. (In der ersten Nacht waren es wenige schwere Bilder über 30-mal: Zwei Spezialisten wurden dadurch schlechter und nicht übernommen.) Geprüft wird auch die Mitte aus altem und neuem Modell, die weniger vergisst.
4. **Prüfen:** Das neue Modell ersetzt das alte nur, wenn es auf eigenen Prüfbildern mindestens einen halben Punkt und eindeutig besser ist und in keinem Bereich mehr als einen Punkt schlechter (nach der Idee der [„Ladder“](https://arxiv.org/abs/1502.04585) gegen Zufallstreffer durch ständiges Messen). Ein zweiter Test bleibt verschlossen; jedes Öffnen wird notiert.
5. **Morgenbericht:** Eine Übersicht zeigt, wer besser geworden ist und wer feststeckt.

**Verlernen:** Wer nur Personen und Fahrzeuge übt, vergisst anderes. Das Modell vom 23. Dezember 2026 fand auf den Kontrollvideos mehr Personen (78 → 87 %), erkannte aber Lastwagen, Messer und Taschen schlechter und kam deshalb nicht in die App. `tools/opinions/forget.py` prüft das vor jeder Übernahme auf 5000 Bildern mit allen 80 Arten von Dingen.

Nach zehn Nächten ohne Fortschritt läuft er nur noch sonntags. Ergebnisse stehen auf GitHub unter **Actions → Night training**; das Modell liegt dort als Datei. In die App kommt nichts von allein.

Mit einer passenden Grafikkarte geht dasselbe auf dem eigenen PC rund 20-mal so schnell wie auf dessen Prozessor: `python tools/nightly/pc.py <Ordner> <Stunden je Spezialist>` oder mit einer Endzeit wie `16:00`, dann teilt es sich die Zeit bis dahin selbst ein (gemessen mit einer Radeon RX 6600 unter Windows und PyTorch von [AMD](https://github.com/ROCm/TheRock)). Mit `QUIET=1` macht die Grafikkarte nach jedem Schritt gleich lange Pause: weniger Hitze und Lärm, dafür etwa halb so viel gelernt pro Stunde.

**Damit nichts verlernt wird:** Auf den Übungsfotos haben Menschen nur Personen und Fahrzeuge eingezeichnet. Rucksäcke, Handys oder Messer, bei denen das kleine Modell unsicher ist, würden sonst als „da ist nichts“ gelernt. Das ist wohl der Grund, warum das Modell vom 23.12.2026 andere Dinge schlechter erkannte (Stichprobe mit 60 Bildern: 9 von 25 solcher Dinge fehlten). Mit einer Datei in `TEACHER` trägt deshalb ein großes Modell ein, was sonst noch zu sehen ist, und unterscheidet Pkw, Lkw und Bus genauer. Wo ein Mensch und ein Fahrzeug stehen, bestimmen weiter die Angaben der Menschen. Ob es hilft, zeigt erst `tools/opinions/forget.py`: altes gegen neues Modell auf den 5000 Bildern von COCO val2017, aus denen keines der beiden gelernt hat.

**Gezielte Bilder:** Zufällig gezogen zeigten von 4800 neuen Bildern nur 51 einen Lkw und 48 einen Bus, aber 4271 eine Person. Seit Ende Dezember 2026 wird deshalb nur noch die Hälfte zufällig gezogen, die andere Hälfte gezielt: gleich viele mit Pkw, Lkw, Bus, Motorrad und Fahrrad (`choose` in `night.py`). Dem **Waffen-Trainer** fehlten Dinge zum Verwechseln: In 11 992 Bildern gab es 5 mit Baseballschläger, 10 mit Handy und 6 mit Schirm. Wohl deshalb hat er Baseballschläger verlernt. Jetzt kommt die Hälfte seiner Bilder ohne Waffe gezielt aus Fotos, in denen Menschen solche Dinge eingezeichnet haben. Meldet er genau dort eine Waffe, zählt das als Fehler, aus dem er lernt. Die Prüfbilder bleiben dieselben.

**Lernen mit Lehrer (Versuch, noch nicht entschieden):** Mit `WAYS="plain teacher"` lernt das Modell für Personen und Fahrzeuge auf zwei Arten, mit denselben Bildern, demselben Anfang und gleich viel Zeit: wie oben, und mit einem großen Modell als Lehrer (`tools/nightly/teacher.py`, Datei in `TEACHER`). Der Lehrer sieht das scharfe Bild, das kleine Modell dasselbe mit Nebel, unscharf oder verwischt, und soll es trotzdem genauso verstehen. Grundlage ist die [Wissensdestillation von Ultralytics](https://docs.ultralytics.com/guides/knowledge-distillation), bei der beide dasselbe Bild sehen. Die Angaben der Menschen bleiben die Hauptsache. In der App ändert sich dadurch weder Größe noch Tempo. Der Bericht stellt beide Arten nebeneinander, getrennt für scharfe und schlechte Bilder.

## Testmodus: wie zuverlässig sind die Alarme?

In den Einstellungen **Testmodus: Alarme bewerten** einschalten. Unten erscheint eine Leiste:

- Jeder neue Alarm steht dort mit **✓** (richtig) und **✗** (Fehlalarm).
- **VERPASST …** trägt ein, was die App übersehen hat: Sturz, Waffe, Zone usw., aber auch „Kennzeichen offen“, „Gesicht offen“ und „Objekt ohne Rahmen“.
- **RAHMEN FALSCH**, dann auf den Rahmen tippen: zählt eine Fehlerkennung.
- **AUSWERTUNG** zeigt pro Alarmart, wie viel Prozent erkannt wurden und wie hoch der Anteil der Fehlalarme ist. Das Ergebnis lässt sich kopieren; „Neuer Test“ fängt von vorn an.

Am besten einen Film mit bekannten Szenen laufen lassen. Ab etwa 10 Fällen pro Art sind die Zahlen aussagekräftig. Die Einträge bleiben auf dem Handy.

## Eigenes Kennzeichen-Modell

`.github/workflows/train-plates.yml` trainiert ein kleines YOLO11n auf den Kennzeichen-Bildern von Open Images V7 (Annotationen CC BY 4.0) auf einem GitHub-Rechner ohne Grafikkarte. Danach hat es im Nachttraining auf einem PC mit Grafikkarte aus eigenen Fehlern weitergelernt. Verglichen wie in der App auf 700 fremden Bildern (`tools/plates/check.py`, ein Blick pro Fahrzeug): bei gleich vielen gefundenen Kennzeichen (75 von 100) nur noch 7 statt 12 unnötige Flecken pro 100 Fahrzeuge. Im strengen verschlossenen Test mit vielen Verwechslungsbildern, bei fast keinem Fehlalarm: 73 statt 25 %. `tools/models/clean.py` entfernt vor dem Veröffentlichen alle Spuren des Trainings-PCs aus der Modelldatei. Das fertige Modell liegt als `tools/models/plates.pt` im Projekt, der App-Build wandelt es für Core ML um. Fehlt es, verpixelt die App Kennzeichen nur über die Texterkennung.

## Debug-Modus und Nachtmodus

- **Debug** (Einstellungen): graue Boxen zeigen Treffer, die noch nicht angezeigt werden, mit Klasse, Sicherheit, Anzahl Bilder (H), Trefferquote (R) und Grund (WAIT, LOWCONF, CHECK, FAILED, LOST). Die cyanfarbene Box ist die Zoom-Kachel.
- **Nacht** (automatisch): Bei Dunkelheit hellt die App das Bild für die Erkennung auf, entrauscht es und erhöht die Belichtung; unten rechts steht `NIGHT`.

## Akku und Anzeige

- **Energie** (Einstellungen): *Sparsam* (720p, 15 Bilder/s, YOLO26s, Geräusch-Radar aus, gröberes GPS), *Auto* (Standard: 20 Bilder/s, spart automatisch bei Stromsparmodus, Akku unter 30 % oder wenn das iPhone heiß wird) und *Maximal* (30 Bilder/s). Beim Sparen steht unten „ECO“. Ab kritischer Hitze läuft die App immer mit 10 Bildern/s.
- **Profi-Look** (Standard): ruhige farbige Rahmen und Schilder (Blau Fahrzeuge, Ocker Personen, Grün Objekte). Skelett und Laufrichtungs-Pfeil erscheinen nur beim anvisierten Ziel (doppelt tippen), bei Alarmen und bei „CROSSING AHEAD“. Ausgeschaltet erscheint das klassische HUD.
- **Kompakte Anzeige** (Standard): Schilder überlappen nie; die große Infokarte gibt es nur für das anvisierte Ziel und Alarme. HOST und READS liegen auf Knöpfen unten.

## Ideen für später

- Eigene Aufnahme direkt in der App (Video mit HUD, ohne Statusleiste)
- Karte der Fahrten in der Leitstelle
- Erkennung von Verkehrsschildern
- Spotter-Sammelalbum mit Seltenheitsstufen
- Bordcomputer-Daten über einen OBD2-Bluetooth-Adapter

## House model (simulation, `house/`)

Preparation for indoor sensors (radar, WiFi sensing, motion and door sensors). So far everything is simulated in a made-up house; no real sensor is connected.

- `tracker.py`: a particle filter that respects the walls estimates the room of **one** person. A sequential test collects evidence until an alarm is justified; red needs a second sensor. It learns from empty hours what is normal (fans, curtains).
- `placement.py [plan.json] [budget]`: which few sensors catch the most simulated break-ins.
- `evaluate.py`: made-up intruders and empty nights, learning and testing on separate runs.
- `demo.py [plan.json]`: writes `house/out/demo.html`, a 3D replay for the browser.

Needs only `numpy`. Keep your own floor plan in `house/private/` or as `house/my_….json`: both are ignored by git. Only for your own rooms, with everybody who lives there informed.
