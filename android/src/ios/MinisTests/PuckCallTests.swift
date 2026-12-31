import AVFoundation
import CallKit
import SwiftUI
import XCTest
@testable import Minis

@MainActor
final class PuckCallTests: XCTestCase {
    private let call = PuckCall.shared

    override func tearDown() async throws {
        call.putAway()
        call.take(["state": "ready", "card": "tidy", "seen": "s"])
        call.take(["state": "card_over", "card": "tidy"])
        call.take(["state": "on"])
    }

    func testAQuestionStaysUntilItIsOver() {
        call.take(["stage": "call", "state": "ready", "card": "c1", "seen": "s1", "about": "Send the mail?"])
        XCTAssertEqual(call.question, PuckCall.Question(card: "c1", seen: "s1", about: "Send the mail?"))
        call.take(["state": "thinking"])
        XCTAssertEqual(call.doing, .thinking)
        call.take(["state": "card_over", "card": "another"])
        XCTAssertNotNil(call.question)
        call.take(["state": "card_over", "card": "c1"])
        XCTAssertNil(call.question)
        call.take(["state": "something new"])
        XCTAssertEqual(call.doing, .nothing)
    }

    func testWhatWentWrongIsNamed() {
        let hub = { (code: String) in HubError(code: code, message: "") }
        XCTAssertEqual(PuckCall.reason(hub("listen"), first: true), .listen)
        XCTAssertEqual(PuckCall.reason(hub("service"), first: true), .service)
        XCTAssertEqual(PuckCall.reason(hub("disconnected"), first: true), .server_gone)
        XCTAssertEqual(PuckCall.reason(hub("not_ready"), first: true), .refused)
        XCTAssertEqual(PuckCall.reason(hub("denied"), first: true), .refused, "the server's word, not the microphone's")
        XCTAssertEqual(PuckCall.reason(PuckCallSound.Failure.unreachable, first: true), .unreachable)
        XCTAssertEqual(PuckCall.reason(PuckCallSound.Failure.unreachable, first: false), .lost)
    }

    /// Right after the app told the system of its calls, the system does not know them yet.
    func testTheFirstCallIsAskedForAgain() async throws {
        let no = { (code: CXErrorCodeRequestTransactionError.Code) in NSError(domain: CXErrorDomainRequestTransaction, code: code.rawValue) }
        var answers = [no(.unknownCallProvider), no(.maximumCallGroupsReached)], asked = 0
        try await PuckCall.begin(UUID(), wanted: { true }, pause: 0.01) { _ in
            asked += 1
            if !answers.isEmpty { throw answers.removeFirst() }
        }
        XCTAssertEqual(asked, 3)
        for (code, times) in [(.unentitled, 1), (.unknownCallProvider, 12)] as [(CXErrorCodeRequestTransactionError.Code, Int)] {
            asked = 0
            do {
                try await PuckCall.begin(UUID(), wanted: { true }, pause: 0.001) { _ in asked += 1; throw no(code) }
                XCTFail("it was refused")
            } catch { XCTAssertEqual((error as NSError).code, code.rawValue) }
            XCTAssertEqual(asked, times)
        }
        asked = 0
        try await PuckCall.begin(UUID(), wanted: { false }, pause: 0.001) { _ in asked += 1; throw no(.unknownCallProvider) }
        XCTAssertEqual(asked, 1, "hung up meanwhile")
    }

    /// With the real system: the very first call of an installation is let through. Needs the microphone.
    func testTheSystemTakesTheFirstCall() async throws {
        guard AVAudioSession.sharedInstance().recordPermission == .granted else { throw XCTSkip("the microphone is not allowed here") }
        let devices = NanoMuseHub.shared.devices
        NanoMuseHub.shared.stop()
        NanoMuseHub.shared.devices = [] // the system lets it begin, and then there is no server
        defer { NanoMuseHub.shared.devices = devices; NanoMuseHub.shared.autoStart() }
        // The simulator ends a call it has let through by itself; a phone goes on to look for the server.
        for _ in 0..<2 {
            call.start(session: "c")
            for _ in 0..<100 where call.phase != .idle { try await Task.sleep(nanoseconds: 100_000_000) }
            XCTAssertEqual(call.phase, .idle)
            XCTAssertNotEqual(call.ending, PuckCall.words(.system))
        }
    }

    func testTheReasonStaysUntilItIsPutAway() async throws {
        let window = UIWindow(windowScene: UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first!)
        window.rootViewController = UIHostingController(rootView: PuckCallBar())
        window.isHidden = false
        defer { window.isHidden = true }
        let before = call.endings
        call.pretend()
        call.fail(.unreachable)
        XCTAssertEqual(call.phase, .idle)
        try await Task.sleep(nanoseconds: 11_000_000_000)
        XCTAssertEqual(call.ending, PuckCall.words(.unreachable), "it was gone after ten seconds before")
        XCTAssertGreaterThan(call.height, 60, "the reason and *Close*")
        call.putAway()
        try await Task.sleep(nanoseconds: 300_000_000)
        XCTAssertEqual(call.height, 0)
        call.pretend()
        call.fail(.lost)
        call.pretend()
        call.fail(nil)
        XCTAssertEqual(call.endings, before + 2)
        XCTAssertNotNil(call.ending, "only a call that is begun, or *Close*, takes it away")
    }

