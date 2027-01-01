import XCTest
@testable import Minis

/// The menu's search, the older chats that are only on the server, and a chat as a text file.
@MainActor
final class PuckChatSearchTests: XCTestCase {
    private var made: [String] = []

    override func tearDown() async throws {
        for id in made { await ChatStore.shared.deleteSession(id) }
    }

    private func chat(_ title: String, _ said: [(MessageRole, String)]) async -> String {
        let id = await ChatStore.shared.createSession(modelId: "test", title: title).id
        made.append(id)
        for (at, one) in said.enumerated() {
            let parts = try? JSONEncoder().encode([ContentPart.text(one.1)])
            await ChatStore.shared.mergeRemoteMessage(id: UUID().uuidString, sessionId: id, role: one.0.rawValue, partsJson: String(decoding: parts ?? Data(), as: UTF8.self),
                                                      createdAt: Date(timeIntervalSince1970: 1_700_000_000 + Double(at) * 60), tokenUsageJson: nil, sortOrder: 0,
                                                      reasoningContent: nil, streamInterruptCount: 0)
        }
        return id
    }

    func testFindsWhatWasSaidAndNotHowItIsStored() async {
        let id = await chat("Garten", [(.user, "Die Übersicht der Beete, bitte."), (.assistant, "Hier: a/b und \"Salat\"."),
                                       (.user, "Und?\n<user-attached-files>\n<file path=\"/var/minis/attachments/uploads/geheim.txt\" size=\"3\" />\n</user-attached-files>")])
        for query in ["übersicht", "ÜBERSICHT", "a/b", "\"salat\"", "der beete"] {
            let found = await ChatStore.shared.nmFind(query)[id]
            XCTAssertNotNil(found, query)
        }
        for query in ["geheim", "user-attached", "\"text\"", "mimeType"] {
            let found = await ChatStore.shared.nmFind(query)[id]
            XCTAssertNil(found, query)
        }
        let newest = await ChatStore.shared.nmFind("und")[id]
        XCTAssertEqual(newest?.text, "Und?")
    }

    func testAnExcerptIsOneLineAroundTheWords() {
        let text = String(repeating: "x", count: 60) + "\n\n  here it is \n" + String(repeating: "y", count: 200)
        let words = PuckChatSearch.excerpt(of: text, around: "HERE")
        XCTAssertEqual(words?.contains("here it is y"), true)
        XCTAssertEqual(words?.first, "…")
        XCTAssertEqual(words?.last, "…")
        XCTAssertLessThan(words?.count ?? 999, 130)
        XCTAssertNil(PuckChatSearch.excerpt(of: "nothing", around: "here"))
    }

    // MARK: On the server

    private func row(_ cid: String, _ mid: String, _ text: String, at: Int, deleted: Bool = false) -> [String: Any] {
        ["cid": cid, "mid": mid, "seq": at, "role": "user", "text": text, "created_at": at, "deleted": deleted]
    }

    func testThePagesOfTheServerAddUp() {
        var pages = PuckServerPages()
        XCTAssertTrue(pages.take(["conversations": [["cid": "a", "title": "Trip", "kind": "side"], ["cid": "b", "title": "Old", "kind": "side"], ["cid": "m", "title": "", "kind": "main"]],
                                  "messages": [row("a", "1", "the blue hotel", at: 1), row("a", "2", "the red hotel", at: 2), row("b", "3", "hotel", at: 3)], "cursor": 3, "more": true]))
        XCTAssertFalse(pages.take(["conversations": [["cid": "b", "deleted": true]], "messages": [row("a", "2", "", at: 4, deleted: true), row("m", "5", "a hotel again", at: 5)], "cursor": 5, "more": false]))
        XCTAssertEqual(pages.cursor, 5)
        let hits = pages.hits("Hotel").sorted { $0.at < $1.at }
        XCTAssertEqual(hits.map(\.cid), ["a", "m"], "a deleted chat is not found")
        XCTAssertEqual(hits.map(\.excerpt), ["the blue hotel", "a hotel again"], "nor a deleted message")
        XCTAssertEqual(hits.map(\.isMain), [false, true])
        XCTAssertEqual(pages.hits("trip").map(\.cid), ["a"])
        XCTAssertNil(pages.page(of: "b"))
        XCTAssertEqual((pages.page(of: "a")?["messages"] as? [[String: Any]])?.compactMap { $0["mid"] as? String }, ["1"])
    }

    /// A page that says there is more and does not move on would otherwise be asked for ever.
    func testAPageThatDoesNotMoveEndsTheReading() {
        var pages = PuckServerPages()
        XCTAssertTrue(pages.take(["cursor": 7, "more": true]))
        XCTAssertFalse(pages.take(["cursor": 7, "more": true]))
    }

