//
//  NanoMuseFeed.swift
//  nanoMuse
//
//  The daily Feed pairs a goal with a relevant journal or memory excerpt. A tool-free
//  model call can prepare a card, or stay quiet. Requests in the Feed's work chat
//  still accept nanomuse-feed blocks. Posts live in nanomuse/feed/YYYY-MM-DD/NN.md.
//
//  Android: feed/FeedPost.kt, feed/FeedStore.kt, feed/FeedFlow.kt, ui/feed/FeedTab.kt.
//

import Foundation
import SwiftUI
import UIKit

// MARK: - Post (pure parse/serialize, tested)

struct NanoMusePost: Identifiable, Equatable {
    var day: String
    var index: Int
    var title: String
    var type: String
    var emoji: String
    var body: String
    var source: [String]
    var createdAt: Date
    var liked: Bool
    var file: URL
    var preparationGoal: String? = nil
    var preparationChat: String? = nil
    var preparationKey: String? = nil
    var citations: [NanoMuseFeedPreparation.Citation]? = nil

    var id: String { "\(day)/" + String(format: "%02d", index) }

    static let types: Set<String> = ["brief", "reminder", "idea", "goal", "memory", "note"]

    static func typeLabel(_ type: String) -> String {
        switch type {
        case "brief": return AppLocalized("Briefing")
        case "reminder": return AppLocalized("Reminder")
        case "idea": return AppLocalized("Idea")
        case "goal": return AppLocalized("Goal")
        case "memory": return AppLocalized("Memory")
        default: return AppLocalized("Note")
        }
    }

    static func defaultEmoji(_ type: String) -> String {
        switch type {
        case "brief": return "📰"
        case "reminder": return "⏰"
        case "idea": return "💡"
        case "goal": return "🎯"
        case "memory": return "🧠"
        default: return "📝"
        }
    }

