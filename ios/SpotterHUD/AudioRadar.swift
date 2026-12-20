import AVFoundation
import SoundAnalysis

/// Sound radar: Apple's built-in sound classifier runs on the microphone signal, on the phone only.
/// Nothing is recorded, stored or sent; only the names of recognised sounds reach the HUD.
/// Speech-like classes are dropped on purpose.
final class AudioRadar: NSObject, SNResultsObserving {
    struct Sound: Equatable, Identifiable {
        let label: String
        let conf: Double
        var id: String { label }
    }

    /// Called on the main thread with the current sounds (strongest first).
    var onSounds: (([Sound]) -> Void)?
    /// Called on the main thread when a siren is heard.
    var onSiren: (() -> Void)?
    var onStatus: ((String?) -> Void)?

    private let engine = AVAudioEngine()
    private let queue = DispatchQueue(label: "spotter.audio")
    private var analyzer: SNAudioStreamAnalyzer?
    private(set) var running = false

    /// Classes that are never shown (people talking, singing, ...).
    private static let blocked = ["speech", "talk", "convers", "whisper", "shout", "yell", "scream", "laugh",
                                  "cry", "sob", "sigh", "sing", "choir", "rap", "babble", "chatter", "child",
                                  "baby", "cough", "sneeze", "breath", "snor", "burp", "hiccup", "gasp"]

    func start() {
        guard !running else { return }
        AVAudioSession.sharedInstance().requestRecordPermission { [weak self] granted in
            guard let self else { return }
            guard granted else {
                DispatchQueue.main.async { self.onStatus?("MIKROFON NICHT ERLAUBT") }
                return
            }
            self.queue.async { self.startEngine() }
        }
    }

    func stop() {
        queue.async {
            guard self.running else { return }
            self.engine.inputNode.removeTap(onBus: 0)
            self.engine.stop()
            self.analyzer = nil
            self.running = false
            DispatchQueue.main.async { self.onSounds?([]) }
        }
    }

    private func startEngine() {
        guard !running else { return }
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.record, mode: .measurement, options: [.mixWithOthers])
            try session.setActive(true, options: [])
            let input = engine.inputNode
            let format = input.outputFormat(forBus: 0)
            guard format.sampleRate > 0 else { return }
            let analyzer = SNAudioStreamAnalyzer(format: format)
            let request = try SNClassifySoundRequest(classifierIdentifier: .version1)
            request.windowDuration = CMTime(seconds: 1.0, preferredTimescale: 48_000)
            request.overlapFactor = 0.5
            try analyzer.add(request, withObserver: self)
            self.analyzer = analyzer
            input.installTap(onBus: 0, bufferSize: 8192, format: format) { [weak self] buffer, time in
                self?.queue.async { self?.analyzer?.analyze(buffer, atAudioFramePosition: time.sampleTime) }
            }
            engine.prepare()
            try engine.start()
            running = true
            DispatchQueue.main.async { self.onStatus?(nil) }
        } catch {
            DispatchQueue.main.async { self.onStatus?("AUDIO-FEHLER") }
        }
    }

    // MARK: SNResultsObserving

    func request(_ request: SNRequest, didProduce result: SNResult) {
        guard let result = result as? SNClassificationResult else { return }
        var sounds: [Sound] = []
        var siren = false
        for c in result.classifications where c.confidence >= 0.35 {
            let id = c.identifier.lowercased()
            if id == "silence" || Self.blocked.contains(where: { id.contains($0) }) { continue }
            if id.contains("siren") || id.contains("emergency_vehicle") { siren = siren || c.confidence >= 0.5 }
            sounds.append(Sound(label: id.replacingOccurrences(of: "_", with: " ").uppercased(),
                                conf: c.confidence))
            if sounds.count == 3 { break }
        }
        DispatchQueue.main.async {
            self.onSounds?(sounds)
            if siren { self.onSiren?() }
        }
    }

    func request(_ request: SNRequest, didFailWithError error: Error) {
        DispatchQueue.main.async { self.onStatus?("AUDIO-FEHLER") }
    }
}
