import XCTest
@testable import Minis

/// The thumbs on replies: kept by the reply's id, told to the relay once, and actions of the
/// reply with VoiceOver. And the phone's id, which outlives the app.
@MainActor
final class PuckVotesTests: XCTestCase {
    private let now = Date(timeIntervalSince1970: 1_800_000_000)

    func testAThumbWaitsForTheRelay() throws {
        var votes = NanoMuseReplyVotes()
        votes.set("a", .init(vote: "down", reason: "slow"), now: now)
        votes.set("b", .init(vote: "up"), now: now)
        // What the relay still says does not undo what was set here.
        votes.apply([["mid": "A", "vote": "up", "reason": ""], ["mid": "C", "vote": "up"], ["mid": "d", "vote": ""]])
        XCTAssertEqual(votes.known["a"], .init(vote: "down", reason: "slow"))
        XCTAssertEqual(votes.known["c"]?.vote, "up")
        XCTAssertNil(votes.known["d"])
        // Over a restart.
        votes = try JSONDecoder().decode(NanoMuseReplyVotes.self, from: JSONEncoder().encode(votes))
        let sent = votes.next
        XCTAssertEqual(sent.count, 2)
        votes.set("a", nil, now: now.addingTimeInterval(5))
        votes.sent(sent, now: now)
        XCTAssertEqual(votes.waiting.keys.sorted(), ["a"], "voted on again meanwhile: the newer one still has to go")
        XCTAssertEqual(votes.waiting["a"]?.vote, "")
        XCTAssertNil(votes.known["a"])
        votes.sent(votes.next, now: now)
        votes.apply([["mid": "c", "vote": ""]])
        XCTAssertNil(votes.known["c"], "taken back on another device")
    }

    func testAReplyTheRelayDoesNotKnowIsWaitedForAnHour() {
        var votes = NanoMuseReplyVotes()
        votes.set("a", .init(vote: "up"), now: now)
        votes.sent(votes.next, unknown: ["a"], now: now.addingTimeInterval(60))
        XCTAssertEqual(votes.waiting.count, 1)
        votes.sent(votes.next, unknown: ["a"], now: now.addingTimeInterval(3700))
        XCTAssertTrue(votes.waiting.isEmpty)
        XCTAssertEqual(votes.known["a"]?.vote, "up", "it stays on this phone")
    }

    func testTheRotorRatesEveryReply() {
        let feedback = NanoMuseFeedback.shared, mid = NanoMuseFeedback.bubble + "test"
        defer { feedback.reset() }
        func titles() -> [String] { NanoMuseReplyRating.actions(for: mid, session: "s").map(\.title) }
        XCTAssertEqual(titles().count, 2)
        XCTAssertEqual(NanoMuseReplyRating.value(feedback.votes[mid]), "")
        NanoMuseReplyRating.actions(for: mid, session: "s")[1].run()
        XCTAssertEqual(feedback.votes[mid]?.vote, "down")
        XCTAssertEqual(titles().count, 2 + NanoMuseFeedback.downReasons.count, "a reason can be given, and need not be")
        let rated = NanoMuseReplyRating.value(feedback.votes[mid])
        NanoMuseReplyRating.actions(for: mid, session: "s")[2].run()
        XCTAssertEqual(feedback.votes[mid], .init(vote: "down", reason: "wrong"), "the reason does not take the thumb back")
        XCTAssertTrue(NanoMuseReplyRating.value(feedback.votes[mid]).hasPrefix(rated + ", "))
        XCTAssertEqual(titles().count, 2)
        NanoMuseReplyRating.actions(for: mid, session: "s")[1].run()
        XCTAssertNil(feedback.votes[mid], "the same again takes it back")
        NanoMuseReplyRating.actions(for: mid, session: "s")[0].run()
        XCTAssertEqual(feedback.votes[mid]?.vote, "up")
    }

