//
//  NanoMuseFirstRun.swift
//  nanoMuse
//
//  The first run, the way Android does it (ui/onboarding/FirstRunSetup.kt):
//  Welcome (the account) → Password (only after a sign-in that created the
//  account) → Notifications → Meet <name>. Android's
//  Hands page does not exist on iPhone (no accessibility service to grant);
//  the phone page asks whether the server may notify it instead.
//

import Combine
import Foundation
import SwiftUI
import UserNotifications

// MARK: - When the setup shows

enum NanoMuseFirstRun {
    private static let doneKey = "nanomuse.setup.done"
    static let notificationsKey = "nanomuse.setup.notifications_seen"

    static var isDone: Bool { UserDefaults.standard.bool(forKey: doneKey) }
    static func markDone() { UserDefaults.standard.set(true, forKey: doneKey) }
    static var notificationsSeen: Bool { UserDefaults.standard.bool(forKey: notificationsKey) }
    static func markNotificationsSeen() { UserDefaults.standard.set(true, forKey: notificationsKey) }

    /// Whether the home shows the setup instead of the chat: until this phone is connected to a
    /// server, since a key of one's own answers nothing here, and for a brand-new install, no
    /// conversation yet, until *Start* has been tapped.
    static func needed(signedIn: Bool, hasSessions: Bool, done: Bool) -> Bool {
        !signedIn || (!hasSessions && !done)
    }

    enum Stage: Int { case welcome, password, notifications, meet }

    /// The page to show, from what the app has. The models are chosen on the server.
    static func stage(signedIn: Bool, fresh: Bool, passwordAnswered: Bool, notificationsSeen: Bool) -> Stage {
        if !signedIn { return .welcome }
        if fresh && !passwordAnswered { return .password }
        return notificationsSeen ? .meet : .notifications
    }

    /// The dot that lights: account · phone · meet.
    static func dot(_ stage: Stage) -> Int {
        switch stage {
        case .welcome, .password: return 0
        case .notifications: return 1
        case .meet: return 2
        }
    }
}

// MARK: - The setup screen

struct NanoMuseFirstRunView: View {
    /// Start was tapped: the setup is done, the first conversation begins in the chat.
    var onStart: () -> Void
    var onSettings: () -> Void

    @ObservedObject private var store = ProviderConfigStore.shared
    @State private var notificationsSeen = NanoMuseFirstRun.notificationsSeen
    @State private var passwordAnswered = false
    @State private var showSignIn = false
    @State private var askedOnce = false
    @State private var agentName = SoulStore.cachedMetadata.name
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    private var signedIn: Bool {
        _ = store.instances
        return NanoMuseCloud.isSignedIn
    }

    private var stage: NanoMuseFirstRun.Stage {
        NanoMuseFirstRun.stage(
            signedIn: signedIn,
            fresh: signedIn && NanoMuseCloud.freshAccount,
            passwordAnswered: passwordAnswered,
            notificationsSeen: notificationsSeen
        )
    }

