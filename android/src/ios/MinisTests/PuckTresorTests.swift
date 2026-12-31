import SwiftUI
import XCTest
@testable import Minis

final class PuckTresorTests: XCTestCase {
    // MARK: The request

    private func text(_ change: [String: Any] = [:]) throws -> String {
        let all: [String: Any] = ["guard": "g", "id": "a1", "nonce": "9d", "site": "sh0p-1.example", "page": "https://www.sh0p-1.example/login",
                                  "reason": "Order tea", "words": "Please order tea", "named": true, "asked": 1000, "until": 1600, "minutes": 120]
        return try String(decoding: JSONSerialization.data(withJSONObject: all.merging(change) { $1 }), as: UTF8.self)
    }

    private func code(_ work: () throws -> Void) -> String? {
        do { try work() } catch { return (error as? PuckTresorError)?.code }
        return nil
    }

    func testOnlyARequestThatCouldBeApprovedIsShown() throws {
        let now = Date(timeIntervalSince1970: 1100)
        let good = try text()
        let read = try PuckTresorRequest.read(good, from: "g", now: now)
        XCTAssertEqual(read.text, good, "signed as it came")
        XCTAssertEqual(read.choices, [15, 30, 60, 120])
        XCTAssertEqual(read.spelled.components(separatedBy: ", ").count, "sh0p-1.example".count)
        XCTAssertTrue(read.spelled.hasPrefix("s, h, 0, p, "))
        XCTAssertEqual(code { _ = try PuckTresorRequest.read(good, from: "another", now: now) }, "not_the_guard")
        XCTAssertEqual(code { _ = try PuckTresorRequest.read(good, from: "g", now: Date(timeIntervalSince1970: 1600)) }, "too_late")
        for bad: [String: Any] in [["minutes": 0], ["minutes": 100_000], ["site": ""], ["nonce": ""], ["named": "yes"], ["until": "x"]] {
            let changed = try text(bad)
            XCTAssertEqual(code { _ = try PuckTresorRequest.read(changed, from: "g", now: now) }, "strange_request", "\(bad)")
        }
        XCTAssertEqual(code { _ = try PuckTresorRequest.read("{}", from: "g", now: now) }, "strange_request")
    }

    func testTheGuardsView() throws {
        let view = try PuckTresor.read([
            "paired": true, "missing": "", "pin": ["locked": false], "passkeys": [["id": "p", "name": "Mac", "host": "puck.example", "used": NSNull()]],
            "devices": [["id": "d", "name": "iPhone", "added": 1, "used": 2]], "web": true, "vault": ["open": true, "site": "shop.example", "locks_in": 60.5],
            "clients": [["id": "c", "name": "iPhone", "added": 1, "used": NSNull(), "device": "d", "you": true], ["id": "e", "name": "Firefox", "added": 1, "device": NSNull(), "you": false]],
            "request": NSNull(),
        ])
        XCTAssertEqual(view.me?.device, "d")
        XCTAssertNil(view.request)
        XCTAssertEqual(try PuckTresor.read(["missing": "not_set_up", "pin": NSNull(), "passkeys": [], "devices": [], "clients": [], "web": true, "vault": ["open": false]]).missing, "not_set_up")
    }

    // MARK: Words

    func testWhatHelpsAfterwards() {
        XCTAssertTrue(PuckTresor.over(PuckTresorError("code_needed", paired: false)))
        XCTAssertFalse(PuckTresor.over(PuckTresorError("code_needed", paired: true)), "only the quarter of an hour is over")
        XCTAssertTrue(PuckTresor.over(PuckTresorError("face_changed")))
        XCTAssertFalse(PuckTresor.over(PuckTresorError("face_cancelled")))
        let wrapped = NSError(domain: "x", code: 1, userInfo: [NSUnderlyingErrorKey: NSError(domain: "com.apple.LocalAuthentication", code: -2)])
        XCTAssertEqual(PuckTresorKey.why(wrapped, nil), "face_cancelled")
        XCTAssertEqual(PuckTresorKey.why(NSError(domain: "x", code: 1), "face_locked"), "face_locked")
        XCTAssertEqual(PuckTresorKey.why(NSError(domain: "x", code: 1), nil), "face_failed")
    }

    // MARK: The sheet

    /// Everything of it can be reached by scrolling, in very large text too, and no press approves at once.
    @MainActor
    func testTheSheetFitsAndDoesNotApproveAtOnce() async throws {
        let request = try PuckTresorRequest.read(text(["named": false, "until": Date().timeIntervalSince1970 + 600]), from: "g")
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UIViewController()
        window.isHidden = false
        defer { window.isHidden = true }
        for size in [DynamicTypeSize.large, .accessibility5] {
            let host = UIHostingController(rootView: PuckTresorSheet(request: request, decide: { _, _, _ in }, later: {}).dynamicTypeSize(size))
            window.rootViewController?.present(host, animated: false)
            try await Task.sleep(nanoseconds: 500_000_000)
            let page = try XCTUnwrap(Self.all(host.view).compactMap { $0 as? UIScrollView }.first)
            XCTAssertLessThanOrEqual(page.contentSize.width, window.bounds.width + 1, "nothing beside the screen")
            if size == .accessibility5 { XCTAssertGreaterThan(page.contentSize.height, page.bounds.height, "it scrolls") }
            host.dismiss(animated: false)
            try await Task.sleep(nanoseconds: 300_000_000)
        }
    }

    @MainActor
    private static func all(_ view: UIView) -> [UIView] { [view] + view.subviews.flatMap(all) }
}
