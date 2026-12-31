import XCTest
@testable import Minis

/// What the ear gets of a message, and what is copied from it.
final class PuckSpokenPartsTests: XCTestCase {
    private func heard(_ markdown: String) -> [String] { NanoMuseMessagePart.split(markdown).map(\.spoken) }
    private func level(_ number: Int) -> String { String(format: AppLocalized("Level %lld"), number) + ": " }

    func testTheLevelIsSaidWhereItChanges() {
        let list = """
        1. Monday
           - Train
           - Hotel
             - Room 3
           - Dinner
        2. Tuesday
        3. Wednesday

        And then:

        - Home
        """
        XCTAssertEqual(heard(list), ["1. Monday", level(2) + "Train", "Hotel", level(3) + "Room 3", level(2) + "Dinner", level(1) + "2. Tuesday",
                                     "3. Wednesday", "And then:", "Home"])
        XCTAssertEqual(heard("- a\n\n- b\n\n  more of b\n\n  - c"), ["a", "b", "more of b", level(2) + "c"], "gaps do not end a list")
        XCTAssertEqual(heard("    - set in\n    - all of it"), ["set in", "all of it"])
        XCTAssertEqual(NanoMuseMessagePart.split(list)[1].text, "Train", "copied without it")
    }

    func testTasksAndQuotes() {
        let done = AppLocalized("task.done"), open = AppLocalized("task.open"), quote = AppLocalized("Quote")
        XCTAssertEqual(heard("- [x] booked\n- [ ] paid\n  - [X] tip"), [done + ": booked", open + ": paid", String(level(2).dropLast(2)) + ", " + done + ": tip"])
        XCTAssertEqual(NanoMuseMessagePart.split("- [x] booked").first?.text, "[x] booked")
        XCTAssertEqual(heard("Look:\n> one\n> two\n>\n> three\n\nMine\n> four"), ["Look:", quote + ": one two", "three", "Mine", quote + ": four"])
    }

    func testMarksWithoutASoundAreLeftOut() {
        XCTAssertEqual(heard("One,<br>two<br/>three.[^1] Four[^b]\n\n[^1]: A note"), ["One, two three. Four[^b]", "A note"], "only notes that are there")
        XCTAssertEqual(heard("Write `<br>` or `[^1]`.\n\n[^1]: x"), ["Write <br> or [^1].", "x"], "code is what it is")
        XCTAssertEqual(heard("| A | B |\n|---|---|\n| x<br>y | z |").last, "x y, B: z")
        XCTAssertEqual(NanoMuseMessagePart.split("a<br>b").first?.text, "a<br>b")
        XCTAssertEqual(NanoMuseSpokenText.pieces("a<br>b"), ["a b"])
    }

    func testLongCodeIsNamedInTheMessageAndReadInItsParts() {
        func block(_ lines: Int) -> String { "Here:\n```swift\n" + (1...lines).map { "line \($0)" }.joined(separator: "\n") + "\n```\nDone." }
        XCTAssertEqual(NanoMuseMessagePart.spoken(block(40)), "Here:\n" + String(format: AppLocalized("Code, %lld lines"), 40) + "\nDone.")
        XCTAssertTrue(NanoMuseMessagePart.spoken(block(4)).contains("line 4"))
        XCTAssertTrue(heard(block(40))[1].contains("line 40"), "nothing is lost in the parts")
    }
}
