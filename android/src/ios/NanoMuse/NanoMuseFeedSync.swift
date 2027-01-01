//
//  NanoMuseFeedSync.swift
//  nanoMuse
//
//  The Feed on every device of the account, over the relay's `/v1/sync/feed` and the Hub's
//  `{"type": "feed"}` frame. This phone mirrors the posts written here; what the other
//  devices wrote or found shows in the Feed room with the name of the device. Nothing
//  becomes a chat message or a notification. Prepared cards stay here: they are checked
//  against evidence that never leaves the phone.
//
//  On from the start in Puck; the switch is in Data controls. Python: nanomuse/sync/feed.py.
//

import CryptoKit
import SwiftUI

/// What another device put in its Feed.
struct NanoMuseRemotePost: Codable, Identifiable, Equatable {
    var id: String
    var kind: String
    var title: String
    var text: String
    var area: String
    var quiet: Bool
    /// Optional: entries saved before likes were shared do not have it.
    var liked: Bool?
    var createdAt: Date
    var deviceName: String
    /// The addresses in the text a picture may be loaded from without being asked; nil from an older server.
    var pictures: [String]?

    var day: String { NanoMuseDay.key(createdAt) }
    var about: PuckReplyTo { PuckReplyTo(post: id, title: title, text: text) }

    init?(row: [String: Any]) {
        guard let id = row["id"] as? String, let kind = row["kind"] as? String, ["run", "post"].contains(kind) else { return nil }
        self.id = id
        self.kind = kind
        title = row["title"] as? String ?? ""
        text = row["text"] as? String ?? ""
        area = row["area"] as? String ?? ""
        quiet = row["quiet"] as? Bool ?? false
        liked = row["liked"] as? Bool ?? false
        pictures = row["pictures"] as? [String]
        createdAt = Date(timeIntervalSince1970: Double(NanoMuseFeedSync.int(row["created_at"])))
        let name = row["device_name"] as? String ?? ""
        deviceName = name.isEmpty ? (row["device"] as? String ?? "") : name
    }
}

@MainActor
final class NanoMuseFeedSync: ObservableObject {
    static let shared = NanoMuseFeedSync()

    static let preference = "nanomuse.feed_sync.enabled"
    private static let keep = 500
    private static let batch = 100
    private static let backfillDays = 30
    private static let maxRounds = 20

    private struct State: Codable {
        var account = ""
        var cursor = 0
        /// Own entry id → the digest last sent; "" when another device deleted it.
        var sent: [String: String] = [:]
        var deletions: [String] = []
        /// Likes set here that the relay does not have yet, by entry id.
        var likes: [String: Bool]? = [:]
        var remote: [NanoMuseRemotePost] = []
    }

    @Published private(set) var entries: [NanoMuseRemotePost] = []
    /// Puck: on until the person turns it off; the relay is the person's own.
    @Published private(set) var enabled = UserDefaults.standard.object(forKey: NanoMuseFeedSync.preference) as? Bool ?? true

    private var state = State()
    private var unsupported = false
    private var pulls = NanoMusePullQueue()
    private var who: String { NanoMuseAccountData.shared.current }
    private var active: Bool { enabled && !unsupported && NanoMuseCloud.isSignedIn && NanoMuseSync.shared.enabled }
    private var file: URL { NanoMuseDirs.root.appendingPathComponent("feed-sync.json") }

    private init() { load() }

    nonisolated static func int(_ value: Any?) -> Int { (value as? NSNumber)?.intValue ?? 0 }

    // MARK: hooks

    func setEnabled(_ on: Bool) {
        guard on != enabled else { return }
        enabled = on
        UserDefaults.standard.set(on, forKey: Self.preference)
        publish()
        sync()
    }

    func reconnected() {
        unsupported = false
        sync()
    }

    /// Another account: its entries are not this one's to show, and ours not its to get.
    func forget() {
        pulls.forget()
        unsupported = false
        state = State()
        try? FileManager.default.removeItem(at: file)
        publish()
    }

    func onHubFrame(_ frame: [String: Any]) {
        if let from = frame["from"] as? String, from == NanoMuseHub.shared.deviceId { return }
        if Self.int(frame["cursor"]) > state.cursor { sync() }
    }

