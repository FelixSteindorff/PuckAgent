//
//  NanoMuseSync.swift
//  nanoMuse
//
//  Contract C7, display rules C8: the account's conversations are the same
//  on every device. This is the client: a side table that gives each local
//  session a `cid` (upstream's schema is not touched), a push of the
//  person's line when it is sent and of the final assistant text when the
//  turn ends, a pull on launch, foreground, the hub's `sync` frame and every
//  minute, and the one-main-chat rule. The whole eligible history goes up
//  on sign-in (oldest first, 200 a POST, the first conversation included);
//  what comes down is inserted into the chat by time, deduplicated by `mid`,
//  and shown as the other device's bubble with a "From {device}" caption.
//  Pulled side conversations are ordinary chats here. Files and images stay
//  where they were made; only their names and sizes travel.
//  C9: "Also sync side chats" is on by default for each device. When
//  turned off, only the main goes up, the pull asks `scope=main`, side rows that
//  still arrive are ignored. Switching it on pulls everything once
//  (`since=0&scope=all&tail=300`, idempotent) and the side chats go up with
//  the next push. The first pull of a table is `since=0&tail=300`: the last
//  300 texts in scope, not the whole history. Presence — "{device}
//  is working…" — is NanoMusePresence; this file tells it when a turn's
//  user line has been pushed and when the turn's end has.
//  C10 (0.1.39): a conversation belongs to the account that first pushed or
//  pulled it — the table that maps it is that account's, and every account
//  that ever synced on this phone keeps its table (`Tables`). Signed in as B,
//  the lists show B's and the unowned conversations, the push takes the same
//  (an unowned one becomes B's with its first push), and A's stay on the
//  phone, hidden, until A is back. A different account than last time starts
//  its table's cursor over (a `tail` pull) and clears presence. Signed out,
//  everything on the phone shows and nothing moves. Accounts are told apart
//  by the relay's opaque `account.id`, never by the identifier.
//  Relay: GET/PUT /v1/sync/state, GET/POST /v1/sync/changes,
//  DELETE /v1/sync/conversations/{cid}, DELETE /v1/sync/changes.
//

import CryptoKit
import Foundation
import SwiftUI
import UIKit

extension Notification.Name {
    /// A main conversation arrived from another device while this phone's main chat was still a
    /// draft; the object is the local session id the shell should show as the main chat.
    static let nanoMuseMainChatAdopt = Notification.Name("nanoMuseMainChatAdopt")
    /// C10: the signed-in account is not the one the tables were open for; the object is the
    /// new account's key. The lists re-read, the main chat re-resolves.
    static let nanoMuseAccountSwitched = Notification.Name("nanoMuseAccountSwitched")
}

@MainActor
final class NanoMuseSync: ObservableObject {
    static let shared = NanoMuseSync()

    // MARK: - Side table

    typealias Entry = NanoMuseSyncEntry

    struct PendingAttachment: Codable {
        var name: String
        var mime: String
        var size: Int
        var sha256: String?
        /// A recording of a voice message: its length, and whether it was deleted.
        var seconds: Double?
        var gone: Bool?
        /// What a document calls itself (relay 0.43).
        var title: String?

        /// The words of its link in the chat. The title is somebody else's text, so it brings no
        /// Markdown with it.
        var linkLabel: String {
            let own = (title ?? "").components(separatedBy: CharacterSet(charactersIn: "[]<>`*\\").union(.controlCharacters)).joined()
                .trimmingCharacters(in: .whitespaces)
            return own.isEmpty ? name.replacingOccurrences(of: "[", with: "").replacingOccurrences(of: "]", with: "") : String(own.prefix(100))
        }
    }

    /// A pulled text that could not be written yet (its chat was running a turn here).
    struct Pending: Codable {
        var mid: String
        var cid: String
        var role: String
        var text: String
        var createdAt: Int
        var deviceName: String
        var attachments: [PendingAttachment]?
        /// Written by the account's server: the answers of this very chat, so no "From …" on them.
        var fromServer: Bool?
    }

    /// An answer the server handed over directly, ready for the chat and the store.
    struct Answer {
        let mid: String
        let text: String
        let parts: [ContentPart]
        let cid: String?
    }

    private struct Store: Codable {
        /// The account the table belongs to; another account starts from an empty one.
        var account = ""
        var cursor = 0
        /// A main-only cursor can pass side-chat edits while this device has opted out.
        var cursorIncludesSides: Bool?
        var sideCursor: Int?
        /// Local session id → entry.
        var entries: [String: Entry] = [:]
        /// The cid every device's main chat shares, once known.
        var mainCid: String?
        /// Conversations deleted locally whose tombstone has not reached the relay yet.
        var pendingDeletes: [String] = []
        /// Whether this table has pulled at least once: a push waits for that (C8 — a device that
        /// has never pulled pulls first, so its main joins the account's instead of racing it).
        var pulled = false
        /// Message id (lowercase) → the name of the device it was written on, for the texts
        /// that came down from elsewhere (the bubble's "From {device}").
        var remoteMids: [String: String] = [:]
        /// Pulled texts waiting for their chat to finish a turn here.
        var deferred: [Pending] = []
        /// C10: the local session the Chat tab showed when this account was last signed in, so
        /// the same chat is the main one again when it comes back.
        var mainSession: String?
        /// The person's thumbs on replies, and those the relay has not heard of yet.
        var votes = NanoMuseReplyVotes()
        /// Message id → the addresses in it a picture may be loaded from without being asked (PuckPictures).
        var pictures: [String: [String]] = [:]
        /// Answer id → the model that gave it and the one that was asked, when those are two (PuckStandIn).
        var stoodIn: [String: [String: String]]?
        /// Message id → what it answers (PuckReply).
        var replies: [String: PuckReplyTo]?
        /// The questions that are open (PuckQuestion).
        var asked: PuckAskedBook?

        init(account: String = "") {
            self.account = account
        }

        /// The 0.1.36 table has none of the C8 fields; they default rather than fail the decode
        /// (a failed decode would mean a fresh table — and every conversation pushed again under new cids).
        init(from decoder: Decoder) throws {
            let c = try decoder.container(keyedBy: CodingKeys.self)
            account = try c.decodeIfPresent(String.self, forKey: .account) ?? ""
            cursor = try c.decodeIfPresent(Int.self, forKey: .cursor) ?? 0
            cursorIncludesSides = try c.decodeIfPresent(Bool.self, forKey: .cursorIncludesSides)
            sideCursor = try c.decodeIfPresent(Int.self, forKey: .sideCursor)
            entries = try c.decodeIfPresent([String: Entry].self, forKey: .entries) ?? [:]
            mainCid = try c.decodeIfPresent(String.self, forKey: .mainCid)
            pendingDeletes = try c.decodeIfPresent([String].self, forKey: .pendingDeletes) ?? []
            pulled = try c.decodeIfPresent(Bool.self, forKey: .pulled) ?? (cursor > 0)
            remoteMids = try c.decodeIfPresent([String: String].self, forKey: .remoteMids) ?? [:]
            deferred = try c.decodeIfPresent([Pending].self, forKey: .deferred) ?? []
            mainSession = try c.decodeIfPresent(String.self, forKey: .mainSession)
            votes = try c.decodeIfPresent(NanoMuseReplyVotes.self, forKey: .votes) ?? NanoMuseReplyVotes()
            pictures = try c.decodeIfPresent([String: [String]].self, forKey: .pictures) ?? [:]
            stoodIn = try c.decodeIfPresent([String: [String: String]].self, forKey: .stoodIn)
            replies = try c.decodeIfPresent([String: PuckReplyTo].self, forKey: .replies)
            asked = try c.decodeIfPresent(PuckAskedBook.self, forKey: .asked)
        }
    }

    /// C10: every account's table, by account key. The one signed in is `store` (and its copy
    /// here is refreshed on every save); the others wait, and say which sessions are theirs.
    private struct Tables: Codable {
        var stores: [String: Store] = [:]
        /// The key of the account the tables were last open for ("" before the first sign-in).
        var current = ""
    }

    private enum Keys {
        /// The local switch (Data controls). Default on, as the contract says.
        static let enabled = "nanomuse.sync.enabled"
        /// Multi-device media/screenshot sync switch. Default on.
        static let mediaEnabled = "nanomuse.sync.media"
        /// C9: "Also sync side chats", per device. Default on.
        static let sideChats = "nanomuse.sync.sidechats"
    }

    static let pushLimit = 200
    static let maxSyncMediaBytes = 16 * 1024 * 1024
    static let maxTurnScreenshots = 4
    /// C9: how many texts in the selected scope a first (or switch-on) pull asks for.
    static let tail = 300

    // MARK: - Observable state

    @Published private(set) var syncing = false
    @Published private(set) var lastError: String?
    /// What the relay says about the account's switch; nil until asked.
    @Published private(set) var serverEnabled: Bool?
    /// What the relay says about multi-device media sync; nil until asked.
    @Published private(set) var serverMediaEnabled: Bool?
    @Published private(set) var conversationCount = 0
    @Published private(set) var messageCount = 0
    /// Bumped when the side table changes, so the drawer's badges re-read.
    @Published private(set) var revision = 0

    private var store = Store()
    /// C10: the other accounts' tables (and the current one's last saved copy).
    private var tables = Tables()
    private var loaded = false
    private var started = false
    private var inForeground = false
    private var pulling = false
    private var pushing = false
    private var clearing = false
    private var pullAgain = false
    private var pushAgain = false
    private var pushDebounce: Task<Void, Never>?
    private var pullTimer: Timer?
    /// 401: nothing more until the account changes.
    private var haltedAccount: String?
    private var observers: [NSObjectProtocol] = []
    /// A callback from an earlier account or sync setting must not update the new table.
    private var generation = 0

    private init() {}

    // MARK: - Switch

    /// The local switch; the relay's own is `serverEnabled`.
    var enabled: Bool {
        get { UserDefaults.standard.object(forKey: Keys.enabled) == nil ? true : UserDefaults.standard.bool(forKey: Keys.enabled) }
        set { UserDefaults.standard.set(newValue, forKey: Keys.enabled) }
    }

    /// Multi-device media/screenshot sync switch; default on.
    var mediaEnabled: Bool {
        get { UserDefaults.standard.object(forKey: Keys.mediaEnabled) == nil ? true : UserDefaults.standard.bool(forKey: Keys.mediaEnabled) }
        set { UserDefaults.standard.set(newValue, forKey: Keys.mediaEnabled) }
    }

    /// C9: existing devices keep an explicit choice, including an opt-out on an older build.
    static func readSideChats(from defaults: UserDefaults) -> Bool {
        defaults.object(forKey: Keys.sideChats) == nil || defaults.bool(forKey: Keys.sideChats)
    }

    var sideChats: Bool {
        get { Self.readSideChats(from: .standard) }
        set { UserDefaults.standard.set(newValue, forKey: Keys.sideChats) }
    }

