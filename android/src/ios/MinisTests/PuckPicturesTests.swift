import Network
import SwiftUI
import XCTest
@testable import Minis

/// A picture from another site is not requested before the server names its address or the person
/// asks for it. A small server in the test counts what is really asked for.
@MainActor
final class PuckPicturesTests: XCTestCase {
    private let pictures = PuckPictures.shared
    private var window: UIWindow?
    private var vm: AIChatViewModel!
    private var site: Site!

    override func setUp() async throws {
        XCTAssertTrue(AccessibilityOn.ready)
        NanoMuseVoiceOver.shared.running = true
        PuckReaderView.on = true
        pictures.forget()
        vm = AIChatViewModel()
        site = try await Site.open()
    }

    override func tearDown() async throws {
        window?.isHidden = true
        window = nil
        site.close()
        pictures.forget()
        NanoMuseVoiceOver.shared.running = UIAccessibility.isVoiceOverRunning
    }

    // MARK: Which may load

    func testAnAddressHasOneSpelling() {
        XCTAssertEqual(PuckPictures.address("HTTPS://Example.ORG:443#top"), "https://example.org/")
        XCTAssertEqual(PuckPictures.address("https://example.org/a%c3%a4.png?q=%2f"), "https://example.org/a%C3%A4.png?q=%2F")
        XCTAssertEqual(PuckPictures.address("https://example.org/ä.png"), "https://example.org/%C3%A4.png")
        XCTAssertEqual(PuckPictures.address("http://example.org:8080/A"), "http://example.org:8080/A")
        XCTAssertNotEqual(PuckPictures.address("https://example.org/a?q=1"), PuckPictures.address("https://example.org/a?q=2"))
        XCTAssertNotEqual(PuckPictures.address("https://example.org/a"), PuckPictures.address("https://example.org/A"))
        XCTAssertNil(PuckPictures.address("roof.png"))
    }

