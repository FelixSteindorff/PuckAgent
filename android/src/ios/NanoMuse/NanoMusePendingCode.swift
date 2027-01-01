import Foundation

/// A sign-in code that was asked for and not used yet. Whoever leaves the app to read the mail may
/// find it started anew; the field for the code is then still there, for as long as the code counts.
/// The code itself is never kept.
struct NanoMusePendingCode: Codable, Equatable {
    /// The server's own default, `CODE_TTL_S`.
    static let lifetime: TimeInterval = 600
    static let pause: TimeInterval = 60
    private static let key = "puck.signin.pendingCode"

    let relay: String
    let identifier: String
    let sentAt: Date

    /// Seconds until another code may be asked for.
    func wait(now: Date = Date()) -> Int {
        min(Int(Self.pause), max(0, Int((Self.pause - now.timeIntervalSince(sentAt)).rounded(.up))))
    }

    func save(_ defaults: UserDefaults = .standard) {
        defaults.set(try? JSONEncoder().encode(self), forKey: Self.key)
    }

    static func forget(_ defaults: UserDefaults = .standard) {
        defaults.removeObject(forKey: key)
    }

    /// The one for this server, if it still counts. One that does not is forgotten, with its address.
    static func current(relay: String, now: Date = Date(), _ defaults: UserDefaults = .standard) -> NanoMusePendingCode? {
        guard let data = defaults.data(forKey: key) else { return nil }
        guard let kept = try? JSONDecoder().decode(Self.self, from: data), kept.relay == relay,
              (0..<lifetime).contains(now.timeIntervalSince(kept.sentAt)) else {
            forget(defaults)
            return nil
        }
        return kept
    }
}
