import SwiftUI
import XCTest
@testable import Minis

/// A message that answers another one or a post: what is said of it, where it is kept, what is sent.
@MainActor
final class PuckReplyTests: XCTestCase {
    private var window: UIWindow!

    override func setUp() async throws { XCTAssertTrue(AccessibilityOn.ready) }

    override func tearDown() async throws {
        window?.isHidden = true
        window = nil
        for chat in PuckReplies.shared.next.keys { PuckReplies.shared.set(nil, in: chat) }
        PuckReplies.shared.arrived(in: PuckReplies.shared.field ?? "")
    }

    private func leaves(_ object: NSObject, _ depth: Int = 0) -> [NSObject] {
        if depth > 80 || object.accessibilityElementsHidden { return [] }
        if object.isAccessibilityElement { return [object] }
        var children = object.accessibilityElements?.compactMap { $0 as? NSObject } ?? []
        let count = object.accessibilityElementCount()
        if children.isEmpty, count != NSNotFound, count > 0 { children = (0..<count).compactMap { object.accessibilityElement(at: $0) as? NSObject } }
        if children.isEmpty { children = (object as? UIView)?.subviews ?? [] }
        return children.flatMap { leaves($0, depth + 1) }
    }

    private let post = PuckReplyTo(post: "pc:p1", title: "A new **bakery**", text: "It opened.")

    private func answer(_ text: String, mid: String?) -> AssistantBlock {
        let block = AssistantBlock(kind: .text, content: text)
        block.nmMid = mid
        return block
    }

    func testTheWordsForWhatIsAnswered() throws {
        let mine = try XCTUnwrap(PuckReplyTo(message: "AB-1", by: "user", text: "When\n\ndoes it **leave**?"))
        XCTAssertEqual(mine.id, "ab-1")
        XCTAssertEqual(mine.words, String(format: AppLocalized("Reply to your message “%@”"), "When does it leave?"))
        XCTAssertEqual(post.words, String(format: AppLocalized("Reply to the post “%@”"), "A new bakery"))
        let long = try XCTUnwrap(PuckReplyTo(message: "x", by: "puck", text: String(repeating: "word ", count: 200)))
        XCTAssertLessThan(long.words.count, 160)
        XCTAssertTrue(long.words.contains(NanoMuseSpeaker.agent))
        XCTAssertNil(PuckReplyTo(message: nil, by: "puck", text: "Still being written"))
        XCTAssertNil(PuckReplyTo(message: "x", by: "puck", text: "  "))
    }

    func testWhatTheServerAndTheRelayGet() throws {
        let mine = try XCTUnwrap(PuckReplyTo(message: "m", by: "puck", text: String(repeating: "a", count: 900)))
        XCTAssertEqual(mine.asked as NSDictionary, ["kind": "message", "id": "m"])
        XCTAssertEqual((mine.kept["text"] as? String)?.count, 280)
        XCTAssertEqual(post.asked as NSDictionary, ["kind": "post", "id": "pc:p1", "whole": true, "title": "A new **bakery**", "text": "It opened."])
        XCTAssertNil(post.kept["whole"])
        let back = try XCTUnwrap(PuckReplyTo(post.kept))
        XCTAssertEqual(back.words, post.words)
        XCTAssertNil(PuckReplyTo(["kind": "mail", "id": "x"]))
        XCTAssertNil(PuckReplyTo(nil))
    }

    func testItWaitsInItsOwnChatAndGoesOnce() {
        let replies = PuckReplies.shared
        replies.begin(post, in: "draft")
        XCTAssertEqual(replies.field, "draft")
        replies.arrived(in: "other")
        XCTAssertEqual(replies.field, "draft")
        replies.arrived(in: "draft")
        XCTAssertNil(replies.field)
        replies.rebind(from: "draft", to: "real")
        XCTAssertNil(replies.take("draft"))
        XCTAssertEqual(replies.take("real"), post)
        XCTAssertNil(replies.take("real"))
        replies.set(post, in: "real")
        replies.giveUp("real")
        XCTAssertNil(replies.next["real"])
    }

    func testItSurvivesARestartWithTheMessage() throws {
        var outbox = NanoMuseServerOutbox()
        outbox.put(.init(mid: "m", account: "a", session: "s", text: "Tell me more", language: "de", createdAt: Date(), replyTo: post))
        let read = try JSONDecoder().decode(NanoMuseServerOutbox.self, from: JSONEncoder().encode(outbox))
        XCTAssertEqual(read.message("m")?.replyTo, post)
        // one written by the build before
        let old = #"{"messages":[{"mid":"m","account":"a","session":"s","text":"x","files":[],"language":"de","createdAt":0,"stage":"waiting","attempt":0,"stop":false}],"attempts":{}}"#
        XCTAssertNotNil(try JSONDecoder().decode(NanoMuseServerOutbox.self, from: Data(old.utf8)).message("m"))
    }

