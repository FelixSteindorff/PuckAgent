import XCTest
@testable import Minis

final class PuckServerApprovalsTests: XCTestCase {
    private func row(_ json: String) throws -> NanoMuseServerTask {
        try JSONDecoder().decode(NanoMuseServerTask.self, from: Data(json.utf8))
    }

    func testTheMainChatShowsEveryApprovalAndASideChatItsOwn() throws {
        let all = [
            try row(#"{"id":"a","kind":"approval","state":"waiting","chat":"main","scopes":["once"],"covers":"task","timeout":600}"#),
            try row(#"{"id":"b","kind":"approval","state":"waiting","chat":"c1"}"#),
            try row(#"{"id":"q","kind":"question","state":"waiting","chat":"main"}"#),
        ]
        XCTAssertEqual(all[0].covers, "task")
        XCTAssertNil(all[1].covers, "a server before the three levels")
        XCTAssertEqual(PuckServerApprovals.rows(all, in: "main").map(\.id), ["a", "b"])
        XCTAssertEqual(PuckServerApprovals.rows(all, in: "c1").map(\.id), ["b"])
        XCTAssertTrue(PuckServerApprovals.rows(all, in: nil).isEmpty, "no chat is on screen")
    }

    func testTheAnswerIsTheOneOfTheTasksRoom() {
        let once = PuckServerApprovals.change("a", allow: true, reason: nil)
        XCTAssertEqual(once["op"] as? String, "approval_decide")
        XCTAssertEqual(once["approved"] as? Bool, true)
        XCTAssertNil(once["scope"], "yes or no, nothing lasting")
        XCTAssertEqual(PuckServerApprovals.change("a", allow: false, reason: "Not today")["reason"] as? String, "Not today")
    }

    func testWhatIsLeftOfTheWaitingTime() throws {
        let waits = try row(#"{"id":"a","kind":"approval","timeout":600}"#)
        let now = Date()
        XCTAssertEqual(PuckServerApprovals.secondsLeft(waits, asked: now.addingTimeInterval(-60), now: now), 540)
        XCTAssertEqual(PuckServerApprovals.secondsLeft(waits, asked: now.addingTimeInterval(-900), now: now), 0)
        XCTAssertEqual(PuckServerApprovals.secondsLeft(waits, asked: now.addingTimeInterval(5), now: now), 600, "the server's clock is ahead")
    }

    /// The sheet goes without an answer when somebody else gave one.
    @MainActor
    func testTheSheetOfAServerQuestion() async {
        let approvals = NanoMuseRemoteApprovals.shared
        func ask(_ id: String) -> NanoMuseRemoteApprovals.Request {
            .init(id: id, deviceId: "server", deviceName: "Puck", sessionId: "", risk: .other, wireRisk: "sensitive",
                  preview: "Send", reason: "", grantTarget: nil, timeout: 60, fromServer: true)
        }
        let first = Task { await approvals.mirror(ask("server|1")) }
        while approvals.current?.id != "server|1" { await Task.yield() }
        approvals.withdrawHubRequests()
        XCTAssertEqual(approvals.current?.id, "server|1", "it does not hang on the hub's connection")
        approvals.settled("server|1")
        guard case .elsewhere = await first.value else { return XCTFail("answered elsewhere") }
        XCTAssertNil(approvals.current)
    }
}