    /// The server's own examples (tests/test_links.py), and more with what its `canonical` answers.
    func testTheServerSpellsAnAddressTheSameWay() {
        for (written, spelled) in [
            ("HTTPS://Example.com:443/a?b=1#part", "https://example.com/a?b=1"),
            ("https://example.com", "https://example.com/"),
            ("https://example.com/ü", "https://example.com/%C3%BC"),
            ("https://example.com/%c3%bc", "https://example.com/%C3%BC"),
            ("https://bücher.example/a", "https://xn--bcher-kva.example/a"),
            ("https://bu\u{308}cher.example/u\u{308}", "https://xn--bcher-kva.example/u%CC%88"),
            ("https://BÜCHER.example/ä?q=ö", "https://xn--bcher-kva.example/%C3%A4?q=%C3%B6"),
            ("https://xn--bcher-kva.example/a", "https://xn--bcher-kva.example/a"),
            ("https://例え.example/図.png", "https://xn--r8jz45g.example/%E5%9B%B3.png"),
            ("https://example.com/a?auto_play=true", "https://example.com/a?auto_play=true"),
            ("https://example.com/a.png?", "https://example.com/a.png"),
            ("https://example.com?q=1", "https://example.com/?q=1"),
            ("https://example.com/a|b[1]{2}^3.png", "https://example.com/a|b[1]{2}^3.png"),
            ("https://example.com/a%zz%2", "https://example.com/a%zz%2"),
            (#"https://example.com/a?q="x""#, "https://example.com/a?q=%22x%22"),
            ("https://example.com/a?u=http://x.org/%2f&b='c'", "https://example.com/a?u=http://x.org/%2F&b='c'"),
            ("https://example.com/a//b/../c", "https://example.com/a//b/../c"),
            ("https://example.com:80/", "https://example.com:80/"),
            ("http://example.com:80/", "http://example.com/"),
            ("https://example.com:/a", "https://example.com/a"),
            ("https://example.com./a", "https://example.com./a"),
            ("https://[2001:DB8::1]:8080/a", "https://[2001:db8::1]:8080/a"),
            ("https://a_b.example/x", "https://a_b.example/x"),
        ] { XCTAssertEqual(PuckPictures.address(written), spelled, written) }
        for none in ["", "ftp://example.com/a", "https://u:p@example.com/a", "https://a.com/x y", "https:///a", #"https://example.com/a\b"#, "https://a..b/"] {
            XCTAssertNil(PuckPictures.address(none), none)
        }
        for other in ["http://example.com/a?b=1", "https://example.com/a/?b=1", "https://example.com/A?b=1", "https://example.com/a?b=1&c=2",
                      "https://x.example.com/a?b=1", "https://example.com:8443/a?b=1", "https://example.com/a?b=1&auto_play=true"] {
            XCTAssertNotEqual(PuckPictures.address(other), "https://example.com/a?b=1")
        }
    }

    /// What is compared is what the phone then asks for.
    func testTheHostIsTheOneThatIsAsked() throws {
        guard #available(iOS 17, *) else { throw XCTSkip("URL knows no such host before iOS 17") }
        for host in ["bücher.example", "straße.example", "例え.example", "пример.example", "münchen-öst.example"] {
            XCTAssertEqual(PuckPictures.address("https://\(host)/a"), try XCTUnwrap(URL(string: "https://\(host)/a")).absoluteString)
        }
    }

    func testOwnFilesAndTheRelayAreNotForeign() {
        for own in ["minis://workspace/roof.png", "nanomuse://workspace/roof.png", "roof.png", "./pictures/a:b.png", "file:///tmp/a.png",
                    NanoMuseCloud.baseURL + "/media/a.png"] {
            XCTAssertFalse(PuckPictures.isForeign(own), own)
        }
        for foreign in ["https://example.org/a.png", "HTTPS://example.org/a.png", "ftp://example.org/a.png", NanoMuseCloud.baseURL + ".example.org/a.png"] {
            XCTAssertTrue(PuckPictures.isForeign(foreign), foreign)
        }
    }

    func testOnlyTheWholeAddressCounts() throws {
        let message = UUID()
        pictures.learn(["https://example.org/a.png?size=1"], in: message)
        XCTAssertNil(pictures.offer("https://EXAMPLE.org/a.png?size=1#x", name: "", in: message))
        for other in ["https://example.org/a.png", "https://example.org/a.png?size=12", "http://example.org/a.png?size=1"] {
            XCTAssertNotNil(pictures.offer(other, name: "", in: message), other)
        }
        XCTAssertNotNil(pictures.offer("https://example.org/a.png?size=1", name: "", in: UUID()), "another answer did not bring it")
        XCTAssertNotNil(pictures.offer("https://example.org/a.png?size=1", name: "", in: nil))
        let offer = try XCTUnwrap(pictures.offer("https://example.org/b.png", name: "A roof", in: message))
        XCTAssertEqual(offer.words, "A roof")
        XCTAssertEqual(offer.title, String(format: AppLocalized("Load picture from %@"), "example.org"))
        XCTAssertEqual(offer.action, String(format: AppLocalized("Load picture: %1$@, from %2$@"), "A roof", "example.org"))
        XCTAssertTrue(offer.button)
        XCTAssertEqual(pictures.offer("https://example.org/b.png", name: " ", in: message)?.name, AppLocalized("Image"))
    }

    func testWhileItIsWrittenThereIsNoButton() async throws {
        let message = UUID(), address = "https://example.org/b.png"
        pictures.wrote(message, done: false)
        XCTAssertEqual(pictures.offer(address, name: "", in: message)?.button, false)
        let links = PuckLinks.all("![A roof](\(address)) and [a page](https://example.org)")
        XCTAssertEqual(PuckLinks.actions(links, speaker: "Puck", message: message).count, 1, "only the page")
        pictures.wrote(message, done: true)
        XCTAssertEqual(pictures.offer(address, name: "", in: message)?.button, true)
        XCTAssertEqual(PuckLinks.actions(links, speaker: "Puck", message: message).first?.title,
                       String(format: AppLocalized("Load picture: %1$@, from %2$@"), "A roof", "example.org"))
        // The end was never told: it is over after a pause.
        pictures.wrote(message, done: false)
        try await until(8) { self.pictures.offer(address, name: "", in: message)?.button == true }
    }

    func testTheListIsKeptWithTheAnswer() throws {
        let mid = UUID().uuidString, address = "https://example.org/kept.png"
        NanoMuseSync.shared.learnPictures([address], of: mid)
        NanoMuseSync.shared.learnPictures(nil, of: mid)
        let row = RawMessage(id: mid, sessionId: "s", role: .assistant, parts: [.text("![](\(address))")], createdAt: Date())
        let bubble = ChatMessage(role: .assistant, content: "", blocks: [AssistantBlock(kind: .text, content: "x")])
        XCTAssertNotNil(pictures.offer(address, name: "", in: bubble.id))
        bubble.nmAnswer(of: row)
        XCTAssertNil(pictures.offer(address, name: "", in: bubble.id))
        // An answer after steps goes into the bubble that has them.
        let whole = ChatMessage(role: .assistant, content: "", blocks: [])
        bubble.nmAnswer(of: row, in: whole)
        XCTAssertNil(pictures.offer(address, name: "", in: whole.id))
    }

    // MARK: What is asked for

    func testNothingIsAskedForBeforeThePersonDoes() async throws {
        let message = reply("Look:\n\n![A roof](\(site.address)/roof.png?mail=private&amp;x=1)\n\nThat is it.")
        let list = try await show([message])
        try await settle(10)
        XCTAssertEqual(site.asked, [])
        let button = try XCTUnwrap(offers().first)
        XCTAssertEqual(button.offer.words, "A roof")
        let element = try XCTUnwrap(list.stops.compactMap { $0 as? PuckReadElement }.first)
        let action = try XCTUnwrap(element.actions.first { $0.title == button.offer.action }, "\(element.actions.map(\.title))")
        action.run()
        try await until { !self.site.asked.isEmpty && self.offers().isEmpty }
        XCTAssertEqual(site.asked, ["/roof.png?mail=private&x=1"])
        try await until { self.pictures.said == PuckLink.spoken(.image, "A roof") }
        try await until { self.drawn() }
        XCTAssertTrue(list.stops.contains { $0 as? PuckReadElement === element }, "the cursor's place stays")
        XCTAssertTrue(element.actions.contains { $0.title == String(format: AppLocalized("Open image: %@"), "A roof") })
    }

    func testAnAddressTheServerNamedLoadsByItself() async throws {
        let message = reply("![A roof](\(site.address)/known.png)\n\n![Another](\(site.address)/other.png)")
        pictures.learn([site.address + "/known.png"], in: message.id)
        _ = try await show([message])
        try await until { self.drawn() }
        XCTAssertEqual(site.asked, ["/known.png"])
        XCTAssertEqual(offers().map(\.offer.name), ["Another"])
        XCTAssertEqual(pictures.said, "", "nobody asked, so nothing is said")
        // The list came later than the text.
        pictures.learn([site.address + "/other.png"], in: message.id)
        try await until { self.offers().isEmpty && self.site.asked.count == 2 }
    }

    func testAPictureThatDoesNotComeSaysSo() async throws {
        let message = reply("![A roof](\(site.address)/missing.png)")
        _ = try await show([message])
        try XCTUnwrap(offers().first).offer.load()
        try await until { self.offers().first?.offer.failed == true }
        let offer = try XCTUnwrap(offers().first?.offer)
        XCTAssertEqual(offer.words, "A roof: " + AppLocalized("The picture could not be loaded."))
        XCTAssertTrue(offer.button, "it can be tried again")
        try await until { self.pictures.said == offer.words }
        let before = site.asked.count
        try await settle(10)
        XCTAssertEqual(site.asked.count, before, "not again by itself")
    }

    func testAVideoWaitsTooAndASoundIsNotFetched() async throws {
        let message = reply("![A walk](\(site.address)/walk.mp4)\n\n![A song](\(site.address)/song.mp3?auto_play=true)")
        _ = try await show([message])
        AIChatViewModel.triggerAutoPlayAudio(in: message.blocks[0].content)
        try await settle(12)
        XCTAssertEqual(site.asked, [])
        let offer = try XCTUnwrap(offers().first?.offer)
        XCTAssertEqual(offer.title, String(format: AppLocalized("Load video from %@"), String(site.address.dropFirst(7))))
        offer.load()
        try await until { !self.site.asked.isEmpty }
    }

    func testAPostShowsWhatItsListNames() async throws {
        let text = "![A roof](\(site.address)/post.png) and ![](\(site.address)/unknown.png)"
        XCTAssertEqual(PuckPostPictures.actions(text, [site.address + "/post.png"]).map(\.title),
                       [String(format: AppLocalized("Load picture: %1$@, from %2$@"), AppLocalized("Image"), String(site.address.dropFirst(7)))])
        try open(PuckPostPictures(text: text, known: [site.address + "/post.png"]))
        try await until { !self.site.asked.isEmpty }
        try await settle(8)
        XCTAssertEqual(site.asked, ["/post.png"])
        PuckPostPictures.actions(text, [site.address + "/post.png"]).first?.run()
        try await until { self.site.asked.count == 2 }
        let post = try XCTUnwrap(NanoMuseRemotePost(row: ["id": "a", "kind": "post", "text": text, "pictures": ["https://example.org/a.png"]]))
        XCTAssertEqual(post.pictures, ["https://example.org/a.png"])
        XCTAssertNil(NanoMuseRemotePost(row: ["id": "a", "kind": "post", "text": text])?.pictures)
    }

    // MARK: Helpers

    private func reply(_ words: String) -> ChatMessage {
        ChatMessage(role: .assistant, content: "", blocks: [AssistantBlock(kind: .text, content: words)])
    }

    private func show(_ messages: [ChatMessage]) async throws -> PuckReaderView {
        vm.messages = messages
        try open(CollectionViewMessageListV3(vm: vm, inputFocused: false, onRetryMessage: { _ in }, onEdit: { _ in }, onDeleteFrom: { _ in }, onCompact: { _ in },
                                             onForceSync: {}, onScreenshotImage: { _ in }, maxContentWidth: 0, floatingBarHeight: 0, inputBarHeight: 60))
        try await settle(8)
        return try XCTUnwrap(all(PuckReaderView.self).first)
    }

    private func open(_ view: some View) throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: view)
        window.isHidden = false
        self.window = window
    }

    private func settle(_ turns: Int) async throws {
        for _ in 0..<turns {
            try await Task.sleep(nanoseconds: 60_000_000)
            window?.layoutIfNeeded()
        }
    }

    private func until(_ seconds: Double = 10, _ holds: () -> Bool, line: UInt = #line) async throws {
        let end = Date().addingTimeInterval(seconds)
        while !holds(), Date() < end { try await settle(1) }
        XCTAssertTrue(holds(), "waited in vain; asked: \(site.asked), said: \(pictures.said)", line: line)
    }

    private func offers() -> [PuckOfferView] { all(PuckOfferView.self) }
    /// The test's picture is on the screen.
    private func drawn() -> Bool { all(UIImageView.self).contains { $0.image.map { $0.size.width == $0.size.height * 3 } ?? false } }

    private func all<T: UIView>(_ type: T.Type) -> [T] {
        func walk(_ view: UIView) -> [T] { [view as? T].compactMap { $0 } + view.subviews.flatMap(walk) }
        return window.map(walk) ?? []
    }
}

