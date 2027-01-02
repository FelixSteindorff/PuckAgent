//
//  NanoMuseReplyVotes.swift
//  nanoMuse
//
//  The person's thumbs on replies, by the id a message has on every device (relay 0.36,
//  docs/cloud.md "Conversation sync"): what is known of them, and what the relay has not heard of
//  yet. A thumb set without a network stays here and goes up with the next push. Nothing here
//  talks to anybody; NanoMuseSync does. Runtime: `ConversationSync.vote`; desktop: `sync.ts`.
//

import Foundation

struct NanoMuseReplyVotes: Codable, Equatable {
    struct Vote: Codable, Equatable {
        /// `up` or `down`.
        var vote: String
        /// One of `NanoMuseFeedback.downReasons` after a thumb down, or empty.
        var reason = ""
    }

    struct Waiting: Codable, Equatable {
        /// `up`, `down`, or empty for one taken back.
        var vote: String
        var reason: String
        /// Unix seconds: the later vote stands, whichever device it comes from.
        var at: Int
    }

    static let batch = 100
    /// How long a thumb waits for a reply the relay does not know yet: it can still be on its way.
    static let patience = 60 * 60

    private(set) var known: [String: Vote] = [:]
    private(set) var waiting: [String: Waiting] = [:]

    mutating func set(_ mid: String, _ vote: Vote?, now: Date = Date()) {
        known[mid] = vote
        waiting[mid] = Waiting(vote: vote?.vote ?? "", reason: vote?.reason ?? "", at: Int(now.timeIntervalSince1970))
    }

    /// What goes up in one request.
    var next: [String: Waiting] {
        Dictionary(uniqueKeysWithValues: waiting.sorted { $0.value.at < $1.value.at }.prefix(Self.batch).map { ($0.key, $0.value) })
    }

    /// The relay has `sent`, but for the replies it does not know. Voted on again meanwhile, the
    /// newer thumb still has to go.
    mutating func sent(_ sent: [String: Waiting], unknown: Set<String> = [], now: Date = Date()) {
        for (mid, vote) in sent where waiting[mid] == vote {
            if unknown.contains(mid), Int(now.timeIntervalSince1970) - vote.at < Self.patience { continue }
            waiting[mid] = nil
        }
    }

    /// The thumbs of a pulled page. A thumb set here that has not gone up yet stands.
    mutating func apply(_ rows: [[String: Any]]) {
        for row in rows {
            guard let mid = (row["mid"] as? String)?.lowercased(), waiting[mid] == nil, let vote = row["vote"] as? String else { continue }
            known[mid] = ["up", "down"].contains(vote) ? Vote(vote: vote, reason: row["reason"] as? String ?? "") : nil
        }
    }
}

// MARK: - With VoiceOver

/// "Good reply" and "Bad reply" as actions of the reply itself. How it was rated is the
/// element's value; the reason for a thumb down is a few more actions on the same element, so
/// nobody loses their place in the chat for giving one, or for leaving it out.
@MainActor
enum NanoMuseReplyRating {
    static func value(_ vote: NanoMuseReplyVotes.Vote?) -> String {
        guard let vote else { return "" }
        guard vote.vote == "down" else { return AppLocalized("Rated as good") }
        let rated = AppLocalized("Rated as bad")
        return vote.reason.isEmpty ? rated : rated + ", " + reason(vote.reason)
    }

    static func actions(for mid: String) -> [NanoMuseMessageAction] {
        let feedback = NanoMuseFeedback.shared
        let current = feedback.votes[mid]
        func rate(_ vote: String, _ why: String? = nil) {
            feedback.vote(messageId: mid, vote, reason: why, keep: why != nil)
            let now = feedback.votes[mid]
            var words = now == nil ? AppLocalized("Rating taken back") : value(now)
            if now?.vote == "down", why == nil { words += ". " + AppLocalized("You can pick a reason among the actions.") }
            NanoMuseVoiceOver.say(words)
        }
        var all = [
            NanoMuseMessageAction(title: AppLocalized("Good reply")) { rate("up") },
            NanoMuseMessageAction(title: AppLocalized("Bad reply")) { rate("down") },
        ]
        if current?.vote == "down", current?.reason.isEmpty == true {
            all += NanoMuseFeedback.downReasons.map { why in NanoMuseMessageAction(title: reason(why)) { rate("down", why) } }
        }
        return all
    }

    private static func reason(_ code: String) -> String {
        String(format: AppLocalized("Reason: %@"), NanoMuseThumbsRow.downReasonText(code))
    }
}

extension ChatMessage {
    /// The rows of a stored turn become one bubble. The row that is an answer, words and no
    /// step, gives its blocks the id it has on every device; what was said on the way stays without.
    /// `whole` is the bubble they go into, when it is another one.
    @MainActor
    func nmAnswer(of raw: RawMessage, in whole: ChatMessage? = nil) {
        guard raw.role == .assistant, !raw.parts.contains(where: { if case .toolUse = $0 { return true } else { return false } }) else { return }
        for block in blocks where block.kind == .text { block.nmMid = raw.id.lowercased() }
        PuckQuestions.shared.dress(self)
        (whole ?? self).nmPictures(of: raw.id)
    }
}
