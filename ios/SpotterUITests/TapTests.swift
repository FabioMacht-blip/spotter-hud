import XCTest

/// Taps on a person like a user does and checks that the app stays alive.
final class TapTests: XCTestCase {
    private func launch(_ extra: [String] = []) -> XCUIApplication {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launchArguments = ["-demo", "-serverHost", "127.0.0.1"] + extra
        app.launch()
        sleep(2)
        return app
    }

    private func shot(_ name: String) {
        let a = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        a.name = name
        a.lifetime = .keepAlways
        add(a)
    }

    private func lockAndCheck(_ app: XCUIApplication, _ name: String) {
        shot(name + "-before")
        let person = app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5))
        person.doubleTap()
        XCTAssertTrue(app.staticTexts["TARGET LOCKED"].waitForExistence(timeout: 10), "no lock panel")
        sleep(6)
        XCTAssertEqual(app.state, .runningForeground, "app is gone after the double tap")
        shot(name + "-locked")
        person.doubleTap()
        sleep(2)
        XCTAssertFalse(app.staticTexts["TARGET LOCKED"].exists, "second double tap must unlock")
        XCTAssertEqual(app.state, .runningForeground)
    }

    func testDoubleTapProLook() { lockAndCheck(launch(), "pro") }

    func testDoubleTapClassicLook() { lockAndCheck(launch(["-proLook", "NO", "-compactHUD", "NO"]), "classic") }

    func testTestModeMarksAlarms() {
        let app = launch(["-testMode", "YES"])
        // The made-up scene raises "PERSON DOWN" after 2 s.
        let alarm = app.staticTexts["PERSON DOWN // PED 001"]
        XCTAssertTrue(alarm.waitForExistence(timeout: 10), "no alarm in the test panel")
        shot("test-panel")
        app.buttons["richtig"].firstMatch.tap()
        app.buttons["RAHMEN FALSCH"].tap()
        XCTAssertTrue(app.staticTexts["JETZT AUF DEN FALSCHEN RAHMEN TIPPEN"].waitForExistence(timeout: 3))
        app.coordinate(withNormalizedOffset: CGVector(dx: 0.75, dy: 0.53)).tap()     // the car
        sleep(1)
        app.buttons["AUSWERTUNG"].tap()
        XCTAssertTrue(app.navigationBars["Testauswertung"].waitForExistence(timeout: 5), "no evaluation")
        XCTAssertTrue(app.staticTexts["FALSCHER RAHMEN"].exists, "false box not counted")
        XCTAssertTrue(app.staticTexts["STURZ"].exists, "fall not counted")
        shot("test-report")
        XCTAssertEqual(app.state, .runningForeground)
    }

    func testSingleTapOpensDetails() {
        let app = launch()
        app.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.5)).tap()
        sleep(4)
        XCTAssertEqual(app.state, .runningForeground, "app is gone after the tap")
        shot("details")
    }
}
