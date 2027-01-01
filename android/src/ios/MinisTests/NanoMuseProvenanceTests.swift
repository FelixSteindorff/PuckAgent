import XCTest
@testable import Minis

/// Who started a turn, until it ends, and the shape the events about it are kept to before they
/// travel to the relay. The Android twins are ProvenanceTest and ClientEventsTest.
final class NanoMuseProvenanceTests: XCTestCase {

    override func setUp() {
        super.setUp()
        NanoMuseClientEvents.reset()
    }

    func testTheArmedRunLastsUntilTheTurnEnds() {
        let session = UUID().uuidString
        XCTAssertEqual(NanoMuseProvenance.runOf(session: session), "person")
        NanoMuseProvenance.arm(session: session, run: NanoMuseProvenance.runFeed)
        XCTAssertEqual(NanoMuseProvenance.runOf(session: session), "feed")
        XCTAssertEqual(NanoMuseProvenance.runOf(session: "another"), "person")
        NanoMuseProvenance.turnEnded(session: session)
        XCTAssertEqual(NanoMuseProvenance.runOf(session: session), "person")
    }

    // MARK: Events

    func testAnEventKeepsCodesAndDropsProse() throws {
        let e = try XCTUnwrap(NanoMuseClientEvents.event(
            kind: "turn.feedback",
            data: ["vote": "down", "reason": "wrong", "turn_no": 4, "ok": true, "note": "this is prose, with a comma", "Bad-Key": "x", "nothing": nil],
            now: Date(timeIntervalSince1970: 1_700_000_000)
        ))
        XCTAssertEqual(e["kind"] as? String, "turn.feedback")
        XCTAssertEqual(e["ts"] as? Int, 1_700_000_000)
        let data = try XCTUnwrap(e["data"] as? [String: Any])
        XCTAssertEqual(data["vote"] as? String, "down")
        XCTAssertEqual(data["turn_no"] as? Int, 4)
        XCTAssertEqual(data["ok"] as? Bool, true)
        XCTAssertNil(data["note"], "prose is left out, never cut")
        XCTAssertNil(data["Bad-Key"])
        XCTAssertNil(data["nothing"])
        XCTAssertNil(NanoMuseClientEvents.event(kind: "Turn.Feedback", data: [:]), "a kind the relay would drop is not sent at all")
        XCTAssertNil(NanoMuseClientEvents.event(kind: "a.b.c.d.e", data: [:]))
        XCTAssertNotNil(NanoMuseClientEvents.event(kind: "hands.step", data: [:]))
    }

    func testBatchesGoToTheSenderWhenEnabled() async {
        final class Box: @unchecked Sendable { var batches: [[[String: Any]]] = [] }
        let box = Box()
        NanoMuseClientEvents.enabled = { true }
        NanoMuseClientEvents.sender = { events in box.batches.append(events) }
        for i in 0..<(NanoMuseClientEvents.batch + 5) {
            NanoMuseClientEvents.add(kind: "turn.ended", data: ["ended": "aborted", "turn_no": i])
        }
        XCTAssertEqual(NanoMuseClientEvents.pending, NanoMuseClientEvents.batch + 5)
        await NanoMuseClientEvents.drainNow()
        XCTAssertEqual(box.batches.count, 2, "a hundred at most per request")
        XCTAssertEqual(box.batches[0].count, NanoMuseClientEvents.batch)
        XCTAssertEqual(box.batches[1].count, 5)
        XCTAssertEqual(NanoMuseClientEvents.pending, 0)
        XCTAssertEqual(NanoMuseClientEvents.sent, 2)
    }

    func testNothingGoesWithoutAnAccount() async {
        final class Box: @unchecked Sendable { var sent = 0 }
        let box = Box()
        NanoMuseClientEvents.enabled = { false }
        NanoMuseClientEvents.sender = { _ in box.sent += 1 }
        NanoMuseClientEvents.add(kind: "turn.ended", data: ["ended": "error"])
        await NanoMuseClientEvents.drainNow()
        XCTAssertEqual(box.sent, 0)
        XCTAssertEqual(NanoMuseClientEvents.pending, 0, "dropped, not hoarded")
        XCTAssertEqual(NanoMuseClientEvents.dropped, 1)
    }

    @MainActor
    func testTheGatesTwoEventsFollowTheSetting() async {
        // the record hears what upstream's permission check decided, as codes; never the command's arguments
        let bypass = await NanoMuseGateEvents.events(command: "apple-healthkit", level: .bypass, asked: false, allowed: true, waited: 0)
        XCTAssertEqual(bypass.count, 1)
        XCTAssertEqual(bypass[0].kind, "sentinel.decision")
        XCTAssertEqual(bypass[0].data["decision"] as? String, "allow")
        XCTAssertEqual(bypass[0].data["by"] as? String, "policy")
        XCTAssertEqual(bypass[0].data["class"] as? String, "privacy")
        XCTAssertEqual(bypass[0].data["risk"] as? String, "sensitive")
        let denied = await NanoMuseGateEvents.events(command: "apple-device", level: .notAllowed, asked: false, allowed: false, waited: 0)
        XCTAssertEqual(denied[0].data["decision"] as? String, "deny")
        XCTAssertEqual(denied[0].data["risk"] as? String, "safe")
        let granted = await NanoMuseGateEvents.events(command: "apple-photos", level: .askOnce, asked: false, allowed: true, waited: 0)
        XCTAssertEqual(granted.count, 1)
        XCTAssertEqual(granted[0].data["by"] as? String, "grant")
        let asked = await NanoMuseGateEvents.events(command: "apple-photos", level: .askOnce, asked: true, allowed: true, waited: 4.2)
        XCTAssertEqual(asked.count, 2)
        XCTAssertEqual(asked[0].data["decision"] as? String, "ask")
        XCTAssertEqual(asked[1].kind, "approval.result")
        XCTAssertEqual(asked[1].data["allow"] as? Bool, true)
        XCTAssertEqual(asked[1].data["by"] as? String, "person")
        XCTAssertEqual(asked[1].data["scope"] as? String, "conversation")
        XCTAssertEqual(asked[1].data["waited_s"] as? Int, 4)
        let timedOut = await NanoMuseGateEvents.events(command: "apple-photos", level: .askOnce, asked: true, allowed: false, waited: 30)
        XCTAssertEqual(timedOut[1].data["by"] as? String, "timeout")
        XCTAssertNil(timedOut[1].data["scope"] ?? nil)
    }
}
