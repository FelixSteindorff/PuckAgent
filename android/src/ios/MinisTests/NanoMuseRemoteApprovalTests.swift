import XCTest
@testable import Minis

final class NanoMuseRemoteApprovalTests: XCTestCase {
    func testCompleteTargetUsesTheWholeResourceAndAction() throws {
        let prefix = String(repeating: "x", count: 60)
        let one = try XCTUnwrap(target(resource: prefix + "one", digest: "a"))
        let two = try XCTUnwrap(target(resource: prefix + "two", digest: "b"))

        XCTAssertNotEqual(one.identity, two.identity)
        XCTAssertTrue(one.identity.contains(prefix + "one"))
    }

    func testMalformedStepsHaveNoName() {
        let legacy = NanoMuseRemoteQuestion(body: [
            "approval_id": "legacy",
            "preview": String(repeating: "same", count: 30),
            "grant_key": "old:string:key",
        ])
        XCTAssertNil(legacy?.grantTarget)
        XCTAssertNil(target(resource: "resource", digest: "not-hex"))
        XCTAssertNil(NanoMuseApprovalGrantTarget(wire: [
            "version": 1, "tool": "shell", "resource": "x",
            "action": "sha256:" + String(repeating: "١", count: 64),
        ]))
    }

    /// A side that does not say what a yes covers means the one step.
    func testTheCardSaysWhatAYesCovers() {
        func covers(_ body: [String: Any]) -> String? {
            NanoMuseRemoteQuestion(body: body.merging(["approval_id": "a"]) { one, _ in one })?.covers
        }
        XCTAssertEqual(covers(["covers": "task"]), "task")
        XCTAssertNil(covers([:]))
        XCTAssertNotEqual(PuckAskLevel.words(covers: "task"), PuckAskLevel.words(covers: "once"))
        XCTAssertEqual(PuckAskLevel.words(covers: nil), PuckAskLevel.words(covers: "once"))
        XCTAssertEqual(PuckAskLevel.words(covers: "always"), PuckAskLevel.words(covers: "once"))
    }

    /// An hour is told in minutes, a short wait in seconds.
    func testTheCardTellsTheWaitInWords() {
        XCTAssertTrue(NanoMuseRemoteApprovalSheet.silence(after: 45).contains("45"))
        XCTAssertTrue(NanoMuseRemoteApprovalSheet.silence(after: 3598).contains("60"))
    }

    /// The same step asks again: no answer is kept on this phone, whatever the older versions stored.
    @MainActor
    func testAYesIsNotRemembered() async {
        let approvals = NanoMuseRemoteApprovals.shared
        XCTAssertNil(UserDefaults.standard.data(forKey: "nanomuse.remote_approvals.always"))
        let step = NanoMuseRemoteApprovals.Request(
            id: "again", deviceId: "d", deviceName: "D", sessionId: "", risk: .other, wireRisk: "other",
            preview: "Tap", reason: "", grantTarget: nil, timeout: 60
        )
        for _ in 0 ..< 2 {
            let asked = Task { await approvals.mirror(step) }
            while approvals.current == nil { await Task.yield() }
            approvals.answer(step.id, .once)
            guard case .once = await asked.value else { return XCTFail("not the answer that was given") }
        }
    }

    private func target(resource: String, digest: String) -> NanoMuseApprovalGrantTarget? {
        NanoMuseApprovalGrantTarget(wire: [
            "version": 1,
            "tool": "shell",
            "resource": resource,
            "action": digest == "not-hex"
                ? "sha256:\(String(repeating: digest, count: 8))"
                : "sha256:\(String(repeating: digest, count: 64))",
        ])
    }
}
