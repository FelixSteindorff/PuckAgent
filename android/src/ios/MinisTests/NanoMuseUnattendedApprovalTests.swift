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
            XCTAssertFalse(NanoMuseSafetyLevel.allowsNewLocalActions(in: defaults))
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

    func testQueuedLocalTurnRequiresEveryPromptToComeFromTheComposer() throws {
        func turn(_ origins: [Bool], _ source: String? = nil, remote: Bool = false) -> UUID? {
            NanoMuseSafetyLevel.queuedLocalTurn(origins, sessionSource: source, remote: remote)
        }
        let first = try XCTUnwrap(turn([true, true]))
        XCTAssertNotEqual(first, try XCTUnwrap(turn([true, true])))
        XCTAssertNil(turn([]))
        XCTAssertNil(turn([false]))
        XCTAssertNil(turn([true, false]))
        XCTAssertNil(turn([true], remote: true))
        for source in ["hub", "shortcut", "cron"] { XCTAssertNil(turn([true], source)) }
    }

    func testNewLocalBrowserActionsContinueWithoutAStoredGrant() {
        let level = NanoMuseSafetyLevel.unattended
        XCTAssertFalse(level.stopsBrowserAction(.navigate, allowsNewLocalActions: false))
        for action in [BrowserAction.click, .type] {
            XCTAssertTrue(level.stopsBrowserAction(action, allowsNewLocalActions: false))
            XCTAssertFalse(level.stopsBrowserAction(action, allowsNewLocalActions: true))
        }
        for action in [BrowserAction.executeJS, .getCookies, .setCookies] {
            XCTAssertTrue(level.stopsBrowserAction(action, allowsNewLocalActions: true))
            XCTAssertFalse(NanoMuseSafetyLevel.balanced.stopsBrowserAction(action, allowsNewLocalActions: false))
        }
        XCTAssertFalse(level.stopsBrowserAction(.handOver, allowsNewLocalActions: false))
        XCTAssertFalse(level.stopsBrowserAction(.handOver, allowsNewLocalActions: true))
    }

    func testUnattendedPromptAllowsEssentialHandOverAndUserProvidedCredentials() throws {
        let localPrompt = try XCTUnwrap(
            NanoMuseSafetyLevel.promptParagraph(level: .unattended, allowsNewLocalActions: true, isDirectLocalTurn: true)
        )
        XCTAssertTrue(localPrompt.contains("hand_over"))
        XCTAssertTrue(localPrompt.contains("non-payment account login credentials"))
        XCTAssertNil(NanoMuseSafetyLevel.promptParagraph(level: .balanced))
    }

    func testUnattendedSettingsAreLimitedToNormalInterfacePreferences() {
        func item(_ path: String, risk: ConfigRisk = .normal) -> PendingConfigChangeItem {
            PendingConfigChangeItem(id: UUID().uuidString, displayName: "", path: path,
                                    oldDisplay: "", newDisplay: "", verb: "set", risk: risk)
        }
        XCTAssertTrue(NanoMuseSafetyLevel.canApplyUnattendedConfig(item("appearance.theme")))
        XCTAssertTrue(NanoMuseSafetyLevel.canApplyUnattendedConfig(item("chat.inputFontSize")))
        XCTAssertFalse(NanoMuseSafetyLevel.canApplyUnattendedConfig(item("chat.sensitive", risk: .sensitive)))
        XCTAssertFalse(NanoMuseSafetyLevel.canApplyUnattendedConfig(item("providers.add")))
        XCTAssertFalse(NanoMuseSafetyLevel.canApplyUnattendedConfig(item("sync.memory")))
        XCTAssertFalse(NanoMuseSafetyLevel.canApplyUnattendedConfig(item("logs.enabled")))
        XCTAssertFalse(NanoMuseSafetyLevel.canApplyUnattendedConfig(item("permissions.minisConfig", risk: .destructive)))
    }
}
