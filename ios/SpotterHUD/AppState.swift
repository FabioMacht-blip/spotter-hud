import Combine
import SwiftUI
import UIKit

enum SettingsKey {
    static let host = "serverHost"
    static let token = "serverToken"
    static let unit = "unitNumber"
    static let sendCrops = "sendCrops"
    static let audio = "audioRadar"
    static let sky = "skyView"
    static let aircraft = "skyAircraft"
    static let satellites = "skySatellites"
    static let starlink = "skyStarlink"
    static let strict = "strictAlarms"
    static let lidar = "useLidar"
    static let zones = "zones"
    static let detectMax = "detectMax"
    static let debug = "debugMode"
    static let autoNight = "autoNight"
    static let compact = "compactHUD"
    static let power = "powerMode"
    static let livePC = "liveToConsole"
    static let proLook = "proLook"
    static let testMode = "testMode"
    static let testLog = "testLog"
    static let testSince = "testSince"
    static let plan = "showPlan"
}

/// What changes with every camera frame. Apart from AppState, so that only the views that show it are drawn again.
final class LiveFrame: ObservableObject {
    struct Content: Equatable {
        var tracks: [TrackSnapshot] = []
        var crowd = CrowdInfo()
        var security = SecurityFrame()
        var debug: [DebugBox] = []
    }
    @Published var content = Content()
    var tracks: [TrackSnapshot] { content.tracks }
    var crowd: CrowdInfo { content.crowd }
    var security: SecurityFrame { content.security }
    var debugBoxes: [DebugBox] { content.debug }
}

/// Central state. All @Published properties are only changed on the main thread.
final class AppState: ObservableObject {
    let live = LiveFrame()
    let lage = LageModel()
    var tracks: [TrackSnapshot] { live.tracks }
    struct Counts: Equatable { var vehicles = 0, moving = 0, people = 0 }
    @Published var counts = Counts()
    /// Alarms of this app session for the plan view (memory only).
    @Published var events: [LageEvent] = []
    @Published var showLage = false
    @Published var vehicleInfo: [Int: VehicleInfo] = [:]
    @Published var recent: [RecentRead] = []
    @Published var env = EnvironmentInfo()
    @Published var host = HostInfo()
    @Published var telemetry = Telemetry()
    @Published var scene: [String] = []
    @Published var linkUp = false
    @Published var rttMs: Int?
    @Published var fps: Double = 0
    @Published var imageSize = CGSize(width: 720, height: 1280)
    @Published var platesMasked = 0
    @Published var facesMasked = 0
    @Published var vehiclesTotal = 0
    @Published var peopleTotal = 0
    /// Test mode: alarms are marked right or wrong, misses are added by hand (see TestMode.swift).
    @Published var testOn = false
    @Published var testLog: [TestEntry] = []
    @Published var testSince: Date?
    /// The next tap on a box marks it as a false box.
    @Published var markingBox = false
    @Published var hostScan = false
    @Published var power = PowerLevel.balanced
    /// Somebody has the live view open on the PC and gets the masked picture.
    @Published var watched = false
    @Published var showSettings = false
    @Published var statusMessage: String?
    @Published var visionEnabled = false
    @Published var dossier: DossierTarget?
    @Published var searchResults: [Int: SearchResult] = [:]
    /// Last known crop per track (vehicles from the crop pipeline, others captured when the dossier opens).
    @Published var thumbs: [Int: UIImage] = [:]
    @Published var alerts: [HUDAlert] = []
    @Published var sounds: [AudioRadar.Sound] = []
    @Published var blueFlash = false
    @Published var audioStatus: String?
    @Published var detInfo = ""
    @Published var night = false
    @Published var weaponModel = false
    @Published var armed = false
    @Published var lidarActive = false
    @Published var viewMode = ViewMode.normal
    @Published var zones: [Zone] = []
    @Published var editingZones = false
    @Published var lockedId: Int?
    @Published var lockImage: UIImage?
    @Published var lockLost = false
    /// Aircraft seen by the camera: matching ADS-B callsign, or "NO TRANSPONDER".
    @Published var airMatch: [Int: String] = [:]
    let sky = SkyTracker()

    let sessionId = UUID().uuidString
    let flags = SharedFlags()
    lazy var pipeline = CameraPipeline(flags: flags)
    private let sensors = Sensors()
    private let link = ServerLink()
    private let audio = AudioRadar()
    private var alertCooldown: [String: Date] = [:]
    private var sirenAt = Date.distantPast
    private var vehicleAt = Date.distantPast
    private var blueSince: Date?
    private var lockLostAt: Date?
    private var lastSlowUI = Date.distantPast
    private var timers: [Timer] = []
    private var started = false
    private var seenVehicleIds = Set<Int>()
    private var seenPersonIds = Set<Int>()
    private let decoder: JSONDecoder = {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return d
    }()

