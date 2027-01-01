import Foundation
import XCTest
@testable import Minis

final class NanoMuseUnattendedApprovalTests: XCTestCase {
    /// The phone follows the server's level. What it had saved itself counts only until it knows
    /// that one, and never makes it freer.
    func testThePhoneHasNoLevelOfItsOwn() throws {
        let suite = "nanoMuse-unattended-tests-\(UUID().uuidString)"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        func now() -> NanoMuseSafetyLevel { NanoMuseSafetyLevel.choice(in: defaults) }

        XCTAssertEqual(now(), .balanced)
        defaults.set("cautious", forKey: NanoMuseSafetyLevel.legacyKey)
        XCTAssertEqual(now(), .cautious)
        for key in [NanoMuseSafetyLevel.legacyKey, NanoMuseSafetyLevel.key] {
            defaults.set("unattended", forKey: key)
            XCTAssertEqual(now(), .balanced)
        }
        for (server, here) in [("cautious", NanoMuseSafetyLevel.cautious), ("balanced", .balanced), ("independent", .balanced)] {
            PuckAskLevel.remember(server, in: defaults)
            XCTAssertEqual(PuckAskLevel.known(in: defaults)?.rawValue, server)
            XCTAssertEqual(now(), here)
        }
        PuckAskLevel.remember("everything", in: defaults)
        XCTAssertNil(PuckAskLevel.known(in: defaults), "an unknown word is no level")
        PuckAskLevel.remember("independent", in: defaults)
        PuckAskLevel.remember(nil, in: defaults)
        XCTAssertNil(PuckAskLevel.known(in: defaults))
    }

    @MainActor
    func testTheServersPlanNamesTheLevel() {
        XCTAssertEqual(NanoMuseServerPlan.parse(#"{"goals":[],"routines":[],"safety_level":"independent"}"#).safety_level, "independent")
        XCTAssertNil(NanoMuseServerPlan.parse(#"{"goals":[],"routines":[]}"#).safety_level)
    }
}
