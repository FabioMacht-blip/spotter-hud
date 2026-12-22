import SwiftUI

@main
struct SpotterApp: App {
    @StateObject private var state = AppState()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(state)
                .environmentObject(state.live)
                .environmentObject(state.lage)
                .preferredColorScheme(.dark)
                .statusBarHidden(true)
                .onAppear {
                    UIApplication.shared.isIdleTimerDisabled = true
                    state.start()
                    if (UserDefaults.standard.string(forKey: SettingsKey.host) ?? "").isEmpty {
                        state.showSettings = true
                    }
                }
        }
    }
}

struct RootView: View {
    @EnvironmentObject var state: AppState
    @State private var chrome: [String: CGRect] = [:]

    var body: some View {
        ZStack {
            CameraView(pipeline: state.pipeline)
                .ignoresSafeArea()
            GeometryReader { geo in
                TrackOverlay(size: geo.size, avoid: Array(chrome.values), top: chrome["top"]?.maxY ?? 8)
            }
            .ignoresSafeArea()
            GeometryReader { geo in
                SkyOverlay(sky: state.sky, size: geo.size)
            }
            .ignoresSafeArea()
            .allowsHitTesting(false)
            HUDChrome()
                .onPreferenceChange(ChromeFrameKey.self) { chrome = $0 }
            if state.editingZones {
                GeometryReader { geo in
                    ZoneEditor(size: geo.size)
                }
                .ignoresSafeArea()
            }
        }
        .background(Color.black)
        .persistentSystemOverlays(.hidden)
        .sheet(isPresented: $state.showSettings) {
            SettingsView().environmentObject(state)
        }
        .sheet(isPresented: $state.showLage) {
            LageScreen().environmentObject(state).environmentObject(state.lage)
        }
        .sheet(item: $state.dossier) { target in
            DossierView(target: target).environmentObject(state).environmentObject(state.live)
        }
    }
}

final class PreviewUIView: UIView {
    override init(frame: CGRect) {
        super.init(frame: frame)
        backgroundColor = .black
        layer.contentsGravity = .resizeAspectFill
        layer.masksToBounds = true
    }

    required init?(coder: NSCoder) { fatalError("not used") }
}

struct CameraView: UIViewRepresentable {
    let pipeline: CameraPipeline

    func makeUIView(context: Context) -> PreviewUIView {
        let v = PreviewUIView()
        pipeline.displayLayer = v.layer
        return v
    }

    func updateUIView(_ uiView: PreviewUIView, context: Context) {}
}
