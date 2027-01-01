//
//  PuckChatSearch.swift
//  Puck
//
//  The menu's search through what was said, and a chat as a text file. A phone gets only the newest
//  part of the account's history when it signs in; the rest stays on the server. The search reads that
//  rest once, keeps it in memory only, and a chat comes onto the phone when it is opened or exported.
//  A chat that is locked is neither searched nor exported.
//

import SwiftUI
import UIKit

/// A chat that has what was looked for.
struct PuckChatHit: Identifiable, Equatable {
    /// The chat on this phone; nil while it is only on the server.
    var session: String?
    /// The conversation as the server names it.
    var cid: String?
    var title: String
    var isMain = false
    var excerpt = ""
    var at: Date

    var id: String { session ?? cid ?? title }
}

/// What the server holds, page by page as it hands it over.
struct PuckServerPages {
    private(set) var cursor = 0
    private var chats: [String: [String: Any]] = [:]
    private var said: [String: [String: [String: Any]]] = [:]

    /// Takes a page; whether another one follows.
    mutating func take(_ page: [String: Any]) -> Bool {
        for chat in page["conversations"] as? [[String: Any]] ?? [] {
            guard let cid = chat["cid"] as? String else { continue }
            if chat["deleted"] as? Bool == true { chats[cid] = nil; said[cid] = nil } else { chats[cid] = chat }
        }
        for row in page["messages"] as? [[String: Any]] ?? [] {
            guard let cid = row["cid"] as? String, let mid = row["mid"] as? String, chats[cid] != nil else { continue }
            said[cid, default: [:]][mid] = row["deleted"] as? Bool == true ? nil : row
        }
        let next = (page["cursor"] as? NSNumber)?.intValue ?? 0
        defer { cursor = max(cursor, next) }
        return page["more"] as? Bool == true && next > cursor
    }

    /// Every chat with the words in its title or its newest message that has them.
    func hits(_ query: String) -> [PuckChatHit] {
        chats.compactMap { cid, chat in
            let title = chat["title"] as? String ?? ""
            let rows = (said[cid] ?? [:]).values.sorted { Self.time($0, "created_at") > Self.time($1, "created_at") }
            let found = rows.lazy.compactMap { row -> (String, Date)? in
                PuckChatSearch.excerpt(of: row["text"] as? String ?? "", around: query).map { ($0, Self.time(row, "created_at")) }
            }.first
            guard found != nil || title.range(of: query, options: .caseInsensitive) != nil else { return nil }
            return PuckChatHit(cid: cid, title: title, isMain: chat["kind"] as? String == "main", excerpt: found?.0 ?? "",
                               at: found?.1 ?? rows.first.map { Self.time($0, "created_at") } ?? Self.time(chat, "updated_at"))
        }
    }

    /// One conversation, in the shape of a page of its own.
    func page(of cid: String) -> [String: Any]? {
        guard let chat = chats[cid] else { return nil }
        let rows = (said[cid] ?? [:]).values.sorted { ($0["seq"] as? NSNumber)?.intValue ?? 0 < ($1["seq"] as? NSNumber)?.intValue ?? 0 }
        return ["conversations": [chat], "messages": Array(rows)]
    }

    private static func time(_ row: [String: Any], _ key: String) -> Date {
        Date(timeIntervalSince1970: (row[key] as? NSNumber)?.doubleValue ?? 0)
    }
}

@MainActor
final class PuckChatSearch: ObservableObject {
    @Published private(set) var hits: [PuckChatHit] = []
    /// The server is still being asked.
    @Published private(set) var asking = false
    /// The server could not be asked: only what is on this phone was searched.
    @Published private(set) var onlyHere = false

    private static var pages = PuckServerPages()
    private static var pagesOf = ""
    private static var reading: Task<Void, Error>?
    private var running: Task<Void, Never>?