    var unit: String { UserDefaults.standard.string(forKey: SettingsKey.unit) ?? "01" }

    func start() {
        guard !started else { return }
        started = true
        UserDefaults.standard.register(defaults: [SettingsKey.sendCrops: true, SettingsKey.unit: "01",
                                                  SettingsKey.audio: true, SettingsKey.sky: true,
                                                  SettingsKey.aircraft: true, SettingsKey.satellites: false,
                                                  SettingsKey.starlink: false, SettingsKey.strict: true,
                                                  SettingsKey.lidar: false, SettingsKey.detectMax: true,
                                                  SettingsKey.debug: false, SettingsKey.autoNight: true,
                                                  SettingsKey.livePC: false, SettingsKey.proLook: true])
        HUD.pro = UserDefaults.standard.bool(forKey: SettingsKey.proLook)
        loadTest()
        #if DEBUG
        if ProcessInfo.processInfo.arguments.contains("-demo") { startDemo(); return }
        #endif
        flags.detectMax = UserDefaults.standard.bool(forKey: SettingsKey.detectMax)
        flags.debug = UserDefaults.standard.bool(forKey: SettingsKey.debug)
        flags.autoNight = UserDefaults.standard.bool(forKey: SettingsKey.autoNight)
        flags.useLidar = UserDefaults.standard.bool(forKey: SettingsKey.lidar)
        flags.strict = UserDefaults.standard.bool(forKey: SettingsKey.strict)
        if let data = UserDefaults.standard.data(forKey: SettingsKey.zones),
           let z = try? JSONDecoder().decode([Zone].self, from: data) {
            zones = z
            flags.zones = z
        }
        sky.onArmed = { [weak self] on in
            self?.flags.armed = on
            self?.armed = on
        }
        sky.onMoved = { [weak self] in
            self?.raise("GUARD:moved", "GUARD // DISARMED // CAMERA MOVED", cooldown: 60, log: false, critical: false)
        }
        sky.start()
        flags.sendCrops = UserDefaults.standard.bool(forKey: SettingsKey.sendCrops)

        pipeline.onFrame = { [weak self] out in
            DispatchQueue.main.async {
                if let cg = out.image { self?.pipeline.show(cg) }
                self?.apply(out)
            }
        }
        pipeline.onScene = { [weak self] labels in
            DispatchQueue.main.async { self?.scene = labels }
        }
        pipeline.onStatus = { [weak self] msg in
            DispatchQueue.main.async { self?.statusMessage = msg.isEmpty ? nil : msg }
        }
        pipeline.onCrop = { [weak self] snap, jpeg, image in
            guard let self else { return }
            self.link.send(["type": "crop", "track": snap.id, "code": snap.code, "label": snap.label,
                            "jpeg": jpeg.base64EncodedString()])
            DispatchQueue.main.async {
                self.thumbs[snap.id] = image
                self.addRecent(RecentRead(id: snap.id, code: snap.code, image: image, time: Date()))
                if self.vehicleInfo[snap.id] == nil {
                    self.vehicleInfo[snap.id] = VehicleInfo(status: self.linkUp ? "pending" : "offline")
                }
            }
        }
        pipeline.onLivePicture = { [weak self] jpeg, marked, weapons, mode in
            // Checked again here: switching it off takes effect at once.
            guard let self, self.flags.liveToPC else { return }
            self.link.sendPicture(jpeg, view: Self.view(of: marked, weapons: weapons, mode: mode))
        }
        pipeline.onHostFrame = { [weak self] jpeg in
            self?.link.send(["type": "host_frame", "jpeg": jpeg.base64EncodedString()])
        }
        sensors.onUpdate = { [weak self] t in
            DispatchQueue.main.async {
                if self?.telemetry != t { self?.telemetry = t }
                self?.flags.egoSpeed = t.speed
                if let lat = t.lat, let lon = t.lon { self?.sky.observer = (lat, lon, t.alt ?? 0) }
                self?.sky.egoSpeed = t.speed
            }
        }
        sky.onGravity = { [weak self] x, y, z in self?.flags.gravity = (x, y, z) }
        sky.onTurn = { [weak self] rate in self?.flags.turnRate = rate }
        audio.onSounds = { [weak self] s in self?.sounds = s }
        audio.onStatus = { [weak self] s in self?.audioStatus = s }
        audio.onSiren = { [weak self] in
            self?.sirenAt = Date()
            self?.checkEmergency()
        }
        link.onStatus = { [weak self] up in
            DispatchQueue.main.async {
                self?.linkUp = up
                if !up {
                    self?.rttMs = nil
                    self?.setWatched(false)
                }
            }
        }
        link.onOpen = { [weak self] in self?.sendHello() }
        link.onMessage = { [weak self] msg in
            DispatchQueue.main.async { self?.handle(msg) }
        }

        sensors.start()
        pipeline.start()
        updatePower()
        pipeline.setPower(power)
        applyFeatureSettings()
        reconnect()

        timers = [
            Timer.scheduledTimer(withTimeInterval: 1.0, repeats: true) { [weak self] _ in self?.sendTelemetry() },
            Timer.scheduledTimer(withTimeInterval: 0.5, repeats: true) { [weak self] _ in self?.sendTracks() },
            Timer.scheduledTimer(withTimeInterval: 2.0, repeats: true) { [weak self] _ in
                self?.link.send(["type": "ping", "t": Date().timeIntervalSince1970])
                self?.updatePower()
            },
            Timer.scheduledTimer(withTimeInterval: 0.12, repeats: true) { [weak self] _ in self?.updateLock() },
            Timer.scheduledTimer(withTimeInterval: 0.15, repeats: true) { [weak self] _ in self?.updateLage() },
            Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in self?.forgetOld() },
        ]
    }

    /// The plan view: positions in the world from the direction of view and the distances.
    private func updateLage(heading: Double? = nil) {
        var p = lage.picture
        p.update(tracks, heading: heading ?? sky.azimuth, speed: telemetry.speed, course: telemetry.course, focalPx: sky.focalPx,
                 width: Double(imageSize.width), time: ProcessInfo.processInfo.systemUptime)
        if p != lage.picture { lage.picture = p }
    }

    /// Pictures and texts of objects that are long gone, so that the app does not grow for hours.
    private func forgetOld() {
        var keep = Set(tracks.map { $0.id } + recent.map { $0.id })
        if let d = dossier { keep.insert(d.id) }
        guard let newest = (Array(thumbs.keys) + Array(vehicleInfo.keys) + Array(searchResults.keys)).max() else { return }
        let old = { (id: Int) -> Bool in id < newest - 60 && !keep.contains(id) }
        if thumbs.keys.contains(where: old) { thumbs = thumbs.filter { !old($0.key) } }
        if vehicleInfo.keys.contains(where: old) { vehicleInfo = vehicleInfo.filter { !old($0.key) } }
        if searchResults.keys.contains(where: old) { searchResults = searchResults.filter { !old($0.key) } }
        // Track numbers only go up: a number that is far behind never comes back.
        seenVehicleIds = seenVehicleIds.filter { !old($0) }
        seenPersonIds = seenPersonIds.filter { !old($0) }
        airMatch = airMatch.filter { keep.contains($0.key) }
        let now = Date()
        alertCooldown = alertCooldown.filter { now.timeIntervalSince($0.value) < 300 }
    }

    func reconnect() {
        let d = UserDefaults.standard
        link.connect(host: d.string(forKey: SettingsKey.host) ?? "", token: d.string(forKey: SettingsKey.token) ?? "")
        flags.sendCrops = d.bool(forKey: SettingsKey.sendCrops)
        applyFeatureSettings()
    }

    /// The PC asks for the live picture; it is only sent if that is allowed in the settings.
    private func setWatched(_ on: Bool) {
        let ok = on && UserDefaults.standard.bool(forKey: SettingsKey.livePC)
        flags.liveToPC = ok
        if watched != ok { watched = ok }
    }

    /// Energy level: chosen in the settings; "Auto" saves on Low Power Mode, low battery or heat.
    func updatePower() {
        let mode = UserDefaults.standard.string(forKey: SettingsKey.power) ?? "auto"
        let info = ProcessInfo.processInfo
        let dev = UIDevice.current
        let onBattery = dev.batteryState == .unplugged
        let lowBattery = onBattery && dev.batteryLevel >= 0 && dev.batteryLevel < 0.3
        let hot = info.thermalState == .serious || info.thermalState == .critical
        var level: PowerLevel
        switch mode {
        case "eco": level = .eco
        case "max": level = .max
        default: level = info.isLowPowerModeEnabled || lowBattery || hot ? .eco : .balanced
        }
        if info.thermalState == .critical { level = .hot }
        guard level != power else { return }
        let changedSaving = level.saving != power.saving
        power = level
        pipeline.setPower(level)
        sensors.setSaving(level.saving)
        if changedSaving { applyFeatureSettings() }
    }

    /// Microphone, sky view, look and live picture follow the switches in the settings.
    func applyFeatureSettings() {
        let d = UserDefaults.standard
        let live = d.bool(forKey: SettingsKey.livePC)
        if !live { setWatched(false) }
        setTestMode(d.bool(forKey: SettingsKey.testMode))
        if HUD.pro != d.bool(forKey: SettingsKey.proLook) {
            HUD.pro.toggle()
            objectWillChange.send()
        }
        if d.bool(forKey: SettingsKey.audio) && !power.saving { audio.start() } else { audio.stop(); sounds = [] }
        sky.showAircraft = d.bool(forKey: SettingsKey.aircraft)
        sky.showSatellites = d.bool(forKey: SettingsKey.satellites)
        sky.showStarlink = d.bool(forKey: SettingsKey.starlink)
        sky.enabled = d.bool(forKey: SettingsKey.sky)
        flags.strict = d.bool(forKey: SettingsKey.strict)
        flags.detectMax = d.bool(forKey: SettingsKey.detectMax)
        flags.debug = d.bool(forKey: SettingsKey.debug)
        flags.autoNight = d.bool(forKey: SettingsKey.autoNight)
        link.send(["type": "settings", "sky": d.bool(forKey: SettingsKey.sky), "live": live])
    }

    /// Quick buttons in the HUD (saved like the switches in the settings).
    func toggleSky(_ key: String) {
        let d = UserDefaults.standard
        d.set(!d.bool(forKey: key), forKey: key)
        sky.showAircraft = d.bool(forKey: SettingsKey.aircraft)
        sky.showSatellites = d.bool(forKey: SettingsKey.satellites)
        sky.showStarlink = d.bool(forKey: SettingsKey.starlink)
        objectWillChange.send()
    }

    // MARK: zones, view modes, target lock

    func addZone(_ shape: Zone.Shape, from a: CGPoint, to b: CGPoint) {
        let letters = "ABCDEFGHIJ".map { String($0) }
        guard let id = letters.first(where: { l in !zones.contains { $0.id == l } }) else { return }
        zones.append(Zone(id: id, shape: shape, ax: Double(a.x), ay: Double(a.y), bx: Double(b.x), by: Double(b.y)))
        saveZones()
    }

    func clearZones() {
        zones = []
        saveZones()
    }

    private func saveZones() {
        flags.zones = zones
        UserDefaults.standard.set(try? JSONEncoder().encode(zones), forKey: SettingsKey.zones)
    }

    func cycleViewMode() {
        var next = ViewMode(rawValue: (viewMode.rawValue + 1) % ViewMode.allCases.count) ?? .normal
        if next == .depth && !lidarActive { next = .normal }
        viewMode = next
        flags.viewMode = next
    }

    func lock(_ id: Int) {
        lockedId = id
        lockLost = false
        lockLostAt = nil
        lockImage = nil
    }

    func unlock() {
        lockedId = nil
        lockImage = nil
        lockLost = false
    }

    /// Zoomed picture of the locked target (from the masked frame) about 8 times a second.
    private func updateLock() {
        guard let id = lockedId else { return }
        if let t = tracks.first(where: { $0.id == id }) {
            lockLost = false
            lockLostAt = nil
            let side = max(t.rect.width * imageSize.width, t.rect.height * imageSize.height) * 1.3
            let w = side / imageSize.width, h = side / imageSize.height
            let r = CGRect(x: t.rect.midX - w / 2, y: t.rect.midY - h / 2, width: w, height: h)
            if let img = pipeline.cropLatest(r) { lockImage = img }
        } else {
            lockLost = true
            lockLostAt = lockLostAt ?? Date()
            if let l = lockLostAt, Date().timeIntervalSince(l) > 6 { unlock() }
        }
    }

    // MARK: alerts

    @discardableResult
    func raise(_ key: String, _ text: String, cooldown: TimeInterval = 20, log: Bool = true,
               critical: Bool = true) -> Bool {
        let now = Date()
        if let last = alertCooldown[key], now.timeIntervalSince(last) < cooldown { return false }
        alertCooldown[key] = now
        alerts.removeAll { $0.key == key }
        alerts.insert(HUDAlert(key: key, text: text, time: now, critical: critical), at: 0)
        if alerts.count > 3 { alerts.removeLast(alerts.count - 3) }
        events.append(LageEvent(time: now, text: text, critical: critical))
        if events.count > 60 { events.removeFirst(events.count - 60) }
        if testOn, let kind = TestKinds.kind(ofAlarmKey: key) {
            testLog.append(TestEntry(kind: kind, text: text, time: now))
            saveTest()
        }
        if log { link.send(["type": "event", "kind": key.components(separatedBy: ":")[0], "text": text]) }
        return true
    }

    // MARK: test mode

    func setTestMode(_ on: Bool) {
        guard on != testOn else { return }
        testOn = on
        markingBox = false
        if on && testSince == nil {
            testSince = Date()
            boxBase = vehiclesTotal + peopleTotal
            saveTest()
        }
    }

    /// Boxes shown since the test started (vehicles and people).
    var testBoxes: Int { max(0, vehiclesTotal + peopleTotal - boxBase) }
    private var boxBase: Int {
        get { UserDefaults.standard.integer(forKey: "testBoxBase") }
        set { UserDefaults.standard.set(newValue, forKey: "testBoxBase") }
    }

    func mark(_ id: UUID, _ verdict: TestEntry.Verdict?) {
        guard let i = testLog.firstIndex(where: { $0.id == id }) else { return }
        testLog[i].verdict = verdict
        saveTest()
    }

    func addMissed(_ kind: String) {
        testLog.append(TestEntry(kind: kind, text: TestKinds.name(kind), time: Date(), verdict: .missed))
        saveTest()
    }

    func markFalseBox(_ t: TrackSnapshot) {
        markingBox = false
        testLog.append(TestEntry(kind: "BOX", text: "\(t.code) // \(t.label.uppercased())", time: Date(), verdict: .wrong))
        saveTest()
    }

    func undoLastTest() {
        guard !testLog.isEmpty else { return }
        testLog.removeLast()
        saveTest()
    }

    func resetTest() {
        testLog = []
        testSince = testOn ? Date() : nil
        boxBase = vehiclesTotal + peopleTotal
        // A new test starts with a new session count, so boxes from before do not count.
        saveTest()
    }

    private func loadTest() {
        let d = UserDefaults.standard
        if let data = d.data(forKey: SettingsKey.testLog), let log = try? JSONDecoder().decode([TestEntry].self, from: data) {
            testLog = log
        }
        testSince = d.object(forKey: SettingsKey.testSince) as? Date
        // The box counter starts at 0 with every app start.
        boxBase = 0
    }

    private func saveTest() {
        if testLog.count > 500 { testLog.removeFirst(testLog.count - 500) }
        let d = UserDefaults.standard
        d.set(try? JSONEncoder().encode(testLog), forKey: SettingsKey.testLog)
        d.set(testSince, forKey: SettingsKey.testSince)
    }

    private func checkEmergency() {
        let siren = Date().timeIntervalSince(sirenAt) < 4
        if siren && blueFlash {
            raise("EMERG", "EMERGENCY VEHICLE // SIREN + BLUE LIGHT")
        } else if siren {
            raise("EMERG", "SIREN DETECTED // EMERGENCY VEHICLE NEARBY")
        } else if blueFlash {
            raise("EMERG", "BLUE LIGHT DETECTED")
        }
    }

    func toggleHostScan() {
        hostScan.toggle()
        if hostScan && host.locked == true {
            host = HostInfo()
            link.send(["type": "host_reset"])
        }
        flags.hostScan = hostScan
    }

    // MARK: dossier / search

    func openDossier(_ t: TrackSnapshot) {
        // People get no picture in the dossier (only live, masked view).
        if t.kind != .person, thumbs[t.id] == nil, let img = pipeline.cropLatest(t.rect) {
            thumbs[t.id] = img
        }
        dossier = DossierTarget(id: t.id, code: t.code, kind: t.kind, label: t.label)
    }

    func openDossier(recent r: RecentRead) {
        dossier = DossierTarget(id: r.id, code: r.code, kind: .vehicle, label: "car")
    }

    func search(_ target: DossierTarget) {
        guard target.kind != .person, linkUp else { return }
        searchResults[target.id] = SearchResult(status: "pending")
        var m: [String: Any] = ["type": "search", "track": target.id, "code": target.code,
                                "kind": target.kind.rawValue, "label": target.label]
        // Objects have no crop on the server yet, so send the (masked) picture along.
        if target.kind == .object, let img = thumbs[target.id], let jpeg = img.jpegData(compressionQuality: 0.85) {
            m["jpeg"] = jpeg.base64EncodedString()
        }
        link.send(m)
    }

    // MARK: outgoing

    private func sendHello() {
        link.send(["type": "hello", "session": sessionId, "device": Self.deviceModel(),
                   "build": Bundle.main.object(forInfoDictionaryKey: "SpotterBuild") as? String ?? "",     // for the hit rate of each version
                   "tz": TimeZone.current.identifier, "unit": unit,
                   "sky": UserDefaults.standard.bool(forKey: SettingsKey.sky),
                   "live": UserDefaults.standard.bool(forKey: SettingsKey.livePC)])
    }

    private func sendTelemetry() {
        let t = telemetry
        var m: [String: Any] = ["type": "telemetry", "thermal": t.thermal]
        func put(_ k: String, _ v: Double?) { if let v, v.isFinite { m[k] = v } }
        put("lat", t.lat); put("lon", t.lon); put("acc", t.acc); put("speed", t.speed)
        put("course", t.course); put("alt", t.alt); put("heading", t.heading)
        if let b = t.battery { m["battery"] = Double(b) }
        // State for the control room.
        put("fps", fps)
        m["armed"] = armed
        m["night"] = night
        m["power"] = power.saving ? "eco" : (power == .max ? "max" : "balanced")
        m["zones"] = zones.map { z -> [String: Any] in
            ["id": z.id, "shape": z.shape.rawValue, "ax": z.ax, "ay": z.ay, "bx": z.bx, "by": z.by]
        }
        link.send(m)
    }

    /// What was marked in one live picture, so that the PC can compare it with what a bigger model sees there.
    private static func view(of marked: [TrackSnapshot], weapons: [HeldItem], mode: ViewMode) -> [String: Any] {
        func box(_ r: CGRect) -> [Double] { [r.minX, r.minY, r.width, r.height].map { Double($0) } }
        let items = marked.map { (t: TrackSnapshot) -> [String: Any] in
            let sure = t.confirmed || t.quality >= 8
            return ["id": t.id, "code": t.code, "kind": t.kind.rawValue, "label": t.label, "conf": Double(t.conf), "sure": sure, "box": box(t.rect)]
        }
        let arms = weapons.map { (w: HeldItem) -> [String: Any] in
            return ["label": w.label, "conf": Double(w.conf), "box": box(w.rect)]
        }
        return ["type": "view", "mode": mode.rawValue, "items": items, "arms": arms]
    }

    private func sendTracks() {
        guard !tracks.isEmpty else { return }
        let items: [[String: Any]] = tracks.map { s in
            var it: [String: Any] = ["id": s.id, "code": s.code, "kind": s.kind.rawValue, "label": s.label,
                                     "conf": Double(s.conf), "motion": s.motion, "age": s.age,
                                     "box": [s.rect.minX, s.rect.minY, s.rect.width, s.rect.height].map { Double($0) }]
            if let d = s.distM, d.isFinite { it["dist"] = d }
            it["q"] = s.quality
            it["sure"] = s.confirmed
            if s.distSD > 0, s.distSD.isFinite { it["sd"] = s.distSD }
            it["az"] = LagePicture.bearing(x: Double(s.rect.midX), heading: lage.picture.heading, width: Double(imageSize.width), focalPx: sky.focalPx)
            if let c = s.closingMS, c.isFinite { it["closing"] = c }
            if let v = s.groundSpeedKmh(ego: telemetry.speed, view: vehicleInfo[s.id]?.view), v.isFinite {
                it["speed_kmh"] = v
            }
            return it
        }
        link.send(["type": "tracks", "t": Date().timeIntervalSince1970, "items": items, "heading": lage.picture.heading,
                   "north": lage.picture.trueNorth, "fov": lage.picture.fov])
    }

    // MARK: incoming

    private func apply(_ out: FrameOutput) {
        if !out.gone.isEmpty { lage.picture.forget(out.gone) }
        // Only publish what changed: every published value redraws the HUD.
        let content = LiveFrame.Content(tracks: out.tracks, crowd: out.crowd, security: out.security, debug: out.debug)
        if live.content != content { live.content = content }
        if imageSize != out.imageSize { imageSize = out.imageSize }
        let vehicles = out.tracks.filter { $0.kind == .vehicle }
        let c = Counts(vehicles: vehicles.count, moving: vehicles.filter { $0.motion == "MOVING" }.count,
                       people: out.tracks.filter { $0.kind == .person }.count)
        if counts != c { counts = c }
        sky.focalPx = out.focalPx
        sky.imageSize = out.imageSize
        let now = Date()
        if now.timeIntervalSince(lastSlowUI) > 0.5 {
            // Counters and timing text twice a second are plenty.
            lastSlowUI = now
            fps = out.fps
            if platesMasked != out.platesMasked { platesMasked = out.platesMasked }
            if facesMasked != out.facesMasked { facesMasked = out.facesMasked }
            if !out.model.isEmpty { detInfo = "YOLO\(out.model) \(Int(out.detMs)) MS" }
            // A weapon alarm goes when nobody is marked any more, so that it never seems to mean somebody else.
            let armedPeople = Set(tracks.filter { t in t.sec.holding.contains { $0.threat >= 2 } }.map { "\($0.id)" })
            let old = { (a: HUDAlert) -> Bool in
                let age = now.timeIntervalSince(a.time)
                guard a.key.hasPrefix("WEAPON:"), age <= 8 else { return age > 8 }
                let who = a.key.components(separatedBy: ":")[1]
                return age > 2.5 && (who == "SCENE" ? self.live.security.loose.isEmpty : !armedPeople.contains(who))
            }
            if alerts.contains(where: old) {
                alerts.removeAll(where: old)
            }
        }
        // Blue light counts only for over a second and together with a vehicle or a siren.
        if out.tracks.contains(where: { $0.kind == .vehicle }) { vehicleAt = now }
        if !out.blueFlash { blueSince = nil } else if blueSince == nil { blueSince = now }
        let plausible = now.timeIntervalSince(vehicleAt) < 5 || now.timeIntervalSince(sirenAt) < 4
        let blue = plausible && blueSince.map { now.timeIntervalSince($0) > 1.2 } == true
        if blue != blueFlash {
            blueFlash = blue
            if blueFlash { checkEmergency() }
        }
        for t in out.tracks where t.crossing {
            raise("CROSS:\(t.id)", "\(t.code) // CROSSING AHEAD", cooldown: 15)
        }
        if night != out.night { night = out.night }
        if weaponModel != out.weaponModel { weaponModel = out.weaponModel }
        if lidarActive != out.lidarActive { lidarActive = out.lidarActive }
        for a in out.security.alerts {
            if raise(a.key, a.text, cooldown: 30, critical: a.critical), a.key.hasPrefix("WEAPON") {
                UINotificationFeedbackGenerator().notificationOccurred(.warning)
            }
        }
        checkAircraft(out.tracks)
        for t in out.tracks where t.kind == .vehicle && !seenVehicleIds.contains(t.id) {
            seenVehicleIds.insert(t.id)
            vehiclesTotal += 1
        }
        for t in out.tracks where t.kind == .person && !seenPersonIds.contains(t.id) {
            seenPersonIds.insert(t.id)
            peopleTotal += 1
        }
    }

    /// Aircraft the camera sees, compared with the public ADS-B positions.
    private func checkAircraft(_ list: [TrackSnapshot]) {
        let planes = list.filter { $0.label == "airplane" || $0.label == "kite" }
        guard !planes.isEmpty, sky.enabled, sky.aircraftFresh else {
            if !airMatch.isEmpty && planes.isEmpty { airMatch = [:] }
            return
        }
        for t in planes where t.age > 3 {
            let c = CGPoint(x: t.rect.midX, y: t.rect.midY)
            let near = sky.aircraftPoints.min { hypot($0.point.x - c.x, $0.point.y - c.y) < hypot($1.point.x - c.x, $1.point.y - c.y) }
            if let n = near, hypot(n.point.x - c.x, n.point.y - c.y) < 0.12 {
                airMatch[t.id] = n.name
            } else {
                airMatch[t.id] = "NO TRANSPONDER"
                if t.age > 5 {
                    raise("UFO:\(t.id)", "NO TRANSPONDER // \(t.code) // UNIDENTIFIED FLYING OBJECT", cooldown: 120,
                          critical: false)
                }
            }
        }
    }

    private func addRecent(_ r: RecentRead) {
        recent.removeAll { $0.id == r.id }
        recent.insert(r, at: 0)
        if recent.count > 4 { recent.removeLast(recent.count - 4) }
    }

    private func decode<T: Decodable>(_ type: T.Type, _ obj: Any?) -> T? {
        guard let obj, JSONSerialization.isValidJSONObject(obj),
              let data = try? JSONSerialization.data(withJSONObject: obj) else { return nil }
        return try? decoder.decode(T.self, from: data)
    }

    private func handle(_ m: [String: Any]) {
        switch m["type"] as? String {
        case "welcome":
            visionEnabled = (m["vision"] as? Bool) ?? false
        case "live":
            setWatched(m["on"] as? Bool ?? false)
        case "pong":
            if let t = m["t"] as? Double { rttMs = Int((Date().timeIntervalSince1970 - t) * 1000) }
        case "enrichment":
            if let id = m["track"] as? Int, let info = decode(VehicleInfo.self, m["data"]) {
                vehicleInfo[id] = info
                if info.status == "not_vehicle" {
                    // Second opinion from the server: not a vehicle after all, hide the track.
                    pipeline.reject(trackId: id)
                    recent.removeAll { $0.id == id }
                }
            }
        case "search_result":
            if let id = m["track"] as? Int, let r = decode(SearchResult.self, m["data"]) {
                searchResults[id] = r
            }
        case "alert":
            if let text = m["text"] as? String {
                raise("SRV:\(m["kind"] as? String ?? "")", text, cooldown: 5, log: false)
            }
        case "aircraft":
            if let list = decode([Aircraft].self, m["data"]) { sky.setAircraft(list) }
        case "satellites":
            if let list = decode([Satellite].self, m["data"]) { sky.setSatellites(list) }
        case "environment":
            if let e = decode(EnvironmentInfo.self, m["data"]) { env = e }
        case "host":
            if let h = decode(HostInfo.self, m["data"]) {
                host = h
                if h.locked == true {
                    hostScan = false
                    flags.hostScan = false
                }
            }
        default:
            break
        }
    }

    static func deviceModel() -> String {
        var info = utsname()
        uname(&info)
        let id = withUnsafeBytes(of: &info.machine) { raw in
            String(decoding: raw.prefix { $0 != 0 }, as: UTF8.self)
        }
        return "\(id) iOS \(UIDevice.current.systemVersion)"
    }
}

