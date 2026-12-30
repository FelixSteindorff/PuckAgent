import SwiftUI
import XCTest
@testable import Minis

/// Every button and field of a form can be seen and touched: at the top, scrolled to the end and
/// above the keyboard. VoiceOver's list of elements does not show this, a covered button is in it
/// all the same. Worth running on a closed iPhone Duo, where the system lets the bars scroll away
/// and the camera takes a strip of the screen.
@MainActor
final class PuckBarsTests: XCTestCase {
    private var window: UIWindow!

    override func setUp() async throws {
        PuckBars.install()
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        window = UIWindow(windowScene: scene)
        window.rootViewController = UIViewController()
        window.isHidden = false
    }

    override func tearDown() async throws {
        window.rootViewController?.dismiss(animated: false)
        window.isHidden = true
        window = nil
    }

    // MARK: The forms

    func testARoutineOnThisPhone() async throws {
        try await reach("routine", NanoMuseRoutineEditor(routine: NanoMuseRoutine(label: "Morning", prompt: long, hour: 9, minute: 0)))
    }

    func testARoutineOfTheServer() async throws {
        try await reach("server routine", NanoMuseServerRoutineEditor(routine: decode(#"{"id":"r","title":"Morning","text":"\#(long)","status":"active","repeat":"daily 09:00"}"#)))
    }

    func testAGoalOfTheServer() async throws {
        try await reach("goal", NanoMuseServerGoalEditor(goal: decode(#"{"id":"g","title":"Read more","about":"\#(long)","status":"active"}"#)))
    }

    func testAnEventRoutine() async throws {
        try await reach("event", NanoMuseServerEventEditor(event: decode(#"{"id":"e","kind":"mail","title":"Post","text":"\#(long)","status":"active"}"#)))
    }

    func testTheFeedsSettings() async throws { try await reach("feed settings", NanoMuseFeedSettingsSheet { _ in }) }

    func testAnOwnKey() async throws { try await reach("own key", NanoMuseOwnKeySheet { _ in }) }

    func testAMessageInParts() async throws {
        try await reach("message", NanoMuseMessageReader(speaker: "Puck", markdown: (0..<60).map { "Line \($0)" }.joined(separator: "\n\n")) {})
    }

    func testTheStepsOfAReply() async throws {
        let message = ChatMessage(role: .assistant, content: "", blocks: (0..<30).map {
            AssistantBlock(kind: .shellTool(command: "echo \($0)"), content: "\($0)", toolStatus: .success, toolUseId: "t\($0)")
        })
        try await reach("steps", PuckStepsList(message: message, snapshots: []) {})
    }

    /// A bar that is told nothing scrolls away on the closed Duo; told to by a screen, it still may.
    func testABarSaysWhatItWasTold() throws {
        guard #available(iOS 27.0, *) else { throw XCTSkip("iOS 27") }
        let plain = UINavigationItem(title: "a"), told = UINavigationItem(title: "b")
        told.navigationBarMinimization.minimizationBehavior = .onScrollDown
        PuckBars.stay(plain)
        PuckBars.stay(told)
        XCTAssertEqual(plain.navigationBarMinimization.minimizationBehavior, .never)
        XCTAssertEqual(told.navigationBarMinimization.minimizationBehavior, .onScrollDown)
    }

    func testAFileOfTheLibrary() async throws {
        let file = try note()
        try await reach("file", NanoMuseFilePreview(url: file))
    }

    func testAFileOfAChat() async throws {
        let file = try note()
        try await reach("file of a chat", NanoMuseFilePreview(url: file) { MinisDocumentPreviewView(fileURL: file) })
    }

    private func note() throws -> URL {
        let file = FileManager.default.temporaryDirectory.appendingPathComponent("puck-bars.txt")
        try "One line".write(to: file, atomically: true, encoding: .utf8)
        return file
    }

    // MARK: The line being written

    func testTheLineBeingWrittenStaysAboveTheKeyboard() {
        let page = CGRect(x: 0, y: 0, width: 400, height: 700), keyboard = CGRect(x: 0, y: 400, width: 400, height: 300)
        XCTAssertNil(PuckCaret.shift(caret: CGRect(x: 10, y: 360, width: 2, height: 20), page: page, keyboard: keyboard))
        XCTAssertEqual(PuckCaret.shift(caret: CGRect(x: 10, y: 420, width: 2, height: 20), page: page, keyboard: keyboard), 52)
        XCTAssertNil(PuckCaret.shift(caret: CGRect(x: 10, y: 900, width: 2, height: 20), page: page, keyboard: .null), "no keyboard")
        XCTAssertNil(PuckCaret.shift(caret: CGRect(x: 10, y: CGFloat.infinity, width: 2, height: 20), page: page, keyboard: keyboard))
    }

    // MARK: The strip at the side

    func testTheReadAloudButtonStandsBetweenTheMenuAndTheTabs() throws {
        let upright = PuckStrip(edge: .trailing, width: 84, top: 174, length: 470)
        let gap = try XCTUnwrap(upright.gap(tabs: 5))
        XCTAssertGreaterThanOrEqual(gap.lowerBound, 174 + 96, "under the two buttons")
        XCTAssertLessThanOrEqual(gap.upperBound, 174 + 470 - 5 * 42, "over the tabs")
        XCTAssertNil(PuckStrip(edge: .trailing, width: 84, top: 140, length: 290).gap(tabs: 5), "on its side there is no room")

        let free = CGRect(x: 382, y: gap.lowerBound, width: 84, height: gap.upperBound - gap.lowerBound)
        let resting = CGRect(x: 326, y: 590, width: 40, height: 40)
        let move = try XCTUnwrap(PuckStripRoom.move(resting, to: free))
        XCTAssertTrue(free.contains(resting.offsetBy(dx: move.width, dy: move.height)))
        XCTAssertNil(PuckStripRoom.move(resting, to: nil))
        XCTAssertNil(PuckStripRoom.move(CGRect(x: 100, y: 500, width: 260, height: 44), to: free), "opened it is too wide")
    }

    /// Not only the sum: the button itself goes there, and comes back when there is no strip.
    func testTheReadAloudButtonGoesIntoTheStrip() async throws {
        let state = VoiceOutputState.shared, was = state.isEnabled
        defer { state.isEnabled = was; PuckStripRoom.shared.set(nil) }
        PuckStripRoom.shared.set(nil)
        state.isEnabled = true
        window.rootViewController = UIHostingController(rootView: SpeechPlayerControl())
        try await Task.sleep(for: .seconds(1))
        let resting = try XCTUnwrap(PuckFront.shared.frames["speech"])
        let free = CGRect(x: window.bounds.maxX - 84, y: 200, width: 84, height: 120)
        PuckStripRoom.shared.set(free)
        try await Task.sleep(for: .seconds(1))
        let moved = try XCTUnwrap(PuckFront.shared.frames["speech"])
        XCTAssertTrue(free.contains(moved), "\(moved) is not in \(free)")
        XCTAssertEqual(moved.midX, free.midX, accuracy: 1)
        PuckStripRoom.shared.set(nil)
        try await Task.sleep(for: .seconds(1))
        XCTAssertEqual(PuckFront.shared.frames["speech"], resting)
    }

    // MARK: Looking

    private let long = Array(repeating: "Look at the mail of the last day and say what matters.", count: 8).joined(separator: " ")

    private func decode<T: Decodable>(_ json: String) throws -> T { try JSONDecoder().decode(T.self, from: Data(json.utf8)) }

    /// As a sheet, as the app shows them; then at both ends of the page.
    private func reach<V: View>(_ name: String, _ make: @autoclosure () throws -> V, file: StaticString = #filePath, line: UInt = #line) async throws {
        let host = UIHostingController(rootView: try make())
        window.rootViewController?.present(host, animated: false)
        try await settle()
        let controls = barControls(in: host.view)
        XCTAssertFalse(controls.isEmpty, "\(name): no buttons in the bar", file: file, line: line)
        for (place, end) in [("top", false), ("end", true)] {
            if let page = Self.pages(in: host.view).max(by: { $0.bounds.height < $1.bounds.height }) {
                let inset = page.adjustedContentInset
                let bottom = max(-inset.top, page.contentSize.height - page.bounds.height + inset.bottom)
                if end { page.setContentOffset(CGPoint(x: 0, y: bottom), animated: false) }
            }
            try await settle()
            let now = barControls(in: host.view)
            XCTAssertEqual(now.count, controls.count, "\(name), \(place): a button of the bar is gone", file: file, line: line)
            // Only a finger's own scrolling takes a bar away, which a test cannot do; what it is told, it can see.
            if #available(iOS 27.0, *) {
                for item in Self.all(host.view).compactMap({ $0 as? UINavigationBar }).compactMap(\.topItem) {
                    XCTAssertNotEqual(item.navigationBarMinimization.minimizationBehavior, .automatic, "\(name), \(place): the bar may scroll away", file: file, line: line)
                }
            }
            for control in now {
                let frame = control.convert(control.bounds, to: window)
                XCTAssertTrue(window.bounds.insetBy(dx: -1, dy: -1).contains(frame), "\(name), \(place): \(frame) is not on the screen \(window.bounds)", file: file, line: line)
                let middle = CGPoint(x: frame.midX, y: frame.midY)
                let hit = window.hitTest(middle, with: nil)
                XCTAssertTrue(hit.map { $0.isDescendant(of: control) || control.isDescendant(of: $0) } ?? false,
                              "\(name), \(place): \(frame) is under \(String(describing: hit))", file: file, line: line)
            }
        }
    }

    private func settle() async throws {
        window.layoutIfNeeded()
        try await Task.sleep(nanoseconds: 400_000_000)
    }

    private static func all(_ view: UIView) -> [UIView] {
        guard !view.isHidden, view.alpha > 0.01 else { return [] }
        return [view] + view.subviews.flatMap(all)
    }

    private static func pages(in view: UIView) -> [UIScrollView] {
        all(view).compactMap { $0 as? UIScrollView }.filter { !($0 is UITextView) && $0.isScrollEnabled }
    }

    /// What can be pressed in the navigation bars.
    private func barControls(in view: UIView) -> [UIControl] {
        let bars = Self.all(view).compactMap { $0 as? UINavigationBar }
        return bars.flatMap { Self.all($0) }.compactMap { $0 as? UIControl }.filter { $0.bounds.width > 20 }
    }

    /// The question whether a step may run shows its answers without scrolling on a short screen.
    func testHalfASheetIsAWholeOneOnAShortScreen() {
        XCTAssertEqual(PuckHalf.height(of: 640), 640)
        XCTAssertEqual(PuckHalf.height(of: 800), 400)
    }

    /// The menu hides the chat's stack from VoiceOver and gives it back: the stack is found in the window
    /// itself, never in a sheet.
    func testTheChatsStackIsFound() {
        let stack = UINavigationController(rootViewController: UIViewController())
        let middle = UIViewController(), root = UIViewController()
        middle.addChild(stack)
        root.addChild(UIViewController())
        root.addChild(middle)
        XCTAssertTrue(PuckHiddenChat.stack(under: root) === stack)
        XCTAssertNil(PuckHiddenChat.stack(under: UIViewController()))
        XCTAssertNil(PuckHiddenChat.stack(under: nil))
    }
}
