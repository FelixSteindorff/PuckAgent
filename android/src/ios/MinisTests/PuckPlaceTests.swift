import SwiftUI
import XCTest
@testable import Minis

/// Where VoiceOver is sent when what it stood on goes. VoiceOver itself does not run in a simulator:
/// the tests say where it is and listen where the app sends it.
@MainActor
final class PuckPlaceTests: XCTestCase {
    private let call = PuckCall.shared, place = PuckPlace.shared
    private var window: UIWindow!
    private var sent: [NSObject] = []
    private var move: ((NSObject) -> Void)!
    private var root: (() -> UIViewController?)!

    override func setUp() async throws {
        XCTAssertTrue(AccessibilityOn.ready)
        NanoMuseVoiceOver.shared.running = true
        (move, root, sent) = (place.move, place.root, [])
        place.move = { [weak self] in self?.sent.append($0); self?.place.went(to: $0) }
        place.root = { [weak self] in self?.window?.rootViewController }
        call.probe = { _, _ in ["ok": true] }
    }

    override func tearDown() async throws {
        call.fail(nil)
        call.putAway()
        call.take(["state": "on"])
        call.probe = nil
        (place.move, place.root) = (move, root)
        window?.isHidden = true
        window = nil
        NanoMuseVoiceOver.shared.running = UIAccessibility.isVoiceOverRunning
    }

    /// A page with the bar over it, as in the app.
    private struct Page: View {
        @ObservedObject var call = PuckCall.shared
        var body: some View {
            VStack {
                PuckCallBar().frame(height: 300)
                Button("Menu") {}.puckPlace(.menu)
                Button("Puck") {}.puckPlace(.title)
                Text(verbatim: "First post")
                if call.phase == .idle { Button("Call Puck") {}.puckPlace(.call) }
            }
        }
    }

