import SwiftUI
import XCTest
@testable import Minis

/// Buying and deleting for good while a call is on.
@MainActor
final class PuckCallConfirmTests: XCTestCase {
    private let call = PuckCall.shared
    private var window: UIWindow!
    private var told: [(action: String, args: [String: Any])] = []

    override func setUp() async throws {
        XCTAssertTrue(AccessibilityOn.ready)
        told = []
        call.probe = { [weak self] in self?.told.append(($0, $1)); return ["ok": true] }
        call.pretend()
    }

    override func tearDown() async throws {
        window?.isHidden = true
        window = nil
        call.hangUp()
        call.confirming = false
        try await Task.sleep(nanoseconds: 100_000_000)
        call.probe = nil
    }

    private func leaves(_ object: NSObject, _ depth: Int = 0) -> [NSObject] {
        if depth > 80 || object.accessibilityElementsHidden { return [] }
        if object.isAccessibilityElement { return [object] }
        if let own = object.accessibilityElements as? [NSObject] { return own.flatMap { leaves($0, depth + 1) } }
        return ((object as? UIView)?.subviews ?? []).flatMap { leaves($0, depth + 1) }
    }

    private func show<V: View>(_ view: V, seconds: Double = 0.5) async throws -> [NSObject] {
        window = UIWindow(windowScene: try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first))
        window.rootViewController = UIHostingController(rootView: view)
        window.makeKeyAndVisible()
        try await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
        return leaves(try XCTUnwrap(window.rootViewController?.view))
    }

    private func field(_ view: UIView) -> UITextField? { view as? UITextField ?? view.subviews.lazy.compactMap(field).first }

    private var outputs: [[String: Bool]] { told.filter { $0.action == "call.output" }.map { $0.args.compactMapValues { $0 as? Bool } } }

    private var sheet: some View {
        PuckConfirmFrame(title: "Buy this?", later: { self.told.append(("later", [:])) }) { _, _ in
            Text(verbatim: "The tea")
            SecureField("PIN", text: .constant(""))
            TextField("Name", text: .constant(""))
        }
        .modifier(PuckCallOnSheet())
    }

    func testHangUpStandsAboveTheSheet() async throws {
        let heard = try await show(sheet).map { $0.accessibilityLabel ?? "" }
        XCTAssertEqual(heard.prefix(4), [AppLocalized("Hang up"), AppLocalized("On a call with Puck"), "Buy this?", "The tea"], "\(heard)")
        call.hangUp()
        try await Task.sleep(nanoseconds: 300_000_000)
        let after = leaves(try XCTUnwrap(window.rootViewController?.view)).map { $0.accessibilityLabel ?? "" }
        XCTAssertEqual(after.first, "Buy this?", "\(after)")
    }

    func testTheDoubleTapHangsUpAndOnlyThenMeansLater() async throws {
        let found = try await show(sheet)
        let title = try XCTUnwrap(found.first { $0.accessibilityLabel == "Buy this?" })
        func tap() -> Bool {
            var one: NSObject? = title
            while let now = one {
                if now.accessibilityPerformMagicTap() { return true }
                let holds = NSSelectorFromString("accessibilityContainer")
                one = (now as? UIResponder)?.next ?? (now.responds(to: holds) ? now.perform(holds)?.takeUnretainedValue() as? NSObject : nil)
            }
            return false
        }
        XCTAssertTrue(tap())
        XCTAssertEqual(call.phase, .idle)
        XCTAssertFalse(told.contains { $0.action == "later" })
        XCTAssertTrue(tap())
        XCTAssertTrue(told.contains { $0.action == "later" })
    }

    func testTheCallHearsNothingWhileAPinIsTyped() async throws {
        _ = try await show(sheet)
        let root = try XCTUnwrap(window.rootViewController?.view), pin = try XCTUnwrap(field(root))
        XCTAssertTrue(pin.isSecureTextEntry)
        XCTAssertTrue(call.hears)
        XCTAssertTrue(pin.becomeFirstResponder())
        XCTAssertTrue(call.typing)
        XCTAssertFalse(call.hears)
        XCTAssertFalse(call.muted, "the person muted nothing")
        XCTAssertEqual(PuckCallBar.state(call), AppLocalized("The call does not hear you while you type"))
        pin.resignFirstResponder()
        try await Task.sleep(nanoseconds: 500_000_000)
        XCTAssertFalse(call.hears, "VoiceOver finishes its word first")
        try await Task.sleep(nanoseconds: 1_200_000_000)
        XCTAssertTrue(call.hears)
    }

    func testAFieldThatGoesAwayWithItsPageLeavesTheCallHearing() async throws {
        _ = try await show(sheet)
        let pin = try XCTUnwrap(field(try XCTUnwrap(window.rootViewController?.view)))
        pin.becomeFirstResponder()
        XCTAssertFalse(call.hears)
        window.rootViewController = UIViewController()
        try await Task.sleep(nanoseconds: 1_700_000_000)
        XCTAssertTrue(call.hears)
    }

    func testAnOrdinaryFieldChangesNothing() async throws {
        let plain = UITextField()
        _ = try await show(Text(verbatim: "Page"))
        window.rootViewController?.view.addSubview(plain)
        XCTAssertTrue(plain.becomeFirstResponder())
        XCTAssertTrue(call.hears)
    }

    func testTheCallHearsNothingOfTheSheet() async throws {
        call.confirming = true
        XCTAssertFalse(call.hears)
        XCTAssertFalse(call.muted)
        XCTAssertEqual(PuckCallBar.state(call), AppLocalized("The call does not hear you while this is open"))
        call.confirming = false
        XCTAssertFalse(call.hears)
        try await Task.sleep(nanoseconds: 1_300_000_000)
        XCTAssertTrue(call.hears)
    }

    func testTheServerHearsThatSomebodyConfirms() async throws {
        call.confirming = true
        call.confirming = true
        call.confirming = false
        try await Task.sleep(nanoseconds: 200_000_000)
        XCTAssertEqual(outputs.map { $0["confirming"] }, [true, false])
        XCTAssertTrue(outputs.allSatisfy { $0["private"] != nil && $0["away"] == false }, "\(outputs)")
        XCTAssertEqual(PuckCallOutput(away: true, confirming: true).args["confirming"] as? Bool, false)
    }

    func testAStepWaitsUntilItIsOver() {
        call.take(["state": "proof", "card": "c1", "about": "Order the tea", "yes": false])
        XCTAssertEqual(call.proof?.about, "Order the tea")
        XCTAssertNil(call.question, "there is no yes for it on the call")
        XCTAssertTrue(PuckServerApprovals.shared.saidOnCall("c1"))
        call.take(["state": "card_over", "card": "c2", "status": "approved"])
        XCTAssertNotNil(call.proof)
        call.take(["state": "card_over", "card": "c1", "status": "expired"])
        XCTAssertNil(call.proof)
        XCTAssertTrue(PuckServerApprovals.shared.saidOnCall("c1"), "Puck says what became of it, also when this comes first")
        call.hangUp()
        XCTAssertFalse(PuckServerApprovals.shared.saidOnCall("c1"))
    }

    func testTheBarLeadsToTheStep() async throws {
        call.take(["state": "proof", "card": "c1", "about": "Order the tea"])
        let found = try await show(PuckCallBar())
        XCTAssertEqual(found.prefix(3).map { $0.accessibilityLabel ?? "" }, [AppLocalized("Hang up"), AppLocalized("Mute"), AppLocalized("Look and confirm")])
        XCTAssertEqual(found.dropFirst(2).first?.accessibilityHint, "Order the tea")
        XCTAssertFalse(found.contains { $0.accessibilityLabel == AppLocalized("Yes, do it") })
    }

    func testWhatWasAskedOnTheCallComesOnEveryPage() throws {
        let rows = try ["a", "b"].map { try JSONDecoder().decode(NanoMuseServerTask.self, from: Data(#"{"id":"\#($0)","kind":"approval","state":"waiting","chat":"c1"}"#.utf8)) }
        XCTAssertEqual(PuckServerApprovals.rows(rows, in: nil, spoken: ["a"]).map(\.id), ["a"])
        XCTAssertEqual(PuckServerApprovals.rows(rows, in: "c2", spoken: ["a"]).map(\.id), ["a"])
        XCTAssertEqual(PuckServerApprovals.rows(rows, in: nil), [])
    }

    private struct Page: View {
        @State var open = false
        var body: some View {
            Text(verbatim: "Page").nanoMuseRemoteApprovalPresenter()
                .sheet(isPresented: $open) { Text(verbatim: "Another sheet") }
                .onReceive(NotificationCenter.default.publisher(for: .init("test.sheet"))) { open = $0.object as? Bool == true }
        }
    }

    /// Also over a page that is a sheet itself, as the settings are.
    func testTheSheetComesOverAnotherSheet() async throws {
        _ = try await show(Page())
        NotificationCenter.default.post(name: .init("test.sheet"), object: true)
        try await Task.sleep(nanoseconds: 900_000_000)
        XCTAssertNotNil(window.rootViewController?.presentedViewController)
        let request = NanoMuseRemoteApprovals.Request(id: "x", deviceId: "server", deviceName: "S", sessionId: "", risk: .other, wireRisk: "", preview: "p", reason: "", grantTarget: nil, timeout: 30, fromServer: true,
                                                      hand: PuckConfirmAsk(card: "x", problem: "No answer"))
        let answer = Task { await NanoMuseRemoteApprovals.shared.mirror(request) }
        func heard() -> [String] {
            var top = window.rootViewController
            while let next = top?.presentedViewController { top = next }
            return leaves(top!.view).map { $0.accessibilityLabel ?? "" }
        }
        try await Task.sleep(nanoseconds: 1_500_000_000)
        XCTAssertEqual(heard().prefix(3), [AppLocalized("Hang up"), AppLocalized("The call does not hear you while this is open"), AppLocalized("This takes a confirmation")], "\(heard())")
        XCTAssertTrue(call.confirming)
        NotificationCenter.default.post(name: .init("test.sheet"), object: false)
        try await Task.sleep(nanoseconds: 1_500_000_000)
        XCTAssertEqual(heard().prefix(3), [AppLocalized("Hang up"), AppLocalized("The call does not hear you while this is open"), AppLocalized("This takes a confirmation")], "\(heard())")
        XCTAssertTrue(call.confirming)
        NanoMuseRemoteApprovals.shared.answer("x", .later)
        _ = await answer.value
        try await Task.sleep(nanoseconds: 900_000_000)
        XCTAssertEqual(heard(), ["Page"])
        XCTAssertFalse(call.confirming)
    }
}
