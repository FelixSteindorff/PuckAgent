//
//  PuckNotificationCategories.swift
//  Puck
//
//  The buttons under a question of the server's, and the one place where kinds of notifications
//  are registered. iOS keeps a single set for the app, and setting it replaces what was there: a
//  part of the app that sets its own alone would take the buttons away. So everybody adds here.
//
//  *No* comes first everywhere. The double tap of the fingers on an Apple Watch picks the first
//  button, and a gesture must never allow anything.
//

import Foundation
import UserNotifications

enum PuckNotificationCategories {
    /// The whole question is in the notification: *No* and *Yes*.
    static let ask = "puck.ask"
    /// Something is left out, or it may be allowed only in the app: *No*, and a tap opens Puck.
    static let open = "puck.open"
    static let no = "puck.no"
    static let yes = "puck.yes"

    private static let lock = NSLock()
    private static var known: [String: UNNotificationCategory] = [:]

    /// The two with buttons, in the language of now.
    static func questions() -> [UNNotificationCategory] {
        let no = UNNotificationAction(identifier: Self.no, title: AppLocalized("No"), options: [])
        // The system asks for the unlock first and hands the answer over afterwards.
        let yes = UNNotificationAction(identifier: Self.yes, title: AppLocalized("Yes"), options: [.authenticationRequired])
        return [(ask, [no, yes]), (open, [no])].map { id, actions in
            UNNotificationCategory(identifier: id, actions: actions, intentIdentifiers: [],
                                   hiddenPreviewsBodyPlaceholder: AppLocalized("Puck needs your approval"), options: [])
        }
    }

    /// Every launch, before iOS hands over a button that started the app.
    static func register() {
        add(questions())
    }

    static func add(_ category: UNNotificationCategory) {
        add([category])
    }

    static func add(_ categories: [UNNotificationCategory]) {
        lock.lock()
        for category in categories { known[category.identifier] = category }
        lock.unlock()
        let center = UNUserNotificationCenter.current()
        // the command line's reminders bring categories of their own (NotificationOffload.m)
        center.getNotificationCategories { there in
            lock.lock()
            defer { lock.unlock() }
            center.setNotificationCategories(merged(there, known))
        }
    }

    static func merged(_ there: Set<UNNotificationCategory>, _ known: [String: UNNotificationCategory]) -> Set<UNNotificationCategory> {
        there.filter { known[$0.identifier] == nil }.union(known.values)
    }
}
