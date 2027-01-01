//
//  NanoMuseProviderReach.swift
//  nanoMuse
//
//  Why a provider did not answer, read off the error a chat keeps with a failed turn, so the
//  message shows a card that says what happened and what helps. The turns are from before
//  1.2.0, when the phone called the providers itself; the stored line is Android's too.
//

import Foundation

enum NanoMuseProviderReach {
    enum Kind: String, Sendable {
        case unreachable
        case regionBlocked = "region_blocked"
        case signedOut = "signed_out"
        case quota
        case rateLimited = "rate_limited"
        /// nanoMuse Cloud refused the turn (`nm_relay:` line; NanoMuseRelayRefusal): `detail` is the whole line, the card is NanoMuseRelayRefusalCard.
        case relay
    }

    struct Reach: Equatable, Sendable {
        var kind: Kind
        /// The host that did not answer, lower-case; empty when the text named none.
        var host: String
        /// What the vendor said, when it said something worth repeating; else the raw line.
        var detail: String = ""
        /// How long the vendor asked us to wait, when it said (`Retry-After`).
        var retryAfterS: Int? = nil

        var isChatGPTPlan: Bool { NanoMuseProviderReach.isPlanHost(host) }
    }

    /// The hosts of the ChatGPT plan: the Codex backend and the token endpoint.
    static let planHosts: Set<String> = ["chatgpt.com", "auth.openai.com"]
    static let regionCode = "unsupported_country_region_territory"

    private static let canonicalPrefix = "nm_reach:"
    private static let quotaMarkers = [
        "usage_limit_reached", "usage_not_included", "insufficient_quota", "quota_exceeded",
        "plan_limit", "exceeded your current quota", "reached your usage limit", "usage limit",
    ]
    private static let offlineWords = [
        "internet connection appears to be offline", "not connected to the internet",
        "could not connect to the server", "network connection was lost",
        "server with the specified hostname could not be found", "cannot find host",
        "connection refused", "connection reset", "network is unreachable", "unexpected end of stream",
        "stream was reset", "broken pipe", "connection abort",
    ]
    private static let timeoutWords = ["timed out", "timeout", "no response from server"]
    private static let tlsWords = ["ssl", "tls", "handshake", "certificate", "secure connection"]

    static func isPlanHost(_ host: String) -> Bool {
        let h = host.lowercased()
        return planHosts.contains { h == $0 || h.hasSuffix("." + $0) }
    }

    /// The failure behind `text`, or nil when it is not one this card is for. `hintHost` is
    /// the host of the provider the turn ran on, for the sentences that name none.
    static func classify(_ text: String, hintHost: String? = nil) -> Reach? {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        if t.isEmpty { return nil }
        if NanoMuseRelayRefusal.isCanonical(t) { return Reach(kind: .relay, host: "", detail: t) }
        if let c = parseCanonical(t) { return c }
        let low = t.lowercased()
        let hint = (hintHost ?? "").lowercased()
        let named = hostIn(t) ?? hint

        if low.contains(regionCode) { return Reach(kind: .regionBlocked, host: named, detail: vendorMessage(t)) }
        if quotaMarkers.contains(where: { low.contains($0) }) { return Reach(kind: .quota, host: named, detail: vendorMessage(t)) }

        let network = low.hasPrefix("network error")
            || offlineWords.contains(where: { low.contains($0) })
            || timeoutWords.contains(where: { low.contains($0) })
            || tlsWords.contains(where: { low.contains($0) })
        guard network else { return nil }
        // a provider's 5xx carries a status; a transport failure never does
        let hasStatus = ["500", "502", "503", "504", "529"].contains { low.range(of: "\\b\($0)\\b", options: .regularExpression) != nil }
        if hasStatus && !timeoutWords.contains(where: { low.contains($0) }) { return nil }
        return Reach(kind: .unreachable, host: named, detail: t)
    }

    /// `nm_reach:<kind>:<host>:<retry_after>|<detail>`, as a failed turn was stored.
    private static func parseCanonical(_ t: String) -> Reach? {
        guard t.hasPrefix(canonicalPrefix) else { return nil }
        let rest = t.dropFirst(canonicalPrefix.count)
        let head: Substring
        let detail: String
        if let bar = rest.firstIndex(of: "|") {
            head = rest[rest.startIndex..<bar]
            detail = String(rest[rest.index(after: bar)...])
        } else {
            head = rest
            detail = ""
        }
        let parts = head.split(separator: ":", omittingEmptySubsequences: false).map(String.init)
        guard parts.count >= 2, let kind = Kind(rawValue: parts[0]) else { return nil }
        let retry = parts.count > 2 ? Int(parts[2]) : nil
        return Reach(kind: kind, host: parts[1], detail: detail, retryAfterS: retry)
    }

    private static func hostIn(_ t: String) -> String? {
        if let r = t.range(of: "\\[host: ([A-Za-z0-9.\\-]+)\\]", options: .regularExpression) {
            let inner = t[r].dropFirst("[host: ".count).dropLast()
            return String(inner).lowercased()
        }
        if let r = t.range(of: "failed to connect to ([A-Za-z0-9.\\-]+)", options: .regularExpression) {
            return String(t[r].dropFirst("failed to connect to ".count)).lowercased()
        }
        if let r = t.range(of: "https?://([A-Za-z0-9.\\-]+)", options: .regularExpression) {
            let s = t[r]
            return String(s[s.range(of: "://")!.upperBound...]).lowercased()
        }
        return nil
    }

    /// The `error.message` of an OpenAI-shaped body inside `t`, or empty. Also read by the
    /// vendor sheet when a key is refused at save time.
    static func vendorMessage(_ t: String) -> String {
        guard let start = t.firstIndex(of: "{"), let data = String(t[start...]).data(using: .utf8),
              let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return "" }
        let err = json["error"] as? [String: Any] ?? json
        guard let m = err["message"] as? String, !m.isEmpty else { return "" }
        return String(m.prefix(300))
    }

    /// "2 h 5 min" / "40 min", for a Retry-After.
    static func duration(_ seconds: Int) -> String {
        let minutes = (seconds + 59) / 60
        let h = minutes / 60
        let m = minutes % 60
        if h > 0 { return String(format: AppLocalized("%d h %d min"), h, m) }
        return String(format: AppLocalized("%d min"), max(m, 1))
    }
}