    /// Looks here first and shows that, then on the server.
    func look(for query: String) {
        running?.cancel()
        let query = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty else {
            (hits, asking, onlyHere) = ([], false, false)
            return
        }
        running = Task { @MainActor [self] in
            try? await Task.sleep(nanoseconds: 300_000_000)
            guard !Task.isCancelled else { return }
            let here = await Self.here(query)
            guard !Task.isCancelled else { return }
            hits = here
            if NanoMuseSync.shared.active {
                asking = true
                do {
                    try await Self.read()
                    guard !Task.isCancelled else { return }
                    hits = Self.merged(here, Self.pages.hits(query).filter { !NanoMuseSync.shared.deletedHere($0.cid ?? "") }) { NanoMuseSync.shared.session(forCid: $0) }
                    onlyHere = false
                } catch {
                    guard !Task.isCancelled else { return }
                    onlyHere = true
                }
                asking = false
            } else {
                onlyHere = false
            }
            UIAccessibility.post(notification: .announcement, argument: Self.count(Self.open(hits).count))
        }
    }

    static func count(_ found: Int) -> String {
        found == 1 ? AppLocalized("1 chat found") : String(format: AppLocalized("%d chats found"), found)
    }

    /// Without those that are locked now: a chat that was locked meanwhile goes from the list at once.
    static func open(_ hits: [PuckChatHit], locked: ((String) -> Bool)? = nil) -> [PuckChatHit] {
        let locked = locked ?? { SessionLockStore.shared.isVisuallyLocked($0) }
        return hits.filter { !locked($0.session ?? "") }
    }

    private static func here(_ query: String) async -> [PuckChatHit] {
        let found = await ChatStore.shared.nmFind(query)
        let main = UserDefaults.standard.string(forKey: NanoMuseMainChat.key)
        return NanoMuseSync.shared.visible(await ChatStore.shared.listSessions()).filter { !$0.isRemote }.compactMap { chat in
            let title = chat.title ?? ""
            let row = found[chat.id]
            guard row != nil || title.range(of: query, options: .caseInsensitive) != nil else { return nil }
            return PuckChatHit(session: chat.id, cid: NanoMuseSync.shared.cid(for: chat.id), title: title, isMain: chat.id == main,
                               excerpt: row?.text ?? "", at: row?.at ?? chat.updatedAt)
        }.sorted { $0.at > $1.at }
    }

    /// Each chat once. The phone's own hit stays unless the server knows words the phone does not have.
    static func merged(_ here: [PuckChatHit], _ there: [PuckChatHit], session: (String) -> String?) -> [PuckChatHit] {
        var out = here
        for var hit in there {
            hit.session = hit.cid.flatMap(session)
            if let at = out.firstIndex(where: { ($0.cid != nil && $0.cid == hit.cid) || ($0.session != nil && $0.session == hit.session) }) {
                if out[at].excerpt.isEmpty, !hit.excerpt.isEmpty { (out[at].excerpt, out[at].at) = (hit.excerpt, hit.at) }
            } else {
                out.append(hit)
            }
        }
        return out.sorted { $0.at > $1.at }
    }

    /// The words around what was found, on one line; nil when it is not there.
    nonisolated static func excerpt(of text: String, around query: String) -> String? {
        guard let found = text.range(of: query, options: .caseInsensitive) else { return nil }
        let from = text.index(found.lowerBound, offsetBy: -40, limitedBy: text.startIndex) ?? text.startIndex
        let to = text.index(found.upperBound, offsetBy: 80, limitedBy: text.endIndex) ?? text.endIndex
        let line = text[from..<to].split(whereSeparator: \.isWhitespace).joined(separator: " ")
        return (from > text.startIndex ? "…" : "") + line + (to < text.endIndex ? "…" : "")
    }

    // MARK: The server's part

    /// Everything the server has, the first time; what is new since then after that.
    private static func read() async throws {
        if let reading { return try await reading.value }
        let task = Task { @MainActor in
            guard let token = NanoMuseCloud.apiKey else { return }
            let account = NanoMuseSync.shared.scope
            if pagesOf != account { (pages, pagesOf) = (PuckServerPages(), account) }
            var more = true
            while more {
                let path = NanoMuseSync.pullPath(since: pages.cursor, sideChats: NanoMuseSync.shared.sideChats)
                let page = try await NanoMuseCloud.call("GET", path, body: nil, token: token)
                guard NanoMuseSync.shared.scope == account else { throw CancellationError() }
                more = pages.take(page)
            }
        }
        reading = task
        defer { reading = nil }
        try await task.value
    }