    func sync() {
        guard active else { return }
        let account = who
        guard pulls.begin(for: account) else { return }
        Task { @MainActor in
            defer { if pulls.finish(for: who) { sync() } }
            do { try await round(account) }
            catch let error as NanoMuseCloudError where error.status == 404 || error.status == 405 {
                if who == account { unsupported = true } // an older relay: the Feed stays local
            } catch {} // the next trigger tries again
        }
    }

    /// The person removed one of this phone's own posts.
    func deleted(_ post: NanoMusePost) {
        let id = Self.entryId(post)
        guard state.account == who, state.sent[id]?.isEmpty == false else { return }
        state.deletions.append(id)
        save()
        sync()
    }

    /// The person removed another device's entry: it goes on every device.
    func delete(_ entry: NanoMuseRemotePost) {
        guard state.account == who else { return }
        state.remote.removeAll { $0.id == entry.id }
        state.deletions.append(entry.id)
        save()
        publish()
        sync()
    }

    /// A like shows on every device and reaches the one that wrote the entry.
    func setLiked(_ entry: NanoMuseRemotePost, _ liked: Bool) {
        guard state.account == who, let at = state.remote.firstIndex(where: { $0.id == entry.id }) else { return }
        state.remote[at].liked = liked
        publish()
        queueLike(entry.id, liked)
    }

    /// The person liked one of this phone's own posts.
    func liked(_ post: NanoMusePost, _ liked: Bool) {
        guard enabled, state.account == who, post.preparationKey == nil, post.preparationChat == nil else { return }
        queueLike(Self.entryId(post), liked)
    }

    private func queueLike(_ id: String, _ liked: Bool) {
        state.likes = (state.likes ?? [:]).merging([id: liked]) { $1 }
        save()
        sync()
    }

    // MARK: one round

    private func round(_ account: String) async throws {
        guard who == account else { return }
        if state.account != account {
            state = State()
            state.account = account
        }
        var changed = false
        for _ in 0..<Self.maxRounds {
            let page = try await NanoMuseCloud.syncFeed(since: state.cursor)
            guard who == account, state.account == account else { return }
            for row in page["entries"] as? [[String: Any]] ?? [] { changed = apply(row) || changed }
            state.cursor = max(state.cursor, Self.int(page["cursor"]))
            guard page["more"] as? Bool == true else { break }
        }
        if changed {
            state.remote = Array(state.remote.sorted { $0.createdAt > $1.createdAt }.prefix(Self.keep))
            publish()
        }
        save()
        try await push(account)
    }

    private func apply(_ row: [String: Any]) -> Bool {
        guard let id = row["id"] as? String else { return false }
        let gone = row["deleted"] as? Bool == true
        if id.hasPrefix(Self.prefix) {
            let post = NanoMuseFeedStore.shared.posts.first { Self.entryId($0) == id }
            if gone {
                state.sent[id] = ""
                if let post { NanoMuseFeedStore.shared.delete(post) }
            } else if let post, state.likes?[id] == nil, let liked = row["liked"] as? Bool, liked != post.liked {
                NanoMuseFeedStore.shared.setLiked(post, liked, share: false)
            }
            return false
        }
        let before = state.remote.count
        state.remote.removeAll { $0.id == id }
        if gone { return state.remote.count != before }
        guard !state.deletions.contains(id), var entry = NanoMuseRemotePost(row: row) else { return false }
        if let liked = state.likes?[id] { entry.liked = liked }
        state.remote.append(entry)
        return true
    }

    private func push(_ account: String) async throws {
        let since = Date().addingTimeInterval(-Double(Self.backfillDays) * 86_400)
        var rows: [[String: Any]] = state.deletions.map { ["id": $0, "deleted": true] }
        var digests: [String: String] = [:]
        for post in NanoMuseFeedStore.shared.posts.reversed() where post.preparationKey == nil && post.preparationChat == nil && post.createdAt >= since {
            let id = Self.entryId(post)
            let digest = Self.digest([post.title, post.body, post.type])
            guard state.sent[id] != "", state.sent[id] != digest, !state.deletions.contains(id) else { continue }
            digests[id] = digest
            rows.append(["id": id, "kind": "post", "title": post.title, "text": post.body, "area": post.type,
                         "created_at": Int(post.createdAt.timeIntervalSince1970)])
        }
        let likes = state.likes ?? [:]
        rows += likes.map { ["id": $0.key, "liked": $0.value] }
        for start in stride(from: 0, to: rows.count, by: Self.batch) {
            let part = Array(rows[start..<min(start + Self.batch, rows.count)])
            _ = try await NanoMuseCloud.pushSyncFeed(part, device: NanoMuseHub.shared.deviceId)
            guard who == account, state.account == account else { return }
            for row in part {
                guard let id = row["id"] as? String else { continue }
                if let liked = row["liked"] as? Bool {
                    if state.likes?[id] == liked { state.likes?[id] = nil }
                } else if let digest = digests[id] { state.sent[id] = digest } else {
                    state.deletions.removeAll { $0 == id }
                    state.sent.removeValue(forKey: id)
                }
            }
            save()
        }
    }

