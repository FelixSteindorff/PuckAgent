import Foundation
import UIKit

/// The account as the phone's account page reads it — `GET /v1/me` in full (relay 0.14+: the
/// operator's limit, usage by kind and by model), the devices holding a key, the account's own
/// timeline, the password, and the ways out. Every field is optional on the wire: an older relay
/// sends fewer, and the page shows what it got. Mirror of the Android `CloudAccountScreen` data
/// and the desktop `AccountPage`.
struct NanoMuseSheet: Sendable {
    struct Spend: Sendable {
        var total: Double
        var grant: Double?
        var left: Double?
        var unlimited: Bool
        var warn: Bool
        var ownKeyDocs: String?
        /// Relay 0.21 (contract C11): the ways on for the person's region, as the relay lists them; nil from an older relay.
        var guidance: NanoMuseGuidance?

        /// What is left, from the relay or from the grant and the total.
        var remaining: Double? {
            if let left { return left }
            guard let grant else { return nil }
            return max(grant - total, 0)
        }
        /// How much of the operator's limit is used, in percent; nil when there is none. The relay
        /// counts in money because its prices are; a person is only shown the share.
        var limitUsed: Int? {
            guard !unlimited, let grant, grant > 0 else { return nil }
            return Int(min(max(total / grant, 0), 1) * 100 + 0.5)
        }
        var exhausted: Bool { !unlimited && grant != nil && (remaining ?? 1) <= 0 }
        var low: Bool { !unlimited && (warn || exhausted || ((grant ?? 0) > 0 && total / (grant ?? 1) >= 0.8)) }
    }

    struct UsageRow: Identifiable, Sendable {
        var id: String { model ?? kind }
        var kind: String
        var model: String?
        var requests: Int
        var promptTokens: Int64
        var completionTokens: Int64
    }

    var hint: String
    var channel: String
    var member: Bool
    var hasPassword: Bool
    var sessions: Int
    var spend: Spend?
    var today: [UsageRow]
    var total: [UsageRow]
    var byModel: [UsageRow]
    /// False when the server says it offers no model: there is nothing to limit then.
    var offersModels: Bool

    static func parse(_ reply: [String: Any]) -> NanoMuseSheet {
        let account = reply["account"] as? [String: Any] ?? [:]
        func num(_ v: Any?) -> Double? {
            if let n = v as? NSNumber { return n.doubleValue }
            if let s = v as? String { return Double(s) }
            return nil
        }
        func rows(_ v: Any?) -> [UsageRow] {
            (v as? [[String: Any]] ?? []).map { r in
                UsageRow(
                    kind: r["kind"] as? String ?? "",
                    model: r["model"] as? String,
                    requests: Int(num(r["requests"]) ?? 0),
                    promptTokens: Int64(num(r["prompt_tokens"]) ?? 0),
                    completionTokens: Int64(num(r["completion_tokens"]) ?? 0)
                )
            }
        }
        var spend: Spend?
        if let s = reply["spend"] as? [String: Any] {
            spend = Spend(
                total: num(s["total"]) ?? 0,
                grant: num(s["grant"]),
                left: s["left"] is NSNull ? nil : num(s["left"]),
                unlimited: (s["unlimited"] as? Bool) ?? ((s["unlimited"] as? NSNumber)?.boolValue ?? false),
                warn: (s["warn"] as? Bool) ?? ((s["warn"] as? NSNumber)?.boolValue ?? false),
                ownKeyDocs: (s["own_key_docs"] as? String).flatMap { $0.isEmpty ? nil : $0 },
                guidance: NanoMuseGuidance.parse(s["guidance"] as? [String: Any])
            )
        }
        let usage = reply["usage"] as? [String: Any] ?? [:]
        let todayBlock = usage["today"] as? [String: Any] ?? [:]
        let totalBlock = usage["total"] as? [String: Any] ?? [:]
        return NanoMuseSheet(
            hint: account["hint"] as? String ?? "",
            channel: account["channel"] as? String ?? "",
            member: (account["member"] as? Bool) ?? ((account["member"] as? NSNumber)?.boolValue ?? false),
            hasPassword: (account["has_password"] as? Bool) ?? ((account["has_password"] as? NSNumber)?.boolValue ?? false),
            sessions: Int(num(account["sessions"]) ?? 0),
            spend: spend,
            today: rows(todayBlock["by_kind"]),
            total: rows(totalBlock["by_kind"]),
            byModel: rows(totalBlock["by_model"]),
            offersModels: (reply["models"] as? [Any]).map { !$0.isEmpty } ?? true
        )
    }
}

/// One device holding a key for the account.
struct NanoMuseSession: Identifiable, Sendable {
    var id: String { prefix }
    var prefix: String
    var device: String
    var via: String
    var createdAt: Date
    var lastUsedAt: Date?
    var current: Bool
}

/// A line of the account's own timeline: sign-ins, settings, refusals — never message content.
struct NanoMuseEvent: Identifiable, Sendable {
    var id: String
    var at: Date
    var kind: String
    var detail: String
}

