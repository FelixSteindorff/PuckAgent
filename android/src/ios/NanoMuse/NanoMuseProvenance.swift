//
//  NanoMuseProvenance.swift
//  nanoMuse
//
//  Who started the turn that runs in a chat: the person, or one of the phone's routines. It is
//  told by whoever starts it (`arm`) and lasts until the turn ends (`turnEnded`); a turn nobody
//  announced is the person's. The question after a Stop (NanoMuseFeedback) asks only the person.
//

import Foundation

enum NanoMuseProvenance {
    static let platform = "ios"

    static let deviceHeader = "X-NanoMuse-Device"
    static let platformHeader = "X-NanoMuse-Platform"

    static let runPerson = "person"
    static let runSchedule = "schedule"
    static let runFeed = "feed"
    static let runGoal = "goal"

    private static let lock = NSLock()
    /// Session id → who the turn under way belongs to, when it is not the person.
    private nonisolated(unsafe) static var runs: [String: String] = [:]

    /// The next turn in `session` is `run`'s (a routine's, the feed's, a goal's), until it ends.
    static func arm(session: String, run: String) {
        lock.lock(); defer { lock.unlock() }
        runs[session] = run
    }

    /// Who the turn under way in `session` belongs to.
    static func runOf(session: String) -> String {
        lock.lock(); defer { lock.unlock() }
        return runs[session] ?? runPerson
    }

    /// The turn in `session` is over, or did not start after all: the next one is the person's
    /// unless someone says otherwise.
    static func turnEnded(session: String) {
        lock.lock(); defer { lock.unlock() }
        runs[session] = nil
    }
}
