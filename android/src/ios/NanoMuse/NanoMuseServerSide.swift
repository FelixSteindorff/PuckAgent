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
        var note: String?
        var steps: [Step]?

        var paused: Bool { status == "paused" }
        var detail: String {
            let count = (progress ?? "").hasSuffix("/0") ? "" : (progress ?? "")
            let until = NanoMuseGoalDeadline.date(due).map { String(format: AppLocalized("Due %@"), $0.formatted(date: .abbreviated, time: .omitted)) } ?? ""
            return [paused ? AppLocalized("Paused") : "", count, next ?? "", until, note ?? ""].filter { !$0.isEmpty }.joined(separator: " · ")
        }
    }

    struct Routine: Decodable, Identifiable, Equatable {
        let id: String
        let text: String
        var status: String?
        var `repeat`: String?
        var next_at: String?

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

    struct Plan: Decodable, Equatable {
        var goals: [Goal] = []
        var routines: [Routine] = []
        /// The server takes changes from the account's devices: new goals and routines go there.
        var writable: Bool?
    }

    @Published private(set) var plan = Plan()

    /// The account has an always-on runtime. It writes the Feed, so this phone does not write one on its own.
    var present: Bool { UserDefaults.standard.string(forKey: Self.key) != nil }

    /// New goals and routines go to the server, whichever device they are made on.
    var writable: Bool { plan.writable == true && NanoMuseCloud.isSignedIn }

    private static let key = "nanomuse.server.plan"

    private init() {
        if let saved = UserDefaults.standard.string(forKey: Self.key) { plan = Self.parse(saved) }
    }

    static func parse(_ text: String) -> Plan {
        (try? JSONDecoder().decode(Plan.self, from: Data(text.utf8))) ?? Plan()
    }

    func apply(_ text: String) {
        UserDefaults.standard.set(text, forKey: Self.key)
        plan = Self.parse(text)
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
        }
        return reply["id"] as? String ?? ""
    }

    func forget() {
        UserDefaults.standard.removeObject(forKey: Self.key)
        plan = Plan()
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

    static func refresh() async {
        let account = NanoMuseAccountData.shared.current
        guard NanoMuseCloud.isSignedIn, let reply = try? await NanoMuseCloud.accountConnectors(),
              let rows = reply["connectors"] as? [[String: Any]], account == NanoMuseAccountData.shared.current else { return }
        var applied = (UserDefaults.standard.dictionary(forKey: key) as? [String: String]) ?? [:]
        var names = Set<String>()
        for row in rows {
            guard let name = row["name"] as? String, !name.isEmpty, let url = row["url"] as? String, !url.isEmpty,
                  let data = try? JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]) else { continue }
            names.insert(name)
            let mark = NanoMuseDocsSync.sha256Hex(String(decoding: data, as: UTF8.self))
            if applied[name] == mark { continue }
            let before = MCPStore.shared.servers.first { $0.id == name }
            // a server of the same name the person set up themselves is theirs
            if before != nil && applied[name] == nil { continue }
            MCPStore.shared.add(MCPServerConfig(
                id: name,
                note: row["note"] as? String,
                enabled: before?.enabled ?? true,
                url: url,
                headers: row["headers"] as? [String: String]
            ))
            applied[name] = mark
        }
        for gone in applied.keys where !names.contains(gone) {
            MCPStore.shared.delete(id: gone)
            applied.removeValue(forKey: gone)
        }
        UserDefaults.standard.set(applied, forKey: key)
    }

    /// Signed out: the account's servers and their keys leave with it.
    static func forget() {
        let applied = (UserDefaults.standard.dictionary(forKey: key) as? [String: String]) ?? [:]
        for name in applied.keys { MCPStore.shared.delete(id: name) }
        UserDefaults.standard.removeObject(forKey: key)
    }
}
