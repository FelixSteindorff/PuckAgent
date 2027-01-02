import SwiftUI
import XCTest
@testable import Minis

/// A question with answers to tap: when its buttons are there, where they stand and what a tap sends.
@MainActor
final class PuckQuestionTests: XCTestCase {
    private var window: UIWindow!

    override func setUp() async throws { XCTAssertTrue(AccessibilityOn.ready) }

    override func tearDown() async throws {
        window?.isHidden = true
        window = nil
        PuckQuestions.shared.show([:])
    }

    private let written = "Where to?\n\n1. Kyoto\n2. Osaka"

    private func asked(_ mid: String = "q1", at: Double = 100, options: [String] = ["Kyoto", "Osaka"]) throws -> PuckAsked {
        try XCTUnwrap(PuckAsked(["text": "Where to?", "options": options], mid: mid, at: at))
    }

    private func block(_ mid: String?) -> AssistantBlock {
        let block = AssistantBlock(kind: .text, content: written)
        block.nmMid = mid
        return block
    }

    func testWhatTheServerSays() throws {
        XCTAssertEqual(try asked("Q1").mid, "q1")
        XCTAssertNil(PuckAsked(nil, mid: "q", at: 1), "an older server or relay says nothing of it")
        XCTAssertNil(PuckAsked(["options": ["a", "b"]], mid: "q", at: 1))
        XCTAssertEqual(PuckAsked(["text": "When?"], mid: "q", at: 1)?.options, [])
    }

    func testOneIsOpenAndOnceClosedItStaysClosed() throws {
        var book = PuckAskedBook()
        book.ask(try asked(), in: "s")
        XCTAssertFalse(book.said(in: "s", at: 99), "written before the question")
        XCTAssertEqual(book.open["s"]?.mid, "q1")
        XCTAssertTrue(book.said(in: "s", at: 100))
        XCTAssertNil(book.open["s"])
        book.ask(try asked(), in: "s")
        XCTAssertNil(book.open["s"], "the same message came again")

        book.ask(try asked("q2", at: 200), in: "s")
        book.ask(try asked("q3", at: 300, options: []), in: "s")
        XCTAssertEqual(book.open["s"]?.mid, "q3")
        book.ask(try asked("q2", at: 200), in: "s")
        book.ask(try asked("q0", at: 50), in: "s")
        XCTAssertEqual(book.open["s"]?.mid, "q3", "an older one does not take its place")
        book.gone("q3")
        XCTAssertTrue(book.open.isEmpty)

        let read = try JSONDecoder().decode(PuckAskedBook.self, from: JSONEncoder().encode(book))
        XCTAssertEqual(read, book)
    }

    func testTheListMakesRoomForButtonsAndComesBack() throws {
        let message = ChatMessage(role: .assistant, content: "", blocks: [block("q1"), block("other"), block(nil)])
        PuckQuestions.shared.show(["s": try asked()])
        PuckQuestions.shared.dress(message)
        let first = message.blocks[0]
        XCTAssertEqual(PuckWords.markdown([first]), "Where to?", "VoiceOver reads the question and then comes to the buttons")
        XCTAssertEqual(PuckWords.facts(first).card, AppLocalized("Answers to tap"))
        XCTAssertEqual(message.blocks[1].content, written)
        XCTAssertEqual(message.blocks[2].content, written)
        XCTAssertNil(PuckQuestions.shared.words(first), "nothing to change")
        PuckQuestions.shared.show([:])
        PuckQuestions.shared.dress(message)
        XCTAssertEqual(first.content, written)
        XCTAssertNil(PuckWords.facts(first).card)
    }

    func testAQuestionWithoutAnswersStaysAsItIs() throws {
        PuckQuestions.shared.show(["s": try asked(options: [])])
        XCTAssertNil(PuckQuestions.shared.words(block("q1")))
    }

    func testEveryAnswerIsAButtonOfItsOwnAfterTheQuestion() throws {
        let question = block("q1"), later = block("r1")
        later.content = "Good morning."
        let message = ChatMessage(role: .assistant, content: "", blocks: [question, later])
        PuckQuestions.shared.show(["s": try asked()])
        PuckQuestions.shared.dress(message)
        let items = message.blocks.map { MessageListItem.assistantBlock(message.id, $0.id) }
        let rows = PuckRow.rows(items, message: { _ in message }, active: { _ in false }, resumes: { _ in false })
        guard rows.count == 3, case .reply(_, let blocks, _) = rows[0], case .view(let item, _) = rows[1], case .reply = rows[2] else { return XCTFail("\(rows)") }
        XCTAssertEqual(blocks.map(\.id), [question.id])
        XCTAssertEqual(item, items[0])

        window = UIWindow(frame: CGRect(x: 0, y: 0, width: 390, height: 600))
        window.rootViewController = UIHostingController(rootView: NanoMuseFenceBlockView(content: question.content))
        window.isHidden = false
        window.layoutIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.5))
        let buttons = leaves(window).filter { $0.accessibilityTraits.contains(.button) }
        XCTAssertEqual(buttons.map(\.accessibilityLabel), ["Kyoto", "Osaka"])
        for button in buttons { XCTAssertGreaterThanOrEqual(button.accessibilityFrame.height, 40) }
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

    func testTheTappedAnswerSurvivesARestart() throws {
        var outbox = NanoMuseServerOutbox()
        outbox.put(.init(mid: "m", account: "a", session: "s", text: "Osaka", language: "de", createdAt: Date(), choice: .init(id: "q1", n: 1)))
        let read = try JSONDecoder().decode(NanoMuseServerOutbox.self, from: JSONEncoder().encode(outbox))
        XCTAssertEqual(read.message("m")?.choice, .init(id: "q1", n: 1))
        // one written by the build before
        let old = #"{"messages":[{"mid":"m","account":"a","session":"s","text":"x","files":[],"language":"de","createdAt":0,"stage":"waiting","attempt":0,"stop":false}],"attempts":{}}"#
        XCTAssertNil(try JSONDecoder().decode(NanoMuseServerOutbox.self, from: Data(old.utf8)).message("m")?.choice)
    }

    func testTheTasksPageKnowsTheQuestionsMessage() throws {
        let task = try JSONDecoder().decode(NanoMuseServerTask.self, from: Data(#"{"id":"e1","kind":"question","state":"waiting","chat":"c","mid":"q1"}"#.utf8))
        XCTAssertEqual(task.mid, "q1")
        XCTAssertEqual(task.acts, [.answer])
        let waits = try JSONDecoder().decode(NanoMuseServerTask.self, from: Data(#"{"id":"queued:1","kind":"step","state":"queued","asks":true}"#.utf8))
        XCTAssertTrue(NanoMuseNowView.facts(waits).contains(AppLocalized("Has a question, after the one that is open")))
    }
}
