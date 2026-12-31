//
//  NanoMuseServerSide.swift
//  nanoMuse
//
//  What the account's always-on runtime does for this phone, over the relay:
//  - its goals and routines (the `plan` document), listed in Goals and carried out there alone,
//    so nothing runs twice;
//  - the MCP servers the operator of a self-hosted relay set up for the account's phones
//    (`GET /v1/me/connectors`), added to this phone's MCP servers without typing an address or a key.
//

import Foundation
import SwiftUI

@MainActor
final class NanoMuseServerPlan: ObservableObject {
    static let shared = NanoMuseServerPlan()

    struct Step: Decodable, Identifiable, Equatable {
        let index: Int
        let title: String
        var status: String?
        var id: Int { index }
        var done: Bool { status == "done" || status == "skipped" }
    }

    struct Goal: Decodable, Identifiable, Equatable {
        let id: String
        let title: String
        var about: String?
        var status: String?
        var progress: String?
        var next: String?
        var due: String?
        var check_in: String?
        var done_when: String?
        var waiting_for: String?
        /// The day the server looks again while the goal is waiting.
        var recheck: String?
        var note: String?
        var steps: [Step]?

        var paused: Bool { status == "paused" }
        var waiting: String {
            guard let what = waiting_for, !what.isEmpty else { return "" }
            let again = NanoMuseGoalDeadline.date(recheck).map { ", " + String(format: AppLocalized("looks again %@"), $0.formatted(date: .abbreviated, time: .omitted)) } ?? ""
            return String(format: AppLocalized("Waiting for: %@"), what) + again
        }
        var detail: String {
            let count = (progress ?? "").hasSuffix("/0") ? "" : (progress ?? "")
            let until = NanoMuseGoalDeadline.date(due).map { String(format: AppLocalized("Due %@"), $0.formatted(date: .abbreviated, time: .omitted)) } ?? ""
            return [paused ? AppLocalized("Paused") : "", waiting, count, waiting.isEmpty ? next ?? "" : "", until, note ?? ""].filter { !$0.isEmpty }.joined(separator: " · ")
        }
    }

    struct Routine: Decodable, Identifiable, Equatable {
        let id: String
        let text: String
        /// Its short name; missing from a server up to 1.0.12.
        var title: String?
        var status: String?
        var `repeat`: String?
        var next_at: String?

        var name: String { (title ?? "").isEmpty ? text : title ?? text }
        var paused: Bool { status == "paused" }
        var nextDate: Date? {
            guard let raw = next_at, !raw.isEmpty else { return nil }
            let plain = ISO8601DateFormatter()
            let fraction = ISO8601DateFormatter()
            fraction.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
            return plain.date(from: raw) ?? fraction.date(from: raw)
        }
        var detail: String {
            let at = paused ? "" : (nextDate?.formatted(date: .abbreviated, time: .shortened) ?? "")
            return [paused ? AppLocalized("Paused") : "", NanoMuseCadence(spec: `repeat` ?? "").words, at].filter { !$0.isEmpty }.joined(separator: " · ")
        }
    }

    /// What the person cares about, as the server ranks it.
    struct Interest: Decodable, Identifiable, Equatable {
        let id: String
        let topic: String
        var level: Int
        /// The person set the level; otherwise it follows from what they ask, like and dislike.
        var chosen: Bool?
        var why: String?

        static let levels = [5, 4, 3, 2, 1]
        static func words(_ level: Int) -> String {
            switch level {
            case 5: return AppLocalized("Very important")
            case 4: return AppLocalized("Important")
            case 3: return AppLocalized("Interested")
            case 2: return AppLocalized("A little")
            default: return AppLocalized("Not interested")
            }
        }
        var detail: String {
            [Self.words(level), chosen == true ? AppLocalized("set by you") : "", why ?? ""].filter { !$0.isEmpty }.joined(separator: " · ")
        }
    }

    struct Badge: Decodable, Equatable {
        var stamp: String
        var waiting: Int?
    }

    struct Plan: Decodable, Equatable {
        var goals: [Goal] = []
        var routines: [Routine] = []
        /// nil from a server that does not know interests yet.
        var interests: [Interest]?
        /// The server takes changes from the account's devices: new goals and routines go there.
        var writable: Bool?
        /// Its other rooms (NanoMuseServerRooms): a stamp that moves when they change, and how much waits for the person.
        var rooms: Badge?
        /// How often Puck asks (PuckAskLevel); nil from a server that does not say.
        var safety_level: String?
        /// A question about a mail shows how it begins (PuckMailText); nil from a server that does not know the setting.
        var notify_mail_text: Bool?
        /// Voice messages; nil from a server that does not know them.
        var voice: Voice?
    }

