import XCTest
@testable import Minis

/// The search and the text file against a relay (docs/ios.md, "Side chats in the drawer"). Runs only against a throwaway
/// one whose address is in the environment, PUCK_LIVE_RELAY, with the test sign-in `rig@example.com`.
@MainActor
final class PuckChatSearchLiveTests: XCTestCase {
    private var relay = ""
    private var token = ""
    private let old = UUID().uuidString.lowercased(), busy = UUID().uuidString.lowercased()

    override func setUp() async throws {
        guard let relay = ProcessInfo.processInfo.environment["PUCK_LIVE_RELAY"] else { throw XCTSkip("no throwaway server") }
        self.relay = relay
        if NanoMuseCloud.isSignedIn { await NanoMuseCloud.signOut() }
        NanoMuseCloud.setBaseURL(relay)
        try await NanoMuseCloud.requestCode(identifier: "rig@example.com")
        // Another device of the account; this phone signs in when that one's chats are there.
        let other = try await NanoMuseCloud.call("POST", "/v1/auth/verify", body: ["identifier": "rig@example.com", "code": "123456", "device": "another"], token: nil)
        token = try XCTUnwrap(other["api_key"] as? String)
    }

    override func tearDown() async throws {
        guard !relay.isEmpty else { return }
        for cid in [old, busy] {
            _ = try? await NanoMuseCloud.call("DELETE", "/v1/sync/conversations/\(cid)", body: nil, token: token)
            if let session = NanoMuseSync.shared.session(forCid: cid) { await ChatStore.shared.deleteSession(session) }
        }
        if NanoMuseCloud.isSignedIn { await NanoMuseCloud.signOut() }
        _ = try? await NanoMuseCloud.call("POST", "/v1/auth/sign-out", body: nil, token: token)
    }

    private func put(_ cid: String, _ title: String, _ texts: [String], from start: Int) async throws {
        for at in stride(from: 0, to: texts.count, by: 100) {
            let rows = texts[at..<min(at + 100, texts.count)].enumerated().map { n, text -> [String: Any] in
                ["cid": cid, "mid": UUID().uuidString.lowercased(), "role": (at + n).isMultiple(of: 2) ? "user" : "assistant", "text": text, "created_at": start + (at + n) * 60]
            }
            let chat: [String: Any] = ["cid": cid, "kind": "side", "title": title, "created_at": start, "updated_at": start + texts.count * 60]
            let reply = try await NanoMuseCloud.call("POST", "/v1/sync/changes", body: ["device": "another", "conversations": [chat], "messages": rows], token: token)
            XCTAssertEqual((reply["rejected"] as? [Any])?.count, 0)
        }
    }

    private func until(_ what: String, _ done: () -> Bool) async throws {
        for _ in 0..<300 where !done() { try await Task.sleep(nanoseconds: 100_000_000) }
        XCTAssertTrue(done(), what)
    }

    func testAnOldChatIsFoundOpenedOnceAndExportedWhole() async throws {
        let now = Int(Date().timeIntervalSince1970)
        try await put(old, "Balcony", (0..<620).map { "line \($0) of the tomatoes" }, from: now - 900_000)
        try await put(busy, "Busy", (0..<320).map { "chatter \($0)" }, from: now - 30_000)
        NanoMuseSync.shared.setSideChats(true)
        try await NanoMuseCloud.requestCode(identifier: "rig@example.com")
        _ = try await NanoMuseCloud.verify(identifier: "rig@example.com", code: "123456")
        NanoMuseSync.shared.start()
        NanoMuseSync.shared.pull()
        try await until("the newest part is here") { NanoMuseSync.shared.session(forCid: self.busy) != nil }
        try await until("the first pull is over") { !NanoMuseSync.shared.syncing }
        XCTAssertNil(NanoMuseSync.shared.session(forCid: old), "a new phone gets only the newest part")

        let search = PuckChatSearch()
        search.look(for: "LINE 3 of")
        try await until("the server's chat is found") { search.hits.contains { $0.cid == self.old } }
        let hit = try XCTUnwrap(search.hits.first { $0.cid == old })
        XCTAssertNil(hit.session)
        XCTAssertEqual([hit.title, hit.excerpt], ["Balcony", "line 3 of the tomatoes"])
        XCTAssertFalse(search.onlyHere)

        let brought = try await PuckChatSearch.bring(old)
        let session = try XCTUnwrap(brought)
        let again = try await PuckChatSearch.bring(old)
        XCTAssertEqual(again, session)
        let rows = await ChatStore.shared.loadMessages(sessionId: session)
        XCTAssertEqual(rows.count, 620, "every message once")
        let chats = await ChatStore.shared.listSessions().filter { $0.title == "Balcony" }
        XCTAssertEqual(chats.count, 1)
        XCTAssertLessThan(try XCTUnwrap(chats.first).updatedAt.timeIntervalSince1970, Double(now - 800_000), "it keeps its place in the list")

        let exported = await PuckChatSearch.export(session)
        let text = try String(contentsOf: XCTUnwrap(exported), encoding: .utf8)
        XCTAssertTrue(text.hasPrefix("Balcony\n\n"))
        for n in [0, 1, 299, 300, 619] { XCTAssertTrue(text.contains("\nline \(n) of the tomatoes\n"), "\(n)") }
        let locked = await PuckChatSearch.export(session, locked: { _ in true })
        XCTAssertNil(locked)
    }
}
