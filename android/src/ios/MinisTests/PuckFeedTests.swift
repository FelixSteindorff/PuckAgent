import XCTest
@testable import Minis

/// Where a post has its news from, as links, and how it was marked, in words.
@MainActor
final class PuckFeedTests: XCTestCase {
    func testTheSourcesAreLinksEachOnce() {
        let links = PuckFeed.links("Read [the page](https://a.example/page) and https://b.example/x.",
                                   sources: ["https://b.example/x", "[A list](https://c.example)", "a note without an address"])
        XCTAssertEqual(links.map(\.url.absoluteString), ["https://a.example/page", "https://b.example/x", "https://c.example"])
        XCTAssertEqual(links.map(\.title), ["the page", "b.example", "A list"])
        XCTAssertEqual(PuckLinks.actions(links, speaker: "Post").map(\.title), links.map(\.action))
    }

    func testAPictureFromTheWebIsNoSource() {
        let links = PuckFeed.links("![A roof](https://a.example/roof.png) ![Mine](minis://workspace/roof.png)")
        XCTAssertEqual(links.map(\.title), ["Mine"])
    }

    func testTheStateInWords() {
        XCTAssertEqual(PuckFeed.state(liked: false, saved: false), "")
        XCTAssertEqual(PuckFeed.state(liked: true, saved: false), AppLocalized("Liked"))
        XCTAssertEqual(PuckFeed.state(liked: true, saved: true), AppLocalized("Liked") + ", " + AppLocalized("Saved"))
    }
}
