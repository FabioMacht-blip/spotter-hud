import Foundation

/// WebSocket connection to the PC server, with automatic reconnect.
final class ServerLink: NSObject, URLSessionWebSocketDelegate {
    var onMessage: (([String: Any]) -> Void)?
    var onStatus: ((Bool) -> Void)?
    var onOpen: (() -> Void)?

    private var urlSession: URLSession!
    private var task: URLSessionWebSocketTask?
    private var url: URL?
    private let queue = DispatchQueue(label: "spotter.link")
    private var connected = false
    private var pictureInFlight = false
    private var generation = 0
    /// Last time anything came from the PC. It answers a ping every 2 s, so a long silence means a dead connection.
    private var lastHeard = Date()
    private static let silence = 8.0

    override init() {
        super.init()
        let cfg = URLSessionConfiguration.default
        cfg.waitsForConnectivity = false
        urlSession = URLSession(configuration: cfg, delegate: self, delegateQueue: nil)
    }

    var isOpen: Bool { queue.sync { connected } }

    /// `host` may be "100.64.1.2", "100.64.1.2:8765", "mein-pc.tailnet.ts.net" or a full ws:// URL.
    func connect(host: String, token: String) {
        var s = host.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !s.isEmpty else { disconnect(); return }
        if !s.contains("://") { s = "ws://" + s }
        guard var comps = URLComponents(string: s) else { return }
        if comps.port == nil { comps.port = 8765 }
        comps.path = "/ws"
        comps.queryItems = [URLQueryItem(name: "token", value: token)]
        guard let u = comps.url else { return }
        queue.async {
            self.url = u
            self.openSocket()
        }
    }

    func disconnect() {
        queue.async {
            self.url = nil
            self.generation += 1
            self.task?.cancel(with: .goingAway, reason: nil)
            self.task = nil
            self.setOpen(false)
        }
    }

    func send(_ message: [String: Any]) {
        queue.async {
            // Out of the WiFi or the PC asleep: the connection looks open for minutes although nobody answers.
            if self.connected, Date().timeIntervalSince(self.lastHeard) > Self.silence { self.openSocket() }
            guard self.connected, let task = self.task,
                  JSONSerialization.isValidJSONObject(message),
                  let data = try? JSONSerialization.data(withJSONObject: message),
                  let text = String(data: data, encoding: .utf8) else { return }
            task.send(.string(text)) { [weak self] error in
                if error != nil { self?.queue.async { self?.dropped() } }
            }
        }
    }

    /// Live picture, right after the list of what was marked in it (the server puts the two together).
    /// Skipped while the previous one is still on its way, so a slow network never piles up.
    func sendPicture(_ jpeg: Data, view: [String: Any]) {
        queue.async {
            guard self.connected, !self.pictureInFlight, let task = self.task else { return }
            self.pictureInFlight = true
            if JSONSerialization.isValidJSONObject(view), let data = try? JSONSerialization.data(withJSONObject: view),
               let text = String(data: data, encoding: .utf8) {
                task.send(.string(text)) { _ in }       // a failure shows with the picture that follows
            }
            task.send(.data(jpeg)) { [weak self] error in
                self?.queue.async {
                    self?.pictureInFlight = false
                    if error != nil { self?.dropped() }
                }
            }
        }
    }

    // MARK: internals (on `queue`)

    private func openSocket() {
        generation += 1
        task?.cancel(with: .goingAway, reason: nil)
        pictureInFlight = false
        setOpen(false)
        guard let url else { return }
        let t = urlSession.webSocketTask(with: url)
        t.maximumMessageSize = 8 * 1024 * 1024
        task = t
        t.resume()
        receive(t, generation)
    }

    private func receive(_ t: URLSessionWebSocketTask, _ gen: Int) {
        t.receive { [weak self] result in
            guard let self else { return }
            self.queue.async {
                guard gen == self.generation else { return }
                switch result {
                case .failure:
                    self.dropped()
                case .success(let msg):
                    self.lastHeard = Date()
                    var data: Data?
                    switch msg {
                    case .string(let s): data = s.data(using: .utf8)
                    case .data(let d): data = d
                    @unknown default: data = nil
                    }
                    if let data, let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                        self.onMessage?(obj)
                    }
                    self.receive(t, gen)
                }
            }
        }
    }

    private func dropped() {
        setOpen(false)
        let gen = generation
        queue.asyncAfter(deadline: .now() + 2) { [weak self] in
            guard let self, gen == self.generation, self.url != nil else { return }
            self.openSocket()
        }
    }

    private func setOpen(_ value: Bool) {
        guard connected != value else { return }
        connected = value
        onStatus?(value)
        if value { onOpen?() }
    }

    // MARK: URLSessionWebSocketDelegate

    func urlSession(_ session: URLSession, webSocketTask: URLSessionWebSocketTask,
                    didOpenWithProtocol proto: String?) {
        queue.async {
            guard webSocketTask === self.task else { return }
            self.lastHeard = Date()
            self.setOpen(true)
        }
    }

    func urlSession(_ session: URLSession, webSocketTask: URLSessionWebSocketTask,
                    didCloseWith closeCode: URLSessionWebSocketTask.CloseCode, reason: Data?) {
        queue.async {
            guard webSocketTask === self.task else { return }
            self.dropped()
        }
    }
}
