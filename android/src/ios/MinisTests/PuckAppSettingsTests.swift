import UIKit
import XCTest
@testable import Minis

/// What moved from the classic list into the normal pages, and what the app icon's menu does there.
@MainActor
final class PuckAppSettingsTests: XCTestCase {
    /// `Bundle.setLanguage` falls back to the system's language without a word when a folder is missing.
    func testEveryLanguageOfferedIsInTheApp() {
        for language in PuckLanguageCard.languages {
            XCTAssertNotNil(Bundle.main.path(forResource: language.id, ofType: "lproj"), language.id)
        }
    }

    func testAChatFromTheAppIconIsOpenedOnce() {
        let router = QuickActionRouter.shared
        _ = router.takeNewChat()
        XCTAssertTrue(router.handle(UIApplicationShortcutItem(type: QuickActionRouter.ShortcutType.newChat, localizedTitle: "")))
        XCTAssertTrue(router.takeNewChat())
        XCTAssertFalse(router.takeNewChat())
    }

    /// The camera waits for the very chat the shell opened, and for no other.
    func testTheCameraOpensInTheChatTheShellMade() {
        let flow = QuickActionWorkflow.shared
        defer { flow.reset(reason: "test"); _ = QuickActionRouter.shared.takeNewChat() }
        _ = QuickActionRouter.shared.handle(UIApplicationShortcutItem(type: QuickActionRouter.ShortcutType.cameraChat, localizedTitle: ""))
        flow.markHome()
        flow.attachTargetSession("__new__a")
        flow.markChatReady(sessionId: "other")
        XCTAssertEqual(flow.state, .waitingForChatMount(.openCamera, targetSessionId: "__new__a"))
        flow.markChatReady(sessionId: "__new__a")
        XCTAssertEqual(flow.state, .chatReady(.openCamera, targetSessionId: "__new__a"))
    }
}