#if DEBUG
/// Made-up scene for the UI test in the simulator (no camera there). Not part of the Release build.
private extension AppState {
    func startDemo() {
        let size = CGSize(width: 720, height: 1280)
        let img = UIGraphicsImageRenderer(size: size).image { c in
            UIColor.darkGray.setFill()
            c.fill(CGRect(origin: .zero, size: size))
        }
        if let cg = img.cgImage { pipeline.showDemo(cg) }
        let t0 = Date()
        setTestMode(UserDefaults.standard.bool(forKey: SettingsKey.testMode))
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in
            self?.raise("FALL:1", "PERSON DOWN // PED 001")
        }
        timers = [
            Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { [weak self] _ in
                let t = Date().timeIntervalSince(t0)
                self?.apply(FrameOutput(tracks: Self.demoTracks(t), platesMasked: 1, facesMasked: 2, fps: 20, imageSize: size))
                self?.updateLage(heading: 40 + 4 * sin(t / 3))
            },
            Timer.scheduledTimer(withTimeInterval: 0.12, repeats: true) { [weak self] _ in self?.updateLock() },
        ]
    }

    static func demoTracks(_ t: Double) -> [TrackSnapshot] {
        let dx = CGFloat(sin(t) * 0.01)
        func pose(_ r: CGRect) -> [String: CGPoint] {
            let at = { (x: CGFloat, y: CGFloat) in CGPoint(x: r.minX + r.width * x, y: r.minY + r.height * y) }
            return ["nose": at(0.5, 0.1), "neck": at(0.5, 0.2), "root": at(0.5, 0.5),
                    "lShoulder": at(0.3, 0.22), "rShoulder": at(0.7, 0.22), "lElbow": at(0.2, 0.36), "rElbow": at(0.8, 0.36),
                    "lWrist": at(0.2, 0.5), "rWrist": at(0.8, 0.5), "lHip": at(0.4, 0.52), "rHip": at(0.6, 0.52),
                    "lKnee": at(0.4, 0.75), "rKnee": at(0.6, 0.75), "lAnkle": at(0.4, 0.97), "rAnkle": at(0.6, 0.97)]
        }
        func person(_ id: Int, _ r: CGRect) -> TrackSnapshot {
            TrackSnapshot(id: id, code: String(format: "PED %03d", id), kind: .person, label: "person", rect: r, conf: 0.8,
                          distM: 6, closingMS: 0.8, motion: "MOVING", age: t,
                          person: PersonAttributes(upper: "BLUE", lower: "BLACK", shoes: "WHITE", carrying: ["BACKPACK"],
                                                   posture: "WALKING", pose: pose(r)),
                          lateralMS: 0.5, predicted: CGPoint(x: r.midX + 0.1, y: r.maxY), distSD: 0.6, quality: 13, confirmed: true,
                          trail: (0..<8).map { CGPoint(x: r.midX - CGFloat($0) * 0.012, y: r.maxY) })
        }
        return [person(1, CGRect(x: 0.4 + dx, y: 0.35, width: 0.2, height: 0.3)),
                person(2, CGRect(x: 0.2 - dx, y: 0.42, width: 0.1, height: 0.15)),
                TrackSnapshot(id: 3, code: "VEH 001", kind: .vehicle, label: "car",
                              rect: CGRect(x: 0.64, y: 0.48, width: 0.22, height: 0.1), conf: 0.9, distM: 14,
                              closingMS: 0, motion: "STATIONARY", age: t, distSD: 1.6, quality: 9)]
    }
}
#endif
