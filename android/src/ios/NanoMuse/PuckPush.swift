//
//  PuckPush.swift
//  Puck
//
//  Notifications from the account's server: Apple's token for this phone goes to the relay
//  (`/v1/me/push/phone`), which sends when the agent needs an answer or has something to say.
//

import SwiftUI
import UIKit
import UserNotifications

@MainActor
final class PuckPush: ObservableObject {
    static let shared = PuckPush()

    enum State: Equatable {
        case unknown, off, unsupported, waiting, on
        case failed(String)
    }

    @Published private(set) var state: State = .unknown
    @Published private(set) var busy = false
    /// Where a tapped notification leads, until the shell is on screen and unlocked.
    @Published private(set) var destination: String?

    private static let wantedKey = "puck.push.wanted"
    private static let previewKey = "puck.push.preview"
    private static let sentKey = "puck.push.sent"
    private static let askedKey = "puck.push.asked"
    private let defaults = UserDefaults.standard
    private var token = ""
    private var offering = false

    var wanted: Bool { defaults.bool(forKey: Self.wantedKey) }
    var preview: Bool { defaults.object(forKey: Self.previewKey) as? Bool ?? true }

    private static var environment: String {
        #if DEBUG
        return "sandbox"
        #else
        return "production"
        #endif
    }

    /// Every launch: iOS may have given this app a new token.
    func start() {
        guard wanted else { state = .off; return }
        state = .waiting
        UIApplication.shared.registerForRemoteNotifications()
    }

    /// Once per sign-in, when the app is on screen: may the server notify this iPhone? Nothing is
    /// asked, and nothing remembered, while the server cannot notify or the app is locked.
    func offer() async {
        guard !offering, !wanted, !defaults.bool(forKey: Self.askedKey), NanoMuseCloud.isSignedIn else { return }
        offering = true
        defer { offering = false }
        guard let view = try? await NanoMuseCloud.push(), view["available"] as? Bool == true else { return }
        let settings = await UNUserNotificationCenter.current().notificationSettings()
        guard settings.authorizationStatus != .denied else { return }
        // A sheet that is just closing (the sign-in's own) would take the question down with it.
        try? await Task.sleep(nanoseconds: 1_000_000_000)
        guard !SessionLockStore.shared.appIsLocked, NanoMuseCloud.isSignedIn, !wanted,
              UIApplication.shared.applicationState == .active, let top = Self.topController() else { return }
        let yes = await withCheckedContinuation { (answer: CheckedContinuation<Bool, Never>) in
            let alert = UIAlertController(
                title: AppLocalized("May Puck notify you?"),
                message: AppLocalized("Your server tells this iPhone when Puck needs an approval, has a question or has something for you, also while the app is closed. The text passes through Apple. You can change this under Background & notifications."),
                preferredStyle: .alert)
            alert.addAction(UIAlertAction(title: AppLocalized("Not now"), style: .cancel) { _ in answer.resume(returning: false) })
            let allow = UIAlertAction(title: AppLocalized("Allow notifications"), style: .default) { _ in answer.resume(returning: true) }
            alert.addAction(allow)
            alert.preferredAction = allow
            top.present(alert, animated: true)
        }
        defaults.set(true, forKey: Self.askedKey)
        guard yes else { return }
        await turn(on: true)
        if case .failed(let reason) = state {
            UIAccessibility.post(notification: .announcement, argument: reason)
        }
    }

    /// The view controller on top, or nil while one is coming or going.
    private static func topController() -> UIViewController? {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let scene = scenes.first { $0.activationState == .foregroundActive }
        var top = scene?.windows.first { $0.isKeyWindow }?.rootViewController
        while let next = top?.presentedViewController { top = next }
        guard let top, !top.isBeingDismissed, !top.isBeingPresented, !(top is UIAlertController) else { return nil }
        return top
    }