    var body: some View {
        VStack(spacing: 0) {
            ZStack {
                NanoMuseDots(current: NanoMuseFirstRun.dot(stage), total: 3)
                HStack {
                    Spacer()
                    Button(action: onSettings) {
                        Image(systemName: "gearshape")
                            .font(.system(size: 18, weight: .medium))
                            .foregroundStyle(.primary)
                            .frame(width: 44, height: 44)
                    }
                    .accessibilityLabel(AppLocalized("Settings"))
                }
                .padding(.trailing, 8)
            }
            .frame(height: 56)
            Group {
                switch stage {
                case .welcome: welcomePage
                case .password: NanoMusePasswordPage { NanoMuseCloud.clearFreshAccount(); passwordAnswered = true }
                case .notifications: NanoMuseNotificationsPage { NanoMuseFirstRun.markNotificationsSeen(); notificationsSeen = true }
                case .meet: meetPage
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .id(stage)
            // Reduce Motion on: the pages crossfade instead of sliding.
            .transition(reduceMotion ? .opacity : .asymmetric(insertion: .move(edge: .trailing).combined(with: .opacity), removal: .move(edge: .leading).combined(with: .opacity)))
            .animation(.easeInOut(duration: 0.26), value: stage)
        }
        .background(NanoMuseTones.surface.ignoresSafeArea())
        .sheet(isPresented: $showSignIn) { NavigationStack { NanoMuseCloudView() } }
        // Straight to the one thing the app needs. Closed without a server, the page stays.
        .onAppear {
            guard !signedIn, !askedOnce else { return }
            askedOnce = true
            showSignIn = true
        }
        // Signed in: the sheet has done its job and goes, so the next page (the password, the
        // source) is in view at once instead of behind the account page.
        .nmOnChange(of: signedIn) { now in
            if now, showSignIn { showSignIn = false }
        }
        .onReceive(NotificationCenter.default.publisher(for: .soulMdChanged)) { _ in
            agentName = SoulStore.cachedMetadata.name
        }
    }

    // The first page: the app's tile (docs/brand.md: the sign-in page stands for the app, not the
    // agent), one line on what it is, the notice, and the door, the account, with a way past it
    // for a key of one's own.
    private var welcomePage: some View {
        NanoMuseSetupPage(
            hero: { NanoMuseBrandMark(size: 96) },
            title: AppLocalized("Welcome to Puck"),
            subtitle: AppLocalized("Puck runs on your own server. This iPhone shows the chat and lends it what only an iPhone has."),
            primaryLabel: AppLocalized("Connect to your server"),
            onPrimary: { showSignIn = true },
            finePrint: AppLocalized("You need the address of your server and your account there."),
            learnMore: URL(string: "https://github.com/FelixSteindorff/PuckAgent/blob/main/docs/ios.md")
        ) {
            NanoMuseFeatureRow(symbol: "server.rack", title: AppLocalized("The server does the work"), subtitle: AppLocalized("It thinks, uses its tools and keeps the chat, also while the iPhone is in your pocket."))
            NanoMuseFeatureRow(symbol: "iphone", title: AppLocalized("The iPhone adds its own data"), subtitle: AppLocalized("Photos, location, health, home and calendar, each only with your permission and while Puck is open."))
            NanoMuseFeatureRow(symbol: "bubble.left.and.bubble.right", title: AppLocalized("One chat everywhere"), subtitle: AppLocalized("The same conversation is on your computers and in the browser."))
        }
    }

    // The last page: the face again, and the hand-off into the first conversation.
    private var meetPage: some View {
        NanoMuseSetupPage(
            hero: { NanoMuseFaceView(mood: .idle, size: 104) },
            title: String(format: AppLocalized("Meet %@"), agentName),
            subtitle: AppLocalized("Next comes your first conversation. Names that are not known yet are asked for there."),
            primaryLabel: AppLocalized("Start"),
            onPrimary: { NanoMuseFirstRun.markDone(); NanoMuseFirstConversation.begin(); onStart() },
            finePrint: AppLocalized("Before anything it cannot take back, such as deleting, sending or paying, it stops and asks you first.")
        ) {
            EmptyView()
        }
    }
}

/// Right after a sign-in that created the account: a password, so the next device signs in
/// without waiting for a code. Skippable; Account has the same form later.
struct NanoMusePasswordPage: View {
    var onDone: () -> Void
    @State private var next = ""
    @State private var again = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        NanoMuseSetupPage(
            hero: { NanoMuseHeroGlyph(symbol: "key") },
            title: AppLocalized("Set a password"),
            subtitle: AppLocalized("Your account is in. With a password, your computers and your other phones sign in at once, without waiting for a code."),
            primaryLabel: AppLocalized("Set the password"),
            onPrimary: { Task { await save() } },
            secondaryLabel: AppLocalized("Skip for now"),
            onSecondary: onDone,
            finePrint: AppLocalized("Optional. You can set or change it later under Account."),
            busy: busy
        ) {
            VStack(spacing: 10) {
                SecureField(AppLocalized("New password (8 characters or more)"), text: $next)
                    .textContentType(.newPassword)
                    .textFieldStyle(.roundedBorder)
                SecureField(AppLocalized("Repeat the new password"), text: $again)
                    .textContentType(.newPassword)
                    .textFieldStyle(.roundedBorder)
                if let error {
                    Text(error).font(.footnote).foregroundStyle(.red).multilineTextAlignment(.center)
                }
            }
        }
    }

    private func save() async {
        guard !busy else { return }
        if next.count < 8 { error = AppLocalized("The password needs at least 8 characters."); return }
        if next != again { error = AppLocalized("The two passwords differ."); return }
        error = nil
        busy = true
        defer { busy = false }
        do {
            try await NanoMuseCloud.setPassword(next, current: nil)
            onDone()
        } catch {
            self.error = NanoMuseCloud.describe(error)
        }
    }
}

/// The phone page: may the server notify this iPhone? The one place that asks; what is answered
/// here is not asked again over the chat (PuckPush.offer).
struct NanoMuseNotificationsPage: View {
    var onDone: () -> Void
    @State private var status: UNAuthorizationStatus = .notDetermined
    @State private var busy = false

    private var granted: Bool { status == .authorized || status == .provisional || status == .ephemeral }

    var body: some View {
        NanoMuseSetupPage(
            hero: { NanoMuseBrandMark(size: 96) }, // the permission ask carries the app's mark, as the sign-in does (#224.6)
            title: AppLocalized("Notifications"),
            subtitle: AppLocalized("Your server tells this iPhone when Puck needs you or has something for you, also while the app is closed."),
            primaryLabel: AppLocalized("Allow notifications"),
            onPrimary: ask,
            secondaryLabel: AppLocalized("Skip for now"),
            onSecondary: { PuckPush.shared.declined(); onDone() },
            finePrint: AppLocalized("The text passes through Apple, for a mail its recipients and subject, and how its text begins only if you turn that on. You can change this under Background & notifications."),
            busy: busy
        ) {
            NanoMuseFeatureRow(symbol: "hand.raised", title: AppLocalized("When Puck needs you"), subtitle: AppLocalized("It asks before a step that needs your yes, and waits for the answer."))
            NanoMuseFeatureRow(symbol: "checkmark.circle", title: AppLocalized("When something is ready"), subtitle: AppLocalized("A long answer, a routine or a goal that moved on."))
        }
        .task { await refresh() }
    }

