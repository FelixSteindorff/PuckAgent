import Combine
import XCTest
@testable import Minis

/// What a message links to and shows, what VoiceOver calls it and where it opens.
@MainActor
final class PuckLinksTests: XCTestCase {
    private func all(_ text: String) -> [PuckLink] { PuckLinks.all(text) }

    func testWhatAMessageCarries() {
        let found = all("""
        ![a cat](minis://attachments/cat.png) and [the plan](minis://workspace/plan.pdf), ![](minis://attachments/talk.m4a)
        [Catalogue](minis://workspace/spaces/catalogue/index.html) ![tour](minis://attachments/tour.mp4) [web](https://a.example/x.png)
        """)
        XCTAssertEqual(found.map(\.kind), [.image, .file, .audio, .link, .video, .link])
        XCTAssertEqual(found.map(\.title), ["a cat", "the plan", "talk.m4a", "Catalogue", "tour", "web"])
        XCTAssertEqual(found.map { $0.source != nil }, [true, false, true, false, true, false])
        XCTAssertTrue(found[0].action.contains("a cat"))
        XCTAssertEqual(NanoMuseMessagePart.links("![a](https://a.example/a.png) [b](https://a.example/b)").map(\.title), ["b"])
    }

    func testAnAddressIsWhole() {
        XCTAssertEqual(all("[w](https://w.example/Puck_(moon)) https://w.example/a_(b)").map(\.url.absoluteString),
                       ["https://w.example/Puck_(moon)", "https://w.example/a_(b)"])
        XCTAssertEqual(all("[t](https://w.example/a?b=1&c=2 \"Title\")").first?.url.absoluteString, "https://w.example/a?b=1&c=2")
        XCTAssertEqual(all("[x](https://w.example/%C3%BCber/)").first?.address, "w.example/über")
        XCTAssertEqual(all("[r](minis://workspace/Bericht%2520Mai.md)").first?.url.lastPathComponent, "Bericht Mai.md", "encoded twice")
        XCTAssertEqual(all("[r](<minis://workspace/Bericht Mai.md>)").first?.url.lastPathComponent, "Bericht Mai.md")
        XCTAssertTrue(all("[bad](javascript:alert(1)) [bad](data:text/html,x)").isEmpty)
    }

    func testAPictureIsSaidAsOne() {
        let spoken = NanoMuseMessagePart.spoken("Here: ![a cat](minis://attachments/cat.png)")
        XCTAssertTrue(spoken.contains(PuckLink.spoken(.image, "a cat")), spoken)
        XCTAssertFalse(spoken.contains("minis://"))
        XCTAssertEqual(AttachmentMeta(path: "/var/minis/attachments/uploads/plan.pdf", size: 1, modified: Date()).nmSpoken, PuckLink.spoken(.file, "plan.pdf"))
    }

    func testTheAppsOwnLinksGoToTheChatAndNotToTheSystem() async throws {
        var offered: [URL] = []
        let watch = MinisOpenURLBroker.shared.$pendingURL.dropFirst().compactMap { $0 }.sink { offered.append($0) }
        defer { watch.cancel(); MinisOpenURLBroker.shared.consume() }
        let file = try XCTUnwrap(URL(string: "minis://attachments/no-such-file.pdf"))
        XCTAssertTrue(PuckLinks.openOwn(file))
        XCTAssertTrue(PuckLinks.openOwn(try XCTUnwrap(URL(string: "nanomuse://attachments/other.pdf"))))
        XCTAssertFalse(PuckLinks.openOwn(try XCTUnwrap(URL(string: "https://a.example"))))
        XCTAssertEqual(offered.map(\.absoluteString), ["minis://attachments/no-such-file.pdf", "minis://attachments/other.pdf"])
        // the app these tests run in has a chat open, and it answers a moment later that the file is
        // missing; left standing, that alert would be in the way of the tests that follow
        for _ in 0..<60 {
            if let alert = alert() {
                await withCheckedContinuation { done in (alert.presentingViewController ?? alert).dismiss(animated: false) { done.resume() } }
                break
            }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        try await Task.sleep(nanoseconds: 500_000_000)
        XCTAssertNil(alert())
    }

    private func alert() -> UIAlertController? {
        for window in UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }).flatMap(\.windows) {
            var top = window.rootViewController
            while let next = top?.presentedViewController { top = next }
            if let alert = top as? UIAlertController { return alert }
        }
        return nil
    }

    func testManyLinksAreOneListAtTheEnd() {
        let text = (1...8).map { "[p\($0)](https://a.example/\($0))" }.joined(separator: " ")
        let actions = PuckLinks.actions(all(text), speaker: "Puck")
        XCTAssertEqual(actions.count, 7)
        XCTAssertTrue(actions.last?.title.contains("8") ?? false)
    }
}
