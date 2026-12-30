import XCTest
@testable import Minis

/// The steps a reply offers to VoiceOver are its own, in its order, with how they went.
@MainActor
final class PuckStepsTests: XCTestCase {
    private func text(_ words: String) -> AssistantBlock { AssistantBlock(kind: .text, content: words) }
    private func step(_ name: String, _ status: ToolBlockStatus = .success) -> AssistantBlock {
        let block = AssistantBlock(kind: .shellTool(command: name), content: "", toolStatus: status, toolUseId: name)
        return block
    }

    func testAReplyHasItsOwnSteps() {
        let first = text("Done."), routine = text("Good morning.")
        let blocks = [text("I look."), step("a"), text("And now?"), step("b", .failed(message: "no")), first, routine]
        let message = ChatMessage(role: .assistant, content: "", blocks: blocks)
        XCTAssertEqual(PuckSteps.of(message, around: first).map(\.toolUseId), ["a", "b"])
        XCTAssertEqual(PuckSteps.of(message, around: blocks[0]).map(\.toolUseId), ["a", "b"])
        XCTAssertEqual(PuckSteps.of(message, around: blocks[1]).map(\.toolUseId), ["a", "b"])
        XCTAssertTrue(PuckSteps.of(message, around: routine).isEmpty, "a routine's words are not the answer before them")
        XCTAssertNil(PuckSteps.action(for: message, around: routine) { [] })
        XCTAssertTrue(PuckSteps.action(for: message, around: first) { [] }?.title.contains("2") ?? false)
        XCTAssertFalse(PuckSteps.failures(in: message, endingWith: first).isEmpty)
        XCTAssertTrue(PuckSteps.failures(in: message, endingWith: blocks[0]).isEmpty, "said once, at the end")
        XCTAssertTrue(PuckSteps.failures(in: message, endingWith: routine).isEmpty)
    }

    func testARunningReplyHasThemToo() {
        let message = ChatMessage(role: .assistant, content: "", blocks: [text(" "), step("a"), step("b", .running)])
        XCTAssertEqual(PuckSteps.of(message).count, 2)
        message.blocks.append(step("c", .running))
        XCTAssertEqual(PuckSteps.of(message, around: message.blocks[1]).count, 3)
        XCTAssertNil(PuckSteps.action(for: ChatMessage(role: .assistant, content: "", blocks: [text("Hi")])) { [] })
    }

    func testAStepSaysItsNameAndHowItWent() {
        let block = step("ls\n-l", .failed(message: "x"))
        XCTAssertEqual(PuckSteps.name(block), "ls -l")
        block.toolSummary = "List the files"
        XCTAssertEqual(PuckSteps.name(block), "List the files")
        XCTAssertEqual(PuckSteps.order(block), "ls\n-l")
        XCTAssertEqual(PuckSteps.facts(block), PuckSteps.state(.failed(message: "")))
        block.toolDuration = 3
        XCTAssertTrue(PuckSteps.facts(block).contains("3"))
    }

    func testHowLongInWords() {
        let german = Locale(identifier: "de_DE")
        XCTAssertEqual(PuckSteps.duration(3.2, locale: german), "3 Sekunden")
        XCTAssertTrue(PuckSteps.duration(125, locale: german).hasPrefix("2 Minuten"))
        XCTAssertTrue(PuckSteps.duration(3720, locale: german).hasPrefix("1 Stunde"))
        XCTAssertEqual(PuckSteps.duration(nil), "")
        XCTAssertFalse(PuckSteps.duration(0.2).isEmpty)
    }

    func testALongResultComesInPieces() {
        XCTAssertEqual(PuckSteps.pieces((1...45).map(String.init).joined(separator: "\n")).count, 3)
        XCTAssertTrue(PuckSteps.pieces("  \n ").isEmpty)
    }
}