    private func refresh() async {
        status = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
    }

    private func ask() {
        guard !busy else { return }
        busy = true
        Task { @MainActor in
            defer { busy = false }
            if status == .denied, let url = URL(string: UIApplication.openSettingsURLString) {
                _ = await UIApplication.shared.open(url)
                await refresh()
                return
            }
            if !granted { _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) }
            await refresh()
            guard granted else { return }
            await PuckPush.shared.agreed()
            onDone()
        }
    }
}

/// Hero, title, one line under it, the page's own rows, then the pill(s) and the fine print.
struct NanoMuseSetupPage<Hero: View, Content: View>: View {
    @ViewBuilder var hero: () -> Hero
    var title: String
    var subtitle: String
    var primaryLabel: String
    var onPrimary: () -> Void
    var secondaryLabel: String? = nil
    var onSecondary: (() -> Void)? = nil
    var finePrint: String
    var learnMore: URL? = nil
    var busy: Bool = false
    @ViewBuilder var content: () -> Content
    /// The title follows Dynamic Type, capped as the header's lines are (NanoMuseHeaderMetrics); the page scrolls, so it may wrap.
    @ScaledMetric(relativeTo: .title) private var titleSize: CGFloat = 26

    /// The fine print as one paragraph, *Learn more* a link at its end.
    private var finePrintText: Text {
        guard let learnMore else { return Text(verbatim: finePrint) }
        let label = AppLocalized("Learn more")
        let link = (try? AttributedString(markdown: "[\(label)](\(learnMore.absoluteString))")) ?? AttributedString(label)
        return Text(verbatim: finePrint + " ") + Text(link)
    }

    var body: some View {
        VStack(spacing: 0) {
            ScrollView {
                VStack(spacing: 14) {
                    hero()
                        .padding(.top, 12)
                    Text(title)
                        .font(.system(size: NanoMuseHeaderMetrics.capped(titleSize, base: 26), weight: .semibold, design: .rounded))
                        .multilineTextAlignment(.center)
                    Text(subtitle)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 12)
                    VStack(alignment: .leading, spacing: 10) {
                        content()
                    }
                    .padding(.top, 10)
                }
                .padding(.horizontal, 24)
                .frame(maxWidth: 520)
                .frame(maxWidth: .infinity)
            }
            VStack(spacing: 10) {
                Button(action: onPrimary) {
                    HStack {
                        if busy { ProgressView().tint(.white) }
                        Text(primaryLabel).font(.headline)
                    }
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 6)
                }
                .buttonStyle(.borderedProminent)
                .tint(NanoMuseTones.button)
                .controlSize(.large)
                .disabled(busy)
                if let secondaryLabel, let onSecondary {
                    Button(secondaryLabel, action: onSecondary)
                        .font(.subheadline.weight(.medium))
                        .disabled(busy)
                }
                // One paragraph with the link at its end, so a long fine print wraps as text
                // instead of sitting beside a "Learn more" column.
                finePrintText
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .tint(NanoMuseTones.action)
                    .multilineTextAlignment(.center)
            }
            .padding(.horizontal, 24)
            .padding(.top, 8)
            .padding(.bottom, 12)
            .frame(maxWidth: 520)
        }
    }
}

struct NanoMuseFeatureRow: View {
    var symbol: String
    var title: String
    var subtitle: String

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: symbol)
                .font(.system(size: 18, weight: .medium))
                .foregroundStyle(NanoMuseTones.action)
                .frame(width: 32, height: 32)
                .background(NanoMuseTones.fill, in: RoundedRectangle(cornerRadius: 9, style: .continuous))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.subheadline.weight(.semibold))
                Text(subtitle).font(.footnote).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .accessibilityElement(children: .combine)
    }
}

struct NanoMuseHeroGlyph: View {
    var symbol: String
    var body: some View {
        Image(systemName: symbol)
            .font(.system(size: 40, weight: .medium))
            .foregroundStyle(NanoMuseTones.action)
            .frame(width: 104, height: 104)
            .background(NanoMuseTones.fill, in: Circle())
            .accessibilityHidden(true)
    }
}

struct NanoMuseDots: View {
    var current: Int
    var total: Int
    var body: some View {
        HStack(spacing: 6) {
            ForEach(0..<total, id: \.self) { i in
                Capsule()
                    .fill(i == current ? NanoMuseTones.action : NanoMuseTones.hairline)
                    .frame(width: i == current ? 18 : 6, height: 6)
            }
        }
    }
}
