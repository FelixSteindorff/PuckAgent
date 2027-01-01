//
//  NanoMuseServerSide.swift
//  nanoMuse
//
//  What the account's always-on runtime does for this phone, over the relay: its goals and routines
//  (the `plan` document), listed in Goals and carried out there alone, so nothing runs twice.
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
}