    /// The side-chat switch: on → one pull of everything (idempotent — what is here already is
    /// known by mid), then this phone's side chats go up with the next push. Off → the pushes
    /// and pulls narrow to the main; what came down stays, as ordinary chats.
    func setSideChats(_ on: Bool) {
        guard on != sideChats else { return }
        generation += 1
        load()
        store.cursorIncludesSides = false
        save()
        sideChats = on
        revision += 1
        if active { pull() }
    }

    /// A fresh install needs just the tail. On opt-in, the tail may omit prior deletions or
    /// even a new main turn, so replay the outstanding changes before advancing the cursor.
    static func pullPlan(cursor: Int, sideCursor: Int?, sideChats: Bool, cursorIncludesSides: Bool?) ->
        (since: Int, tail: Int?, replayFrom: Int?) {
        let widened = sideChats && cursorIncludesSides != true && cursor > 0
        if widened { return (0, tail, sideCursor ?? cursor) }
        if cursor == 0 { return (0, tail, nil) }
        return (cursor, nil, nil)
    }

    /// The query a pull makes. `tail` is asked on a table's first pull (cursor 0) and on the
    /// switch-on pull; otherwise the pull is incremental.
    nonisolated static func pullPath(since: Int, sideChats: Bool, tail: Int? = nil) -> String {
        var path = "/v1/sync/changes?since=\(since)&limit=500&scope=\(sideChats ? "all" : "main")"
        if let tail { path += "&tail=\(tail)" }
        return path
    }

    /// The chat on this phone that is one of the account's conversations, when it is here and shown.
    func session(forCid cid: String) -> String? {
        if !loaded { load() }
        return store.entries.first { $0.value.cid == cid && shows($0.key) }?.key
    }

    /// The cid of a mapped session, for presence; nil for a draft or an unmapped chat.
    func cid(for sessionId: String) -> String? {
        if !loaded { load() }
        return store.entries[sessionId]?.cid
    }

    /// The cids of those of these chats that the account shares; nil until its chats are read here.
    func cids(of sessions: Set<String>) -> [String]? {
        if !loaded { load() }
        guard loaded, store.account == accountKey else { return active ? nil : [] }
        return sessions.compactMap { store.entries[$0]?.cid }.sorted()
    }

    /// Whether a conversation of `kind` is this device's business under the switch.
    nonisolated static func takes(kind: String, sideChats: Bool) -> Bool {
        kind == "main" || sideChats
    }

    var active: Bool {
        !clearing && NanoMuseCloud.isSignedIn && enabled && haltedAccount != accountKey
    }

    /// C10: the key a table is filed under — the relay's opaque `account.id`; the 0.1.38 key
    /// (the hint, or the key's tail) only for a relay that sends no id. "" when signed out.
    private var accountKey: String {
        Self.accountKey(id: NanoMuseCloud.account?.id, hint: NanoMuseCloud.account?.hint, apiKey: NanoMuseCloud.apiKey)
    }

    /// What 0.1.38 filed the one table under, to find it again the first time after the update.
    private var legacyAccountKey: String {
        Self.accountKey(id: nil, hint: NanoMuseCloud.account?.hint, apiKey: NanoMuseCloud.apiKey)
    }

    /// The table's key for an account: its id when the relay gave one, else the hint, else the
    /// key's last eight characters; "" for none of the three (signed out).
    nonisolated static func accountKey(id: String?, hint: String?, apiKey: String?) -> String {
        if let id, !id.isEmpty { return id }
        if let hint, !hint.isEmpty { return hint }
        if let apiKey, !apiKey.isEmpty { return String(apiKey.suffix(8)) }
        return ""
    }

    /// C10, rule 2: whether a session is shown and pushed under the signed-in account — one no
    /// account has synced yet, or one of the current account's. Signed out, everything shows.
    nonisolated static func visible(owner: String?, current: String) -> Bool {
        current.isEmpty || owner == nil || owner == current
    }

    // MARK: - C10: whose conversation

    /// The account a session belongs to — the one whose table maps it (it was pushed to or
    /// pulled from that account); nil for a session no account has synced.
    func owner(of sessionId: String) -> String? {
        if !loaded { load() }
        if store.entries[sessionId] != nil { return store.account }
        for (key, table) in tables.stores where key != store.account && table.entries[sessionId] != nil { return key }
        return nil
    }

    /// Whether the lists show this session right now: C10 (`visible(owner:current:)` over the
    /// sync tables) and C12 (the owner row, `NanoMuseAccountData.shows`) both agree, and it is
    /// not the feed's working conversation, which is the agent's and no chat of the person's.
    func shows(_ sessionId: String) -> Bool {
        !NanoMuseFeedFlow.isFeedSession(sessionId)
            && Self.visible(owner: owner(of: sessionId), current: accountKey) && NanoMuseAccountData.shared.shows(sessionId)
    }

    /// C12: the account's table goes with its chats (a sign-out without *Keep*, *Delete
    /// account*): a later sign-in starts a fresh table rather than reading the missing
    /// sessions as deletions and tombstoning them on the account's other devices.
    func dropTable(for account: String) {
        load()
        guard loaded, !account.isEmpty else { return }
        tables.stores.removeValue(forKey: account)
        if store.account == account {
            generation += 1
            store = Store(account: account)
            NanoMuseFeedback.shared.show([:])
            PuckQuestions.shared.show([:])
            pushDebounce?.cancel()
        }
        guard let data = try? JSONEncoder().encode(tables) else { return }
        try? data.write(to: Self.tablesURL, options: .atomic)
        revision += 1
    }

    /// The sessions the lists show: `shows` over a list.
    func visible(_ sessions: [ChatSession]) -> [ChatSession] {
        sessions.filter { shows($0.id) }
    }

    /// The local session the Chat tab showed when the current account was last signed in, if
    /// it is remembered (set when the account was switched away from).
    var rememberedMainSession: String? {
        if !loaded { load() }
        return store.mainSession
    }

    /// NanoMuseCloud signed an account in or out: the tables are re-filed now rather than at
    /// the next push, so the lists and the main chat follow at once. Signed in, the account's
    /// chats come down now (Android's `ConversationSync.signedIn`): before, nothing pulled
    /// until the app was sent to the background and back or a session changed, so a fresh
    /// sign-in sat on an empty draft while the other device's main chat waited on the relay.
    func accountChanged() {
        generation += 1
        load()
        if accountKey.isEmpty {
            // signed out: what the relay said about the account's conversations is forgotten and
            // the lists show everything on the phone again; the table waits for an account
            NanoMusePresence.shared.reset()
            revision += 1
            NotificationCenter.default.post(name: .sessionDidUpdate, object: nil)
            return
        }
        signedIn()
    }

    /// A new key for the signed-in account: the stop after a 401 is over, whatever account the
    /// key is for (signing in again as the same account used to stay halted until the app was
    /// killed), the tail comes down, the minute pull starts, and this phone's own history
    /// follows (the pull schedules the push).
    private func signedIn() {
        haltedAccount = nil
        guard started, active else { return }
        pull()
        if inForeground { startPullTimer() }
    }

    /// The signed-in account is not the one `store` is for: file the current table, take the
    /// account's own (re-keyed from the 0.1.38 key when that is how it was filed) or a fresh
    /// one, start its cursor over (rule 4), clear presence, tell the lists and the main chat.
    private func activate(_ key: String) {
        let previous = tables.current
        if !previous.isEmpty {
            store.mainSession = Self.localMainSessionId()
            tables.stores[previous] = store
        }
        let legacyKey = legacyAccountKey
        var next: Store
        if let own = tables.stores[key] {
            next = own
        } else if !legacyKey.isEmpty, legacyKey != key, let legacy = tables.stores.removeValue(forKey: legacyKey) {
            next = legacy
        } else {
            next = Store(account: key)
        }
        next.account = key
        // the cursor over: the next pull is the tail pull, and the push waits for it
        next.cursor = 0
        next.sideCursor = nil
        next.cursorIncludesSides = nil
        next.pulled = false
        store = next
        tables.current = key
        tables.stores[key] = next
        save()
        generation += 1
        if haltedAccount != key { haltedAccount = nil }
        NanoMusePresence.shared.reset()
        // the lists and the Chat tab: off the view update that may have asked for the table
        Task { @MainActor [self] in
            revision += 1
            NotificationCenter.default.post(name: .nanoMuseAccountSwitched, object: key)
            NotificationCenter.default.post(name: .sessionDidUpdate, object: nil)
        }
    }

    // MARK: - Lifecycle