    /// What is chosen for speech on the server, and how long recordings stay there.
    struct Voice: Decodable, Equatable {
        var listen: Bool
        var speak: Bool
        /// Days; 0 is not at all, -1 is always.
        var keep_days: Int
        var kept: Int?
        /// How many recordings each choice deletes at once.
        var would_go: [String: Int]?

        static let choices = [0, 7, 30, 365, -1]
        static func words(_ days: Int) -> String {
            switch days {
            case 0: return AppLocalized("Not at all")
            case 7: return AppLocalized("7 days")
            case 30: return AppLocalized("30 days")
            case 365: return AppLocalized("1 year")
            default: return AppLocalized("Always")
            }
        }
        /// What is asked before a choice deletes something; nil when it deletes nothing.
        func question(_ days: Int) -> String? {
            let gone = would_go?[String(days)] ?? 0
            guard gone > 0 else { return nil }
            return gone == 1 ? AppLocalized("1 recording is older and is deleted at once, on every device. Its words stay.")
                : String(format: AppLocalized("%lld recordings are older and are deleted at once, on every device. Their words stay."), gone)
        }
    }

    /// Voice messages can be recorded: something on the server recognises speech.
    var listens: Bool { plan.voice?.listen == true && NanoMuseCloud.isSignedIn }

    @Published private(set) var plan = Plan() { didSet { PuckAskLevel.remember(plan.safety_level) } }

    /// Approvals and questions under Tasks.
    var waiting: Int { plan.rooms?.waiting ?? 0 }
    var waitingWords: String {
        waiting == 1 ? AppLocalized("1 waiting for you") : String(format: AppLocalized("%lld waiting for you"), waiting)
    }
    /// What the tab says: "Tasks, 2 waiting for you".
    var tasksLabel: String {
        waiting == 0 ? AppLocalized("Tasks") : waiting == 1 ? AppLocalized("Tasks, 1 waiting for you")
            : String(format: AppLocalized("Tasks, %lld waiting for you"), waiting)
    }

    /// The account has an always-on runtime. It writes the Feed, so this phone does not write one on its own.
    var present: Bool { UserDefaults.standard.string(forKey: Self.key) != nil }

    /// New goals and routines go to the server, whichever device they are made on.
    var writable: Bool { plan.writable == true && NanoMuseCloud.isSignedIn }

    private static let key = "nanomuse.server.plan"

    private init() {
        // Not through the setter: it writes a setting, the views that follow the settings ask for
        // `shared` while it is still being made, and the app is gone at its start.
        if let saved = UserDefaults.standard.string(forKey: Self.key) { _plan = Published(initialValue: Self.parse(saved)) }
    }

    static func parse(_ text: String) -> Plan {
        (try? JSONDecoder().decode(Plan.self, from: Data(text.utf8))) ?? Plan()
    }

    func apply(_ text: String) {
        UserDefaults.standard.set(text, forKey: Self.key)
        plan = Self.parse(text)
        NanoMuseServerRooms.shared.refresh()
        NanoMusePlanHandover.run()
    }

    /// One change on the server (`op` and its fields); the rooms show the plan it answers with.
    @discardableResult
    func change(_ body: [String: Any]) async throws -> String {
        let account = NanoMuseAccountData.shared.current
        let reply = try await NanoMuseCloud.changePlan(body)
        guard account == NanoMuseAccountData.shared.current else { throw CancellationError() }
        if let answer = reply["plan"], let data = try? JSONSerialization.data(withJSONObject: answer) {
            let text = String(decoding: data, as: UTF8.self)
            UserDefaults.standard.set(text, forKey: Self.key)
            plan = Self.parse(text)
            NanoMuseServerRooms.shared.refresh()
        }
        return reply["id"] as? String ?? ""
    }

    func forget() {
        UserDefaults.standard.removeObject(forKey: Self.key)
        plan = Plan()
        NanoMuseServerRooms.shared.forget()
    }

