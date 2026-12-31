import XCTest
@testable import Minis

/// A table in a message, for the ear: every cell says which column it stands in.
@MainActor
final class PuckTableTests: XCTestCase {
    private let week = """
    The week:

    | Day | Rain | Wind |
    |:----|:----:|-----:|
    | Monday | none | weak |
    | Tuesday | | **strong** |

    That is all.
    """

    func testARowSaysItsColumns() {
        let parts = NanoMuseMessagePart.split(week)
        XCTAssertEqual(parts.map(\.text), ["The week:", AppLocalized("Table") + ": Day, Rain, Wind", "Monday, Rain: none, Wind: weak", "Tuesday, Wind: strong", "That is all."])
        XCTAssertEqual(parts.map(\.kind), [.text, .item, .item, .item, .text])
    }

    func testWhatIsATableAndWhatIsNot() throws {
        XCTAssertEqual(PuckTable.all(week).count, 1)
        XCTAssertEqual(PuckTable.all("```\n| a | b |\n|---|---|\n| 1 | 2 |\n```"), [], "in a block of code")
        XCTAssertEqual(PuckTable.all("one | two\nthree | four"), [], "a sentence with a bar in it")
        let bare = try XCTUnwrap(PuckTable.all("a | b\n--- | ---\n1 | x\\|y\n").first)
        XCTAssertEqual(bare.headers, ["a", "b"])
        XCTAssertEqual(bare.rows, [["1", "x|y"]])
        // Still being written: the first line alone is read as before.
        XCTAssertEqual(NanoMuseMessagePart.split("| a | b |").map(\.text), ["a, b"])
        XCTAssertEqual(bare.spoken(["1", "2", "more than there are columns"]), "1, b: 2, more than there are columns")
    }

    func testEveryTableCanBeOpened() {
        let open = AppLocalized("View table full screen")
        XCTAssertTrue(PuckTable.actions("No table | here").isEmpty)
        XCTAssertEqual(PuckTable.actions(week).map(\.title), [open])
        let two = PuckTable.actions(week + "\n\n| Name | Age |\n|---|---|\n| A | 1 |")
        XCTAssertEqual(two.map(\.title), [open + ": Day, Rain, Wind", open + ": Name, Age"])
        defer { NanoMuseTableViewerBus.shared.active = nil }
        two[1].run()
        XCTAssertEqual(NanoMuseTableViewerBus.shared.active?.rows, [["A", "1"]])
    }
}