    /// Brings all of a conversation onto this phone. Returns the chat it is here.
    @discardableResult
    static func bring(_ cid: String) async throws -> String? {
        try await read()
        guard let page = pages.page(of: cid) else { return NanoMuseSync.shared.session(forCid: cid) }
        return await NanoMuseSync.shared.bring(page, of: cid)
    }

    // MARK: As a text file

    /// The chat as a text file for the share sheet; nil while it is locked. What is only on the
    /// server is fetched first; if that does not work the file says so.
    static func export(_ session: String, locked: ((String) -> Bool)? = nil) async -> URL? {
        let locked = locked ?? { SessionLockStore.shared.isVisuallyLocked($0) }
        guard !locked(session) else { return nil }
        var whole = true
        if NanoMuseSync.shared.active, let cid = NanoMuseSync.shared.cid(for: session) {
            whole = (try? await bring(cid)) != nil
        }
        guard let chat = await ChatStore.shared.getSession(session), !locked(session) else { return nil }
        let text = plain(title: chat.title ?? AppLocalized("New chat"), rows: await ChatStore.shared.loadMessages(sessionId: session),
                         agent: NanoMuseHomeView.currentAgentName(), whole: whole)
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("chat-as-text", isDirectory: true)
        try? FileManager.default.removeItem(at: folder) // the one before
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let file = folder.appendingPathComponent("chat.txt")
        do { try Data(text.utf8).write(to: file, options: .completeFileProtection) } catch { return nil }
        return file
    }

    static func plain(title: String, rows: [RawMessage], agent: String, whole: Bool = true) -> String {
        let time = DateFormatter()
        (time.dateStyle, time.timeStyle) = (.medium, .short)
        var out = title + "\n"
        if !whole { out += AppLocalized("The server could not be reached. Older messages may be missing.") + "\n" }
        for row in rows.sorted(by: { $0.createdAt < $1.createdAt }) {
            let (text, files) = NanoMuseUserRow.read(row.parts)
            let body = ([text] + files.map { "[" + ($0 as NSString).lastPathComponent + "]" }).filter { !$0.isEmpty }.joined(separator: "\n")
            guard !body.isEmpty, !row.isToolResultOnly, !row.isInternalBridge else { continue }
            out += "\n\(row.role == .user ? AppLocalized("You") : agent), \(time.string(from: row.createdAt))\n\(body)\n"
        }
        return out
    }
}

extension SessionLockStore {
    /// Locks a chat from its menu. The first one also switches the lock of single chats on, which
    /// takes Face ID once, as the switch in the settings does.
    func lockChat(_ session: String) async {
        if !globalEnabled {
            guard await BiometricAuth.authenticate(reason: AppLocalized("Enable \(BiometricAuth.biometryDisplayName) protection for chat sessions")) else { return }
            globalEnabled = true
        }
        lock(session)
        UIAccessibility.post(notification: .announcement, argument: AppLocalized("Chat locked"))
    }

    /// There is a lock on the chat that asks for Face ID, so its menu offers to take it off. The main chat
    /// gets none there, but it can have one: from its time as a side chat, or from an earlier version.
    func canRemoveLock(_ session: String, available: Bool = BiometricAuth.isAvailable) -> Bool {
        available && globalEnabled && isLocked(session)
    }

    func unlockChat(_ session: String) async {
        guard await BiometricAuth.authenticate(reason: AppLocalized("Remove the lock from this chat")) else { return }
        unlockPermanently(session)
        UIAccessibility.post(notification: .announcement, argument: AppLocalized("Lock removed"))
    }
}

/// A chat's text, ready for the share sheet.
struct PuckChatFile: Identifiable {
    let url: URL
    var id: String { url.path }
}
