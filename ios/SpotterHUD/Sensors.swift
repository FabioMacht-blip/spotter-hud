import CoreLocation
import UIKit

/// GPS, speed, compass, altitude, battery, thermal state.
final class Sensors: NSObject, CLLocationManagerDelegate {
    private let manager = CLLocationManager()
    private(set) var current = Telemetry()
    private var check = SpeedCheck()
    private var fixAt = 0.0
    private var timer: Timer?
    /// Called on the main thread.
    var onUpdate: ((Telemetry) -> Void)?

    func start() {
        manager.delegate = self
        // "Best" instead of "BestForNavigation" (that one is meant for phones on a charger).
        manager.desiredAccuracy = kCLLocationAccuracyBest
        manager.activityType = .automotiveNavigation
        manager.distanceFilter = kCLDistanceFilterNone
        manager.headingFilter = 3
        manager.headingOrientation = .portrait
        manager.requestWhenInUseAuthorization()
        UIDevice.current.isBatteryMonitoringEnabled = true
        startUpdates()
        // Standing still can mean no new place at all: then the last speed must not stay on the screen.
        timer = Timer.scheduledTimer(withTimeInterval: 2, repeats: true) { [weak self] _ in
            guard let self, (self.current.speed ?? 0) > 0, ProcessInfo.processInfo.systemUptime - self.fixAt > SpeedCheck.stale else { return }
            self.current.speed = SpeedCheck.old(self.current.speed)
            self.emit()
        }
    }

    private func startUpdates() {
        let status = manager.authorizationStatus
        guard status == .authorizedWhenInUse || status == .authorizedAlways else { return }
        manager.startUpdatingLocation()
        if CLLocationManager.headingAvailable() { manager.startUpdatingHeading() }
    }

    /// Energy saving: coarser GPS and fewer updates.
    func setSaving(_ on: Bool) {
        manager.desiredAccuracy = on ? kCLLocationAccuracyNearestTenMeters : kCLLocationAccuracyBest
        manager.distanceFilter = on ? 5 : kCLDistanceFilterNone
        manager.headingFilter = on ? 8 : 3
    }

    func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        startUpdates()
    }

    func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let l = locations.last else { return }
        current.lat = l.coordinate.latitude
        current.lon = l.coordinate.longitude
        current.acc = l.horizontalAccuracy >= 0 ? l.horizontalAccuracy : nil
        fixAt = ProcessInfo.processInfo.systemUptime
        current.speed = check.update(time: l.timestamp.timeIntervalSince1970, lat: l.coordinate.latitude, lon: l.coordinate.longitude,
                                     speed: l.speed, speedError: l.speedAccuracy, placeError: l.horizontalAccuracy)
        current.course = l.course >= 0 ? l.course : nil
        current.alt = l.verticalAccuracy >= 0 ? l.altitude : nil
        emit()
    }

    func locationManager(_ manager: CLLocationManager, didUpdateHeading newHeading: CLHeading) {
        guard newHeading.headingAccuracy >= 0 else { return }
        current.heading = newHeading.trueHeading >= 0 ? newHeading.trueHeading : newHeading.magneticHeading
        emit()
    }

    func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {}

    private func emit() {
        let level = UIDevice.current.batteryLevel
        current.battery = level >= 0 ? level : nil
        switch ProcessInfo.processInfo.thermalState {
        case .nominal: current.thermal = "NOMINAL"
        case .fair: current.thermal = "FAIR"
        case .serious: current.thermal = "HOT"
        case .critical: current.thermal = "CRITICAL"
        @unknown default: current.thermal = "?"
        }
        onUpdate?(current)
    }
}