    func turn(on: Bool) async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        guard on else {
            await leave()
            defaults.set(true, forKey: Self.askedKey) // switched off by hand: do not ask again
            return
        }
        guard NanoMuseCloud.isSignedIn else {
            state = .failed(AppLocalized("Sign in to your server first."))
            return
        }
        do {
            let view = try await NanoMuseCloud.push()
            guard view["available"] as? Bool == true else { state = .unsupported; return }
        } catch let error as NanoMuseCloudError where error.status == 404 {
            state = .unsupported
            return
        } catch {
            state = .failed(error.localizedDescription)
            return
        }
        let center = UNUserNotificationCenter.current()
        guard (try? await center.requestAuthorization(options: [.alert, .sound, .badge])) == true else {
            state = .failed(AppLocalized("Notifications are off for Puck in the iPhone's settings."))
            return
        }
        defaults.set(true, forKey: Self.wantedKey)
        state = .waiting
        UIApplication.shared.registerForRemoteNotifications()
    }

    func setPreview(_ on: Bool) async {
        defaults.set(on, forKey: Self.previewKey)
        objectWillChange.send()
        await register()
    }

    func received(_ data: Data) async {
        token = data.map { String(format: "%02x", $0) }.joined()
        await register()
    }

    func failed(_ error: Error) {
        state = .failed(error.localizedDescription)
    }

    private func register() async {
        guard wanted, !token.isEmpty else { return }
        guard NanoMuseCloud.isSignedIn else { state = .off; return }
        do {
            _ = try await NanoMuseCloud.push("PUT", "/phone", [
                "token": token, "environment": Self.environment, "preview": preview, "device": UIDevice.current.name
            ])
            defaults.set(token, forKey: Self.sentKey)
            state = .on
        } catch {
            state = .failed(error.localizedDescription)
        }
    }

    /// Turned off, or signing out: the relay forgets this phone.
    func leave() async {
        let known = token.isEmpty ? defaults.string(forKey: Self.sentKey) ?? "" : token
        if !known.isEmpty, NanoMuseCloud.isSignedIn {
            _ = try? await NanoMuseCloud.push("POST", "/phone/remove", ["token": known])
        }
        defaults.removeObject(forKey: Self.wantedKey)
        defaults.removeObject(forKey: Self.sentKey)
        defaults.removeObject(forKey: Self.askedKey)
        token = ""
        UIApplication.shared.unregisterForRemoteNotifications()
        state = .off
    }

    /// Asks the server for a notification; the answer is a sentence for the person.
    func test() async -> String {
        do {
            let answer = try await NanoMuseCloud.push("POST", "/send", [
                "title": "Puck", "body": AppLocalized("Notifications work"), "kind": "test", "url": "/"
            ])
            if (answer["sent"] as? Int ?? 0) > 0 { return AppLocalized("Sent. It should arrive in a moment.") }
            return answer["error"] as? String ?? AppLocalized("The server knows no phone yet.")
        } catch {
            return error.localizedDescription
        }
    }

    func tapped(_ url: String) {
        destination = url
    }

    /// The tab a notification leads to, once; nil while the app is locked.
    func takeDestination() -> NanoMuseTab? {
        guard let url = destination, !SessionLockStore.shared.appIsLocked else { return nil }
        destination = nil
        let tab = URLComponents(string: url)?.queryItems?.first { $0.name == "tab" }?.value
        return tab.flatMap(NanoMuseTab.init(rawValue:)) ?? .chat
    }
}

/// *Notifications from the server* under Background & notifications.
struct PuckPushCard: View {
    let allowed: Bool
    let changed: () async -> Void
    @ObservedObject private var push = PuckPush.shared
    @State private var note = ""

    var body: some View {
        NanoMuseCard {
            NanoMuseToggleRow(title: AppLocalized("Notifications from the server"), isOn: Binding(
                get: { push.state == .on || push.state == .waiting },
                set: { on in
                    note = ""
                    Task {
                        await push.turn(on: on)
                        await changed()
                        say(message)
                    }
                }))
            if push.state == .on {
                NanoMuseRowDivider()
                NanoMuseToggleRow(title: AppLocalized("Show the text on the lock screen"), isOn: Binding(
                    get: { push.preview },
                    set: { on in Task { await push.setPreview(on) } }))
                NanoMuseRowDivider()
                NanoMuseActionRow(title: AppLocalized("Send a test"), titleColor: NanoMuseTones.action, chevron: false) {
                    Task {
                        note = await push.test()
                        say(note)
                    }
                }
            }
        }
        NanoMuseCaption(text: caption)
    }

    private var message: String {
        switch push.state {
        case .unsupported: return AppLocalized("Your server cannot notify iPhones yet. Its operator needs a key from Apple, see the server's README.")
        case .failed(let reason): return reason
        default: return ""
        }
    }

    private var caption: String {
        if !note.isEmpty { return note }
        if !message.isEmpty { return message }
        return AppLocalized("Puck reaches you when it needs an approval, has a question or finished something for you, also while the app is closed. The text passes through Apple; without it on the lock screen, only the kind of message does.")
    }

    private func say(_ text: String) {
        guard !text.isEmpty else { return }
        UIAccessibility.post(notification: .announcement, argument: text)
    }
}