/// `GET /v1/config` (relay 0.15): what a client prints before anyone signs in.
struct NanoMuseConfig: Sendable {
    var allowanceCny: Double?
    var signupOpen: Bool?
    /// Where the server can send a sign-in code (relay 0.38). One that does not say is offered
    /// with an e-mail address only; a number typed anyway still goes to it.
    var signIn: [String] = []
    var takesPhone: Bool { signIn.contains("phone") }
    var takesEmail: Bool { !takesPhone || signIn.contains("email") }

    /// Keep one relay's figures for ten minutes. A previous sheet's reply can arrive
    /// after another server was chosen, or after the sheet was closed.
    @MainActor
    final class Cache {
        private var entry: (base: String, at: Date, config: NanoMuseConfig)?

        func value(currentBase: () -> String, load: @MainActor () async throws -> NanoMuseConfig) async -> NanoMuseConfig? {
            let base = currentBase()
            if let entry, entry.base == base, Date().timeIntervalSince(entry.at) < 600 {
                return entry.config
            }
            guard let config = try? await load(), !Task.isCancelled, currentBase() == base else { return nil }
            entry = (base, Date(), config)
            return config
        }
    }
}

extension NanoMuseCloud {
    private static let configCache = NanoMuseConfig.Cache()

    static func config() async -> NanoMuseConfig? {
        await configCache.value(currentBase: { baseURL }) {
            func num(_ v: Any?) -> Double? { (v as? NSNumber)?.doubleValue }
            let reply = try await call("GET", "/v1/config", body: nil, token: nil)
            return NanoMuseConfig(
                allowanceCny: num(reply["allowance_cny"]),
                signupOpen: reply["signup_open"] as? Bool,
                signIn: reply["sign_in"] as? [String] ?? []
            )
        }
    }

    private static func key() throws -> String {
        guard let key = apiKey else { throw CloudError(code: "signed_out", message: "Sign in first", status: 401) }
        return key
    }

    /// The whole of `/v1/me`.
    static func sheet() async throws -> NanoMuseSheet {
        let reply = try await call("GET", "/v1/me", body: nil, token: key())
        account = parseAccount(reply)
        NanoMuseAllowance.shared.absorb(me: reply) // the 80 % heads-up, the region's guidance (contract C11)
        return NanoMuseSheet.parse(reply)
    }

    /// Every device holding a key, this one marked.
    static func sessions() async throws -> [NanoMuseSession] {
        let reply = try await call("GET", "/v1/me/sessions", body: nil, token: key())
        return (reply["sessions"] as? [[String: Any]] ?? []).compactMap { s in
            guard let prefix = s["prefix"] as? String else { return nil }
            let created = (s["created_at"] as? NSNumber)?.doubleValue ?? 0
            let used = (s["last_used_at"] as? NSNumber)?.doubleValue
            return NanoMuseSession(
                prefix: prefix,
                device: s["device"] as? String ?? "",
                via: s["via"] as? String ?? "code",
                createdAt: Date(timeIntervalSince1970: created),
                lastUsedAt: used.map { Date(timeIntervalSince1970: $0) },
                current: (s["current"] as? Bool) ?? ((s["current"] as? NSNumber)?.boolValue ?? false)
            )
        }
    }

    /// Retire one device's key.
    static func revokeSession(prefix: String) async throws {
        let safe = prefix.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? prefix
        _ = try await call("DELETE", "/v1/me/sessions/\(safe)", body: nil, token: key())
    }

    /// The account's timeline, newest first.
    static func events(limit: Int = 40) async throws -> [NanoMuseEvent] {
        let reply = try await call("GET", "/v1/me/events?limit=\(limit)", body: nil, token: key())
        return (reply["events"] as? [[String: Any]] ?? []).enumerated().map { index, e in
            let ts = (e["ts"] as? NSNumber)?.doubleValue ?? 0
            let id = (e["id"] as? NSNumber).map { "\($0)" } ?? "\(ts)-\(index)"
            return NanoMuseEvent(id: id, at: Date(timeIntervalSince1970: ts), kind: e["kind"] as? String ?? "", detail: e["detail"] as? String ?? "")
        }
    }

    /// Set or change the password; an empty `password` with `current` removes it.
    static func setPassword(_ password: String, current: String?) async throws {
        var body: [String: Any] = ["password": password]
        if let current, !current.isEmpty { body["current"] = current }
        _ = try await call("POST", "/v1/auth/password", body: body, token: key())
    }

    /// Every device's key, this phone's included; then the provider leaves the app, and this
    /// phone's copy of the account's data stays only with `keep` (contract C12).
    static func signOutEverywhere(keep: Bool = false) async throws {
        _ = try await call("POST", "/v1/auth/sign-out-all", body: ["all": true], token: key())
        await forgetLocally(keep: keep)
    }

    /// The account, its keys, ledger, devices and synced conversations — gone for good at the
    /// relay; and everything of it on this phone — chats, memory, feed, goals, face, the key —
    /// goes too (contract C12). The next sign-in with the same address is a new account.
    static func deleteAccount() async throws {
        _ = try await call("POST", "/v1/auth/delete", body: nil, token: key())
        await forgetLocally(keep: false)
    }
}