    func testAnAnswerHasTheIdOfItsRowAndWhatWasSaidOnTheWayHasNone() {
        func row(_ id: String, _ parts: [ContentPart]) -> RawMessage {
            RawMessage(id: id, sessionId: "s", role: .assistant, parts: parts, createdAt: now)
        }
        func bubble(_ row: RawMessage) -> ChatMessage {
            let message = ChatMessage(role: .assistant, content: "", blocks: [AssistantBlock(kind: .text, content: "Hi")])
            message.nmAnswer(of: row)
            return message
        }
        XCTAssertEqual(bubble(row("ABC", [.text("Hi")])).blocks[0].nmMid, "abc")
        XCTAssertNil(bubble(row("ABC", [.text("I look."), .toolUse(ToolUse(toolUseId: "t", name: "x", input: "{}", description: nil, thoughtSignature: nil))])).blocks[0].nmMid)
    }

    func testAReplyWithoutWordsHasOneStop() {
        func step(_ name: String) -> AssistantBlock { AssistantBlock(kind: .shellTool(command: name), content: "", toolStatus: .cancelled, toolUseId: name) }
        func text(_ words: String) -> AssistantBlock { AssistantBlock(kind: .text, content: words) }
        let blocks = [text(" "), step("a"), step("b")]
        let message = ChatMessage(role: .assistant, content: "", blocks: blocks)
        XCTAssertEqual(blocks.filter { PuckSteps.standsIn($0, in: message, active: false) }.map(\.toolUseId), ["b"])
        XCTAssertFalse(blocks.contains { PuckSteps.standsIn($0, in: message, active: true) }, "while it works, the line that says so is enough")
        // Kept in the chat for it even where the steps are switched off.
        let kept = NanoMuseSteps.visibleBlocks(blocks, active: false, showSteps: false) { PuckSteps.standsIn($0, in: message, active: false) }
        XCTAssertEqual(kept.map(\.toolUseId), ["b"])
        XCTAssertTrue(NanoMuseSteps.visibleBlocks(blocks, active: false, showSteps: false).isEmpty)
        message.blocks.append(text("Done."))
        XCTAssertFalse(blocks.contains { PuckSteps.standsIn($0, in: message, active: false) }, "the words have the steps")
        let failed = ChatMessage(role: .assistant, content: "", blocks: blocks)
        failed.error = "No network"
        XCTAssertFalse(blocks.contains { PuckSteps.standsIn($0, in: failed, active: false) }, "the error has them")
    }

    func testAMessageSaysWhereItCameFrom() {
        XCTAssertEqual(NanoMuseSpeaker.from(nil, "You"), "You")
        XCTAssertEqual(NanoMuseSpeaker.from("", "You"), "You")
        let said = NanoMuseSpeaker.from("Pixel 8", "You")
        XCTAssertTrue(said.hasPrefix("You, ") && said.hasSuffix("Pixel 8"))
        let server = NanoMuseSpeaker.from(NanoMuseSpeaker.agent, "You")
        XCTAssertTrue(server.hasPrefix("You") && !server.contains(NanoMuseSpeaker.agent), "never as if it were the agent's words")
    }

    func testThePhoneKeepsItsIdOverANewInstallation() {
        func choose(_ found: NanoMuseInstallation.Found, _ copy: String?, _ kept: Bool) -> [String] {
            let (id, write) = NanoMuseInstallation.choose(keychain: found, copy: copy, kept: kept) { "new" }
            return [id, write ? "write" : ""]
        }
        XCTAssertEqual(choose(.id("phone-1"), nil, false), ["phone-1", ""], "installed again")
        XCTAssertEqual(choose(.none, "phone-1", false), ["phone-1", "write"], "an update from before the Keychain")
        XCTAssertEqual(choose(.none, "phone-1", true), ["new", "write"], "a backup on another phone: another device")
        XCTAssertEqual(choose(.none, nil, false), ["new", "write"])
        XCTAssertEqual(choose(.locked, "phone-1", true), ["phone-1", ""], "not unlocked yet: nothing is decided")
        XCTAssertEqual(NanoMuseHub.shared.deviceId, NanoMuseHub.shared.deviceId)
        XCTAssertTrue(NanoMuseHub.shared.deviceId.hasPrefix("phone-"))
    }
}
