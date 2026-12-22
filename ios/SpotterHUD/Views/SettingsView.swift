import SwiftUI

struct SettingsView: View {
    @EnvironmentObject var state: AppState
    @Environment(\.dismiss) private var dismiss
    @AppStorage(SettingsKey.host) private var host = ""
    @AppStorage(SettingsKey.token) private var token = ""
    @AppStorage(SettingsKey.unit) private var unit = "01"
    @AppStorage(SettingsKey.sendCrops) private var sendCrops = true
    @AppStorage(SettingsKey.audio) private var audio = true
    @AppStorage(SettingsKey.sky) private var sky = true
    @AppStorage(SettingsKey.aircraft) private var aircraft = true
    @AppStorage(SettingsKey.satellites) private var satellites = false
    @AppStorage(SettingsKey.starlink) private var starlink = false
    @AppStorage(SettingsKey.strict) private var strict = true
    @AppStorage(SettingsKey.lidar) private var lidar = false
    @AppStorage(SettingsKey.detectMax) private var detectMax = true
    @AppStorage(SettingsKey.debug) private var debug = false
    @AppStorage(SettingsKey.autoNight) private var autoNight = true
    @AppStorage(SettingsKey.compact) private var compact = true
    @AppStorage(SettingsKey.power) private var power = "auto"
    @AppStorage(SettingsKey.livePC) private var livePC = false
    @AppStorage(SettingsKey.proLook) private var proLook = true
    @AppStorage(SettingsKey.testMode) private var testMode = false

    var body: some View {
        NavigationView {
            Form {
                Section {
                    TextField("z. B. 100.101.102.103 oder pc.tailnet.ts.net", text: $host)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    TextField("Token (steht beim Start von server.py)", text: $token)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                    HStack {
                        Text("Status")
                        Spacer()
                        Text(state.linkUp ? "verbunden" : "nicht verbunden")
                            .foregroundColor(state.linkUp ? .green : .secondary)
                    }
                    Toggle("Livebild an Leitstelle", isOn: $livePC)
                        .onChange(of: livePC) { _ in state.applyFeatureSettings() }   // off means off at once
                } header: {
                    Text("PC-Server")
                } footer: {
                    Text("Das Livebild geht nur an deinen PC, nur solange dort die Live-Ansicht der Leitstelle offen oder der Fehler-Wächter eingeschaltet ist, und nur mit verpixelten Köpfen und Kennzeichen. Der PC speichert es nicht; nur wenn du dort „Fehlerbilder behalten“ einschaltest, bleiben einzelne Bilder einige Tage auf deinem PC. Adresse und Port 8765 werden automatisch ergänzt. Über Tailscale funktioniert das auch unterwegs über Mobilfunk.")
                }

                Section {
                    Picker("Energie", selection: $power) {
                        Text("Sparsam").tag("eco")
                        Text("Auto").tag("auto")
                        Text("Maximal").tag("max")
                    }
                    .onChange(of: power) { _ in state.updatePower() }
                    Toggle("Lagebild-Look (Symbole, Kompass, Lageplan)", isOn: $proLook)
                    Toggle("Kompakte Anzeige (mehr Überblick)", isOn: $compact)
                    Toggle("Genaues Erkennungsmodell (YOLO26l)", isOn: $detectMax)
                    Toggle("Nachtmodus automatisch", isOn: $autoNight)
                    Toggle("Debug: unbestätigte Kandidaten zeigen", isOn: $debug)
                    Toggle("Testmodus: Alarme bewerten", isOn: $testMode)
                        .onChange(of: testMode) { on in state.setTestMode(on) }
                    Toggle("Fahrzeug-Ausschnitte an PC senden", isOn: $sendCrops)
                    TextField("Unit-Nummer", text: $unit)
                        .keyboardType(.numberPad)
                } header: {
                    Text("Analyse")
                } footer: {
                    Text("Der Nachtmodus hellt das Bild bei Dunkelheit für die Erkennung auf. Der Debug-Modus zeigt graue Boxen für Treffer, die (noch) nicht bestätigt sind, mit Grund: WAIT = zu wenige Bilder, LOWCONF = zu unsicher, CHECK = wartet auf Gegenprüfung, FAILED = Gegenprüfung fehlgeschlagen, LOST = gerade nicht gesehen. Im Testmodus bewertest du jeden Alarm mit ✓ oder ✗ und trägst Verpasstes nach; die Auswertung zeigt, wie zuverlässig jede Alarmart ist. Die Einträge bleiben auf dem Handy. Das genaue Modell findet deutlich mehr kleine und weit entfernte Objekte. Ist das iPhone zu langsam dafür, schaltet die App automatisch auf das schnelle Modell um (unten rechts steht, welches läuft). Ausschnitte werden erst nach dem Verpixeln von Kennzeichen und Gesichtern gesendet. Kennzeichen werden nie ausgelesen oder gespeichert.")
                }

                Section {
                    Toggle("Geräusch-Radar (Mikrofon)", isOn: $audio)
                    Toggle("Himmel: Flugzeuge und Satelliten", isOn: $sky)
                    if sky {
                        Toggle("Flugzeuge anzeigen", isOn: $aircraft)
                        Toggle("Satelliten anzeigen", isOn: $satellites)
                        if satellites {
                            Toggle("Auch Starlink (sehr viele)", isOn: $starlink)
                        }
                    }
                    Toggle("Strenge Alarm-Prüfung (weniger Fehlalarme)", isOn: $strict)
                    Toggle("LiDAR verwenden (Beta, nur Pro-Modelle)", isOn: $lidar)
                } header: {
                    Text("Extras")
                } footer: {
                    Text("Das Geräusch-Radar ordnet Geräusche nur auf dem Handy ein. Es wird nichts aufgenommen, gespeichert oder gesendet, und Sprache wird ignoriert. Für den Himmel fragt der PC öffentliche Flugdaten (ADS-B) und Satellitenbahnen ab; dafür bekommt der Dienst deine ungefähre Position (auf ca. 1 km gerundet). Sicherheits-Alarme (Zonen, Herumlungern, abgestellte Taschen, Kamera-Manipulation) sind nur scharf, wenn das Handy ruhig steht. Waffen werden nur als „POSSIBLE“ markiert – immer selbst hinschauen. LiDAR wirkt nach einem Neustart der App.")
                }
            }
            .navigationTitle("Spotter")
            .onDisappear { state.applyFeatureSettings() }
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Verbinden") {
                        state.reconnect()
                        dismiss()
                    }
                }
            }
        }
    }
}