    /// For the system prompt: that these exist, and that this phone does not run them.
    var promptFragment: String? {
        guard !plan.goals.isEmpty || !plan.routines.isEmpty else { return nil }
        let lines = plan.goals.prefix(20).map { "- goal \($0.id): \($0.title) (\($0.detail))" }
            + plan.routines.prefix(20).map { "- routine \($0.id): \($0.text.prefix(200)) (\($0.detail))" }
        return "## Goals and routines on the server\nThe user's always-on server carries these out by itself; do not run or recreate them on this phone. "
            + "To add or change one, use the goal and routine tools of the MCP server when it is available. To note progress on a goal or mark it done, "
            + "you can also end your reply with one `nanomuse-goal-update` block holding its goal_id.\n" + lines.joined(separator: "\n")
    }
}

/// The MCP servers this account's relay hands to its phones.
@MainActor
enum NanoMuseAccountConnectors {
    /// name → the JSON last applied. A server the person deleted or changed stays as they left it
    /// until the relay hands out something new.
    private static let key = "nanomuse.account.connectors"
    /// Requests are numbered: an answer that comes after a newer one's is not taken.
    private static var round = 0
    private static var taken = 0

    private static var applied: [String: String] {
        get { (UserDefaults.standard.dictionary(forKey: key) as? [String: String]) ?? [:] }
        set { UserDefaults.standard.set(newValue, forKey: key) }
    }

    static func refresh() async {
        let account = NanoMuseAccountData.shared.current
        round += 1
        let mine = round
        guard NanoMuseCloud.isSignedIn, let reply = try? await NanoMuseCloud.accountConnectors(),
              let rows = reply["connectors"] as? [[String: Any]], account == NanoMuseAccountData.shared.current,
              mine > taken else { return }
        taken = mine
        let known = NanoMuseSharedConnections.shared
        known.rows = rows.compactMap(NanoMuseSharedConnections.Row.init)
        known.canShare = (reply["can_share"] as? Bool) ?? false
        known.shareNew = (reply["share_new"] as? Bool) ?? false
        take(rows)
    }

    /// What of the account's list this phone takes over.
    static func take(_ rows: [[String: Any]]) {
        var applied = Self.applied
        var names = Set<String>()
        for row in rows {
            guard let name = row["name"] as? String, !name.isEmpty, let url = row["url"] as? String, !url.isEmpty,
                  let data = try? JSONSerialization.data(withJSONObject: row.filter { !["shared", "device", "label"].contains($0.key) },
                                                         options: [.sortedKeys]) else { continue }
            names.insert(name)
            let mark = NanoMuseDocsSync.sha256Hex(String(decoding: data, as: UTF8.self))
            if applied[name] == mark { continue }
            let headers = row["headers"] as? [String: String]
            // a reference would be filled in from this phone's own variables
            if NanoMuseSharedConnections.refers(url, headers) { continue }
            let servers = MCPStore.shared.servers
            let before = servers.first { $0.id == name }
            // a server of the same name or address the person set up themselves is theirs
            let address = NanoMuseSharedConnections.address(url)
            if servers.contains(where: { ($0.id == name || $0.url.map(NanoMuseSharedConnections.address) == address)
                && (applied[name] == nil || $0.id != name) }) { continue }
            MCPStore.shared.add(MCPServerConfig(
                id: name,
                note: row["note"] as? String,
                enabled: before?.enabled ?? true,
                url: url,
                headers: headers
            ))
            applied[name] = mark
        }
        for gone in applied.keys where !names.contains(gone) {
            MCPStore.shared.delete(id: gone)
            applied.removeValue(forKey: gone)
        }
        Self.applied = applied
    }

    /// Share a server of this phone with the account's other devices, or stop it.
    /// `instead`: the server as it was before an edit that may have changed its address.
    static func share(_ server: MCPServerConfig, _ on: Bool, instead: MCPServerConfig? = nil) async throws {
        let known = NanoMuseSharedConnections.shared
        let row = known.row(for: server) ?? instead.flatMap(known.row(for:))
        if on {
            guard NanoMuseSharedConnections.shareable(server), let url = server.url else { return }
            let name = row?.name ?? NanoMuseSharedConnections.freeName(server.id, taken: known.rows.map(\.name))
            var body: [String: Any] = ["url": url, "headers": server.headers ?? [:], "label": server.id]
            if let note = server.note { body["note"] = note }
            _ = try await NanoMuseCloud.changeConnector("PUT", name, body: body)
        } else if let row, row.shared {
            _ = try await NanoMuseCloud.changeConnector("DELETE", row.name, body: nil)
            // it stays here as a server of this phone's own
            applied.removeValue(forKey: server.id)
        }
        await refresh()
    }