    func testReplyIsAnActionOfWhatIsFinished() {
        let bridge = CellStateBridgeV2()
        let done = PuckMessageActions.reply("a1", about: PuckReplies.about([answer("At nine.", mid: "a1")]), bridge: bridge)
        XCTAssertEqual(done.first?.title, AppLocalized("Reply"))
        XCTAssertNil(PuckReplies.about([answer("At ni", mid: nil)]))
        let mine = ChatMessage(role: .user, content: "When?")
        XCTAssertNil(PuckReplies.about(mine)) // not stored yet
        mine.nmRow = "U1"
        XCTAssertEqual(PuckReplies.about(mine)?.id, "u1")
        XCTAssertEqual(PuckMessageActions.mine(mine, withdraw: nil, edit: {}, retry: nil, screenshot: nil, delete: nil).first?.title, AppLocalized("Reply"))
        let queued = ChatMessage(role: .user, content: "Later", isQueued: true)
        queued.nmRow = "U2"
        XCTAssertNil(PuckReplies.about(queued))
    }

    func testASentReplySaysFirstWhatItAnswers() {
        let mine = ChatMessage(role: .user, content: "Tell me more")
        XCTAssertEqual(PuckWords.mine(mine), "Tell me more")
        XCTAssertEqual(PuckReplyLine.takes(mine), 0)
        mine.nmReplyTo = post
        XCTAssertEqual(PuckWords.mine(mine), post.words + ". Tell me more")
        XCTAssertEqual(PuckWords.text(mine), "Tell me more") // what is copied
        XCTAssertGreaterThan(PuckReplyLine.takes(mine), 0)
    }

    func testTheFieldNamesWhatIsAnswered() {
        XCTAssertEqual(PuckReplyField.label("Message", empty: true, about: nil), "")
        XCTAssertEqual(PuckReplyField.label("Message", empty: false, about: nil), "Message")
        XCTAssertEqual(PuckReplyField.label("Message", empty: true, about: post), "Message, " + post.words)
    }

    private func show<V: View>(_ view: V) async throws -> UIView {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: view)
        window.makeKeyAndVisible()
        for _ in 0..<5 {
            try await Task.sleep(nanoseconds: 60_000_000)
            window.layoutIfNeeded()
        }
        return try XCTUnwrap(window.rootViewController?.view)
    }

    /// *Reply* on a post before the tab has its chat: one is found or begun, never nothing.
    func testTheMainChatIsThereForAReply() async {
        let before = UserDefaults.standard.string(forKey: NanoMuseMainChat.key)
        defer { UserDefaults.standard.set(before, forKey: NanoMuseMainChat.key) }
        let main = NanoMuseMainChat()
        XCTAssertNil(main.chatId)
        async let one = main.ready()
        async let two = main.ready()
        let ids = await [one, two]
        XCTAssertFalse(ids[0].isEmpty)
        XCTAssertEqual(ids[0], ids[1])
        XCTAssertEqual(main.chatId, ids[0])
    }

    /// The synced main chat takes the place of the draft: the reply and the wish for the field go along.
    func testAReplyBegunInADraftGoesToTheChatThatReplacesIt() {
        PuckReplies.shared.begin(post, in: "__new__1")
        PuckReplies.shared.rebind(from: "__new__1", to: "real")
        XCTAssertEqual(PuckReplies.shared.field, "real")
        XCTAssertNil(PuckReplies.shared.next["__new__1"])
        XCTAssertEqual(PuckReplies.shared.take("real"), post)
        PuckReplies.shared.arrived(in: "real")
    }

    func testOverTheFieldVoiceOverFindsOneButton() async throws {
        PuckReplies.shared.set(post, in: "c")
        let found = leaves(try await show(PuckReplyBar(chat: "c")))
        XCTAssertEqual(found.map { $0.accessibilityLabel ?? "" }, [AppLocalized("Do not send as a reply")])
        XCTAssertTrue(try XCTUnwrap(found.first).accessibilityActivate())
        XCTAssertNil(PuckReplies.shared.next["c"])
    }

    /// *Reply* opens the keyboard in its own chat, and what was begun there is still there.
    func testTheFieldTakesTheKeyboardAndKeepsTheDraft() async throws {
        func typed(_ view: UIView) -> [UIView] { (view is UITextInput ? [view] : []) + view.subviews.flatMap(typed) }
        struct Page: View {
            @State var text = "Begun before"
            @State var focused = false
            var body: some View {
                NanoMuseComposerField(text: $text, isFocused: $focused, placeholder: "Message", onReturn: {}, onCaret: { _ in }, onArrowUp: { false },
                                      onArrowDown: { false }, onTab: { false }, onOverflow: { _ in }, chat: "c")
            }
        }
        let page = try await show(Page())
        PuckReplies.shared.begin(post, in: "another")
        try await Task.sleep(nanoseconds: 900_000_000)
        XCTAssertFalse(typed(page).contains(where: \.isFirstResponder))
        PuckReplies.shared.begin(post, in: "c")
        try await Task.sleep(nanoseconds: 1_300_000_000)
        XCTAssertNil(PuckReplies.shared.field)
        XCTAssertTrue(typed(page).contains(where: \.isFirstResponder))
        let field = try XCTUnwrap(leaves(page).first)
        XCTAssertEqual(field.accessibilityLabel, "Message, " + post.words)
        XCTAssertEqual(field.accessibilityValue, "Begun before")
    }
}