    private static let iso: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ssZ"
        return f
    }()

    private static func escape(_ s: String) -> String {
        s.replacingOccurrences(of: "\n", with: " ").replacingOccurrences(of: ";", with: "，").trimmingCharacters(in: .whitespaces)
    }

    private static func unescape(_ s: String) -> String {
        var t = s.trimmingCharacters(in: .whitespaces)
        if t.count >= 2, t.hasPrefix("\""), t.hasSuffix("\"") { t = String(t.dropFirst().dropLast()) }
        return t
    }

    func serialize() -> String {
        var s = "---\n"
        s += "title: \(Self.escape(title))\n"
        s += "type: \(type)\n"
        if !emoji.trimmingCharacters(in: .whitespaces).isEmpty { s += "emoji: \(emoji)\n" }
        if let citations, let encoded = try? JSONEncoder().encode(citations) {
            s += "citations: " + String(decoding: encoded, as: UTF8.self) + "\n"
        } else if !source.isEmpty { s += "source: \(source.map(Self.escape).joined(separator: "; "))\n" }
        s += "created: \(Self.iso.string(from: createdAt))\n"
        if let preparationGoal { s += "preparation-goal: \(Self.escape(preparationGoal))\n" }
        if let preparationChat { s += "preparation-chat: \(Self.escape(preparationChat))\n" }
        if let preparationKey { s += "preparation-key: \(Self.escape(preparationKey))\n" }
        if liked { s += "liked: true\n" }
        s += "---\n\n"
        s += body.trimmingCharacters(in: .whitespacesAndNewlines) + "\n"
        return s
    }

    /// Front matter + body → a post; nil when the name or the text are not a post.
    static func parse(text: String, day: String, index: Int, file: URL, modified: Date) -> NanoMusePost? {
        let (meta, body) = splitFrontMatter(text)
        let created = meta["created"].flatMap { iso.date(from: $0) } ?? modified
        var title = meta["title"].map(unescape) ?? ""
        if title.isEmpty {
            title = body.split(separator: "\n", omittingEmptySubsequences: true).first.map { String($0).trimmingCharacters(in: CharacterSet(charactersIn: "# ")) } ?? ""
        }
        let citations = meta["citations"].flatMap { try? JSONDecoder().decode([NanoMuseFeedPreparation.Citation].self, from: Data($0.utf8)) }
        let source = citations?.map(\.display) ?? (meta["source"] ?? "").split(separator: ";").map { unescape(String($0)) }.filter { !$0.isEmpty }
        let type = (meta["type"] ?? "").isEmpty ? "note" : meta["type"]!
        return NanoMusePost(day: day, index: index, title: title, type: type, emoji: meta["emoji"] ?? "", body: body.trimmingCharacters(in: .whitespacesAndNewlines), source: source, createdAt: created, liked: meta["liked"] == "true", file: file, preparationGoal: meta["preparation-goal"], preparationChat: meta["preparation-chat"], preparationKey: meta["preparation-key"], citations: citations)
    }

    static func splitFrontMatter(_ text: String) -> ([String: String], String) {
        let lines = text.components(separatedBy: "\n")
        guard lines.first?.trimmingCharacters(in: .whitespaces) == "---" else { return ([:], text) }
        guard let end = lines.dropFirst().firstIndex(where: { $0.trimmingCharacters(in: .whitespaces) == "---" }) else { return ([:], text) }
        var meta: [String: String] = [:]
        for line in lines[1..<end] {
            guard let i = line.firstIndex(of: ":"), i > line.startIndex else { continue }
            meta[String(line[..<i]).trimmingCharacters(in: .whitespaces)] = String(line[line.index(after: i)...]).trimmingCharacters(in: .whitespaces)
        }
        let body = lines.dropFirst(end + 1).joined(separator: "\n")
        return (meta, body)
    }

    /// What the model's `nanomuse-feed` block becomes before it is written.
    struct Draft: Equatable {
        var title: String
        var type: String
        var emoji: String
        var body: String
        var source: [String]
        var preparationGoal: String? = nil
        var preparationChat: String? = nil
        var preparationKey: String? = nil
        var citations: [NanoMuseFeedPreparation.Citation]? = nil

        init?(block o: [String: Any]) {
            let title = (o["title"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            let body = (o["body"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            guard !title.isEmpty, !body.isEmpty else { return nil }
            let rawType = (o["type"] as? String ?? "").trimmingCharacters(in: .whitespaces).lowercased()
            var source: [String] = []
            if let arr = o["source"] as? [Any] {
                source = arr.compactMap { ($0 as? String)?.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            } else if let s = o["source"] as? String {
                source = s.split(whereSeparator: { $0 == ";" || $0 == "," }).map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            }
            self.title = title
            self.body = body
            self.type = NanoMusePost.types.contains(rawType) ? rawType : "note"
            self.emoji = String((o["emoji"] as? String ?? "").trimmingCharacters(in: .whitespaces).prefix(4))
            self.source = Array(source.prefix(4))
        }
    }
}

// MARK: - Store

@MainActor
final class NanoMuseFeedStore: ObservableObject {
    static let shared = NanoMuseFeedStore()
    static let maxPostsPerDay = 12
    static let keepDays = 30
    private let seenKey = "nanomuse.feed.preparations.seen"

    var seenPreparations: Set<String> {
        Set(UserDefaults.standard.stringArray(forKey: seenKey) ?? []).union(posts.compactMap(\.preparationKey))
    }

    /// A deleted card must stay dismissed even after a restore from its Markdown file.
    /// Only fingerprints live in the account's defaults. Sign-out stashes or erases them.
    func remember(_ key: String?) {
        guard let key else { return }
        var seen = UserDefaults.standard.stringArray(forKey: seenKey) ?? []
        guard !seen.contains(key) else { return }
        seen.append(key)
        UserDefaults.standard.set(seen, forKey: seenKey)
    }


    /// Newest day first, then by index.
    @Published private(set) var posts: [NanoMusePost] = []
    @Published private(set) var preferences: String = ""

    var root: URL { NanoMuseDirs.root.appendingPathComponent("feed", isDirectory: true) }
    var preferencesFile: URL { NanoMuseDirs.root.appendingPathComponent("feed-preferences.md") }

    private init() {
        try? FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        reload()
    }

    /// The text the person wrote here while this phone wrote the feed.
    var ownPreferences: String? { preferences.isEmpty || preferences == Self.defaultPreferences ? nil : preferences }

    static var defaultPreferences: String {
        AppLocalized("Build me a feed about what I care about. Keep it short and direct, easy to skim, no clickbait.")
    }

    private static let dayName = try! NSRegularExpression(pattern: "^\\d{4}-\\d{2}-\\d{2}$")
    private static let fileName = try! NSRegularExpression(pattern: "^(\\d{2})\\.md$")

    private static func isDay(_ name: String) -> Bool {
        dayName.firstMatch(in: name, range: NSRange(location: 0, length: (name as NSString).length)) != nil
    }

    private static func index(of name: String) -> Int? {
        let ns = name as NSString
        guard let m = fileName.firstMatch(in: name, range: NSRange(location: 0, length: ns.length)) else { return nil }
        return Int(ns.substring(with: m.range(at: 1)))
    }

    private var chatRoot: URL { NanoMuseDirs.root.appendingPathComponent("feed-chat", isDirectory: true) }
    @Published private var liveChatKeys = Set<String>()
    private var validationGeneration = UUID()

    func invalidateChatCards() {
        validationGeneration = UUID()
        if !liveChatKeys.isEmpty { liveChatKeys.removeAll() }
    }

    func discardChatCards() {
        try? FileManager.default.removeItem(at: chatRoot)
        posts.removeAll { $0.preparationChat != nil }
    }

    func validateChatCards() async {
        let generation = UUID()
        validationGeneration = generation
        guard NanoMuseFeedChatIndex.enabled, posts.contains(where: { $0.preparationChat != nil }) else { return }
        let keys = await NanoMuseFeedWriter.liveChatKeys()
        guard validationGeneration == generation, !Task.isCancelled else { return }
        if liveChatKeys != keys { liveChatKeys = keys }
    }

    func reload() {
        let fm = FileManager.default
        let roots = NanoMuseFeedChatIndex.enabled ? [root, chatRoot] : [root]
        let days = Set(roots.flatMap { (try? fm.contentsOfDirectory(atPath: $0.path)) ?? [] }).filter(Self.isDay).sorted(by: >)
        var all: [NanoMusePost] = []
        for day in days {
            var ofDay: [NanoMusePost] = []
            for folder in roots {
                let dir = folder.appendingPathComponent(day, isDirectory: true)
                let files = (try? fm.contentsOfDirectory(atPath: dir.path)) ?? []
                for name in files {
                    guard let index = Self.index(of: name) else { continue }
                    let url = dir.appendingPathComponent(name)
                    guard let text = try? String(contentsOf: url, encoding: .utf8) else { continue }
                    let modified = (try? fm.attributesOfItem(atPath: url.path)[.modificationDate] as? Date) ?? Date()
                    guard let post = NanoMusePost.parse(text: text, day: day, index: index, file: url, modified: modified),
                          (folder == chatRoot) == (post.preparationChat != nil) else { continue }
                    ofDay.append(post)
                }
            }
            // A batch is written in one go and shares a `created` time: the newest batch first,
            // and inside a batch the model's order, most important first (#555).
            all.append(contentsOf: ofDay.sorted { a, b in
                a.createdAt != b.createdAt ? a.createdAt > b.createdAt : a.index < b.index
            })
        }
        posts = all
        let saved = ((try? String(contentsOf: preferencesFile, encoding: .utf8)) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        preferences = saved.isEmpty ? Self.defaultPreferences : saved
    }

    func recentVisibleTitles(limit: Int) -> [String] {
        var titles: [String] = []
        for post in posts where post.preparationChat == nil && canShow(post) {
            titles.append(post.title)
            if titles.count == limit { break }
        }
        return titles
    }

    func canShow(_ post: NanoMusePost) -> Bool {
        if let chat = post.preparationChat {
            guard NanoMuseFeedChatIndex.allows(chat), let key = post.preparationKey, liveChatKeys.contains(key) else { return false }
        }
        guard post.preparationKey != nil else { return true }
        let locks = SessionLockStore.shared
        guard !locks.appIsLocked, NanoMuseFeedFlow.sessionId.map(locks.isLocked) != true else { return false }
        guard let id = post.preparationGoal else { return true }
        guard let goal = NanoMuseGoalStore.shared.goal(id: id) else { return false }
        return !goal.usesProtectedSession(in: locks.lockedSessionIds)
    }

    @discardableResult
    func savePreferences(_ text: String) -> Bool {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        do { try (t + "\n").write(to: preferencesFile, atomically: true, encoding: .utf8) }
        catch { return false }
        preferences = t.isEmpty ? Self.defaultPreferences : t
        return true
    }

    func setLiked(_ post: NanoMusePost, _ liked: Bool, share: Bool = true) {
        var p = post
        p.liked = liked
        try? p.serialize().write(to: p.file, atomically: true, encoding: .utf8)
        posts = posts.map { $0.file == post.file ? p : $0 }
        if share { NanoMuseFeedSync.shared.liked(post, liked) }
    }

    func delete(_ post: NanoMusePost) {
        remember(post.preparationKey)
        try? FileManager.default.removeItem(at: post.file)
        posts.removeAll { $0.file == post.file }
        NanoMuseFeedSync.shared.deleted(post)
    }

    private func nextIndex(day: String) -> Int {
        (posts.filter { $0.day == day }.map(\.index).max() ?? 0) + 1
    }

    /// Writes a batch for today, continuing today's numbering. Returns what was written.
    @discardableResult
    func append(_ drafts: [NanoMusePost.Draft], now: Date = Date()) -> [NanoMusePost] {
        guard !drafts.isEmpty else { return [] }
        let day = NanoMuseDay.key(now)
        var next = nextIndex(day: day)
        var written: [NanoMusePost] = []
        for d in drafts {
            if next > Self.maxPostsPerDay { break }
            let dir = (d.preparationChat == nil ? root : chatRoot).appendingPathComponent(day, isDirectory: true)
            try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let file = dir.appendingPathComponent(String(format: "%02d.md", next))
            let post = NanoMusePost(day: day, index: next, title: String(d.title.prefix(80)), type: d.type, emoji: d.emoji, body: d.body, source: d.source, createdAt: now, liked: false, file: file, preparationGoal: d.preparationGoal, preparationChat: d.preparationChat, preparationKey: d.preparationKey, citations: d.citations)
            do {
                try post.serialize().write(to: file, atomically: true, encoding: .utf8)
                remember(post.preparationKey)
                if post.preparationChat != nil, let key = post.preparationKey { liveChatKeys.insert(key) }
                written.append(post)
                next += 1
            } catch {
                continue
            }
        }
        if !written.isEmpty {
            reload()
            prune()
            NanoMuseFeedSync.shared.sync()
        }
        return written
    }

    private func prune() {
        let fm = FileManager.default
        for folder in [root, chatRoot] {
            let days = ((try? fm.contentsOfDirectory(atPath: folder.path)) ?? []).filter(Self.isDay).sorted(by: >)
            for day in days.dropFirst(Self.keepDays) {
                try? fm.removeItem(at: folder.appendingPathComponent(day))
            }
        }
    }

    var latestDay: String? { posts.first?.day }
}

// MARK: - Flow

@MainActor
enum NanoMuseFeedFlow {
    static let block = "feed"

    private enum Keys {
        static let routine = "nanomuse.feed.routine"
        static let session = "nanomuse.feed.session"
    }

    static var routineId: String? { UserDefaults.standard.string(forKey: Keys.routine) }
    static var sessionId: String? { UserDefaults.standard.string(forKey: Keys.session) }
    static var routine: NanoMuseRoutine? { routineId.flatMap { NanoMuseScheduler.shared.routine(id: $0) } }
    static func isFeedSession(_ id: String) -> Bool { !id.isEmpty && id == sessionId }

    /// An earlier version wrote the Feed on this phone every day. Its routine and what it wrote
    /// stay; it does not run any more.
    static func retireRoutine() {
        if let id = routineId, routine?.enabled == true { NanoMuseScheduler.shared.setEnabled(id, false) }
    }

    /// The account's server writes the Feed, and can say how it goes about it.
    static var writtenElsewhere: Bool { NanoMuseServerPlan.shared.present }

    /// After every finished turn: `nanomuse-feed` blocks become posts.
    static func afterTurn(session: String, assistantText: String?) {
        if NanoMuseFeedChatIndex.allows(session) {
            NotificationCenter.default.post(name: .nmFeedChatChanged, object: nil)
        }
        guard NanoMuseAccountData.shared.shows(session), !SessionLockStore.shared.appIsLocked, !SessionLockStore.shared.isLocked(session),
              let text = assistantText, NanoMuseFences.contains(text, kind: block) else { return }
        let store = NanoMuseFeedStore.shared
        let today = store.posts.filter { $0.day == NanoMuseDay.key() }
        let drafts = NanoMuseFences.objects(block, in: text)
            .compactMap(NanoMusePost.Draft.init(block:))
            .filter { d in !today.contains { $0.title.lowercased() == String(d.title.prefix(80)).lowercased() } }
        guard !drafts.isEmpty else { return }
        store.append(drafts)
    }

    /// Appended to the system prompt of the feed's conversation (nil elsewhere).
    static func systemAddendum(session: String, memoryEnabled: Bool) -> String? {
        guard isFeedSession(session) else { return nil }
        let store = NanoMuseFeedStore.shared
        let recent = memoryEnabled ? store.recentVisibleTitles(limit: 24) : []
        var s = "## This conversation writes the user's feed (Puck)\n"
        s += "The Feed tab shows short posts you write for the user, like Muse's feed. The user's standing instruction for it:\n"
        s += "> " + store.preferences.replacingOccurrences(of: "\n", with: "\n> ") + "\n\n"
        if memoryEnabled {
            s += "What you know about them right now (from GLOBAL.md, the diary of the last seven days, USER.md and their goals):\n"
            let d = digest()
            s += (d.isEmpty ? "(nothing recorded yet; write a gentle first day: what the feed is for, and three things you could start tracking or preparing if they tell you a little about themselves)" : d) + "\n\n"
        } else {
            s += "Memory is off for this conversation. Use only what the user shares here.\n\n"
        }
        s += "When a message asks you to write the feed: reply with one short line, then 3 to 6 posts, EACH as its own fenced code block tagged `nanomuse-feed` "
        s += "containing JSON {\"emoji\": \"one emoji\", \"title\": \"<= 30 characters\", \"type\": \"brief|reminder|idea|goal|memory|note\", "
        s += "\"body\": \"2 to 6 sentences or a short bullet list, Markdown allowed\", \"source\": [\"where it came from, e.g. GLOBAL.md, diary 2026-09-24, goal: <title>\"]}. "
        s += "Write in the user's language; be concrete and useful (today's follow-ups, things they said they would do, goal progress, something they would enjoy); no clickbait, no filler, nothing you already posted. "
        s += "Use tools only if a post needs a live fact (weather, a price, a date), at most two quick lookups. Say nothing after the last block.\n"
        if !recent.isEmpty { s += "Recent titles (do not repeat): \(recent.joined(separator: " · "))\n" }
        s += "In ordinary conversation here, answer normally; add a `nanomuse-feed` block only when the user asks to put something in the feed."
        return s
    }

    /// Bounded digest of the agent's memory and the person's goals.
    private static func digest() -> String {
        var sb = ""
        func add(_ label: String, _ url: URL, limit: Int) {
            guard let text = try? String(contentsOf: url, encoding: .utf8) else { return }
            let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !t.isEmpty else { return }
            sb += "### \(label)\n" + (t.count > limit ? String(t.prefix(limit)) + " …" : t) + "\n"
        }
        let memory = NanoMuseDirs.memory
        add("USER.md", memory.appendingPathComponent("USER.md"), limit: 1500)
        add("GLOBAL.md", memory.appendingPathComponent("GLOBAL.md"), limit: 2500)
        for i in 0..<7 {
            guard let date = Calendar.current.date(byAdding: .day, value: -i, to: Date()) else { continue }
            let name = NanoMuseDay.key(date) + ".md"
            add("Diary \(name)", memory.appendingPathComponent(name), limit: i == 0 ? 1500 : 600)
        }
        let protectedSessions = SessionLockStore.shared.lockedSessionIds
        let goals = NanoMuseGoalStore.shared.goals.filter { !$0.usesProtectedSession(in: protectedSessions) }
        if !goals.isEmpty {
            sb += "### Goals\n"
            for g in goals {
                sb += "- \(g.title): \(g.status.rawValue), \(g.progress)%" + (g.lastNote.map { "; last: \($0)" } ?? "") + "\n"
            }
        }
        return String(sb.prefix(7000))
    }

    /// "Can we talk about this post from my feed: …" — what Discuss sends.
    static func discussOpener(_ post: NanoMusePost) -> String {
        String(format: AppLocalized("Can we talk about this post from my feed:\n\n**%@**\n\n%@"), post.title, post.body)
    }

    static func discussOpener(_ entry: NanoMuseRemotePost) -> String {
        String(format: AppLocalized("Can we talk about this post from my feed:\n\n**%@**\n\n%@"), entry.title, entry.text)
    }
}

// MARK: - Feed room

struct NanoMuseFeedRoom: View {
    var chrome: NanoMuseRoomChrome
    var onDiscuss: (NanoMusePost) -> Void
    var onDiscussRemote: (NanoMuseRemotePost) -> Void
    var onOpenSession: (String) -> Void

    @ObservedObject private var store = NanoMuseFeedStore.shared
    @ObservedObject private var scheduler = NanoMuseScheduler.shared
    @AppStorage(NanoMuseGoalDeadline.preference) private var showDeadlines = true
    @State private var showSettings = false
    @State private var showSaved = false
    @ObservedObject private var rooms = NanoMuseServerRooms.shared
    @State private var detail: NanoMusePost?
    @ObservedObject private var feedSync = NanoMuseFeedSync.shared
    @State private var remoteDetail: NanoMuseRemotePost?
    /// The server looks for new finds; nil without one, and with one that cannot yet.
    private var look: NanoMuseFeedLook? { NanoMuseFeedFlow.writtenElsewhere ? rooms.data?.feed : nil }

    @ObservedObject private var locks = SessionLockStore.shared
    @ObservedObject private var goals = NanoMuseGoalStore.shared

    private var visiblePosts: [NanoMusePost] { store.posts.filter { store.canShow($0) } }
    private var groupedDays: [String] {
        var seen: [String] = []
        for p in visiblePosts where !seen.contains(p.day) { seen.append(p.day) }
        for e in feedSync.entries where !seen.contains(e.day) { seen.append(e.day) }
        return seen.sorted(by: >)
    }

    private enum Row: Identifiable {
        case own(NanoMusePost), remote(NanoMuseRemotePost)
        var id: String {
            switch self {
            case .own(let post): return post.id
            case .remote(let entry): return entry.id
            }
        }
        var date: Date {
            switch self {
            case .own(let post): return post.createdAt
            case .remote(let entry): return entry.createdAt
            }
        }
    }

    /// One day, newest first; a batch written here keeps its own order.
    private func rows(_ day: String) -> [Row] {
        let all = visiblePosts.filter { $0.day == day }.map(Row.own) + feedSync.entries.filter { $0.day == day }.map(Row.remote)
        return all.enumerated().sorted {
            $0.element.date != $1.element.date ? $0.element.date > $1.element.date : $0.offset < $1.offset
        }.map(\.element)
    }

    var body: some View {
        VStack(spacing: 0) {
            // Android: the Feed's header has the sliders where the other rooms have •••.
            NanoMuseRoomHeader(chrome: chrome) {
                HStack(spacing: 8) {
                    if rooms.data == nil {
                        NanoMuseRoundButton(symbol: "slider.horizontal.3", label: AppLocalized("Feed settings")) { showSettings = true }
                    } else {
                        Menu {
                            Button { showSaved = true } label: { Label(AppLocalized("Saved posts"), systemImage: "bookmark") }
                            Button { showSettings = true } label: { Label(AppLocalized("Feed settings"), systemImage: "slider.horizontal.3") }
                        } label: { NanoMuseRoundDisc(symbol: "ellipsis") }
                            .accessibilityLabel(Text(AppLocalized("More")))
                    }
                }
            }
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 14) {
                    if let look { NanoMuseFeedLookBar(look: look) }
                    // C5: the day's title, the intro card until it is acknowledged, then the posts or the empty state.
                    Text(dayLabel(NanoMuseDay.key()))
                        .font(.footnote.weight(.semibold))
                        .accessibilityAddTraits(.isHeader)
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 4)
                    if showDeadlines {
                        NanoMuseDeadlineCard(onOpenSession: onOpenSession)
                    }
                    if visiblePosts.isEmpty && feedSync.entries.isEmpty {
                        emptyState
                    } else {
                        ForEach(groupedDays, id: \.self) { day in
                            if day != NanoMuseDay.key() {
                                Text(dayLabel(day))
                                    .font(.footnote.weight(.semibold))
                                    .accessibilityAddTraits(.isHeader)
                                    .foregroundStyle(.secondary)
                                    .padding(.horizontal, 4)
                            }
                            ForEach(rows(day)) { row in
                                switch row {
                                case .own(let post):
                                    NanoMusePostCard(post: post, onDiscuss: { open(post, discuss: true) }, onOpen: { open(post, discuss: false) })
                                case .remote(let entry):
                                    NanoMuseRemotePostCard(entry: entry, onDiscuss: { onDiscussRemote(entry) }, onOpen: { remoteDetail = entry })
                                }
                            }
                        }
                    }
                }
                .modifier(NanoMuseReadingPlace.Targets())
                .padding(16)
            }
            .modifier(NanoMuseReadingPlace(on: look != nil))
            .refreshable { store.reload(); feedSync.sync(); if look != nil { rooms.refresh(force: true) }; await store.validateChatCards() }
        }
        .background(NanoMuseTones.canvas.ignoresSafeArea())
        .modifier(NanoMuseNewPostsSaid(entries: feedSync.entries, on: look != nil))
        .onAppear {
            store.invalidateChatCards()
            store.reload()
            rooms.refresh()
            NanoMuseFeedFlow.retireRoutine()
        }
        .task {
            while !Task.isCancelled {
                await store.validateChatCards()
                do { try await Task.sleep(nanoseconds: 30_000_000_000) } catch { return }
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .nmFeedChatChanged).receive(on: RunLoop.main)) { _ in
            store.invalidateChatCards()
            Task { await store.validateChatCards() }
        }
        .nmOnChange(of: locks.lockedSessionIds) { _ in
            store.invalidateChatCards()
            Task { await store.validateChatCards() }
        }
        .nmOnChange(of: visiblePosts.map(\.id)) { ids in
            if let post = detail, !ids.contains(post.id) { detail = nil }
        }
        .onReceive(NotificationCenter.default.publisher(for: .nanoMuseAccountSwitched)) { _ in
            detail = nil
            remoteDetail = nil
            showSettings = false
        }
        .sheet(item: $remoteDetail) { entry in
            NanoMuseRemotePostDetail(entry: entry, onDiscuss: {
                remoteDetail = nil
                onDiscussRemote(entry)
            })
        }
        .sheet(isPresented: $showSaved) { NanoMuseSavedPostsSheet() }
        .sheet(isPresented: $showSettings) { NanoMuseFeedSettingsSheet(onOpenSession: onOpenSession) }
        .sheet(item: $detail) { post in
            if let current = visiblePosts.first(where: { $0.id == post.id && $0.createdAt == post.createdAt && $0.preparationKey == post.preparationKey }) {
                NanoMusePostDetail(post: current, onDiscuss: { open(current, discuss: true) })
            }
        }
    }

    private func open(_ post: NanoMusePost, discuss: Bool) {
        Task { @MainActor in
            if post.preparationChat != nil { await store.validateChatCards() }
            guard let current = store.posts.first(where: { $0.file == post.file && $0.createdAt == post.createdAt }),
                  store.canShow(current) else { return }
            if discuss {
                detail = nil
                onDiscuss(current)
            } else {
                detail = current
            }
        }
    }

    @ViewBuilder
    private var emptyState: some View {
        staticCard("🖼️", AppLocalized("Nothing in the feed yet"),
                   look != nil ? AppLocalized("What your server finds about your interests appears here, and in the morning a post about your day when there is something to say.")
                       : AppLocalized("Your server writes the feed for all your devices."))
    }

    private func staticCard(_ emoji: String, _ title: String, _ body: String) -> some View {
        HStack(alignment: .top, spacing: 12) {
            Text(emoji).font(.title2).accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 6) {
                Text(title).font(.body.weight(.semibold))
                Text(body).font(.subheadline).foregroundStyle(.secondary)
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(NanoMuseTones.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
    }

    private func dayLabel(_ day: String) -> String {
        guard let date = NanoMuseDay.date(day) else { return day }
        if Calendar.current.isDateInToday(date) { return AppLocalized("Today") }
        if Calendar.current.isDateInYesterday(date) { return AppLocalized("Yesterday") }
        return date.formatted(date: .abbreviated, time: .omitted)
    }
}

struct NanoMusePostCard: View {
    var post: NanoMusePost
    var onDiscuss: () -> Void
    var onOpen: () -> Void
    @ObservedObject private var store = NanoMuseFeedStore.shared
    @ObservedObject private var rooms = NanoMuseServerRooms.shared

    private var saveLabel: String { rooms.saved(title: post.title, body: post.body) == nil ? AppLocalized("Save") : AppLocalized("Remove from the saved posts") }
    private func save() { rooms.toggleSaved(title: post.title, body: post.body, area: post.type, date: post.createdAt) }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(post.emoji.isEmpty ? NanoMusePost.defaultEmoji(post.type) : post.emoji)
                Text(post.title).font(.body.weight(.semibold)).lineLimit(2)
                Spacer(minLength: 0)
                Text(NanoMusePost.typeLabel(post.type))
                    .font(.caption2.weight(.medium))
                    .padding(.horizontal, 7).padding(.vertical, 3)
                    .background(NanoMuseTones.fill, in: Capsule())
                    .foregroundStyle(.secondary)
            }
            NanoMuseInlineMarkdown(text: post.body)
                .font(.subheadline)
                .lineLimit(6)
            if let citations = post.citations {
                Label(citations.map(\.label).joined(separator: " · "), systemImage: "link")
                    .lineLimit(2).font(.caption).foregroundStyle(.secondary)
            }
            HStack(spacing: 14) {
                Text(post.createdAt.formatted(date: .omitted, time: .shortened)).font(.caption).foregroundStyle(.tertiary)
                Spacer()
                Button { store.setLiked(post, !post.liked) } label: {
                    Image(systemName: post.liked ? "heart.fill" : "heart")
                        .foregroundStyle(post.liked ? Color.red : Color.secondary)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(post.liked ? AppLocalized("Unlike") : AppLocalized("Like")))
                Button(action: onDiscuss) {
                    Label(AppLocalized("Discuss"), systemImage: "bubble.left").labelStyle(.titleAndIcon)
                }
                .font(.footnote.weight(.medium))
                .tint(NanoMuseTones.action)
                Menu {
                    Button(action: onOpen) { Label(AppLocalized("Details"), systemImage: "info.circle") }
                    if rooms.data != nil { Button(action: save) { Label(saveLabel, systemImage: "bookmark") } }
                    Button(role: .destructive) { store.delete(post) } label: { Label(AppLocalized("Remove this post"), systemImage: "trash") }
                } label: {
                    Image(systemName: "ellipsis").foregroundStyle(.secondary).frame(width: 24, height: 24).contentShape(Rectangle())
                }
                .accessibilityLabel(Text(AppLocalized("More")))
            }
        }
        .padding(14)
        .background(NanoMuseTones.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .contentShape(Rectangle())
        .onTapGesture(perform: onOpen)
        // One stop per card for VoiceOver: the text in one go, the buttons as actions.
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(spoken))
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { onOpen() }
        .modifier(PuckFeedCard(title: post.title, links: PuckFeed.links(post.body, sources: post.source), liked: post.liked, saved: rooms.data != nil && rooms.saved(title: post.title, body: post.body) != nil))
        .accessibilityAction(named: Text(AppLocalized("Discuss")), onDiscuss)
        .accessibilityAction(named: Text(post.liked ? AppLocalized("Unlike") : AppLocalized("Like"))) {
            store.setLiked(post, !post.liked)
            PuckFeed.said(liked: !post.liked)
        }
        .modifier(NanoMuseSaveAction(label: rooms.data == nil ? nil : saveLabel, save: save))
        .accessibilityAction(named: Text(AppLocalized("Remove this post"))) { store.delete(post) }
    }

    private var spoken: String {
        var parts = [post.title, NanoMuseSpoken.plain(post.body), NanoMusePost.typeLabel(post.type)]
        if let citations = post.citations { parts.append(citations.map(\.label).joined(separator: ", ")) }
        parts.append(post.createdAt.formatted(date: .omitted, time: .shortened))
        return parts.joined(separator: ", ")
    }
}

/// Bold, italics and links in a short body; the Markdown of a post is small on purpose.
struct NanoMuseInlineMarkdown: View {
    var text: String
    var body: some View {
        // What the chat opens itself goes there, not to the system.
        words.environment(\.openURL, OpenURLAction { PuckLinks.openOwn($0) ? .handled : .systemAction })
    }

    @ViewBuilder
    private var words: some View {
        if let attributed = try? AttributedString(markdown: text, options: AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)) {
            Text(attributed)
        } else {
            Text(text)
        }
    }
}