    /// Deleted here by the person: shared from this phone, it leaves the other devices too.
    static func removed(_ server: MCPServerConfig) {
        guard let row = NanoMuseSharedConnections.shared.row(for: server), row.shared,
              row.device == NanoMuseHub.shared.deviceId else { return }
        Task {
            _ = try? await NanoMuseCloud.changeConnector("DELETE", row.name, body: nil)
            await refresh()
        }
    }

    /// Signed out: the account's servers and their keys leave with it.
    static func forget() {
        taken = round   // what is still under way was the old account's
        for name in applied.keys { MCPStore.shared.delete(id: name) }
        UserDefaults.standard.removeObject(forKey: key)
        NanoMuseSharedConnections.shared.forget()
    }
}

/// What the account shares, for the screens: which connections every device has, and whether the
/// relay can share at all. Shared are HTTP servers with a key or none; a command, a server on the
/// phone itself and an OAuth sign-in stay on the device they were set up on.
@MainActor
final class NanoMuseSharedConnections: ObservableObject {
    static let shared = NanoMuseSharedConnections()

    struct Row: Equatable {
        var name: String
        var url: String
        /// false: set up by the relay's operator for this kind of device.
        var shared: Bool
        var device: String

        init?(_ json: [String: Any]) {
            guard let name = json["name"] as? String, let url = json["url"] as? String else { return nil }
            self.name = name
            self.url = url
            shared = (json["shared"] as? Bool) ?? false
            device = (json["device"] as? String) ?? ""
        }
    }

    @Published var rows: [Row] = []
    @Published var canShare = false
    @Published var shareNew = false

    func forget() {
        rows = []
        canShare = false
        shareNew = false
    }

    func row(for server: MCPServerConfig) -> Row? {
        guard let url = server.url else { return nil }
        let here = Self.address(url)
        return rows.first { Self.address($0.url) == here }
    }

    func isShared(_ server: MCPServerConfig) -> Bool { row(for: server)?.shared ?? false }

    /// Whether the switch is offered: not for one the relay's operator handed out.
    func offers(_ server: MCPServerConfig) -> Bool {
        canShare && Self.shareable(server) && row(for: server)?.shared != false
    }

    nonisolated static func shareable(_ server: MCPServerConfig) -> Bool {
        guard let url = server.url, let parts = URLComponents(string: url), let host = parts.host?.lowercased(),
              ["http", "https"].contains(parts.scheme?.lowercased() ?? ""), server.oauth == nil,
              !refers(url, server.headers) else { return false }
        let bare = host.trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        return !(bare == "localhost" || bare.hasSuffix(".localhost") || bare.hasPrefix("127.") || bare == "::1" || bare == "0.0.0.0")
    }

    /// The connections for the prompt, and what to tell the person when none has what they ask for.
    nonisolated static func promptFragment(_ servers: String?) -> String {
        (servers.map { $0 + "\n" } ?? "No MCP server is connected on this phone.\n")
            + "When the user asks for something from a service (mail, calendar, files, a shop) that no connection or tool here offers, say plainly "
            + "that this phone has no connection to it, and that they can add one under Settings, Connectors, or switch on \u{201C}On all your devices\u{201D} for it on a "
            + "device that has it. When a connection is there but a call fails, give the reason the call returned. Do not call it a passing problem unless the reason says so."
    }

    /// `$NAME` in an address or a header is filled in from the variables of the device it is on.
    nonisolated static func refers(_ url: String, _ headers: [String: String]?) -> Bool {
        ([url] + (headers.map { Array($0.values) } ?? []))
            .contains { $0.range(of: #"\$\{?[A-Za-z_]"#, options: .regularExpression) != nil }
    }

    /// The server without its query, where a key may ride.
    nonisolated static func address(_ url: String) -> String {
        guard var parts = URLComponents(string: url.trimmingCharacters(in: .whitespaces)) else { return url }
        parts.query = nil
        parts.fragment = nil
        let text = (parts.string ?? url).lowercased()
        return text.hasSuffix("/") ? String(text.dropLast()) : text
    }

    nonisolated static func freeName(_ id: String, taken: [String]) -> String {
        let plain = id.replacingOccurrences(of: "[^A-Za-z0-9._-]+", with: "-", options: .regularExpression)
            .trimmingCharacters(in: CharacterSet(charactersIn: "-._"))
        let name = plain.isEmpty ? "server" : String(plain.prefix(64))
        var free = name, n = 2
        while taken.contains(free) {
            free = "\(name.prefix(60))-\(n)"
            n += 1
        }
        return free
    }
}
