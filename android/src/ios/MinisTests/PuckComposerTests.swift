import SwiftUI
import XCTest
@testable import Minis

/// The message field and what stands around it, as VoiceOver finds it.
@MainActor
final class PuckComposerTests: XCTestCase {
    private var window: UIWindow!
    private var removed: [UUID] = []

    override func setUp() async throws { XCTAssertTrue(AccessibilityOn.ready) }

    override func tearDown() async throws {
        window?.isHidden = true
        window = nil
        NanoMuseVoiceOver.shared.running = UIAccessibility.isVoiceOverRunning
    }

    private func leaves(_ object: NSObject, _ depth: Int = 0) -> [NSObject] {
        if depth > 80 || object.accessibilityElementsHidden { return [] }
        if object.isAccessibilityElement { return [object] }
        var children = object.accessibilityElements?.compactMap { $0 as? NSObject } ?? []
        let count = object.accessibilityElementCount()
        if children.isEmpty, count != NSNotFound, count > 0 { children = (0..<count).compactMap { object.accessibilityElement(at: $0) as? NSObject } }
        if children.isEmpty { children = (object as? UIView)?.subviews ?? [] }
        return children.flatMap { leaves($0, depth + 1) }
    }

    private func show<V: View>(_ view: V) async throws -> [NSObject] {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: view)
        window.isHidden = false
        for _ in 0..<5 {
            try await Task.sleep(nanoseconds: 60_000_000)
            window.layoutIfNeeded()
        }
        return leaves(try XCTUnwrap(window.rootViewController?.view))
    }

    private func attachment(_ name: String, _ kind: InputAttachment.Kind = .image, _ state: InputAttachment.LoadState = .ready) -> InputAttachment {
        InputAttachment(fileName: name, cacheURL: URL(fileURLWithPath: "/tmp/" + name), kind: kind, loadState: state)
    }

    func testTheFieldThenWhatIsAttachedThenTheButtons() async throws {
        let all = [attachment("roof.jpg"), attachment("bill.pdf", .document), attachment("sea.jpg", .image, .loading), attachment("sky.jpg", .image, .failed)]
        let found = try await show(VStack {
            // as the chat stacks them: what is attached is drawn over the field
            InputAttachmentGridView(attachments: all, onRemove: { [weak self] in self?.removed.append($0.id) })
                .modifier(PuckReadingGroup(priority: PuckReading.attached))
            NanoMuseComposerPill(isProcessing: false, canSend: true, canEnqueue: false, onCamera: {}, onPhotos: {}, onFile: {}, onPasteImage: { _ in },
                                 onCommands: {}, onMic: {}, onSend: {}, onEnqueue: {}, onStop: {}, showMicButton: true) { Button("The field") {} }
        }.modifier(PuckReadingGroup()))
        let send = Bundle.main.localizedString(forKey: "Send", value: nil, table: nil)
        let names = found.map { $0.accessibilityLabel ?? "" }
        XCTAssertEqual(names.first, "The field", "\(names)")
        XCTAssertEqual(Array(names.dropFirst().prefix(4)), all.map(PuckChip.name), "\(names)")
        XCTAssertEqual(names.count, 8, "\(names)")
        XCTAssertEqual(names.last, send)
        let chips = Array(found.dropFirst().prefix(4))
        XCTAssertEqual(chips.map { $0.accessibilityValue ?? "" }, ["", "", AppLocalized("Loading…"), AppLocalized("Failed")])
        XCTAssertEqual(chips.map { $0.accessibilityCustomActions?.map(\.name) ?? [] }, [[AppLocalized("Remove")], [AppLocalized("Remove")], [], [AppLocalized("Remove")]])
        XCTAssertTrue(chips[0].accessibilityTraits.contains(.button))
        XCTAssertFalse(chips[2].accessibilityTraits.contains(.button))
        let remove = try XCTUnwrap(chips[3].accessibilityCustomActions?.first)
        _ = remove.actionHandler?(remove)
        XCTAssertEqual(removed, [all[3].id])
    }

    func testTheOrderOfTheWholeScreen() {
        let order = [PuckReading.call, PuckReading.menu, PuckReading.menuButton, PuckReading.moreButton, PuckReading.header, PuckReading.content,
                     PuckReading.composer, PuckReading.tabs, PuckReading.floating]
        XCTAssertEqual(order, order.sorted(by: >))
        XCTAssertEqual(Set(order).count, order.count)
        XCTAssertGreaterThan(PuckReading.field, PuckReading.attached)
        XCTAssertGreaterThan(PuckReading.attached, 0)
    }

    func testTheKeyboardStaysAwayAfterAReplyWithVoiceOver() {
        NanoMuseVoiceOver.shared.running = true
        XCTAssertFalse(PuckKeyboard.comesAfterReply(wanted: true))
        NanoMuseVoiceOver.shared.running = false
        XCTAssertTrue(PuckKeyboard.comesAfterReply(wanted: true))
        XCTAssertFalse(PuckKeyboard.comesAfterReply(wanted: false))
    }
}
