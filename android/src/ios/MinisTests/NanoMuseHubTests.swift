import XCTest
@testable import Minis

/// The hub's roster and its connection scope (docs/hub.md).
@MainActor
final class NanoMuseHubTests: XCTestCase {
    func testDisconnectedRosterStillRecognizesMentionsWithoutAdvertisingOnline() throws {
        let original = try XCTUnwrap(HubDevice(["id": "desk", "name": "Desk", "online": true]))
        let cached = original.withoutPresence()
        XCTAssertTrue(original.online)
        XCTAssertFalse(cached.online)
        XCTAssertEqual(NanoMuseDeviceMention.matches("@Desk hello", devices: [cached]).first?.device.id, original.id)
    }

    func testDelayedCallbackCannotUseAnotherConnectionAfterSignOut() {
        let hub = NanoMuseHub()
        let first = hub.connectionScope()
        XCTAssertTrue(first() === hub)
        hub.stop()
        let second = hub.connectionScope()
        XCTAssertNil(first())
        XCTAssertTrue(second() === hub)
        hub.stop()
        XCTAssertNil(first())
        XCTAssertNil(second())
    }
}
