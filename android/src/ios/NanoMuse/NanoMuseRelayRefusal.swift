//
//  NanoMuseRelayRefusal.swift
//  nanoMuse
//
//  What the relay said when it refused a model call, as a chat from before 1.2.0 keeps it: a
//  failed turn's error was stored as one line (`nm_relay:`), and the card under that message
//  (NanoMuseRelayRefusalCard) still says it in one plain sentence with the right button. Nothing
//  writes the line any more: the phone calls no model, and the server's own errors arrive as text.
//

import Foundation

enum NanoMuseRelayRefusal {
    /// What the relay said, in the words the cards are keyed by.
    enum Kind: String, Sendable {
        /// 429 `allowance_exhausted`, 402 `out_of_tokens`: the pool is spent — the ways-on card.
        case exhausted
        /// 429 `allowance_exhausted` with `paused: true` (relay 0.22): paused by the operator, not spent — the same card, another lead.
        case allowancePaused = "allowance_paused"
        /// 429 `daily_cap`: today's share is spent — the same card, the day's heading.
        case dailyCap = "daily_cap"
        /// 413 (the relay's `too_large`, or a proxy's plain page): shorten it or start a new chat.
        case tooLarge = "too_large"
        /// 400 `content_rejected`: the provider's content check declined the words (the relay's code, or a
        /// provider's own `DataInspectionFailed` on a key of one's own). Final: the same words come back
        /// refused, so nothing retries it; change them or start a new chat.
        case contentRejected = "content_rejected"
        /// 401: the key was retired elsewhere (`bad_key`), or the account was deleted (`account_deleted`).
        case signedOut = "signed_out"
        /// 403: the account is disabled, or this relay does not take it (`not_invited`, `signup_closed`).
        case disabled
        /// 429 otherwise: `rate_limited`, `too_many_in_flight`, `provider_busy` (with `retry_after`), `locked`.
        case busy
        /// 404 `model_not_offered`: the chosen model left the menu.
        case model
        /// 503 `service_paused` (relay 0.22): the operator paused the relay; nothing is lost.
        case servicePaused = "service_paused"
        /// 503 `sync_paused` (relay 0.22): conversation sync is off for now.
        case syncPaused = "sync_paused"
        /// 503 `hub_paused` (relay 0.22): the device hub is off for now.
        case hubPaused = "hub_paused"
        /// 5xx: the relay, or the provider behind it, did not answer.
        case relayDown = "relay_down"
        /// Any other refusal: the relay's own sentence is shown.
        case other
    }

    /// One refusal, as the chat keeps it.
    struct Refusal: Equatable, Sendable {
        var kind: Kind
        /// The HTTP status; 0 when none.
        var status: Int
        /// The relay's `code`; `http_<status>` without one.
        var code: String
        /// The relay's own sentence, English; empty when it sent none.
        var message: String = ""
        /// `retry_after` in seconds, when the relay said when to come back.
        var retryAfterS: Int? = nil
        /// Relay 0.22: one of the operator's switches, not use (`paused: true`).
        var paused: Bool = false

        /// The error `NanoMuseCloud.describe` turns into the sentence.
        var cloudError: NanoMuseCloudError {
            NanoMuseCloudError(code: code, message: message, status: status, retryAfterS: retryAfterS, paused: paused)
        }
    }

    /// `nm_relay:<kind>:<status>:<code>:<retry_after>:<paused>|<message>` (the same line as Android).
    private static let canonicalPrefix = "nm_relay:"

    /// The refusal behind a stored error line, or nil when it is not one of ours.
    static func fromCanonical(_ text: String) -> Refusal? {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard t.hasPrefix(canonicalPrefix) else { return nil }
        let rest = t.dropFirst(canonicalPrefix.count)
        let head: Substring
        let message: String
        if let bar = rest.firstIndex(of: "|") {
            head = rest[rest.startIndex..<bar]
            message = String(rest[rest.index(after: bar)...])
        } else {
            head = rest
            message = ""
        }
        let parts = head.split(separator: ":", omittingEmptySubsequences: false).map(String.init)
        guard parts.count >= 5, let kind = Kind(rawValue: parts[0]) else { return nil }
        return Refusal(kind: kind, status: Int(parts[1]) ?? 0, code: parts[2], message: message, retryAfterS: Int(parts[3]), paused: parts[4] == "1")
    }

    /// True when the stored error line is one of ours.
    static func isCanonical(_ text: String) -> Bool {
        text.trimmingCharacters(in: .whitespacesAndNewlines).hasPrefix(canonicalPrefix)
    }
}
