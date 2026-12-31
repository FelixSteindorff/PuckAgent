import XCTest
@testable import Minis

final class NanoMuseSharedPlanTests: XCTestCase {
    func testCadenceReadsAndWritesTheServersWords() {
        for spec in ["", "daily 08:05", "weekdays 07:30", "weekly thu 09:00", "monthly 15 18:00"] {
            XCTAssertEqual(NanoMuseCadence(spec: spec).spec, spec)
        }
        XCTAssertEqual(NanoMuseCadence(spec: "weekly").spec, "weekly mon 09:00")
        XCTAssertEqual(NanoMuseCadence(spec: "now and then").spec, "")
    }

    func testAMessageIsReadInParts() {
        let text = "# Plan\nFirst **line**\nsecond line\n\n- one\n2) two\n\n| A | B |\n|---|---|\n| 1 | 2 |\n---\n> said\n\n```swift\nlet a = 1\n\nlet b = 2\n```"
        let parts = NanoMuseMessagePart.split(text)
        XCTAssertEqual(parts.map(\.kind), [.heading, .text, .item, .item, .item, .item, .text, .code])
        XCTAssertEqual(parts.map(\.text), ["Plan", "First line second line", "one", "2. two", AppLocalized("Table") + ": A, B", "1, B: 2", "said", "let a = 1\n\nlet b = 2"])
        XCTAssertEqual(NanoMuseMessagePart.split("```\nopen").map(\.text), ["open"], "a reply still being written")
        XCTAssertTrue(NanoMuseMessagePart.split(" \n\n").isEmpty)
    }

    func testLinksAreNamedOnceAndSafe() {
        let text = "See [the page](https://a.example/x) and https://a.example/x, https://b.example/y. ![pic](https://c.example/z.png) [bad](javascript:alert(1))"
        let links = NanoMuseMessagePart.links(text)
        XCTAssertEqual(links.map(\.title), ["the page", "b.example"])
        XCTAssertEqual(links.map(\.url.absoluteString), ["https://a.example/x", "https://b.example/y"])
    }

    func testWorkThatNamesThePhoneStays() {
        XCTAssertTrue(NanoMusePlanHandover.namesPhone("Starte den Kurzbefehl Licht"))
        XCTAssertFalse(NanoMusePlanHandover.namesPhone("Fasse meine Mails zusammen"))
    }
}