    func testOnlyACallThatWaitedInVainBeginsAnew() {
        XCTAssertTrue(PuckCall.beginsAnew("lost", onHold: true))
        XCTAssertFalse(PuckCall.beginsAnew("lost", onHold: false))
        for reason in ["replaced", "hung_up", "gone", "silence"] { XCTAssertFalse(PuckCall.beginsAnew(reason, onHold: true)) }
    }

    func testWithoutACallTheDoubleTapIsNotTaken() {
        XCTAssertFalse(call.magicTap())
        call.hangUp()
        call.yes()
        XCTAssertEqual(call.phase, .idle)
        XCTAssertFalse(AudioSessionCoordinator.shared.isCapturing)
    }

    /// Whoever never calls has the app as it was: nothing of the system's calls, no audio session.
    func testNothingOfACallIsThereBeforeOne() async throws {
        let session = AVAudioSession.sharedInstance()
        let before = (session.category, session.mode, session.recordPermission)
        let head = Head(chat: "c")
        defer { head.close() }
        try await head.appear()
        call.hangUp(); call.mute(true); call.yes(); call.no()
        XCTAssertFalse(call.magicTap())
        for part in Mirror(reflecting: call).children where part.label?.contains("provider") == true || part.label?.contains("controller") == true {
            XCTAssertTrue("\(part.value)" == "nil", "\(part.label ?? "") was made")
        }
        XCTAssertTrue(before == (session.category, session.mode, session.recordPermission))
    }

    // MARK: The button in the head of a chat

    func testTheButtonStandsBeforeMoreAndClearOfTheRest() async throws {
        let appearance = NanoMuseAppearance.shared, was = appearance.avatarSize
        defer { appearance.avatarSize = was }
        let strip = PuckStrip(edge: .trailing, width: 84, top: 60, length: 290)
        var wide = strip
        wide.wide = true
        for size in NanoMuseAvatarSize.allCases {
            appearance.avatarSize = size
            for (width, strip) in [(320, nil), (390, nil), (360, strip), (640, wide)] as [(CGFloat, PuckStrip?)] {
                let head = Head(chat: "c", width: width, strip: strip)
                defer { head.close() }
                try await head.appear()
                let found = head.elements(), what = "\(size), \(width), \(String(describing: strip)): \(found)"
                XCTAssertEqual(found.prefix(3).map(\.0), ["Menu", AppLocalized("Call Puck"), "More"], what)
                XCTAssertTrue(found.contains { $0.0.hasPrefix("A long name") }, what)
                for (i, one) in found.enumerated() {
                    XCTAssertTrue(head.window.bounds.insetBy(dx: -1, dy: -1).contains(one.1), what)
                    for other in found.dropFirst(i + 1) {
                        let common = one.1.intersection(other.1)
                        XCTAssertFalse(common.width > 1 && common.height > 1, "\(one.0) over \(other.0), \(what)")
                    }
                }
                XCTAssertGreaterThanOrEqual(found.dropFirst().first?.1.width ?? 0, 44, what)
            }
        }
    }

    func testNoButtonInAnEmptyDraftOrWithoutCalls() async throws {
        for (chat, actions) in [(nil, ["chat.send", "call.begin"]), ("c", ["chat.send"])] as [(String?, [String])] {
            let head = Head(chat: chat, actions: actions)
            defer { head.close() }
            try await head.appear()
            XCTAssertEqual(head.elements().prefix(2).map(\.0), ["Menu", "More"])
        }
    }

    /// The real chat: on an iPhone Duo the system moves some buttons of its bar into the strip at
    /// the side and leaves others at the top, and which ones hangs on how *More* is made.
    func testASideChatHasItInTheSystemsBar() async throws {
        let head = Head(chat: "c")
        defer { head.close() }
        head.window.frame = UIScreen.main.bounds
        head.show(NavigationStack(path: .constant(["c"])) {
            Text(verbatim: "Page").navigationDestination(for: String.self) { id in
                AIChatView(sessionId: id).modifier(PuckCallTool(id: id, draft: false)).environmentObject(ShareCoordinator.shared)
            }
        })
        try await head.appear()
        let found = head.elements(), call = try XCTUnwrap(found.firstIndex { $0.0 == AppLocalized("Call Puck") }, "\(found)")
        XCTAssertEqual(found.dropFirst(call + 1).first?.0, AppLocalized("More options"), "\(found)")
        XCTAssertEqual(found[call].1.midY, found.dropFirst(call + 1).first?.1.midY ?? 0, accuracy: 2, "side by side: \(found)")
    }