struct NanoMusePostDetail: View {
    var post: NanoMusePost
    var onDiscuss: () -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    HStack(spacing: 8) {
                        Text(post.emoji.isEmpty ? NanoMusePost.defaultEmoji(post.type) : post.emoji).font(.title2).accessibilityHidden(true)
                        Text(post.title).font(.title3.weight(.bold)).accessibilityAddTraits(.isHeader)
                    }
                    NanoMuseInlineMarkdown(text: post.body).font(.body)
                    PuckPostPictures(text: post.body, known: nil)
                    Divider()
                    // A grid sizes the label column to the longest label ("Geschrieben", "Написано") instead of a fixed 72 pt.
                    Grid(alignment: .topLeading, horizontalSpacing: 12, verticalSpacing: 8) {
                        row(AppLocalized("Type"), NanoMusePost.typeLabel(post.type))
                        row(AppLocalized("Written"), post.createdAt.formatted(date: .abbreviated, time: .shortened))
                        if !post.source.isEmpty { row(AppLocalized("From"), post.source.joined(separator: "\n")) }
                        if post.preparationChat == nil { row(AppLocalized("File"), "nanomuse/feed/\(post.id).md") }
                    }
                    .font(.footnote)
                    PuckFeedSources(links: PuckFeed.links(post.body, sources: post.source))
                    Button(action: onDiscuss) {
                        Label(AppLocalized("Discuss"), systemImage: "bubble.left").frame(maxWidth: .infinity).padding(.vertical, 8)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(NanoMuseTones.button)
                }
                .padding(20)
            }
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button(AppLocalized("Done")) { dismiss() } } }
        }
    }

    private func row(_ label: String, _ value: String) -> some View {
        GridRow {
            Text(label).foregroundStyle(.secondary)
            Text(value).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

/// What this phone shows and says by itself, and how much the server does.
struct NanoMuseFeedSettingsSheet: View {
    var onOpenSession: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @AppStorage(NanoMuseChatOutreach.preference) private var chatOutreach = true
    @State private var useChat = NanoMuseFeedChatIndex.enabled
    @ObservedObject private var deadlineAlerts = NanoMuseDeadlineNotifications.shared
    @Environment(\.openURL) private var openURL
    @AppStorage(NanoMuseGoalDeadline.notifyPreference) private var notifyDeadlines = true
    @AppStorage(NanoMuseGoalDeadline.preference) private var showDeadlines = true

    @ObservedObject private var rooms = NanoMuseServerRooms.shared
    private var look: NanoMuseFeedLook? { NanoMuseFeedFlow.writtenElsewhere ? rooms.data?.feed : nil }
    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Toggle(AppLocalized("Show goal deadlines"), isOn: Binding(
                        get: { showDeadlines }, set: { showDeadlines = $0; deadlineAlerts.refresh() }
                    )).tint(NanoMuseTones.action)
                    if showDeadlines {
                        Toggle(AppLocalized("Notify me on goal deadlines"), isOn: Binding(
                            get: { notifyDeadlines },
                            set: { enabled in
                                notifyDeadlines = enabled
                                if enabled { NanoMuseScheduler.shared.requestNotificationPermission() }
                                deadlineAlerts.refresh()
                            }
                        )).tint(NanoMuseTones.action)
                        if notifyDeadlines && deadlineAlerts.denied {
                            Button(AppLocalized("Open Settings")) {
                                if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                            }
                        }
                    }
                } footer: {
                    if showDeadlines {
                        Text(AppLocalized("At 09:00 on the due date for goals without scheduled check-ins."))
                    }
                }
                Section {
                    Toggle(AppLocalized("Message me in my main chat"), isOn: Binding(
                        get: { chatOutreach }, set: { NanoMuseChatOutreach.shared.setEnabled($0) }
                    )).tint(NanoMuseTones.action)
                } footer: {
                    Text(AppLocalized("Between 09:00 and 20:00, Puck can ask about a goal due today or a new commitment you mentioned in your main chat. You can turn these check-ins off here."))
                }
                Section {
                    NavigationLink(AppLocalized("Public sources")) { NanoMusePublicWatchSettings() }
                    NavigationLink(AppLocalized("Calendar changes in chat")) { NanoMuseCalendarWatchSettings() }
                }
                Section {
                    Toggle(AppLocalized("Prepare from my chats"), isOn: Binding(get: { useChat }, set: { NanoMuseFeedChatIndex.setEnabled($0); useChat = $0 }))
                        .tint(NanoMuseTones.action)
                        .onReceive(NotificationCenter.default.publisher(for: .nmFeedChatChanged)) { _ in useChat = NanoMuseFeedChatIndex.enabled }
                } footer: {
                    Text(AppLocalized("Use new messages you send in unlocked chats with memory on to ask about upcoming commitments. Turning this off also removes older cards made from chats."))
                }
                if let look { NanoMuseServerLevelSection(look: look) }
                if look == nil {
                    Section {
                        Text(AppLocalized("Your server writes the feed for all your devices."))
                            .font(.footnote).foregroundStyle(.secondary)
                    } header: { Text(AppLocalized("Feed")) }
                }
            }
            .navigationTitle(AppLocalized("Feed"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { Button(AppLocalized("Done")) { dismiss() } }
            }
        }
    }
}

/// A persisted `nanomuse-feed` fence in the chat: "Added to your feed".
struct NanoMuseFeedFenceCard: View {
    var object: [String: Any]
    var body: some View {
        let title = object["title"] as? String ?? ""
        let emoji = (object["emoji"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? NanoMusePost.defaultEmoji(object["type"] as? String ?? "note")
        HStack(spacing: 10) {
            Text(emoji)
            VStack(alignment: .leading, spacing: 2) {
                Text(AppLocalized("Added to your feed")).font(.caption).foregroundStyle(.secondary)
                Text(title).font(.subheadline.weight(.semibold)).lineLimit(2)
            }
            Spacer(minLength: 0)
            Button(AppLocalized("Open")) { NotificationCenter.default.post(name: .nanoMuseOpenRoom, object: "feed") }
                .font(.footnote.weight(.medium))
                .tint(NanoMuseTones.action)
        }
        .padding(12)
        .background(NanoMuseTones.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
    }
}

extension Notification.Name {
    /// Switch the Muse shell to a room: object is "feed" | "goals" | "ideas" | "library".
    static let nanoMuseOpenRoom = Notification.Name("nanoMuse.openRoom")
}