    // MARK: state

    private static var prefix: String { NanoMuseHub.shared.deviceId.lowercased() + ":" }

    /// The day's numbering is reused after a deletion, so the time is part of the id.
    private static func entryId(_ post: NanoMusePost) -> String {
        prefix + String(format: "%@-%02d-%d", post.day, post.index, Int(post.createdAt.timeIntervalSince1970))
    }

    /// For a reply to a post written here.
    static func about(_ post: NanoMusePost) -> PuckReplyTo { PuckReplyTo(post: entryId(post), title: post.title, text: post.body) }

    private static func digest(_ parts: [String]) -> String {
        SHA256.hash(data: Data(parts.joined(separator: "\u{1F}").utf8)).map { String(format: "%02x", $0) }.joined()
    }

    private func publish() {
        entries = enabled && state.account == who ? state.remote.filter { !$0.quiet } : [] // a quiet entry only says that something ran
    }

    private func load() {
        if let data = try? Data(contentsOf: file), let saved = try? JSONDecoder().decode(State.self, from: data) { state = saved }
        publish()
    }

    private func save() {
        guard let data = try? JSONEncoder().encode(state) else { return }
        try? data.write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }
}

extension NanoMuseCloud {
    /// The devices' Feed entries after `since` (`GET /v1/sync/feed`).
    static func syncFeed(since: Int) async throws -> [String: Any] {
        guard let key = apiKey, !key.isEmpty else { throw CloudError(code: "bad_key", message: "Not signed in", status: 401) }
        return try await call("GET", "/v1/sync/feed?since=\(max(0, since))", body: nil, token: key)
    }

    static func pushSyncFeed(_ entries: [[String: Any]], device: String) async throws -> [String: Any] {
        guard let key = apiKey, !key.isEmpty else { throw CloudError(code: "bad_key", message: "Not signed in", status: 401) }
        return try await call("POST", "/v1/sync/feed", body: ["device": device, "entries": entries], token: key)
    }
}

// MARK: - Screens

/// Another device's entry in the Feed room, with the same buttons and actions as an own post.
struct NanoMuseRemotePostCard: View {
    var entry: NanoMuseRemotePost
    var onReply: () -> Void
    var onDiscuss: () -> Void
    var onOpen: () -> Void

