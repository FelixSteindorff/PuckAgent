import CryptoKit
import Foundation

/// What the steps this phone decides itself go by. The person's setting is the server's
/// (PuckAskLevel); here it only says whether this phone is careful. `unattended` can no longer
/// be chosen, and a phone that had it is balanced.
enum NanoMuseSafetyLevel: String {
    case cautious, balanced, unattended

    static let legacyKey = "nanomuse.safety_level"
    static let key = "nanomuse.safety_level_v2"

    static var current: Self { choice(in: .standard) }

    static func choice(in defaults: UserDefaults) -> Self {
        if let server = PuckAskLevel.known(in: defaults) { return server == .cautious ? .cautious : .balanced }
        let saved = defaults.string(forKey: key) ?? defaults.string(forKey: legacyKey)
        return saved == Self.cautious.rawValue ? .cautious : .balanced
    }

    static let needsPermission = "Unattended mode stopped this step. Report confirmed progress and the blocked step without asking a question. Do not ask for permission, hand it over, retry or work around it."
}

/// Optional reasons typed on this device, keyed by a digest of the original approval scope.
enum NanoMuseDeclineNotes {
    static let maxLength = 240
    private static let key = "nanomuse.approval_decline_notes"

    static func scope(_ parts: String...) -> String {
        let encoded = parts.map { "\($0.utf8.count):\($0)" }.joined(separator: "|")
        return SHA256.hash(data: Data(encoded.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    static func reason(_ scope: String?) -> String? {
        guard let scope else { return nil }
        return notes.first { $0["scope"] == scope }?["reason"]
    }

    @MainActor
    static func remember(_ scope: String?, reason: String?) {
        guard let scope, let reason else { return }
        let text = String(reason.trimmingCharacters(in: .whitespacesAndNewlines).prefix(maxLength))
        guard !text.isEmpty else { return }
        let history = notes.filter { $0["scope"] != scope }
        UserDefaults.standard.set([["scope": scope, "reason": text]] + Array(history.prefix(63)), forKey: key)
    }

    @MainActor
    static func clear() { UserDefaults.standard.removeObject(forKey: key) }

    private static var notes: [[String: String]] {
        UserDefaults.standard.array(forKey: key) as? [[String: String]] ?? []
    }
}