    func testTheOfferHasSoundBothWaysAndTheLineForPings() async throws {
        let sound = PuckCallSound(muted: true) {}
        defer { sound.close() }
        XCTAssertTrue(sound.muted)
        let sdp = try await sound.offer()
        XCTAssertTrue(sdp.contains("m=audio") && sdp.contains("a=sendrecv") && sdp.contains("m=application"), sdp)
        XCTAssertTrue(sdp.contains("opus/48000"))
    }
}

/// A chat's head in a window of its own, with a server that can do `actions`, in the largest text.
@MainActor
private final class Head {
    let window: UIWindow
    private let devices = NanoMuseHub.shared.devices

    init(chat: String?, width: CGFloat = 390, strip: PuckStrip? = nil, actions: [String] = ["chat.send", "call.begin"]) {
        // In a simulator that is signed in, the real list would take this one's place.
        NanoMuseHub.shared.stop()
        NanoMuseHub.shared.devices = [HubDevice(["id": "s", "name": "Server", "kind": "computer", "online": true, "actions": actions])].compactMap { $0 }
        window = UIWindow(windowScene: UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first!)
        window.frame = CGRect(x: 0, y: 0, width: width, height: 700)
        show(NanoMuseStillHeader(name: "A long name for an agent", onFace: {}, leading: {
            NanoMuseRoundButton(symbol: "equal", label: "Menu") {}
        }, trailing: {
            NanoMuseRoundButton(symbol: "ellipsis", label: "More") {}
        })
        .environment(\.puckCallChat, chat)
        .environment(\.puckStrip, strip)
        .padding(.trailing, strip?.width ?? 0)
        .frame(maxHeight: .infinity, alignment: .top))
    }

    func show(_ view: some View) {
        window.rootViewController = UIHostingController(rootView: view.environment(\.dynamicTypeSize, .accessibility5))
    }

    /// SwiftUI says nothing to VoiceOver until somebody asks; this is what the tools for interface tests use.
    private static func listening(_ on: Bool) {
        let root = ProcessInfo.processInfo.environment["IPHONE_SIMULATOR_ROOT"] ?? ""
        guard let library = dlopen(root + "/usr/lib/libAccessibility.dylib", RTLD_NOW), let set = dlsym(library, "_AXSSetAutomationEnabled") else { return }
        unsafeBitCast(set, to: (@convention(c) (Int32) -> Void).self)(on ? 1 : 0)
    }

    func appear() async throws {
        Self.listening(true)
        window.isHidden = false
        window.layoutIfNeeded()
        try await Task.sleep(for: .milliseconds(400))
    }

    func close() {
        Self.listening(false)
        window.isHidden = true
        NanoMuseHub.shared.devices = devices
        NanoMuseHub.shared.autoStart()
    }

    /// What VoiceOver finds, in its order.
    func elements() -> [(String, CGRect)] { Self.inside(window) }

    private static func inside(_ thing: NSObject) -> [(String, CGRect)] {
        if thing.accessibilityElementsHidden || (thing as? UIView)?.isHidden == true { return [] }
        if thing.isAccessibilityElement { return [(thing.accessibilityLabel ?? "", thing.accessibilityFrame)] }
        if let own = thing.accessibilityElements as? [NSObject] { return own.flatMap(inside) }
        return ((thing as? UIView)?.subviews ?? []).flatMap(inside)
    }
}

/// Against a real voice service (`voice/`), without a server: does this phone's offer fit it, and does
/// sound go both ways? `TEST_RUNNER_PUCK_VOICE_SERVICE=http://host:8791`; skipped without it. The
/// service needs `PUCK_VOICE_ADDRESS`.
@MainActor
final class PuckCallLiveTests: XCTestCase {
    func testTheSoundFindsItsWay() async throws {
        guard let address = ProcessInfo.processInfo.environment["PUCK_VOICE_SERVICE"], let url = URL(string: address.replacingOccurrences(of: "http", with: "ws") + "/call") else {
            throw XCTSkip("no voice service")
        }
        let line = URLSession.shared.webSocketTask(with: url)
        line.resume()
        defer { line.cancel(with: .normalClosure, reason: nil) }
        var lost = false
        let sound = PuckCallSound(muted: false) { lost = true }
        defer { sound.close() }
        let offer = try JSONSerialization.data(withJSONObject: ["do": "offer", "sdp": try await sound.offer(), "host": ""])
        try await line.send(.string(String(decoding: offer, as: UTF8.self)))
        var answered = false
        for _ in 0..<20 {
            guard case .string(let text) = try await line.receive(),
                  let told = try JSONSerialization.jsonObject(with: Data(text.utf8)) as? [String: Any] else { continue }
            if told["is"] as? String == "answer" {
                try await sound.answer(told["sdp"] as? String ?? "")
                answered = true
            }
            if answered, told["is"] as? String == "link", told["on"] as? Bool == true {
                // The pings have to arrive: without them the service lets go after three seconds.
                // And the service has to answer them, or this phone would take the way for lost after four.
                try await Task.sleep(nanoseconds: 10_000_000_000)
                XCTAssertFalse(lost)
                try await line.send(.string(#"{"do": "go_on"}"#))
                return
            }
        }
        XCTFail("the service never said that the sound is there")
    }
}