    private func show<V: View>(_ view: V) async throws {
        window = UIWindow(windowScene: try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first))
        window.rootViewController = UIHostingController(rootView: view)
        window.isHidden = false
        try await rest(0.4)
    }

    private func rest(_ seconds: Double) async throws { try await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000)) }

    private var all: [NSObject] { PuckPlace.leaves(window.rootViewController!.view) }
    private func at(_ stop: PuckPlace.Stop) throws -> NSObject { try XCTUnwrap(PuckPlace.find(stop, in: all), "\(all.map { $0.accessibilityLabel ?? "" })") }
    private func text(_ label: String) throws -> NSObject { try XCTUnwrap(all.first { $0.accessibilityLabel == label }) }
    private var names: [String] { sent.map { $0.accessibilityLabel ?? "" } }

    func testAfterACallItIsWhereItWasBefore() async throws {
        call.pretend()
        try await show(Page())
        place.went(to: try text("First post"))
        place.went(to: try at(.hangUp))
        call.fail(nil)
        try await rest(1)
        XCTAssertEqual(names, ["First post"])
    }

    func testWhatWasThereBeforeIsGoneAndItIsAtTheButtonForACall() async throws {
        try await show(Page())
        place.went(to: try at(.call))
        call.pretend()
        try await rest(0.3)
        place.went(to: try at(.mute))
        call.fail(nil)
        try await rest(1.2)
        XCTAssertEqual(sent.map { PuckPlace.name(of: $0) }, [PuckPlace.Stop.call.rawValue])
    }

    func testWhoReadsOrTypesStaysThere() async throws {
        call.pretend()
        try await show(Page())
        place.went(to: try at(.hangUp))
        place.went(to: try text("First post"))
        call.fail(nil)
        try await rest(1)
        XCTAssertEqual(names, [])
        call.pretend()
        call.fail(.lost)
        XCTAssertFalse(place.toTheReason, "it is announced and the place stays")
    }

    func testASheetKeepsThePlace() async throws {
        call.pretend()
        try await show(Page())
        place.went(to: try at(.hangUp))
        window.rootViewController?.present(UIViewController(), animated: false)
        call.fail(nil)
        try await rest(1)
        XCTAssertEqual(names, [])
    }

    func testTheReasonAndThenBack() async throws {
        call.pretend()
        try await show(Page())
        place.went(to: try text("First post"))
        place.went(to: try at(.hangUp))
        call.fail(.lost)
        XCTAssertTrue(place.toTheReason)
        try await rest(0.4)
        place.went(to: try at(.close))
        call.putAway()
        try await rest(1)
        XCTAssertEqual(names, ["First post"])
    }

    /// Not to *Hang up*: the next double tap would end the call.
    func testAfterAYesItIsAtTheLineAndNotAtHangUp() async throws {
        call.pretend()
        call.take(["state": "ready", "card": "c", "seen": "s", "about": "Send it?"])
        try await show(Page())
        place.went(to: try at(.yes))
        call.yes()
        try await rest(1)
        XCTAssertEqual(sent.map { PuckPlace.name(of: $0) }, [PuckPlace.Stop.state.rawValue])
    }

    func testTheFirstThingOfARoom() async throws {
        try await show(Page())
        place.go([.page])
        try await rest(1)
        XCTAssertEqual(names, ["First post"])
        place.go([.title])
        place.go([.menu])
        try await rest(1)
        XCTAssertEqual(names, ["First post", "Menu"], "only the last one asked for")
    }

    /// The real pages have the names.
    func testTheRealHeadersHaveTheirNames() async throws {
        try await show(NavigationStack(path: .constant(["c"])) {
            Text(verbatim: "Page").navigationDestination(for: String.self) { AIChatView(sessionId: $0).environmentObject(ShareCoordinator.shared) }
        })
        try await rest(0.5)
        place.go([.title])
        try await rest(0.8)
        XCTAssertEqual(names, ["Puck"], "\(all.map { $0.accessibilityLabel ?? "" })")
        window.isHidden = true
        try await show(VStack {
            NanoMuseRoomHeader(chrome: NanoMuseRoomChrome(liveId: nil, name: "Puck", hasMainSession: false, onMenu: {})) { Button("More") {} }
            Text(verbatim: "First post")
        })
        XCTAssertEqual(try at(.menu).accessibilityLabel, AppLocalized("Chats and settings"))
        XCTAssertNotNil(PuckPlace.find(.title, in: all))
        XCTAssertEqual(try at(.page).accessibilityLabel, "First post")
    }

    // MARK: Send, stop

    private final class Typing: ObservableObject {
        @Published var works = false
        @Published var text = true
        var did: [String] = []
    }

    private struct Pill: View {
        @ObservedObject var typing: Typing
        var body: some View {
            NanoMuseComposerPill(isProcessing: typing.works, canSend: typing.text && !typing.works, canEnqueue: typing.text && typing.works,
                                 onCamera: {}, onPhotos: {}, onFile: {}, onPasteImage: { _ in }, onCommands: {}, onMic: {},
                                 onSend: { typing.did.append("send"); typing.text = false; typing.works = true },
                                 onEnqueue: { typing.did.append("queue"); typing.text = false },
                                 onStop: { typing.did.append("stop"); typing.works = false }) { Text(verbatim: "field") }
        }
    }

    func testOneButtonSendsAndStopsButNotWithTheSameTap() async throws {
        let typing = Typing()
        try await show(Pill(typing: typing))
        let button = try XCTUnwrap(all.last), name = button.accessibilityLabel
        XCTAssertTrue(button.accessibilityActivate())
        try await rest(0.2)
        XCTAssertTrue(all.last === button, "VoiceOver stays on it")
        XCTAssertNotEqual(button.accessibilityLabel, name)
        _ = button.accessibilityActivate()
        XCTAssertEqual(typing.did, ["send"])
        try await rest(1.3)
        typing.text = true
        try await rest(0.2)
        _ = button.accessibilityActivate()
        try await rest(1.4)
        _ = button.accessibilityActivate()
        XCTAssertEqual(typing.did, ["send", "queue", "stop"])
        try await rest(0.2)
        XCTAssertTrue(all.last === button)
    }
}
