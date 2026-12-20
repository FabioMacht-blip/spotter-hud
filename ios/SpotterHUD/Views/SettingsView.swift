import SwiftUI

struct SettingsView: View {
    @EnvironmentObject var state: AppState
    @Environment(\.dismiss) private var dismiss
    @AppStorage(SettingsKey.host) private var host = ""
    @AppStorage(SettingsKey.token) private var token = ""
    @AppStorage(SettingsKey.unit) private var unit = "01"
    @AppStorage(SettingsKey.sendCrops) private var sendCrops = true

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
                } header: {
                    Text("PC-Server")
                } footer: {
                    Text("Adresse und Port 8765 werden automatisch ergänzt. Über Tailscale funktioniert das auch unterwegs über Mobilfunk.")
                }

                Section {
                    Toggle("Fahrzeug-Ausschnitte an PC senden", isOn: $sendCrops)
                    TextField("Unit-Nummer", text: $unit)
                        .keyboardType(.numberPad)
                } header: {
                    Text("Analyse")
                } footer: {
                    Text("Ausschnitte werden erst nach dem Verpixeln von Kennzeichen und Gesichtern gesendet. Kennzeichen werden nie ausgelesen oder gespeichert.")
                }
            }
            .navigationTitle("Spotter")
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
