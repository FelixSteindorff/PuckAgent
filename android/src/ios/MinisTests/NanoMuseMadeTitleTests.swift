import XCTest
@testable import Minis

/// A title the server made (`title_auto`, relay 0.40) and a name given on this phone.
final class NanoMuseMadeTitleTests: XCTestCase {
    func testANameGivenHereIsKeptUntilItIsUp() {
        var entry = NanoMuseSyncEntry(cid: "c", kind: "side", pushedTitle: "")
        XCTAssertFalse(entry.renamedHere(""), "nobody has named it")
        XCTAssertTrue(entry.renamedHere("Rome"))
        XCTAssertEqual(entry.titleToSend("Rome"), "Rome")
        entry.pushedTitle = "Rome"
        XCTAssertFalse(entry.renamedHere("Rome"), "the relay knows it: what comes from there counts")
        entry.pushedTitle = nil
        XCTAssertFalse(entry.renamedHere(""))
        XCTAssertTrue(entry.renamedHere("Rome"))
    }
}