/// A web site on this machine that remembers what was asked for.
final class Site: @unchecked Sendable {
    private let listener: NWListener
    private let lock = NSLock()
    private var paths: [String] = []
    /// Connections, also those on which nothing was asked.
    private var visits = 0
    private let picture: Data
    private(set) var address = ""

    var asked: [String] { lock.lock(); defer { lock.unlock() }; return paths }

    var visited: Int { lock.lock(); defer { lock.unlock() }; return visits }

    private init() throws {
        listener = try NWListener(using: .tcp, on: .any)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        picture = UIGraphicsImageRenderer(size: CGSize(width: 300, height: 100), format: format).pngData { context in
            UIColor.red.setFill()
            context.fill(CGRect(x: 0, y: 0, width: 300, height: 100))
        }
    }

    static func open() async throws -> Site {
        let site = try Site()
        site.listener.newConnectionHandler = { [weak site] connection in site?.serve(connection) }
        site.listener.start(queue: DispatchQueue(label: "site"))
        for _ in 0..<100 where site.listener.state != .ready { try await Task.sleep(nanoseconds: 20_000_000) }
        site.address = "http://127.0.0.1:\(site.listener.port?.rawValue ?? 0)"
        return site
    }

    func close() { listener.cancel() }

    private func serve(_ connection: NWConnection) {
        lock.lock()
        visits += 1
        lock.unlock()
        connection.start(queue: DispatchQueue(label: "visitor"))
        connection.receive(minimumIncompleteLength: 1, maximumLength: 65536) { [self] data, _, _, _ in
            let path = data.flatMap { String(data: $0, encoding: .utf8) }?.components(separatedBy: " ").dropFirst().first ?? ""
            lock.lock()
            paths.append(path)
            lock.unlock()
            let there = path.contains(".png") && !path.contains("missing")
            let body = there ? picture : Data()
            let head = "HTTP/1.1 \(there ? "200 OK" : "404 Not Found")\r\nContent-Type: image/png\r\nContent-Length: \(body.count)\r\nConnection: close\r\n\r\n"
            connection.send(content: Data(head.utf8) + body, completion: .contentProcessed { _ in connection.cancel() })
        }
    }
}
