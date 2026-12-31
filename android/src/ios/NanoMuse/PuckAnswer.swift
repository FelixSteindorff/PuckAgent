//
//  PuckAnswer.swift
//  Puck
//
//  A question answered on its notification, on the iPhone's lock screen or on an Apple Watch. iOS
//  starts the app in the background for it, so there is no view, no chat and no hub here: one
//  change to the server (`approval_decide`), and a notification that says how it went. Nothing is
//  kept to be sent later: a yes that comes hours late is not what the person meant.
//
//  The answer carries a mark of the words that were shown (`seen`). The server takes a yes only for
//  exactly those (nanomuse/server/ask_note.py, docs/cloud.md).
//

import CryptoKit
import UIKit
import UserNotifications

@MainActor
enum PuckAnswer {
    struct Question: Equatable, Sendable {
        let id: String
        let title: String
        let body: String
        var url = "/"
        var category = ""
        /// The server's sign for the whole step, also for what the words leave out.
        var mark = ""

        init(id: String, title: String, body: String, url: String = "/", category: String = "", mark: String = "") {
            (self.id, self.title, self.body, self.url, self.category, self.mark) = (id, title, body, url, category, mark)
        }

        /// What the notification on this phone shows.
        init?(_ content: UNNotificationContent) {
            guard let puck = content.userInfo["puck"] as? [String: Any], let id = puck["id"] as? String, !id.isEmpty else { return nil }
            self.init(id: id, title: content.title, body: content.body, url: puck["url"] as? String ?? "/", category: content.categoryIdentifier, mark: puck["mark"] as? String ?? "")
        }
    }

    enum Press: Equatable { case open, no, yes, nothing }

    enum Outcome: Equatable {
        case done(Bool)
        case answered(Bool, on: String)
        case expired, changed, onlyInApp
        /// The question goes on waiting, as far as anybody can tell.
        case notSent, unknown, locked, signedOut
    }

    /// Only a tap on the notification itself opens the app. Whatever button iOS names, now or in a
    /// later version, is never taken for one.
    nonisolated static func press(_ action: String) -> Press {
        switch action {
        case UNNotificationDefaultActionIdentifier: return .open
        case PuckNotificationCategories.no: return .no
        case PuckNotificationCategories.yes: return .yes
        default: return .nothing
        }
    }