    /// Called once from the app root: load the table, watch the app's life, pull.
    func start() {
        guard !started else { return }
        started = true
        load()
        let center = NotificationCenter.default
        observers.append(center.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in
                NanoMuseHub.shared.wake()
                self?.foregrounded()
            }
        })
        observers.append(center.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in self?.backgrounded() }
        })
        observers.append(center.addObserver(forName: .sessionDidUpdate, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in self?.schedulePush() }
        })
        foregrounded()
    }

    private func foregrounded() {
        inForeground = true
        guard active else { return }
        pull()
        startPullTimer()
    }

    /// The minute pull while the app is in front (contract C7: at launch, on the hub's `sync` frame, and once a minute).
    private func startPullTimer() {
        pullTimer?.invalidate()
        pullTimer = Timer.scheduledTimer(withTimeInterval: 60, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.pull() }
        }
    }

    private func backgrounded() {
        inForeground = false
        pullTimer?.invalidate()
        pullTimer = nil
        pushDebounce?.cancel()
        pushDebounce = nil
        guard active else { return }
        push()
    }

    /// The hub heard `{"type":"sync","what":"conversations","cursor":N,"from":id}`.
    func onHubFrame(_ frame: [String: Any]) {
        guard (frame["what"] as? String ?? "conversations") == "conversations" else { return }
        if let from = frame["from"] as? String, from == NanoMuseHub.shared.deviceId { return }
        let cursor = (frame["cursor"] as? Int) ?? Int((frame["cursor"] as? Double) ?? 0)
        if cursor > store.cursor { pull() }
    }

    // MARK: - Hooks from the chat

    /// A turn finished in `session` (the real id, or a draft id that is not a session yet).
    func turnFinished(session: String) {
        guard !session.hasPrefix(NanoMuseMainChat.draftPrefix) else { return }
        schedulePush()
        // Texts that arrived while this chat was busy go in once the activity tracker has let go.
        if !store.deferred.isEmpty {
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 1_500_000_000)
                await self.flushDeferred()
            }
        }
    }

    /// The person's line is stored and the account's server works on it: the line goes up for the
    /// other devices, and the server is the one that says who is at work.
    func messageWritten(session: String) {
        guard active, !session.hasPrefix(NanoMuseMainChat.draftPrefix) else { return }
        pushDebounce?.cancel()
        pushDebounce = nil
        push()
    }

    /// What names this chat on the server: its id in the synced chats, given now when it has none.
    func conversation(for sessionId: String) async -> (cid: String, kind: String, title: String) {
        load()
        let session = await ChatStore.shared.getSession(sessionId)
        let title = session?.title ?? ""
        if let entry = store.entries[sessionId] { return (entry.cid, entry.kind, title) }
        guard let session else { return (sessionId.lowercased(), "side", title) }
        let entry = ensureEntry(for: session, isMain: sessionId == ownMainSessionId())
        save()
        return (entry.cid, entry.kind, title)
    }

    /// The server's answer with its files fetched and its pictures in place.
    func prepareAnswer(mid: String, text: String, attachments: [[String: Any]], session: String) async -> Answer {
        load()
        let cid = store.entries[session]?.cid
        let id = mid.isEmpty ? UUID().uuidString.lowercased() : mid
        let pending = Pending(
            mid: id, cid: cid ?? "", role: "assistant", text: text, createdAt: Int(Date().timeIntervalSince1970),
            deviceName: "", attachments: Self.attachments(from: attachments), fromServer: true
        )
        let ready = await rendered(pending, for: session)
        return Answer(mid: id, text: ready.text, parts: ready.parts, cid: cid)
    }

    /// The answer into the store under the id it has on every device, so the pull that brings
    /// it again finds it there. False when there was nothing to write or it is there already.
    func writeAnswer(_ answer: Answer, session: String) async -> Bool {
        guard !answer.text.isEmpty, await ChatStore.shared.loadSingleMessage(id: answer.mid) == nil else { return false }
        await ChatStore.shared.appendMessage(RawMessage(
            id: answer.mid, sessionId: session, role: .assistant, parts: answer.parts, createdAt: Date()
        ))
        if let cid = answer.cid, store.entries[session]?.cid == cid {
            store.entries[session]?.knownMids.insert(answer.mid)
            store.deferred.removeAll { $0.mid == answer.mid }
            save()
        }
        return true
    }

    /// The device a pulled text was written on — the bubble's "From {device}" — or nil for this
    /// phone's own. Cheap: a dictionary lookup, read for every row the chat lays out.
    func fromDevice(mid: String) -> String? {
        if !loaded { load() }
        guard let name = store.remoteMids[mid.lowercased()] else { return nil }
        return name.isEmpty ? AppLocalized("A device") : name
    }

    /// The chat was renamed (or otherwise changed) — push soon.
    func conversationChanged(_ sessionId: String) {
        schedulePush()
    }

    /// The chat is about to be deleted locally: remember its cid for the tombstone.
    func conversationWillBeDeleted(_ sessionId: String) {
        NanoMuseServerChat.shared.forget(session: sessionId)
        load()
        guard let entry = store.entries[sessionId] else { return }
        // #1041: never tombstone the shared main chat (or side chats while side-chat sync is off).
        if entry.kind == "main" || sessionId == ownMainSessionId() { return }
        if entry.kind == "side" && !sideChats { return }
        store.entries.removeValue(forKey: sessionId)
        store.pendingDeletes.append(entry.cid)
        save()
        schedulePush()
    }

    /// The device a synced chat came from, for the drawer's "From Pixel 8"; nil for this phone's own.
    func originDeviceName(for sessionId: String) -> String? {
        _ = revision
        load()
        guard let entry = store.entries[sessionId], let id = entry.fromDevice, id != NanoMuseHub.shared.deviceId else { return nil }
        if let live = NanoMuseHub.shared.others.first(where: { $0.id == id }) { return live.name }
        return entry.fromDeviceName
    }

    // MARK: - Data controls

    /// Reads the relay's switch and counts.
    func refreshState() async {
        guard NanoMuseCloud.isSignedIn, let token = NanoMuseCloud.apiKey else { return }
        let epoch = generation
        do {
            let reply = try await NanoMuseCloud.call("GET", "/v1/sync/state", body: nil, token: token)
            guard generation == epoch else { return }
            apply(state: reply)
            lastError = nil
        } catch {
            if generation == epoch { note(error) }
        }
    }

    /// The switch: off → the relay deletes everything and this phone stops; on → an empty store,
    /// this phone's conversations go up again.
    func setEnabled(_ on: Bool) async {
        generation += 1
        enabled = on
        guard NanoMuseCloud.isSignedIn, let token = NanoMuseCloud.apiKey else { return }
        let epoch = generation
        do {
            let reply = try await NanoMuseCloud.call("PUT", "/v1/sync/state", body: ["enabled": on], token: token)
            guard generation == epoch else { return }
            apply(state: reply)
            lastError = nil
            if on {
                load()
                for key in store.entries.keys { store.entries[key]?.requestBackfill() }
                // The relay's store is empty again: pull first (the cursor keeps counting), then
                // everything this phone has goes up — the full backfill, oldest first.
                store.pulled = false
                save()
                foregrounded()
            } else {
                pullTimer?.invalidate()
                pullTimer = nil
            }
        } catch {
            if generation == epoch { note(error) }
        }
    }

    /// Multi-device media/screenshot sync toggle (independent of synced chat text).
    func setMediaEnabled(_ on: Bool) async {
        mediaEnabled = on
        revision += 1
        guard NanoMuseCloud.isSignedIn, let token = NanoMuseCloud.apiKey else { return }
        let epoch = generation
        do {
            let reply = try await NanoMuseCloud.call("PUT", "/v1/sync/state", body: ["media_enabled": on], token: token)
            guard generation == epoch else { return }
            apply(state: reply)
            lastError = nil
        } catch {
            if generation == epoch { note(error) }
        }
    }

    /// "Delete synced conversations": the store is wiped, the switch stays.
    func deleteSynced() async {
        guard !clearing, NanoMuseCloud.isSignedIn, let token = NanoMuseCloud.apiKey else { return }
        load()
        clearing = true
        defer { clearing = false }
        generation += 1
        pushDebounce?.cancel()
        let epoch = generation
        do {
            _ = try await NanoMuseCloud.call("DELETE", "/v1/sync/changes", body: nil, token: token)
            guard generation == epoch else { return }
            conversationCount = 0
            messageCount = 0
            lastError = nil
            // Keep the receipts. Only new messages should recreate a cleared chat.
            store.deferred.removeAll()
            store.pendingDeletes.removeAll()
            save()
        } catch {
            if generation == epoch { note(error) }
        }
    }

    private func apply(state reply: [String: Any]) {
        if let on = reply["enabled"] as? Bool {
            serverEnabled = on
            enabled = on
        }
        if let mediaOn = reply["media_enabled"] as? Bool {
            serverMediaEnabled = mediaOn
            mediaEnabled = mediaOn
        }
        if let counts = reply["counts"] as? [String: Any] {
            conversationCount = (counts["conversations"] as? Int) ?? 0
            messageCount = (counts["messages"] as? Int) ?? 0
        }
        // C9: who is at work on what, as the relay remembers it (unexpired only).
        if let working = reply["working"] as? [[String: Any]] { NanoMusePresence.shared.apply(list: working) }
    }

    // MARK: - Push

    private func schedulePush() {
        guard active else { return }
        // Signed in since the last foreground: the minute pull starts now.
        if inForeground, pullTimer == nil { foregrounded() }
        pushDebounce?.cancel()
        pushDebounce = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: 2_000_000_000)
            guard !Task.isCancelled else { return }
            self?.push()
        }
    }

    /// Everything the relay does not have yet: new or changed conversations, new texts, tombstones.
    func push() {
        guard active, let token = NanoMuseCloud.apiKey else { return }
        load()
        // A table that never pulled pulls first: the account's main may already exist, and our
        // main must join it rather than race it. The pull schedules this push when it is done.
        guard loaded, store.account == accountKey else { return }
        if pulling { return } // a successful pull schedules a push
        guard store.pulled, !sideChats || store.cursorIncludesSides == true else { pull(); return }
        if pushing { pushAgain = true; return }
        let epoch = generation
        pushing = true
        syncing = true
        Task { @MainActor [self] in
            defer {
                pushing = false
                syncing = pulling
                if pushAgain { pushAgain = false; schedulePush() }
                if pullAgain { pullAgain = false; pull() }
            }
            guard generation == epoch, active else { return }
            do {
                try await pushTombstones(token: token)
                guard generation == epoch else { return }
                try await pushChanges(token: token)
                guard generation == epoch else { return }
                try await pushVotes(token: token)
                guard generation == epoch else { return }
                lastError = nil
            } catch {
                if generation == epoch { note(error) }
            }
        }
    }

    /// The person rated a reply here: kept, and told to the other devices with the next push.
    func rate(_ mid: String, _ vote: NanoMuseReplyVotes.Vote?) {
        load()
        store.votes.set(mid, vote)
        save()
        schedulePush()
    }

    /// What the server said about the pictures of an answer; nothing when it is an older one.
    func learnPictures(_ raw: Any?, of mid: String) {
        guard !mid.isEmpty, let list = raw as? [String], !list.isEmpty else { return }
        load()
        guard store.pictures[mid.lowercased()] != list else { return }
        store.pictures[mid.lowercased()] = list
        save()
    }

    func pictures(of mid: String) -> [String] {
        if !loaded { load() }
        return store.pictures[mid.lowercased()] ?? []
    }

    func learnStoodIn(_ raw: Any?, of mid: String) {
        guard !mid.isEmpty, let names = raw as? [String: String], names["model"]?.isEmpty == false else { return }
        load()
        store.stoodIn = (store.stoodIn ?? [:]).merging([mid.lowercased(): names]) { $1 }
        save()
    }

    func stoodIn(_ mid: String) -> [String: String]? {
        if !loaded { load() }
        return store.stoodIn?[mid.lowercased()]
    }

    func learnReply(_ about: PuckReplyTo?, of mid: String) {
        guard let about, !mid.isEmpty else { return }
        load()
        // What is known here may be more than the relay keeps of it.
        guard store.replies?[mid.lowercased()] == nil else { return }
        store.replies = (store.replies ?? [:]).merging([mid.lowercased(): about]) { $1 }
        save()
    }

    /// A message that is a question, as long as the relay or the server calls it open.
    func learnQuestion(_ raw: Any?, of mid: String, in session: String, at: Double) {
        guard let question = PuckAsked(raw, mid: mid, at: at) else { return }
        changeQuestions { $0.ask(question, in: session) }
    }

    /// The person wrote in this chat, which closes its question.
    func said(in session: String, at: Double? = nil) { changeQuestions { $0.said(in: session, at: at) } }

    private func changeQuestions(_ edit: (inout PuckAskedBook) -> Void) {
        load()
        var book = store.asked ?? PuckAskedBook()
        edit(&book)
        guard book != store.asked ?? PuckAskedBook() else { return }
        store.asked = book
        save()
    }

    func replyTo(_ mid: String) -> PuckReplyTo? {
        if !loaded { load() }
        return store.replies?[mid.lowercased()]
    }

    /// The thumbs, after the texts they belong to. A relay before 0.36 has no such call and takes none.
    private func pushVotes(token: String) async throws {
        let epoch = generation
        let votes = store.votes.next
        guard !votes.isEmpty else { return }
        var unknown = Set<String>()
        do {
            let reply = try await NanoMuseCloud.call("POST", "/v1/sync/feedback", body: [
                "device": NanoMuseHub.shared.deviceId,
                "feedback": votes.map { ["mid": $0.key, "vote": $0.value.vote, "reason": $0.value.reason, "at": $0.value.at] as [String: Any] },
            ], token: token)
            unknown = Set((reply["rejected"] as? [[String: Any]] ?? []).filter { $0["reason"] as? String == "unknown_mid" }.compactMap { $0["mid"] as? String })
        } catch let error as NanoMuseCloudError where error.status == 404 || error.status == 405 {}
        guard generation == epoch else { return }
        store.votes.sent(votes, unknown: unknown)
        save()
    }

    private func pushTombstones(token: String) async throws {
        guard sideChats, !store.pendingDeletes.isEmpty else { return }
        let epoch = generation
        for cid in store.pendingDeletes {
            do {
                _ = try await NanoMuseCloud.call("DELETE", "/v1/sync/conversations/\(cid)", body: nil, token: token)
            } catch let error as NanoMuseCloudError where error.status == 404 {
                // already gone
            }
            guard generation == epoch else { return }
            store.pendingDeletes.removeAll { $0 == cid }
            save()
        }
    }

    /// The wire timestamp is in whole seconds. Keep sub-second precision locally, so a
    /// reply written in the same second as its question triggers a second scan.
    nonisolated static func localStamp(_ date: Date) -> Int {
        Int(date.timeIntervalSince1970 * 1_000_000)
    }

    /// Both arrays have their own limit. Send the parents first, then their children.
    static func pushBatches(conversations: Int, messages: Int) -> [(parents: Range<Int>, rows: Range<Int>)] {
        var batches: [(parents: Range<Int>, rows: Range<Int>)] = []
        var parent = 0
        var row = 0
        while parent < conversations || row < messages {
            let end = min(parent + pushLimit, conversations)
            let next = end == conversations ? min(row + pushLimit, messages) : row
            batches.append((parent..<end, row..<next))
            parent = end
            row = next
        }
        return batches
    }

    private func pushChanges(token: String, restoring: Set<String> = [], canRedirect: Bool = true) async throws {
        let epoch = generation
        // Oldest first (C8): a sign-in backfills the whole history in the order it happened, the
        // first conversation at the head.
        let every = await eligibleSessions().sorted { $0.createdAt < $1.createdAt }
        guard generation == epoch else { return }
        let mainId = ownMainSessionId()
        let alive = Set(every.map(\.id))
        // C9: with the side-chat switch off only the main chat goes up — the one mapped as main,
        // or the shell's main when it has no entry yet. The side chats stay this phone's.
        // C10, rule 3: another account's conversations never go up under this one — only the
        // current account's and the unowned (which become this account's with this push).
        // C12: nor the chats another account, or nobody, owns on this phone.
        let sideChats = sideChats
        let sessions = every.filter { session in
            guard Self.visible(owner: owner(of: session.id), current: store.account), NanoMuseAccountData.shared.shows(session.id) else { return false }
            return sideChats || session.id == mainId || store.entries[session.id]?.kind == "main"
        }

        // Sessions that vanished without passing through the drawer's delete (Clear-all, upstream list).
        // #1041: never auto-tombstone the shared main chat, and leave side chats alone while side-chat sync is off.
        for (id, entry) in store.entries where !alive.contains(id) {
            if entry.kind == "main" || id == mainId { continue }
            if entry.kind == "side" && !sideChats { continue }
            store.entries.removeValue(forKey: id)
            store.pendingDeletes.append(entry.cid)
        }
        if !store.pendingDeletes.isEmpty {
            save()
            try await pushTombstones(token: token)
            guard generation == epoch else { return }
        }

        var conversations: [[String: Any]] = []
        var messages: [[String: Any]] = []
        // What each message record came from, to mark it known once accepted.
        var pending: [(session: String, mid: String)] = []

        for session in sessions {
            let entry = ensureEntry(for: session, isMain: session.id == mainId)
            // The shell's main can map as side when another local session already holds the shared cid.
            guard Self.takes(kind: entry.kind, sideChats: sideChats) else { continue }
            let updated = Self.localStamp(session.updatedAt)
            if entry.needsHeader(title: session.title ?? "", restoring: restoring) {
                var record: [String: Any] = [
                    "cid": entry.cid,
                    "kind": entry.kind,
                    "created_at": Int(session.createdAt.timeIntervalSince1970),
                    "updated_at": Int(session.updatedAt.timeIntervalSince1970),
                ]
                if let title = entry.titleToSend(session.title ?? "") { record["title"] = title }
                conversations.append(record)
            }

            // Only a session that changed since its last push is read; the rest is known.
            guard entry.knownMids.isEmpty || entry.pushedUpdatedAt != updated else { continue }
            let local = await ChatStore.shared.loadMessages(sessionId: session.id)
            guard generation == epoch else { return }
            let present = Set(local.map { $0.id.lowercased() })
            // The scripted opening of an earlier version went up under such ids and was never a row here; it stays there.
            // Texts that were deleted here since the relay got them.
            for mid in entry.knownMids where !present.contains(mid) && !mid.hasPrefix("intro-") {
                messages.append(["mid": mid, "cid": entry.cid, "role": "user", "text": "", "created_at": Int(Date().timeIntervalSince1970), "deleted": true])
                pending.append((session.id, mid))
            }
            var turnMedia: [MediaRef] = []
            var uploadedShas = Set<String>()
            let uploadMedia = mediaEnabled
            for message in local.sorted(by: { $0.createdAt < $1.createdAt }) {
                let mid = message.id.lowercased()
                if message.role == .user && !message.isToolResultOnly {
                    turnMedia = []
                } else {
                    for part in message.parts {
                        switch part {
                        case .toolResult(let tr):
                            if let ref = tr.mediaRef { turnMedia.append(ref) }
                            if let snapRef = tr.snapshot?.mediaRef { turnMedia.append(snapRef) }
                        case .mediaRef(let ref) where message.role == .assistant:
                            turnMedia.append(ref)
                        default:
                            break
                        }
                    }
                }
                // What came down from another device is theirs to push, not ours.
                guard !entry.knownMids.contains(mid), store.remoteMids[mid] == nil else {
                    if message.role == .assistant { turnMedia = [] }
                    continue
                }
                let extraRefs = message.role == .assistant ? turnMedia : []
                let row = await record(
                    message,
                    sessionId: session.id,
                    cid: entry.cid,
                    extraRefs: extraRefs,
                    uploadMedia: uploadMedia,
                    uploadedShas: &uploadedShas
                )
                guard generation == epoch else { return }
                guard let record = row else { continue }
                if message.role == .assistant { turnMedia = [] }
                messages.append(record)
                pending.append((session.id, mid))
            }
        }

        // Persist newly minted conversation ids before sending so a lost acknowledgement
        // and restart retries the same parents instead of duplicating whole chats.
        if !conversations.isEmpty || !messages.isEmpty { save() }
        let headers = Set(conversations.compactMap { $0["cid"] as? String })
        var missing = Set<String>()
        var refused = Set<String>()
        for batch in Self.pushBatches(conversations: conversations.count, messages: messages.count) {
            let body: [String: Any] = [
                "device": NanoMuseHub.shared.deviceId,
                "conversations": Array(conversations[batch.parents]),
                "messages": Array(messages[batch.rows]),
            ]
            let reply = try await NanoMuseCloud.call("POST", "/v1/sync/changes", body: body, token: token)
            guard generation == epoch else { return }
            let rejected = reply["rejected"] as? [[String: Any]] ?? []
            let rejectedMids = Set(rejected.compactMap { $0["mid"] as? String })
            let absent = Set(rejected.compactMap { row -> String? in
                guard row["reason"] as? String == "unknown_cid" else { return nil }
                return row["mid"] as? String
            })
            refused.formUnion(rejected.compactMap { $0["cid"] as? String })
            missing.formUnion(Entry.missingHeaders(rejected: rejected, messages: messages[batch.rows], sent: headers))
            for index in batch.rows {
                let (session, mid) = pending[index]
                let deleted = messages[index]["deleted"] as? Bool == true
                if rejectedMids.contains(mid) && !(deleted && absent.contains(mid)) {
                    if let cid = messages[index]["cid"] as? String { refused.insert(cid) }
                    continue
                }
                if deleted {
                    store.entries[session]?.knownMids.remove(mid)
                } else {
                    store.entries[session]?.knownMids.insert(mid)
                }
            }
            if let mainId, let entry = store.entries[mainId], entry.kind == "main", store.mainCid == nil, !refused.contains(entry.cid),
               conversations[batch.parents].contains(where: { $0["cid"] as? String == entry.cid }) {
                store.mainCid = entry.cid
            }
            save()
            // Another device's main chat was there first: ours joins it.
            if let clash = rejected.first(where: { ($0["reason"] as? String) == "main_exists" }),
               let cidMain = clash["cid_main"] as? String,
               let rejectedCid = clash["cid"] as? String {
                if canRedirect, cidMain != rejectedCid,
                   let session = sessions.first(where: { store.entries[$0.id]?.cid == rejectedCid }) {
                    adoptMain(cidMain, session: session)
                    try await pushChanges(token: token, restoring: restoring, canRedirect: false)
                }
                return
            }
        }
        // Stamp pushedTitle/pushedUpdatedAt only AFTER every batch succeeded so a mid-push
        // offline error retries remaining batches instead of permanently skipping them.
        for session in sessions {
            guard let entry = store.entries[session.id], Self.takes(kind: entry.kind, sideChats: sideChats) else { continue }
            if refused.contains(entry.cid) { continue }
            store.entries[session.id]?.pushedTitle = session.title ?? ""
            store.entries[session.id]?.pushedUpdatedAt = Self.localStamp(session.updatedAt)
        }
        save()
        if !missing.isEmpty, restoring.isEmpty {
            try await pushChanges(token: token, restoring: missing, canRedirect: canRedirect)
        }
    }

    /// The relay keeps one main conversation. Retry only pending messages under its ID.
    private func adoptMain(_ cidMain: String, session: ChatSession) {
        store.mainCid = cidMain
        let mapped = store.entries.contains(where: { $0.value.cid == cidMain })
        store.entries[session.id]?.joinMain(cidMain, localTitle: session.title ?? "", alreadyMapped: mapped)
        save()
        revision += 1
    }

    /// The record for a text (and optional verified media blobs) the relay should have, or nil for what is not synced.
    private func record(
        _ message: RawMessage,
        sessionId: String,
        cid: String,
        extraRefs: [MediaRef] = [],
        uploadMedia: Bool = false,
        uploadedShas: inout Set<String>
    ) async -> [String: Any]? {
        let epoch = generation
        // A voice message goes up from the server, which has its words.
        if NanoMuseVoiceNote(message) != nil { return nil }
        if message.isToolResultOnly || message.isInternalBridge || message.id.hasPrefix(NanoMuseOutreachJournal.localPublicPrefix) { return nil }
        var text = ""
        var collectedRefs: [MediaRef] = []
        for part in message.parts {
            switch part {
            case .text(let s):
                text += text.isEmpty ? s : "\n" + s
            case .mediaRef(let ref):
                // The person's files are named in the text; the row's own picture is a copy.
                if message.role == .assistant { collectedRefs.append(ref) }
            case .toolUse:
                // An assistant step that calls a tool is not the final answer of the turn.
                if message.role == .assistant { return nil }
            case .toolResult:
                return nil
            }
        }
        if message.role == .assistant && !extraRefs.isEmpty {
            var seen = Set(collectedRefs.map(\.relativePath))
            var deduped: [MediaRef] = []
            for ref in extraRefs where !seen.contains(ref.relativePath) {
                seen.insert(ref.relativePath)
                deduped.append(ref)
            }
            collectedRefs.append(contentsOf: deduped.suffix(Self.maxTurnScreenshots))
        }
        // The model's `<system-reminder>` notes ride inside the person's text here and are
        // hidden by every screen; the other devices store the record as is, so they go before
        // the push (Android's Transcript does the same). A turn that was only a reminder, such
        // as the stop-and-continue nudge, is not a message at all.
        // So do the lists of attached files the phone keeps in the row; the files travel instead.
        let own = message.role == .user ? NanoMuseUserRow.read(message.parts) : (text: "", paths: [])
        let trimmed = message.role == .user ? own.text : RawMessage.stripSystemReminders(text).trimmingCharacters(in: .whitespacesAndNewlines)

        var seenPaths = Set<String>()
        var mediaSources: [(name: String, mime: String, fileURL: URL)] = []
        for ref in collectedRefs {
            let name = ref.originalFileName ?? (ref.relativePath as NSString).lastPathComponent
            let mime = ref.mimeType.isEmpty ? Self.inferMime(name) : ref.mimeType
            let url = ChatStore.shared.minisBaseURL.appendingPathComponent(ref.relativePath)
            seenPaths.insert(url.standardizedFileURL.path)
            mediaSources.append((name: name, mime: mime, fileURL: url))
        }
        if message.role == .assistant {
            for item in Self.extractMarkdownLocalMedia(from: trimmed, sessionId: sessionId) {
                let key = item.fileURL.standardizedFileURL.path
                if seenPaths.contains(key) { continue }
                seenPaths.insert(key)
                mediaSources.append(item)
            }
        }

        var attachments: [[String: Any]] = []
        for path in own.paths {
            // Exactly the file the server is given with the message, under the same hash.
            let ready = await Task.detached(priority: .utility) { () -> (NanoMuseUserRow.Payload, String)? in
                guard let file = try? NanoMuseUserRow.payload(path: path, session: sessionId) else { return nil }
                return (file, SHA256.hash(data: file.data).map { String(format: "%02x", $0) }.joined())
            }.value
            guard generation == epoch else { return nil }
            guard let (file, sha) = ready else {
                attachments.append(["name": (path as NSString).lastPathComponent, "mime": Self.inferMime(path)])
                continue
            }
            var a: [String: Any] = ["name": file.name, "mime": file.mime, "size": file.data.count]
            if uploadMedia, file.data.count <= Self.maxSyncMediaBytes, await Self.onRelay(sha, file, &uploadedShas) { a["sha256"] = sha }
            guard generation == epoch else { return nil }
            attachments.append(a)
        }
        for source in mediaSources {
            var a: [String: Any] = ["name": source.name, "mime": source.mime]
            if let attrs = try? FileManager.default.attributesOfItem(atPath: source.fileURL.path),
               let size = attrs[.size] as? Int {
                a["size"] = size
                if uploadMedia,
                   size > 0,
                   size <= Self.maxSyncMediaBytes,
                   Self.isSyncableMediaMime(source.mime),
                   let data = try? Data(contentsOf: source.fileURL) {
                    let mime = NanoMuseChatImageFormat.mimeType(for: data, declared: source.mime)
                    a["mime"] = mime
                    let sha = SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
                    var ok = uploadedShas.contains(sha)
                    if !ok {
                        if (try? await NanoMuseRelayMedia.hasBlob(sha)) == true {
                            ok = true
                            uploadedShas.insert(sha)
                        } else if generation == epoch, mediaEnabled,
                                  (try? await NanoMuseRelayMedia.putBlob(sha, mime: mime, data: data)) != nil {
                            ok = true
                            uploadedShas.insert(sha)
                        }
                    }
                    guard generation == epoch else { return nil }
                    if ok { a["sha256"] = sha }
                }
            }
            attachments.append(a)
        }
        guard !trimmed.isEmpty || !attachments.isEmpty else { return nil }
        var record: [String: Any] = [
            "mid": message.id.lowercased(),
            "cid": cid,
            "role": message.role.rawValue,
            "text": trimmed,
            "created_at": Int(message.createdAt.timeIntervalSince1970),
        ]
        if !attachments.isEmpty { record["attachments"] = attachments }
        if message.role == .user, let about = replyTo(message.id) { record["reply_to"] = about.kept }
        return record
    }

    private static func onRelay(_ sha: String, _ file: NanoMuseUserRow.Payload, _ uploaded: inout Set<String>) async -> Bool {
        if uploaded.contains(sha) { return true }
        if (try? await NanoMuseRelayMedia.hasBlob(sha)) != true {
            guard (try? await NanoMuseRelayMedia.putBlob(sha, mime: file.mime, data: file.data)) != nil else { return false }
        }
        uploaded.insert(sha)
        return true
    }

    private static let markdownImageRegex = try? NSRegularExpression(pattern: #"!\[([^\]]*)\]\(([^)\s]+)\)"#)

    private static func isDeviceLocalImageURL(_ rawURL: String) -> Bool {
        let lower = rawURL.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        if lower.hasPrefix("http://") || lower.hasPrefix("https://") || lower.hasPrefix("data:") { return false }
        return lower.hasPrefix("minis://")
            || lower.hasPrefix("file://")
            || lower.hasPrefix("/var/minis/")
            || lower.hasPrefix("/data/")
            || lower.hasPrefix("/storage/")
            || lower.hasPrefix("/users/")
            || lower.hasPrefix("/var/mobile/")
            || lower.hasPrefix("/private/var/")
            || lower.hasPrefix("/tmp/")
            || (lower.hasPrefix("/") && Self.isSyncableMediaMime(Self.inferMime(lower)))
    }

    nonisolated static func resolveLocalMediaURL(_ rawURL: String, sessionId: String) -> URL? {
        let trimmed = rawURL.trimmingCharacters(in: .whitespacesAndNewlines)
        let withoutQuery = trimmed.split(separator: "?", maxSplits: 1).first.map(String.init) ?? trimmed
        let fm = FileManager.default
        if withoutQuery.lowercased().hasPrefix("minis://"), let url = URL(string: withoutQuery), let host = url.host {
            let subPaths = MinisURLPathDecoding.subPathCandidates(for: url)
            for subPath in subPaths {
                let sessionCandidate = AIChatViewModel.minisPersistentBase
                    .appendingPathComponent(sessionId, isDirectory: true)
                    .appendingPathComponent(host, isDirectory: true)
                    .appendingPathComponent(subPath)
                if fm.fileExists(atPath: sessionCandidate.path) { return sessionCandidate }
                let directCandidate = ChatStore.shared.minisBaseURL
                    .appendingPathComponent(host, isDirectory: true)
                    .appendingPathComponent(subPath)
                if fm.fileExists(atPath: directCandidate.path) { return directCandidate }
            }
            return resolveMinisFileURL(url: url)
        }
        if withoutQuery.lowercased().hasPrefix("file://"), let url = URL(string: withoutQuery), url.isFileURL {
            return fm.fileExists(atPath: url.path) ? url : nil
        }
        if withoutQuery.hasPrefix("/var/minis/") {
            let suffix = String(withoutQuery.dropFirst("/var/minis/".count))
            let parts = suffix.split(separator: "/", maxSplits: 1)
            if parts.count == 2 {
                let candidate = AIChatViewModel.minisPersistentBase
                    .appendingPathComponent(sessionId, isDirectory: true)
                    .appendingPathComponent(String(parts[0]), isDirectory: true)
                    .appendingPathComponent(String(parts[1]))
                if fm.fileExists(atPath: candidate.path) { return candidate }
            }
        }
        if withoutQuery.hasPrefix("/"), fm.fileExists(atPath: withoutQuery) {
            return URL(fileURLWithPath: withoutQuery)
        }
        return nil
    }

    private static func extractMarkdownLocalMedia(from text: String, sessionId: String) -> [(name: String, mime: String, fileURL: URL)] {
        guard let regex = markdownImageRegex else { return [] }
        let ns = text as NSString
        let matches = regex.matches(in: text, range: NSRange(location: 0, length: ns.length))
        var out: [(name: String, mime: String, fileURL: URL)] = []
        for match in matches where match.numberOfRanges >= 3 {
            let rawURL = ns.substring(with: match.range(at: 2)).trimmingCharacters(in: .whitespacesAndNewlines)
            guard isDeviceLocalImageURL(rawURL),
                  let resolved = resolveLocalMediaURL(rawURL, sessionId: sessionId) else { continue }
            let name = resolved.lastPathComponent.isEmpty ? "image.png" : resolved.lastPathComponent
            let mime = inferMime(name)
            guard isSyncableMediaMime(mime) else { continue }
            out.append((name: name, mime: mime, fileURL: resolved))
        }
        return out
    }

    private static func isSyncableMediaMime(_ mime: String) -> Bool {
        let lower = mime.lowercased()
        return lower.hasPrefix("image/") || lower.hasPrefix("audio/") || lower.hasPrefix("video/")
    }

    nonisolated static func inferMime(_ name: String) -> String {
        switch (name as NSString).pathExtension.lowercased() {
        case "jpg", "jpeg": return "image/jpeg"
        case "png": return "image/png"
        case "webp": return "image/webp"
        case "gif": return "image/gif"
        case "mp4", "m4v": return "video/mp4"
        case "mov": return "video/quicktime"
        case "mp3": return "audio/mpeg"
        case "m4a": return "audio/mp4"
        case "wav": return "audio/wav"
        case "pdf": return "application/pdf"
        case "txt", "md", "csv", "log": return "text/plain"
        default: return "application/octet-stream"
        }
    }

    // MARK: - Pull

    /// The relay includes the main conversation's metadata even when side chats fill the tail.
    nonisolated static func missingHome(in reply: [String: Any]) -> String? {
        guard (reply["skipped"] as? Int ?? 0) > 0,
              let conversations = reply["conversations"] as? [[String: Any]],
              let home = conversations.first(where: { $0["kind"] as? String == "main" && $0["deleted"] as? Bool != true }),
              let cid = home["cid"] as? String else { return nil }
        let rows = reply["messages"] as? [[String: Any]] ?? []
        return rows.contains { $0["cid"] as? String == cid && $0["deleted"] as? Bool != true } ? nil : cid
    }

    private func fillingHomeTail(_ reply: [String: Any], token: String) async throws -> [String: Any] {
        guard let cid = Self.missingHome(in: reply) else { return reply }
        let epoch = generation
        let local = store.entries.first(where: { $0.value.cid == cid })?.key ?? ownMainSessionId()
        if let local, await ChatStore.shared.messageCount(sessionId: local) > 0 { return reply }
        guard generation == epoch else { return reply }
        let path = Self.pullPath(since: 0, sideChats: false, tail: Self.tail)
        let home = try await NanoMuseCloud.call("GET", path, body: nil, token: token)
        let rows = reply["messages"] as? [[String: Any]] ?? []
        let seen = Set(rows.compactMap { $0["mid"] as? String })
        let extra = (home["messages"] as? [[String: Any]] ?? []).filter {
            $0["cid"] as? String == cid && !seen.contains($0["mid"] as? String ?? "")
        }
        // Keep the original all-scope cursor. A side message may have arrived during this GET.
        var filled = reply
        filled["messages"] = extra + rows
        return filled
    }

    /// What the other devices wrote since our cursor, applied in `seq` order.
    func pull() {
        guard active, let token = NanoMuseCloud.apiKey else { return }
        if pulling || pushing { pullAgain = true; return }
        load()
        guard loaded, store.account == accountKey else { return }
        let epoch = generation
        pulling = true
        syncing = true
        Task { @MainActor [self] in
            defer {
                pulling = false
                syncing = pushing
                if pullAgain { pullAgain = false; pull() }
            }
            guard generation == epoch, active else { return }
            do {
                var more = true
                var touched = false
                let includeSides = sideChats
                var plan = Self.pullPlan(
                    cursor: store.cursor, sideCursor: store.sideCursor, sideChats: includeSides,
                    cursorIncludesSides: store.cursorIncludesSides
                )
                // An empty conversation can restore own-device rows across all pages.
                var emptyAtPullStart = Set<String>()
                while more {
                    let path = Self.pullPath(since: plan.since, sideChats: includeSides, tail: plan.tail)
                    var reply = try await NanoMuseCloud.call("GET", path, body: nil, token: token)
                    guard generation == epoch, active else { return }
                    if includeSides, !store.pulled, store.cursor == 0, plan.tail != nil {
                        reply = try await fillingHomeTail(reply, token: token)
                        guard generation == epoch, active else { return }
                    }
                    let changed = await apply(changes: reply, emptyAtPullStart: &emptyAtPullStart)
                    guard generation == epoch else { return }
                    touched = touched || changed
                    let cursor = (reply["cursor"] as? Int) ?? Int((reply["cursor"] as? Double) ?? 0)
                    if let replay = plan.replayFrom, cursor > replay {
                        // Keep the previous cursor durable until the gap is read. On a network
                        // failure, the next pull can safely replay the tail and the gap again.
                        save()
                        plan = (replay, nil, nil)
                        continue
                    }
                    store.cursor = cursor
                    store.cursorIncludesSides = includeSides
                    if includeSides { store.sideCursor = cursor }
                    save()
                    more = ((reply["more"] as? Bool) ?? false) && cursor > plan.since
                    plan = (cursor, nil, nil)
                }
                if !store.pulled {
                    store.pulled = true
                    save()
                }
                lastError = nil
                if touched {
                    revision += 1
                    NotificationCenter.default.post(name: .cloudSyncDidFetchChanges, object: nil)
                    NotificationCenter.default.post(name: .sessionDidUpdate, object: nil)
                }
                // Our own texts the relay does not have yet (first pull after sign-in, a new main cid).
                schedulePush()
            } catch {
                if generation == epoch { note(error) }
            }
        }
    }

    /// Whose history this phone shows, and whether its side chats are part of it.
    var scope: String { accountKey + (sideChats ? "" : " main") }

    /// A chat deleted on this phone that the relay has not heard of yet.
    func deletedHere(_ cid: String) -> Bool { store.pendingDeletes.contains(cid) }

    /// One conversation of the relay with everything in it, read by the search (PuckChatSearch).
    /// Returns the chat it is on this phone.
    func bring(_ page: [String: Any], of cid: String) async -> String? {
        for _ in 0..<100 where pulling || pushing { try? await Task.sleep(nanoseconds: 100_000_000) }
        guard active, !pulling, !pushing else { return nil }
        load()
        // Before the first pull the account's main chat is not settled.
        guard loaded, store.account == accountKey, store.pulled else { return nil }
        let epoch = generation
        pulling = true
        defer {
            pulling = false
            if pullAgain { pullAgain = false; pull() }
        }
        // This phone's own rows come back too: they may be gone since a new installation.
        var takesOwn = Set(store.entries.filter { $0.value.cid == cid }.map(\.key))
        let before = store.entries.first { $0.value.cid == cid }?.key
        let changed = await apply(changes: page, emptyAtPullStart: &takesOwn)
        guard generation == epoch else { return nil }
        let session = store.entries.first { $0.value.cid == cid }?.key
        if let session, changed {
            await ChatStore.shared.nmDateByMessages(session)
            if before == nil, let chat = await ChatStore.shared.getSession(session), generation == epoch {
                store.entries[session]?.pushedUpdatedAt = Self.localStamp(chat.updatedAt)
            }
            NotificationCenter.default.post(name: .cloudSyncDidFetchChanges, object: nil)
            NotificationCenter.default.post(name: .sessionDidUpdate, object: nil)
        }
        save()
        return session
    }

    /// One page. Returns true when something changed locally.
    private func apply(changes reply: [String: Any], emptyAtPullStart: inout Set<String>) async -> Bool {
        let epoch = generation
        var changed = false
        let me = NanoMuseHub.shared.deviceId
        // C10: the account's main joins the shell's main chat only when that chat is this
        // account's business — never another account's conversation still pinned to the tab
        let mainId = ownMainSessionId()
        let sideChats = sideChats

        for record in reply["conversations"] as? [[String: Any]] ?? [] {
            guard generation == epoch else { return false }
            guard let cid = record["cid"] as? String else { continue }
            let deleted = (record["deleted"] as? Bool) ?? false
            let kind = (record["kind"] as? String) ?? "side"
            let title = (record["title"] as? String).flatMap { $0.isEmpty ? nil : $0 }
            let device = record["device"] as? String
            let deviceName = record["device_name"] as? String
            let local = store.entries.first(where: { $0.value.cid == cid })
            // Even a previously mapped side chat stays untouched while the switch is off.
            guard Self.takes(kind: kind, sideChats: sideChats) else { continue }
            // Replaying an old tail must not recreate a chat deleted locally while offline.
            if store.pendingDeletes.contains(cid) { continue }

            if deleted {
                store.deferred.removeAll { $0.cid == cid }
                if let local {
                    if local.value.kind == "main" || local.key == mainId {
                        // #1041: keep the home conversation row; clear what was said in it.
                        await ChatStore.shared.deleteMessages(sessionId: local.key)
                        guard generation == epoch else { return false }
                        let session = await ChatStore.shared.getSession(local.key)
                        guard generation == epoch else { return false }
                        // A tombstone is permanent. Do not recreate an empty main
                        // or replay its scripted opening before the next local turn.
                        var next = local.value
                        next.joinMain(UUID().uuidString.lowercased(), localTitle: session?.title ?? "")
                        next.knownMids = Set(local.value.knownMids.filter { $0.hasPrefix("intro-") })
                        store.entries[local.key] = next
                    } else {
                        store.entries.removeValue(forKey: local.key)
                        await ChatStore.shared.deleteSession(local.key)
                    }
                    changed = true
                }
                guard generation == epoch else { return false }
                if store.mainCid == cid { store.mainCid = nil }
                continue
            }

            if kind == "main" {
                store.mainCid = cid
                if let local {
                    let sessionId = local.key
                    if let title, title != local.value.pushedTitle, await ChatStore.shared.getSession(sessionId)?.title != title, generation == epoch {
                        await ChatStore.shared.updateSessionTitle(sessionId, title: title, category: nil)
                        guard generation == epoch else { return false }
                        store.entries[sessionId]?.pushedTitle = title
                        changed = true
                    }
                } else if let mainId, store.entries[mainId]?.kind != "side" {
                    let session = await ChatStore.shared.getSession(mainId)
                    guard generation == epoch else { return false }
                    var own = store.entries[mainId] ?? Entry(cid: cid, kind: "main")
                    own.joinMain(cid, localTitle: title ?? session?.title ?? "")
                    store.entries[mainId] = own
                    if let title, session?.title != title {
                        await ChatStore.shared.updateSessionTitle(mainId, title: title, category: nil)
                        guard generation == epoch else { return false }
                    }
                    changed = true
                } else {
                    // No main chat here yet (a draft): the account's main becomes a session the shell adopts.
                    let session = await ChatStore.shared.createSession(modelId: Self.defaultModelId(), title: title, source: "nanomuse-sync")
                    guard generation == epoch else { return false }
                    store.entries[session.id] = Entry(cid: cid, kind: "main", fromDevice: device, fromDeviceName: deviceName, pushedTitle: title, pushedUpdatedAt: nil, knownMids: [])
                    NotificationCenter.default.post(name: .nanoMuseMainChatAdopt, object: session.id)
                    changed = true
                }
                continue
            }

            if let local {
                let sessionId = local.key
                let here = await ChatStore.shared.getSession(sessionId)?.title
                if let title, title != local.value.pushedTitle, here != title, generation == epoch,
                   !((record["title_auto"] as? Bool) ?? false) || !local.value.renamedHere(here ?? "") {
                    await ChatStore.shared.updateSessionTitle(sessionId, title: title, category: nil)
                    guard generation == epoch else { return false }
                    store.entries[sessionId]?.pushedTitle = title
                    changed = true
                }
            } else {
                let session = await ChatStore.shared.createSession(modelId: Self.defaultModelId(), title: title, source: "nanomuse-sync")
                guard generation == epoch else { return false }
                store.entries[session.id] = Entry(cid: cid, kind: "side", fromDevice: device, fromDeviceName: deviceName, pushedTitle: title, pushedUpdatedAt: Self.localStamp(session.updatedAt), knownMids: [])
                changed = true
            }
        }

        // #1041: snapshot conversations that are empty before messages land on this page.
        for (sessionId, entry) in store.entries where !emptyAtPullStart.contains(sessionId) {
            if entry.knownMids.isEmpty, await ChatStore.shared.loadMessages(sessionId: sessionId).isEmpty {
                emptyAtPullStart.insert(sessionId)
            }
        }

        // Texts, grouped by conversation so each session's ids are read once.
        var presentBySession: [String: Set<String>] = [:]
        for record in reply["messages"] as? [[String: Any]] ?? [] {
            guard generation == epoch else { return false }
            guard let mid = (record["mid"] as? String)?.lowercased(), let cid = record["cid"] as? String,
                  let entry = store.entries.first(where: { $0.value.cid == cid }) else { continue }
            let sessionId = entry.key
            // C9: a side chat's texts stay where they were written while the switch is off.
            guard Self.takes(kind: entry.value.kind, sideChats: sideChats) else { continue }
            let deleted = (record["deleted"] as? Bool) ?? false
            if deleted {
                // Local ids are shared across accounts. Only delete a row of this conversation.
                for id in Set([mid, mid.uppercased()]) {
                    let row = await ChatStore.shared.loadSingleMessage(id: id)
                    guard generation == epoch else { return false }
                    if row?.sessionId == sessionId { await ChatStore.shared.deleteLocalMessage(messageId: id) }
                }
                guard generation == epoch else { return false }
                store.entries[sessionId]?.knownMids.remove(mid)
                store.remoteMids.removeValue(forKey: mid)
                store.pictures.removeValue(forKey: mid)
                store.replies?.removeValue(forKey: mid)
                changeQuestions { $0.gone(mid) }
                store.deferred.removeAll { $0.mid == mid }
                changed = true
                continue
            }
            learnPictures(record["pictures"], of: mid)
            learnReply(PuckReplyTo(record["reply_to"]), of: mid)
            let at = (record["created_at"] as? NSNumber)?.doubleValue ?? 0
            learnQuestion(record["ask"], of: mid, in: sessionId, at: at)
            // What was written here has closed it here already.
            if record["role"] as? String == "user", record["device"] as? String != me { said(in: sessionId, at: at) }
            // A voice message that was spoken here: its words come back from the server.
            let files = record["attachments"] as? [[String: Any]] ?? []
            if files.contains(where: { $0["voice"] as? Bool == true }), let found = await NanoMuseVoiceRows.find(mid), found.row.sessionId == sessionId {
                guard generation == epoch else { return false }
                let note = Self.voice(mid: mid, text: record["text"] as? String ?? "", Self.attachments(from: files))
                var mine = await NanoMuseVoiceRows.change(mid) {
                    if let note, !note.words.isEmpty { ($0.words, $0.code) = (note.words, "") }
                }
                if note?.gone == true, !found.note.gone {
                    await NanoMuseVoiceRows.removeRecording(mid) // the file too
                    mine = true
                }
                guard generation == epoch else { return false }
                store.entries[sessionId]?.knownMids.insert(mid)
                if mine { changed = true }
                continue
            }
            // Our own texts are here already (or were deleted here, which the push says): the echo.
            // #1041: on reinstall/empty DB, restore our own messages instead of skipping them.
            let isOwnEcho = (record["device"] as? String) == me
            if isOwnEcho && !emptyAtPullStart.contains(sessionId) {
                store.entries[sessionId]?.knownMids.insert(mid)
                continue
            }
            if store.entries[sessionId]?.knownMids.contains(mid) == true || store.deferred.contains(where: { $0.mid == mid }) { continue }
            if presentBySession[sessionId] == nil {
                presentBySession[sessionId] = Set(await ChatStore.shared.loadMessages(sessionId: sessionId).map { $0.id.lowercased() })
                guard generation == epoch else { return false }
            }
            if presentBySession[sessionId]?.contains(mid) == true { store.entries[sessionId]?.knownMids.insert(mid); continue }
            guard let roleName = record["role"] as? String, MessageRole(rawValue: roleName) != nil else { continue }
            let text = (record["text"] as? String) ?? ""
            let parsedAttachments = Self.attachments(from: record["attachments"] as? [[String: Any]] ?? []) ?? []
            guard !text.isEmpty || !parsedAttachments.isEmpty else { store.entries[sessionId]?.knownMids.insert(mid); continue }
            let created = (record["created_at"] as? Int) ?? Int((record["created_at"] as? Double) ?? Date().timeIntervalSince1970)
            let pending = Pending(
                mid: mid,
                cid: cid,
                role: roleName,
                text: text,
                createdAt: created,
                deviceName: (record["device_name"] as? String) ?? "",
                attachments: parsedAttachments.isEmpty ? nil : parsedAttachments,
                fromServer: roleName == "assistant" && NanoMuseServerChat.shared.isServer(record["device"] as? String)
            )
            if await insert(pending, into: sessionId) {
                if isOwnEcho { store.remoteMids.removeValue(forKey: mid) }
                presentBySession[sessionId]?.insert(mid)
                changed = true
            }
        }
        guard generation == epoch else { return false }
        // Recordings that were deleted: the message itself does not come again.
        for record in reply["recordings"] as? [[String: Any]] ?? [] {
            guard let mid = (record["mid"] as? String)?.lowercased() else { continue }
            await NanoMuseVoiceRows.removeRecording(mid)
            guard generation == epoch else { return false }
            for at in store.deferred.indices where store.deferred[at].mid == mid {
                for file in (store.deferred[at].attachments ?? []).indices where store.deferred[at].attachments?[file].seconds != nil {
                    store.deferred[at].attachments?[file].gone = true
                }
            }
        }
        store.votes.apply(reply["feedback"] as? [[String: Any]] ?? [])
        if !store.deferred.isEmpty, await writeDeferred() { changed = true }
        return changed
    }

    static func attachments(from records: [[String: Any]]) -> [PendingAttachment]? {
        let out = records.compactMap { raw -> PendingAttachment? in
            guard let name = raw["name"] as? String, !name.isEmpty else { return nil }
            let mime = (raw["mime"] as? String) ?? "application/octet-stream"
            let size = (raw["size"] as? Int) ?? Int((raw["size"] as? Double) ?? 0)
            let sha = (raw["sha256"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
            let valid = sha?.count == 64 && sha?.allSatisfy(\.isHexDigit) == true
            let voice = raw["voice"] as? Bool == true
            return PendingAttachment(name: name, mime: mime, size: size, sha256: valid ? sha : nil,
                                     seconds: voice ? (raw["seconds"] as? NSNumber)?.doubleValue ?? 0 : nil, gone: voice ? raw["gone"] as? Bool : nil,
                                     title: raw["title"] as? String)
        }
        return out.isEmpty ? nil : out
    }

    /// One pulled text into its chat, by time (C8: a late row goes where it happened, not at the
    /// end). While that chat runs a turn here the store refuses — the row waits in `deferred` and
    /// `turnFinished` / the next pull write it. Returns true when the row is in the database.
    private func insert(_ pending: Pending, into sessionId: String) async -> Bool {
        let epoch = generation
        if SessionActivityTracker.isActiveThreadSafe(sessionId) {
            if !store.deferred.contains(where: { $0.mid == pending.mid }) { store.deferred.append(pending) }
            return false
        }
        let ready = await rendered(pending, for: sessionId)
        guard generation == epoch else { return false }
        guard let data = try? JSONEncoder().encode(ready.parts), let partsJSON = String(data: data, encoding: .utf8) else { return false }
        let existing = await ChatStore.shared.loadSingleMessage(id: pending.mid)
        guard generation == epoch, existing == nil || existing?.sessionId == sessionId else { return false }
        // The wire has whole seconds and comes in order: what was written within the second of
        // the row before it would otherwise land above it.
        var written = Date(timeIntervalSince1970: TimeInterval(pending.createdAt))
        if existing == nil, let last = await ChatStore.shared.nmNewest(sessionId),
           last >= written, last.timeIntervalSince(written) < 1 {
            written = last.addingTimeInterval(0.001)
        }
        await ChatStore.shared.mergeRemoteMessage(
            id: pending.mid, sessionId: sessionId, role: pending.role, partsJson: partsJSON,
            createdAt: written, tokenUsageJson: nil, sortOrder: 0,
            reasoningContent: nil, streamInterruptCount: 0
        )
        // A local run can start while downloading blobs. The store skips merges during
        // that run, so confirm the row exists before marking it known and moving on.
        let row = await ChatStore.shared.loadSingleMessage(id: pending.mid)
        guard generation == epoch, store.entries[sessionId]?.cid == pending.cid else { return false }
        guard row?.sessionId == sessionId else {
            if !store.deferred.contains(where: { $0.mid == pending.mid }) { store.deferred.append(pending) }
            return false
        }
        await ChatStore.shared.nmTouchSession(sessionId)
        guard generation == epoch else { return false }
        store.entries[sessionId]?.knownMids.insert(pending.mid)
        if pending.fromServer != true { store.remoteMids[pending.mid] = pending.deviceName }
        store.deferred.removeAll { $0.mid == pending.mid }
        return true
    }

    /// A pulled message that was spoken; the recording is fetched when the person plays it.
    static func voice(mid: String, text: String, _ files: [PendingAttachment]?) -> NanoMuseVoiceNote? {
        guard let file = files?.first(where: { $0.seconds != nil }) else { return nil }
        return NanoMuseVoiceNote(mid: mid, path: NanoMuseVoiceNote.folder + "voice-\(mid).wav", seconds: file.seconds ?? 0, sha: file.sha256 ?? "",
                                 gone: file.gone == true, words: text.trimmingCharacters(in: .whitespacesAndNewlines))
    }

    /// A pulled text as this phone shows it: its files fetched, pictures in place, documents as links.
    private func rendered(_ pending: Pending, for sessionId: String) async -> (text: String, parts: [ContentPart]) {
        if pending.role == "user", let note = Self.voice(mid: pending.mid, text: pending.text, pending.attachments) {
            return (note.row, [.text(note.row)])
        }
        var finalText = pending.text
        var mediaParts: [ContentPart] = []
        var userFileTags: [String] = []
        var fallbackNames: [String] = []
        let downloadMedia = mediaEnabled
        let rawAttachments = pending.attachments ?? []
        var resolvedAttachments: [(att: PendingAttachment, saved: (ref: MediaRef, size: Int, mime: String)?)] = []
        for att in rawAttachments {
            var saved: (ref: MediaRef, size: Int, mime: String)?
            if downloadMedia, let sha = att.sha256, !sha.isEmpty,
               let blob = try? await NanoMuseRelayMedia.getBlob(sha),
               !blob.data.isEmpty, blob.data.count <= Self.maxSyncMediaBytes {
                let declared = (att.mime.isEmpty || att.mime == "application/octet-stream") ? blob.mime : att.mime
                let mime = NanoMuseChatImageFormat.mimeType(for: blob.data, declared: declared)
                let ref = await ChatStore.shared.saveMedia(
                    data: blob.data, mimeType: mime, sessionId: sessionId,
                    originalFileName: att.name, subdir: "attachments"
                )
                saved = (ref, blob.data.count, mime)
            }
            resolvedAttachments.append((att, saved))
        }

        var consumed = Set<Int>()
        if pending.role != "user", let regex = Self.markdownImageRegex, !finalText.isEmpty {
            let ns = finalText as NSString
            let matches = regex.matches(in: finalText, range: NSRange(location: 0, length: ns.length))
            if !matches.isEmpty {
                var rebuilt = ""
                var cursor = 0
                for match in matches where match.numberOfRanges >= 3 {
                    let fullRange = match.range
                    if fullRange.location > cursor {
                        rebuilt += ns.substring(with: NSRange(location: cursor, length: fullRange.location - cursor))
                    }
                    let alt = ns.substring(with: match.range(at: 1)).trimmingCharacters(in: .whitespacesAndNewlines)
                    let rawURL = ns.substring(with: match.range(at: 2)).trimmingCharacters(in: .whitespacesAndNewlines)
                    if !Self.isDeviceLocalImageURL(rawURL) {
                        rebuilt += ns.substring(with: fullRange)
                        cursor = fullRange.location + fullRange.length
                        continue
                    }
                    let pathOnly = rawURL.split(separator: "?", maxSplits: 1).first.map(String.init) ?? rawURL
                    let rawBase = (pathOnly as NSString).lastPathComponent
                    let urlBase = rawBase.removingPercentEncoding ?? rawBase
                    var matchedIdx = resolvedAttachments.indices.first { idx in
                        !consumed.contains(idx) && (
                            (!urlBase.isEmpty && resolvedAttachments[idx].att.name.caseInsensitiveCompare(urlBase) == .orderedSame) ||
                            (!alt.isEmpty && resolvedAttachments[idx].att.name.caseInsensitiveCompare(alt) == .orderedSame)
                        )
                    }
                    if matchedIdx == nil {
                        matchedIdx = resolvedAttachments.indices.first { idx in
                            guard !consumed.contains(idx) else { return false }
                            let m = resolvedAttachments[idx].saved?.mime ?? resolvedAttachments[idx].att.mime
                            return Self.isSyncableMediaMime(m)
                        }
                    }
                    if let idx = matchedIdx {
                        consumed.insert(idx)
                        let entry = resolvedAttachments[idx]
                        if let saved = entry.saved, Self.isSyncableMediaMime(saved.mime) {
                            let fileName = (saved.ref.relativePath as NSString).lastPathComponent
                            let safeAlt = (alt.isEmpty ? entry.att.name : alt)
                                .replacingOccurrences(of: "[", with: "")
                                .replacingOccurrences(of: "]", with: "")
                            rebuilt += "![\(safeAlt)](minis://attachments/\(fileName))"
                        } else {
                            let label = entry.att.name.isEmpty ? (urlBase.isEmpty ? alt : urlBase) : entry.att.name
                            rebuilt += String(format: AppLocalized("Files on the other device: %@"), label.isEmpty ? "image" : label)
                        }
                    } else {
                        let label = urlBase.isEmpty ? (alt.isEmpty ? "image" : alt) : urlBase
                        rebuilt += String(format: AppLocalized("Files on the other device: %@"), label)
                    }
                    cursor = fullRange.location + fullRange.length
                }
                if cursor < ns.length {
                    rebuilt += ns.substring(from: cursor)
                }
                finalText = rebuilt
            }
        }

        for (idx, entry) in resolvedAttachments.enumerated() where !consumed.contains(idx) {
            let att = entry.att
            if let saved = entry.saved {
                let fileName = (saved.ref.relativePath as NSString).lastPathComponent
                let linuxPath = "/var/minis/attachments/\(fileName)"
                if pending.role == "user" {
                    let escapedPath = linuxPath.replacingOccurrences(of: "\"", with: "&quot;")
                    userFileTags.append("<file path=\"\(escapedPath)\" size=\"\(saved.size)\" />")
                    mediaParts.append(.mediaRef(saved.ref))
                } else if Self.isSyncableMediaMime(saved.mime) {
                    let safeAlt = att.name.replacingOccurrences(of: "[", with: "").replacingOccurrences(of: "]", with: "")
                    let md = "![\(safeAlt)](minis://attachments/\(fileName))"
                    finalText = finalText.isEmpty ? md : finalText + "\n\n" + md
                } else {
                    let link = "[\(att.linkLabel)](minis://attachments/\(fileName.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? fileName))"
                    finalText = finalText.isEmpty ? link : finalText + "\n\n" + link
                }
            } else {
                fallbackNames.append(att.name)
            }
        }
        if !fallbackNames.isEmpty {
            let line = String(format: AppLocalized("Files on the other device: %@"), fallbackNames.joined(separator: ", "))
            finalText = finalText.isEmpty ? line : finalText + "\n\n" + line
        }
        if !userFileTags.isEmpty {
            let xml = "<user-attached-files>\n" + userFileTags.joined(separator: "\n") + "\n</user-attached-files>"
            finalText = finalText.isEmpty ? xml : finalText + "\n\n" + xml
        }
        var parts: [ContentPart] = []
        if !finalText.isEmpty || mediaParts.isEmpty {
            parts.append(.text(finalText))
        }
        parts.append(contentsOf: mediaParts)
        return (finalText, parts)
    }

    /// The texts that waited for a running chat, tried again. True when any went in.
    private func writeDeferred() async -> Bool {
        var wrote = false
        let epoch = generation
        for pending in store.deferred {
            guard generation == epoch else { return false }
            guard let entry = store.entries.first(where: { $0.value.cid == pending.cid }) else {
                store.deferred.removeAll { $0.mid == pending.mid }
                continue
            }
            guard Self.takes(kind: entry.value.kind, sideChats: sideChats) else { continue }
            if await insert(pending, into: entry.key) { wrote = true }
        }
        return wrote
    }

    /// After a turn: the waiting texts go in and the open chat is told.
    private func flushDeferred() async {
        guard active, !pulling else { return }
        load()
        let wrote = await writeDeferred()
        save()
        guard wrote else { return }
        revision += 1
        NotificationCenter.default.post(name: .cloudSyncDidFetchChanges, object: nil)
        NotificationCenter.default.post(name: .sessionDidUpdate, object: nil)
    }

    // MARK: - Sessions

    /// This phone's own conversations, as Android picks them: not iCloud copies of another device's,
    /// not the feed's, not a routine's or a goal's working session, not a session another device
    /// opened here through the hub (`task` calls, source "nanomuse-hub").
    private func eligibleSessions() async -> [ChatSession] {
        let all = await ChatStore.shared.listSessions()
        let routineSessions = Set(NanoMuseScheduler.shared.routines.compactMap(\.sessionId))
        let hiddenSources: Set<String> = ["nanomuse-routine", "nanomuse-goal", "nanomuse-hub"]
        return all.filter { session in
            if session.isRemote { return false }
            if NanoMuseFeedFlow.isFeedSession(session.id) { return false }
            if routineSessions.contains(session.id) { return false }
            if let source = session.source, hiddenSources.contains(source) { return false }
            return true
        }
    }

    /// The session the Chat tab shows, when it is a real session.
    private static func localMainSessionId() -> String? {
        guard let id = UserDefaults.standard.string(forKey: NanoMuseMainChat.key), !id.hasPrefix(NanoMuseMainChat.draftPrefix) else { return nil }
        return id
    }

    /// C10: the Chat tab's session when it may be this account's main — unowned, or already the
    /// current account's; nil while another account's conversation is still pinned there.
    private func ownMainSessionId() -> String? {
        guard let id = Self.localMainSessionId() else { return nil }
        return Self.visible(owner: owner(of: id), current: store.account) && NanoMuseAccountData.shared.shows(id) ? id : nil
    }

    private static func defaultModelId() -> String {
        ProviderConfigStore.shared.defaultPrimaryGroupId ?? LLMModel.claudeHaiku45.id
    }

    @discardableResult
    private func ensureEntry(for session: ChatSession, isMain: Bool) -> Entry {
        if let entry = store.entries[session.id] { return entry }
        var kind = "side"
        if isMain {
            // One main per account: ours is main while no other local session already holds the shared cid.
            if let mainCid = store.mainCid, store.entries.contains(where: { $0.value.cid == mainCid }) {
                kind = "side"
            } else {
                kind = "main"
            }
        }
        let cid: String
        if kind == "main", let mainCid = store.mainCid {
            cid = mainCid
        } else {
            cid = UUID().uuidString.lowercased()
        }
        let entry = Entry(cid: cid, kind: kind, fromDevice: nil, fromDeviceName: nil, pushedTitle: nil, pushedUpdatedAt: nil, knownMids: [])
        store.entries[session.id] = entry
        revision += 1
        return entry
    }

    // MARK: - Errors

    private func note(_ error: Error) {
        if let cloud = error as? NanoMuseCloudError {
            if cloud.status == 401 {
                haltedAccount = accountKey
                lastError = AppLocalized("Sign in to sync")
                return
            }
            if cloud.status == 409 && cloud.code == "sync_off" {
                enabled = false
                serverEnabled = false
                lastError = nil
                return
            }
            if cloud.code == "unreachable" { return }
        }
        lastError = NanoMuseCloud.describe(error)
    }

    // MARK: - Persistence

    private static var supportDirectory: URL {
        (try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory
    }

    /// The one table of 0.1.36–0.1.38 (read once, to become the first entry of `tablesURL`).
    private static var fileURL: URL { supportDirectory.appendingPathComponent("nanomuse-sync.json") }
    /// C10: every account's table.
    private static var tablesURL: URL { supportDirectory.appendingPathComponent("nanomuse-sync-accounts.json") }

    private func load() {
        let account = accountKey
        if !loaded {
            if let data = try? Data(contentsOf: Self.tablesURL) {
                tables = (try? JSONDecoder().decode(Tables.self, from: data)) ?? Tables()
            } else if FileManager.default.fileExists(atPath: Self.tablesURL.path) {
                // There but unreadable (the phone is locked, the app woke in the background):
                // keep the file and read again on the next call; `save` stays off until then,
                // so an empty table is never written over every account's history.
                return
            } else if let data = try? Data(contentsOf: Self.fileURL), let saved = try? JSONDecoder().decode(Store.self, from: data), !saved.account.isEmpty {
                // the 0.1.38 table, filed under the key it carried (the hint); `activate` re-keys
                // it to the account's id the first time that account is seen signed in
                tables = Tables(stores: [saved.account: saved], current: saved.account)
            } else {
                tables = Tables()
            }
            loaded = true
            store = tables.stores[tables.current] ?? Store(account: tables.current)
            NanoMuseFeedback.shared.show(store.votes.known)
            PuckQuestions.shared.show(store.asked?.open ?? [:])
        }
        // Signed out: the tables wait for an account; what is on the phone is the person's to see.
        guard !account.isEmpty else { return }
        if tables.current != account {
            activate(account)
        }
        if haltedAccount != nil, haltedAccount != account { haltedAccount = nil }
    }

    private func save() {
        guard loaded else { return }
        NanoMuseFeedback.shared.show(store.votes.known)
        PuckQuestions.shared.show(store.asked?.open ?? [:])
        if !store.account.isEmpty { tables.stores[store.account] = store }
        if tables.current.isEmpty { tables.current = store.account }
        guard let data = try? JSONEncoder().encode(tables) else { return }
        try? data.write(to: Self.tablesURL, options: .atomic)
    }
}