    func testAChatStandsInTheListOnce() {
        let now = Date()
        let here = [PuckChatHit(session: "s", cid: "a", title: "Trip", at: now), PuckChatHit(session: "t", title: "Only here", excerpt: "x", at: now - 5)]
        let there = [PuckChatHit(cid: "a", title: "Trip", excerpt: "the hotel", at: now - 100), PuckChatHit(cid: "c", title: "Older", excerpt: "hotel", at: now - 50)]
        let all = PuckChatSearch.merged(here, there) { $0 == "a" ? "s" : nil }
        XCTAssertEqual(all.map(\.title), ["Only here", "Older", "Trip"])
        XCTAssertEqual(all.map(\.session), ["t", nil, "s"])
        XCTAssertEqual(all.last?.excerpt, "the hotel", "older words the phone does not have")
    }

    // MARK: Locked

    func testALockedChatIsNeitherFoundNorExported() async {
        let id = await chat("Private", [(.user, "a secret")])
        let hit = PuckChatHit(session: id, title: "Private", excerpt: "a secret", at: Date())
        XCTAssertEqual(PuckChatSearch.open([hit]) { _ in true }, [])
        XCTAssertEqual(PuckChatSearch.open([hit]) { _ in false }, [hit])
        let locked = await PuckChatSearch.export(id) { _ in true }
        XCTAssertNil(locked)
        let open = await PuckChatSearch.export(id) { _ in false }
        XCTAssertEqual(open.flatMap { try? String(contentsOf: $0, encoding: .utf8) }?.contains("a secret"), true)
    }

    /// A locked side chat made the main chat: its menu is the only one left that can take the lock off.
    func testTheLockComesOffTheMainChatToo() async {
        let id = await chat("Private", [(.user, "a secret")]), lock = SessionLockStore.shared
        let was = lock.globalEnabled, pinned = UserDefaults.standard.string(forKey: NanoMuseMainChat.key)
        defer {
            lock.unlockPermanently(id)
            lock.globalEnabled = was
            UserDefaults.standard.set(pinned, forKey: NanoMuseMainChat.key)
        }
        let main = NanoMuseMainChat()
        main.pin(id)
        XCTAssertEqual(main.liveId, id)
        lock.globalEnabled = true
        XCTAssertFalse(lock.canRemoveLock(id, available: true), "no lock, nothing to take off")
        lock.lock(id)
        XCTAssertTrue(lock.canRemoveLock(id, available: true))
        lock.noteUnlock(id)
        XCTAssertTrue(lock.canRemoveLock(id, available: true), "opened for now, but still locked the next time")
        lock.globalEnabled = false
        XCTAssertFalse(lock.canRemoveLock(id, available: true), "the lock of single chats is off, it asks for nothing")
        lock.globalEnabled = true
        lock.unlockPermanently(id)
        XCTAssertFalse(lock.canRemoveLock(id, available: true))
    }

    // MARK: As text

    func testAChatAsTextHasWhatWasSaidInOrder() async throws {
        let id = await chat("Garden", [(.user, "Water?\n<user-attached-files>\n<file path=\"/var/minis/attachments/uploads/bed.jpg\" size=\"3\" />\n</user-attached-files>"),
                                       (.assistant, "<system-reminder>hidden</system-reminder>Yes, today.")])
        let text = PuckChatSearch.plain(title: "Garden", rows: await ChatStore.shared.loadMessages(sessionId: id), agent: "Puck")
        XCTAssertTrue(text.hasPrefix("Garden\n"))
        let question = try XCTUnwrap(text.range(of: "Water?\n[bed.jpg]\n")), answer = try XCTUnwrap(text.range(of: "\nYes, today.\n"))
        XCTAssertLessThan(question.lowerBound, answer.lowerBound)
        XCTAssertTrue(text.contains("\nPuck, "))
        XCTAssertFalse(text.contains("hidden"))
        XCTAssertFalse(text.contains("<file"))
        XCTAssertFalse(text.contains(AppLocalized("The server could not be reached. Older messages may be missing.")))
        XCTAssertTrue(PuckChatSearch.plain(title: "Garden", rows: [], agent: "Puck", whole: false).contains(AppLocalized("The server could not be reached. Older messages may be missing.")))
    }

    func testAFetchedChatStandsWhereItsNewestMessagePutsIt() async {
        let id = await chat("Old", [(.user, "one"), (.assistant, "two")])
        await ChatStore.shared.nmDateByMessages(id)
        let at = await ChatStore.shared.getSession(id)?.updatedAt
        XCTAssertEqual(at, Date(timeIntervalSince1970: 1_700_000_060))
    }
}