    private var liked: Bool { entry.liked == true }
    private var likeLabel: String { liked ? AppLocalized("Unlike") : AppLocalized("Like") }
    private var saveLabel: String { rooms.saved(title: entry.title, body: entry.text) == nil ? AppLocalized("Save") : AppLocalized("Remove from the saved posts") }
    private var origin: String { String(format: AppLocalized("From %@"), entry.deviceName) }
    private var time: String { entry.createdAt.formatted(date: .omitted, time: .shortened) }
    @ObservedObject private var rooms = NanoMuseServerRooms.shared
    private func save() { rooms.toggleSaved(title: entry.title, body: entry.text, area: entry.area, date: entry.createdAt) }
    private func like() { NanoMuseFeedSync.shared.setLiked(entry, !liked) }
    private func remove() { NanoMuseFeedSync.shared.delete(entry) }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let day = entry.dayWords { Text("☀️ \(day)").font(.caption.weight(.semibold)).foregroundStyle(NanoMuseTones.action) }
            Text(entry.title).font(.body.weight(.semibold)).lineLimit(2)
            NanoMuseInlineMarkdown(text: entry.text).font(.subheadline).lineLimit(6)
            HStack(spacing: 14) {
                Text("\(origin) · \(time)").font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button(action: like) {
                    Image(systemName: liked ? "heart.fill" : "heart").foregroundStyle(liked ? Color.red : Color.secondary)
                }
                .buttonStyle(.plain)
                Button(action: onReply) {
                    Label(AppLocalized("Reply"), systemImage: "arrowshape.turn.up.left").labelStyle(.titleAndIcon)
                }
                .font(.footnote.weight(.medium))
                .tint(NanoMuseTones.action)
                Menu {
                    Button(action: onDiscuss) { Label(AppLocalized("Discuss in a new side chat"), systemImage: "bubble.left") }
                    Button(action: onOpen) { Label(AppLocalized("Details"), systemImage: "info.circle") }
                    if rooms.data != nil { Button(action: save) { Label(saveLabel, systemImage: "bookmark") } }
                    Button(role: .destructive, action: remove) { Label(AppLocalized("Remove this post"), systemImage: "trash") }
                } label: {
                    Image(systemName: "ellipsis").foregroundStyle(.secondary).frame(width: 24, height: 24).contentShape(Rectangle())
                }
            }
        }
        .multilineTextAlignment(.leading)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(NanoMuseTones.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .contentShape(Rectangle())
        .onTapGesture(perform: onOpen)
        // One stop per card for VoiceOver, as on an own post: the buttons are actions.
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(entry.spoken(origin: origin, time: time)))
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { onOpen() }
        .modifier(PuckFeedCard(title: entry.title, links: PuckFeed.links(entry.text), liked: liked, saved: rooms.data != nil && rooms.saved(title: entry.title, body: entry.text) != nil))
        .accessibilityAction(named: Text(AppLocalized("Reply")), onReply)
        .accessibilityAction(named: Text(AppLocalized("Discuss in a new side chat")), onDiscuss)
        .accessibilityAction(named: Text(likeLabel)) {
            PuckFeed.said(liked: !liked)
            like()
        }
        .modifier(NanoMuseSaveAction(label: rooms.data == nil ? nil : saveLabel, save: save))
        .accessibilityAction(named: Text(AppLocalized("Remove this post")), remove)
    }
}

struct NanoMuseRemotePostDetail: View {
    var entry: NanoMuseRemotePost
    var onReply: () -> Void
    var onDiscuss: () -> Void
    @ObservedObject private var feed = NanoMuseFeedSync.shared
    @Environment(\.dismiss) private var dismiss

    private var liked: Bool { feed.entries.first { $0.id == entry.id }?.liked == true }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    if let day = entry.dayWords { Text(day).font(.subheadline.weight(.semibold)).foregroundStyle(NanoMuseTones.action) }
                    Text(entry.title).font(.title3.weight(.bold)).accessibilityAddTraits(.isHeader)
                    NanoMuseInlineMarkdown(text: entry.text).font(.body).textSelection(.enabled)
                    PuckPostPictures(text: entry.text, known: entry.pictures)
                    PuckFeedSources(links: PuckFeed.links(entry.text))
                    Divider()
                    Text(String(format: AppLocalized("From %@"), entry.deviceName))
                    Text(entry.createdAt.formatted(date: .abbreviated, time: .shortened)).foregroundStyle(.secondary)
                    Button(action: onReply) {
                        Label(AppLocalized("Reply"), systemImage: "arrowshape.turn.up.left").frame(maxWidth: .infinity).padding(.vertical, 8)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(NanoMuseTones.button)
                    Button(action: onDiscuss) { Label(AppLocalized("Discuss in a new side chat"), systemImage: "bubble.left") }
                    Button { feed.setLiked(entry, !liked) } label: {
                        Label(liked ? AppLocalized("Unlike") : AppLocalized("Like"), systemImage: liked ? "heart.fill" : "heart")
                    }
                    Button(role: .destructive) {
                        feed.delete(entry)
                        dismiss()
                    } label: { Label(AppLocalized("Remove this post"), systemImage: "trash") }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(20)
            }
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button { dismiss() } label: { Label(AppLocalized("Done"), systemImage: "checkmark") }
                }
            }
        }
    }
}

/// The switch in Data controls, beside "Also sync side chats".
struct NanoMuseFeedSyncToggle: View {
    @ObservedObject private var feed = NanoMuseFeedSync.shared

    var body: some View {
        Toggle(isOn: Binding(get: { feed.enabled }, set: { feed.setEnabled($0) })) {
            VStack(alignment: .leading, spacing: 2) {
                Text(AppLocalized("Show the Feed on all my devices"))
                Text(AppLocalized("The text of posts and background results is kept on Puck Server for devices with this setting on. Files and approvals stay where they are."))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
    }
}
