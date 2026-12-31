import XCTest
@testable import Minis

@MainActor
final class NanoMuseFeedWishesTests: XCTestCase {
    private var sent: [[String: Any]] = []
    private var works = true

    private func made() -> NanoMuseFeedWishes {
        NanoMuseFeedWishes(send: { [self] in sent.append($0); return works }, speak: { _ in })
    }

    func testASaveSaysWhatWasSeen() async {
        let wishes = made()
        await wishes.save()
        XCTAssertTrue(sent.isEmpty, "nothing before the server's text is there")
        wishes.take("Space")
        XCTAssertEqual(wishes.text, "Space")
        XCTAssertFalse(wishes.changed)
        wishes.text = "Space and trains\n"
        await wishes.save()
        XCTAssertEqual(sent.last as? [String: String], ["op": "feed_wishes", "text": "Space and trains", "before": "Space"])
        XCTAssertFalse(wishes.changed)
    }

    func testNothingWrittenIsLost() async {
        let wishes = made()
        wishes.take("Space")
        wishes.text = "Trains"
        works = false
        await wishes.save()
        XCTAssertEqual(wishes.text, "Trains")
        XCTAssertTrue(wishes.changed)
        XCTAssertFalse(wishes.said.isEmpty)
        wishes.take("Ships") // written on another device meanwhile
        XCTAssertEqual(wishes.text, "Trains")
        works = true
        await wishes.save()
        XCTAssertEqual(sent.last?["before"] as? String, "Ships")
        wishes.take("Planes")
        XCTAssertEqual(wishes.text, "Planes", "nobody is writing: the server's text shows")
        wishes.text = String(repeating: "x", count: 2001)
        let count = sent.count
        await wishes.save()
        XCTAssertEqual(sent.count, count)
    }
}