    nonisolated static func seen(_ question: Question) -> String {
        let words = ([question.id, question.title, question.body] + (question.mark.isEmpty ? [] : [question.mark])).joined(separator: "\n")
        return SHA256.hash(data: Data(words.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    nonisolated static func change(_ question: Question, approved: Bool, device: String) -> [String: Any] {
        ["op": "approval_decide", "id": question.id, "approved": approved, "via": "notification", "seen": seen(question), "device": device]
    }

    // MARK: - Sending

    typealias Send = @MainActor ([String: Any]) async throws -> Void

    /// Asks once more when the first try did not say how it ended: the server tells the same phone
    /// the same result for the same answer.
    static func give(_ question: Question, approved: Bool, device: String, send: Send) async -> Outcome {
        let body = change(question, approved: approved, device: device)
        var perhaps = false
        for _ in 0..<2 {
            do {
                try await send(body)
                return .done(approved)
            } catch {
                let outcome = outcome(error)
                guard outcome == .unknown || outcome == .notSent else { return outcome }
                perhaps = perhaps || outcome == .unknown
            }
        }
        return perhaps ? .unknown : .notSent
    }

    nonisolated static func outcome(_ error: Error) -> Outcome {
        guard let cloud = error as? NanoMuseCloudError else { return .unknown }
        if cloud.status == 401 { return .signedOut }
        if cloud.code == "gone" {
            switch cloud.refusal?.reason {
            case "expired": return .expired
            case "changed": return .changed
            case "app": return .onlyInApp
            case "answered": return .answered(cloud.refusal?.approved ?? false, on: cloud.refusal?.on ?? "")
            default: return .expired
            }
        }
        return cloud.neverLeft ? .notSent : .unknown
    }

    // MARK: - What the person hears

    /// In place of the question. Whatever did not work makes a sound; silence means it went through.
    nonisolated static func note(_ outcome: Outcome, to question: Question) -> UNMutableNotificationContent {
        let content = UNMutableNotificationContent()
        content.title = question.title.isEmpty ? "Puck" : question.title
        content.threadIdentifier = "approval"
        content.userInfo = ["puck": ["kind": "result", "url": question.url]]
        var waits = false
        switch outcome {
        case .done(let yes):
            content.title = yes ? AppLocalized("You said yes") : AppLocalized("You said no")
            content.body = question.title.isEmpty ? question.body : question.title
            content.interruptionLevel = .passive
            return content
        case .answered(let yes, let on):
            let said = yes ? AppLocalized("This was already answered with yes.") : AppLocalized("This was already answered with no.")
            let place = on == "web" ? AppLocalized("Answered in the web app.") : on.isEmpty ? "" : String(format: AppLocalized("Answered on: %@"), on)
            content.body = [said, place].filter { !$0.isEmpty }.joined(separator: " ")
        case .expired:
            content.body = AppLocalized("This question has expired. Nothing was done.")
        case .changed:
            content.body = AppLocalized("This question has changed, so your yes does not count. Open Puck to see it.")
        case .onlyInApp:
            content.body = AppLocalized("This can be allowed only in the app. Open Puck to see the question.")
        case .notSent:
            content.subtitle = AppLocalized("Your answer did not arrive. Still waiting.")
            waits = true
        case .unknown:
            content.subtitle = AppLocalized("Not certain that your answer arrived.")
            waits = true
        case .locked:
            content.subtitle = AppLocalized("Not sent. Unlock the iPhone once first.")
            waits = true
        case .signedOut:
            content.subtitle = AppLocalized("Not sent. Sign in to your server in Puck.")
            waits = true
        }
        if waits {
            // the question again, word for word, with its buttons: a second yes needs the same mark
            content.title = question.title
            content.body = question.body
            content.categoryIdentifier = question.category
            content.userInfo = ["puck": ["kind": "approval", "url": question.url, "id": question.id, "mark": question.mark]]
        }
        content.sound = .default
        content.interruptionLevel = .timeSensitive
        return content
    }

    nonisolated static func identifier(_ question: Question) -> String { "puck.answer.\(question.id)" }

    // MARK: - From iOS

    /// Takes every button of a question; false for a tap, which opens the app as it always did.
    nonisolated static func takes(_ response: UNNotificationResponse, done: @escaping () -> Void) -> Bool {
        let press = press(response.actionIdentifier)
        guard press != .open else { return false }
        guard press != .nothing, let question = Question(response.notification.request.content) else {
            done()
            return true
        }
        Task { @MainActor in
            await carry(question, approved: press == .yes)
            done()
        }
        return true
    }

    private static func carry(_ question: Question, approved: Bool) async {
        let app = UIApplication.shared
        var time = UIBackgroundTaskIdentifier.invalid
        time = app.beginBackgroundTask(withName: "puck.answer") {
            app.endBackgroundTask(time)
            time = .invalid
        }
        defer { if time != .invalid { app.endBackgroundTask(time) } }
        let outcome: Outcome
        if approved, SessionLockStore.shared.appLockEnabled {
            outcome = .onlyInApp // the notification came before the lock was set
        } else if NanoMuseCloud.apiKey == nil {
            outcome = app.isProtectedDataAvailable ? .signedOut : .locked
        } else {
            outcome = await give(question, approved: approved, device: UIDevice.current.name) { body in
                _ = try await NanoMuseCloud.changePlan(body, timeout: 10)
            }
        }
        let request = UNNotificationRequest(identifier: identifier(question), content: note(outcome, to: question), trigger: nil)
        try? await UNUserNotificationCenter.current().add(request)
        if app.applicationState == .active { NanoMuseServerRooms.shared.refresh(force: true) }
    }

    // MARK: - Taking notifications away

    /// The server says these wait no longer.
    static func settled(_ puck: [String: Any]) async {
        let ids = Set(puck["ids"] as? [String] ?? [])
        await remove { question, _ in ids.contains(question.id) }
        if let badge = puck["badge"] as? Int { try? await UNUserNotificationCenter.current().setBadgeCount(max(0, badge)) }
    }

    /// The app has the list of what waits, as it was asked for at `since`.
    static func settle(waiting: Set<String>, since: Date) async {
        await remove { question, date in date < since && !waiting.contains(question.id) }
    }

    private static func remove(_ gone: (Question, Date) -> Bool) async {
        let center = UNUserNotificationCenter.current()
        let ids = await center.deliveredNotifications().filter { note in
            Question(note.request.content).map { gone($0, note.date) } ?? false
        }.map(\.request.identifier)
        if !ids.isEmpty { center.removeDeliveredNotifications(withIdentifiers: ids) }
    }

    /// The app is open: "You said yes" has been read or is not needed any more.
    static func clearResults() async {
        let center = UNUserNotificationCenter.current()
        let ids = await center.deliveredNotifications().filter {
            ($0.request.content.userInfo["puck"] as? [String: Any])?["kind"] as? String == "result"
        }.map(\.request.identifier)
        if !ids.isEmpty { center.removeDeliveredNotifications(withIdentifiers: ids) }
    }
}
