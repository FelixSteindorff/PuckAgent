//
//  NanoMusePublicWatches.swift
//  nanoMuse
//
//  The public sources the account's server follows (nanomuse/server/public_watches.py, through
//  `/v1/me/watches`): shown and changed here, read and judged there. What an earlier version of
//  this app followed by itself is handed over once; an entry leaves the phone only when the
//  server has said that it has it.
//

import Foundation
import SwiftUI

struct NanoMuseWatchRow: Identifiable, Equatable {
    let id, kind, target, label, status: String
    let origin: String?
    let lastChecked: Date?
    let unavailable: Bool

    init?(_ json: [String: Any]) {
        guard let kind = json["kind"] as? String, let target = json["target"] as? String, let status = json["status"] as? String else { return nil }
        self.kind = kind
        self.target = target
        self.status = status
        id = json["id"] as? String ?? kind + " " + target
        label = json["label"] as? String ?? target
        origin = json["origin"] as? String
        lastChecked = NanoMuseFeedLook.date(json["last_checked"] as? String)
        unavailable = json["unavailable"] as? Bool ?? false
    }
}

/// The list an earlier version kept in the preferences (`{enabled, rows}`), and what is left of
/// it once the server has answered.
enum NanoMuseWatchHandover {
    static func rows(_ state: [String: Any]) -> [[String: Any]] {
        (state["rows"] as? [[String: Any]] ?? []).filter { row in
            ["active", "paused", "suggested"].contains(row["status"] as? String ?? "") && NanoMuseWatchRow(row) != nil
        }
    }

    /// A list that was switched off here does not start looking there.
    static func given(_ state: [String: Any]) -> [[String: Any]] {
        let off = state["enabled"] as? Bool == false
        return rows(state).map { row in
            var out = row.filter { ["kind", "target", "status", "origin"].contains($0.key) }
            if off, out["status"] as? String == "active" { out["status"] = "paused" }
            return out
        }
    }

    /// The rows the server did not take, one word for each that was sent; nil when the answer
    /// does not fit the question, and then everything stays.
    static func left(_ state: [String: Any], results: [String]) -> [[String: Any]]? {
        let sent = rows(state)
        guard sent.count == results.count else { return nil }
        return zip(sent, results).filter { !["taken", "known"].contains($0.1) }.map(\.0)
    }
}

@MainActor
final class NanoMusePublicWatches: ObservableObject {
    static let shared = NanoMusePublicWatches()

    typealias Ask = @MainActor ([String: Any]?) async throws -> [String: Any]

    enum Obstacle: Equatable {
        case signedOut, tooOld, unreachable

        var words: String {
            switch self {
            case .signedOut: return AppLocalized("Sign in to your Puck Server first. It follows the sources.")
            case .tooOld: return AppLocalized("Your server is too old for this. Update it, then come back.")
            case .unreachable: return AppLocalized("Your server cannot be reached right now.")
            }
        }
    }

    // The account lifecycle puts aside and restores nanomuse.feed.* preferences.
    static let storage = "nanomuse.feed.publicWatches"
    private static let pause: TimeInterval = 10 * 60

    @Published private(set) var rows: [NanoMuseWatchRow] = []
    @Published private(set) var enabled = true
    @Published private(set) var loaded = false
    @Published private(set) var busy = false
    @Published private(set) var obstacle: Obstacle?
    /// What the server did not take over. It is not looked after here any more.
    @Published private(set) var kept: [NanoMuseWatchRow] = []

    private var revision = ""
    private var generation = UUID()
    private var handing = false
    private var nextTry = Date.distantPast
    private let ask: Ask
    private let defaults: UserDefaults
    private let owner: @MainActor () -> String

    init(ask: @escaping Ask = { try await NanoMuseCloud.publicWatches($0) },
         defaults: UserDefaults = .standard,
         owner: @escaping @MainActor () -> String = { NanoMuseAccountData.shared.current }) {
        self.ask = ask
        self.defaults = defaults
        self.owner = owner
        kept = Self.local(defaults).compactMap(NanoMuseWatchRow.init)
    }

    func accountChanged() {
        generation = UUID()
        nextTry = .distantPast
        rows = []
        loaded = false
        obstacle = nil
        kept = Self.local(defaults).compactMap(NanoMuseWatchRow.init)
    }

    private static func state(_ defaults: UserDefaults) -> [String: Any]? {
        guard let data = defaults.data(forKey: storage) else { return nil }
        return try? JSONSerialization.jsonObject(with: data) as? [String: Any]
    }

    private static func local(_ defaults: UserDefaults) -> [[String: Any]] {
        state(defaults).map(NanoMuseWatchHandover.rows) ?? []
    }

    // MARK: The server's list

    func load() async {
        await handOver(now: true)
        _ = await say(nil)
    }

    /// One change to a row, a new source or the switch. False when it was not taken: the list is
    /// then the server's of this moment.
    @discardableResult
    func edit(_ fields: [String: Any]) async -> Bool {
        guard loaded, !busy else { return false }
        busy = true
        defer { busy = false }
        var change = fields
        change["op"] = "edit"
        change["revision"] = revision
        guard let answer = await say(change) else { return false }
        return (answer["error"] as? String ?? "").isEmpty
    }

    private func say(_ change: [String: Any]?) async -> [String: Any]? {
        let mine = generation
        do {
            let answer = try await ask(change)
            guard mine == generation else { return nil }
            take(answer)
            return answer
        } catch {
            guard mine == generation else { return nil }
            switch (error as? NanoMuseCloudError)?.status {
            case 401: obstacle = .signedOut
            case 404: obstacle = .tooOld
            // a change that cannot be read (an address that is none) is no trouble with the server
            case 400: break
            default: obstacle = .unreachable
            }
            return nil
        }
    }

    private func take(_ view: [String: Any]) {
        obstacle = nil
        loaded = true
        enabled = view["enabled"] as? Bool ?? true
        revision = view["revision"] as? String ?? ""
        rows = (view["watches"] as? [[String: Any]] ?? []).compactMap(NanoMuseWatchRow.init)
    }

    // MARK: What this phone followed itself

    /// Gives the server what an earlier version followed here. Without one, or with one that is
    /// too old, everything stays and is tried again later. Asked twice, the server says that it
    /// knows them already.
    func handOver(now: Bool = false) async {
        guard !handing, now || Date() >= nextTry, let state = Self.state(defaults) else { return }
        let given = NanoMuseWatchHandover.given(state)
        guard !given.isEmpty else { return keep([]) }
        handing = true
        defer { handing = false }
        nextTry = Date().addingTimeInterval(Self.pause)
        let mine = generation, account = owner()
        guard let answer = await say(["op": "take_over", "watches": given]), mine == generation, account == owner(),
              let left = NanoMuseWatchHandover.left(state, results: answer["results"] as? [String] ?? []) else { return }
        keep(left)
    }

    /// The person does not want one that stayed.
    func forget(_ row: NanoMuseWatchRow) {
        keep(Self.local(defaults).filter { NanoMuseWatchRow($0)?.id != row.id })
    }

    private func keep(_ left: [[String: Any]]) {
        if left.isEmpty {
            defaults.removeObject(forKey: Self.storage)
        } else if var state = Self.state(defaults) {
            state["rows"] = left
            if let data = try? JSONSerialization.data(withJSONObject: state) { defaults.set(data, forKey: Self.storage) }
        }
        kept = left.compactMap(NanoMuseWatchRow.init)
    }
}
