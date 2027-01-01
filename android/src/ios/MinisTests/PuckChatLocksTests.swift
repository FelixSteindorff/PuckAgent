import XCTest
@testable import Minis

/// What the server hears about the chats that are locked on this iPhone.
@MainActor
final class PuckChatLocksTests: XCTestCase {
    func testOnlyIdsAndTheBeginningOfTheKeyAreSent() throws {
        let body = PuckChatLocks.body(chats: ["c1", "c2"], phone: "d1", key: "nm_abcdefghijklmnop")
        XCTAssertEqual(Set(body.keys), ["op", "phone", "sign_in", "chats"])
        XCTAssertEqual(body["op"] as? String, "locks")
        XCTAssertEqual(body["sign_in"] as? String, "nm_abcdefg")
        XCTAssertEqual(body["chats"] as? [String], ["c1", "c2"])
    }

    func testAServerThatIsAwayIsAskedAgainAndAnOldOneIsNot() {
        func error(_ status: Int) -> NanoMuseCloudError { NanoMuseCloudError(code: "x", message: "", status: status) }
        for status in [0, 408, 429, 502] { XCTAssertTrue(PuckChatLocks.worthAnotherTry(error(status)), "\(status)") }
        for status in [400, 401, 404] { XCTAssertFalse(PuckChatLocks.worthAnotherTry(error(status)), "\(status)") }
        XCTAssertTrue(PuckChatLocks.worthAnotherTry(URLError(.notConnectedToInternet)))
    }

    func testALockAndItsRemovalBothReachTheServerAlsoWhenItWasAway() async {
        let locks = PuckChatLocks()
        var chats = ["c1"], sent: [[String]] = [], away = 2
        locks.pauses = [0.01, 0.01, 0.01]
        locks.state = { ("nm_abcdefghij", chats) }
        locks.send = { body in
            if away > 0 { away -= 1; throw URLError(.notConnectedToInternet) }
            sent.append(body["chats"] as? [String] ?? ["?"])
        }
        func settled(_ count: Int) async {
            for _ in 0..<200 where sent.count < count { try? await Task.sleep(nanoseconds: 10_000_000) }
        }
        locks.tell()
        await settled(1)
        XCTAssertEqual(sent, [["c1"]])
        locks.tell() // nothing new
        chats = []
        away = 1
        locks.tell()
        await settled(2)
        XCTAssertEqual(sent, [["c1"], []], "the removal")
        locks.tell(again: true)
        await settled(3)
        XCTAssertEqual(sent.count, 3, "the app came to the front: said again")
        locks.state = { nil }
        locks.tell(again: true)
        try? await Task.sleep(nanoseconds: 50_000_000)
        XCTAssertEqual(sent.count, 3, "signed out, or the chats are not read yet")
    }
}
