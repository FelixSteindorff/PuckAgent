//
//  PuckTresorSheet.swift
//  Puck
//
//  "May Puck use a saved login?" The heading gets VoiceOver's focus, then come the website and
//  the reasons, then the buttons: nothing before the website can approve. Magic tap and escape
//  mean "Later". The yes takes Face ID or Touch ID, the no does not.
//

import Combine
import SwiftUI
import UIKit

struct PuckTresorSheet: View {
    let request: PuckTresorRequest
    /// Tests look at the sheet without a vault behind it.
    var decide: (PuckTresorRequest, Bool, Int) async throws -> Void = { try await PuckTresor.shared.decide($0, approve: $1, minutes: $2) }
    let later: () -> Void

    @State private var minutes = 0
    /// A finger that was already on its way must not meet "Approve".
    @State private var ready = false
    @State private var busy = false
    @State private var failure = ""
    @State private var over = false
    @State private var hidden = false
    @AccessibilityFocusState private var focus: Place?

    private enum Place { case title, failure }

    private var details: PuckTresorRequest.Details { request.details }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Text(AppLocalized("May Puck use a saved login?"))
                    .font(.title2.bold())
                    .accessibilityAddTraits(.isHeader)
                    .accessibilityFocused($focus, equals: .title)
                website
                if !details.named {
                    Label {
                        Text(AppLocalized("Careful: you did not name this website in the chat. Refuse if you do not know why it is asked for."))
                    } icon: {
                        Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(NanoMuseTones.waiting).accessibilityHidden(true)
                    }
                }
                line(AppLocalized("Puck's reason"), details.reason.isEmpty ? AppLocalized("none given") : details.reason)
                if !details.words.isEmpty { line(AppLocalized("Your last message"), details.words) }
                line(AppLocalized("Page"), details.page)
                Text(AppLocalized("Your yes counts for this website and this task only. Puck's model does not get to see the password."))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                if !over { duration }
                if !failure.isEmpty {
                    Text(failure).bold().accessibilityFocused($focus, equals: .failure)
                }
                buttons
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(20)
        }
        .accessibilityAction(.escape, later)
        .puckMagicTap(later)
        .modifier(PuckCallOnSheet())
        .opacity(hidden ? 0 : 1)
        .background(NanoMuseTones.canvas.ignoresSafeArea())
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didEnterBackgroundNotification)) { _ in hidden = true } // the app switcher's picture
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.willEnterForegroundNotification)) { _ in hidden = false }
        .onAppear { if minutes == 0 { minutes = request.choices.contains(30) ? 30 : request.choices[0] } }
        .task {
            try? await Task.sleep(nanoseconds: 600_000_000)
            focus = .title
            try? await Task.sleep(nanoseconds: 600_000_000)
            ready = true
        }
        .task {
            let left = details.until - Date().timeIntervalSince1970
            try? await Task.sleep(nanoseconds: UInt64(max(0, left) * 1_000_000_000))
            guard !Task.isCancelled, !busy, !over else { return }
            fail(PuckTresorError("too_late"))
        }
    }

    private var website: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(AppLocalized("Website")).font(.footnote).foregroundStyle(.secondary)
            Text(details.site).font(.title3.bold().monospaced())
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(AppLocalized("Website") + ": " + details.site))
        .accessibilityAction(named: Text(AppLocalized("Spell"))) { NanoMuseVoiceOver.say(request.spelled) }
    }

    private func line(_ title: String, _ text: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.footnote).foregroundStyle(.secondary)
            Text(text)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text("\(title): \(text)"))
    }

    /// A menu with a label of its own: a menu picker cuts very large text off.
    private var duration: some View {
        Menu {
            Picker(AppLocalized("How long the vault may stay open"), selection: $minutes) {
                ForEach(request.choices, id: \.self) { Text(lasting($0)).tag($0) }
            }
        } label: {
            Label { Text(lasting(minutes)).multilineTextAlignment(.leading) } icon: { Image(systemName: "chevron.up.chevron.down").font(.footnote) }
                .padding(.vertical, 8)
                .contentShape(Rectangle())
        }
        .tint(NanoMuseTones.action)
        .disabled(busy)
        .accessibilityLabel(Text(AppLocalized("How long the vault may stay open")))
        .accessibilityValue(Text(lasting(minutes)))
    }

    private func lasting(_ minutes: Int) -> String { String(format: AppLocalized("Lock again after %d minutes at most"), minutes) }

    @ViewBuilder
    private var buttons: some View {
        VStack(spacing: 12) {
            if over {
                Button(action: later) { wide(AppLocalized("Done")) }.buttonStyle(.borderedProminent)
            } else {
                Button { answer(true) } label: {
                    wide(busy ? AppLocalized("One moment…") : String(format: AppLocalized("Approve with %@"), BiometricAuth.biometryDisplayName))
                }
                .buttonStyle(.borderedProminent)
                .disabled(!ready || busy)
                Button(role: .destructive) { answer(false) } label: { wide(AppLocalized("Refuse")) }
                    .buttonStyle(.bordered)
                    .disabled(busy)
                Button(action: later) { wide(AppLocalized("Later")) }.buttonStyle(.bordered)
            }
        }
        .controlSize(.large)
        .tint(NanoMuseTones.action)
        .padding(.top, 6)
    }

    private func wide(_ text: String) -> some View {
        Text(text).multilineTextAlignment(.center).frame(maxWidth: .infinity)
    }

    private func answer(_ yes: Bool) {
        guard !busy else { return }
        busy = true
        failure = ""
        Task { @MainActor in
            do { try await decide(request, yes, minutes) } catch { fail(error) }
            busy = false
        }
    }

    private func fail(_ error: Error) {
        failure = PuckTresor.words(error)
        over = PuckTresor.final(error)
        Task { @MainActor in
            // the question for the face has just closed
            try? await Task.sleep(nanoseconds: 700_000_000)
            focus = .failure
        }
    }
}

/// Puts the sheet over whatever is on screen, also over another sheet; behind a locked app it waits.
@MainActor
final class PuckTresorPresenter {
    static let shared = PuckTresorPresenter()

    private var wanted: PuckTresorRequest?
    private var shown: (id: String, host: Host)?
    private var trying = false
    private var lock: AnyCancellable?

    private init() {
        lock = SessionLockStore.shared.$appIsLocked.receive(on: DispatchQueue.main).sink { [weak self] locked in
            MainActor.assumeIsolated {
                // the lock lies under sheets
                guard locked, let self, let shown = self.shown else { return }
                self.shown = nil
                shown.host.dismiss(animated: false)
                self.wanted = PuckTresor.shared.request
                self.present()
            }
        }
    }

    func show(_ request: PuckTresorRequest) {
        guard shown?.id != request.id else { return }
        wanted = request
        present()
    }

    private func present() {
        guard !trying else { return }
        trying = true
        Task { @MainActor in
            defer { trying = false }
            while let next = wanted {
                if !SessionLockStore.shared.appIsLocked, UIApplication.shared.applicationState == .active, let top = PuckPush.topController() {
                    wanted = nil
                    let put = {
                        PuckTresor.shared.putOff(next.id)
                        _ = Self.shared.close(next.id)
                    }
                    let host = Host(rootView: AnyView(PuckTresorSheet(request: next, later: put)))
                    host.later = put
                    host.isModalInPresentation = true
                    shown = (next.id, host)
                    top.present(host, animated: true)
                    return
                }
                try? await Task.sleep(nanoseconds: 700_000_000)
            }
        }
    }

    /// True when the sheet was on screen.
    @discardableResult
    func close(_ id: String) -> Bool {
        if wanted?.id == id { wanted = nil }
        guard let shown, shown.id == id else { return false }
        self.shown = nil
        shown.host.dismiss(animated: true)
        return true
    }

    /// What it stood on was closed, and the sheet with it: that is "Later".
    fileprivate func vanished(_ host: Host) {
        guard let shown, shown.host === host else { return }
        self.shown = nil
        PuckTresor.shared.putOff(shown.id)
    }

    /// For a phone that is not paired: where that is done.
    func showPage() {
        guard let top = PuckPush.topController() else { return }
        top.present(UIHostingController(rootView: NanoMusePageSheet(title: AppLocalized("Passwords")) { PuckTresorPage() }), animated: true)
    }

    fileprivate final class Host: UIHostingController<AnyView> {
        var later: () -> Void = {}

        override func accessibilityPerformEscape() -> Bool { later(); return true }
        override func accessibilityPerformMagicTap() -> Bool { later(); return true }

        override func viewDidDisappear(_ animated: Bool) {
            super.viewDidDisappear(animated)
            if presentingViewController == nil { PuckTresorPresenter.shared.vanished(self) }
        }
    }
}

/// "Puck is waiting for you" under the conversation, for a request that was put off or that this
/// phone cannot show.
struct PuckTresorWaitingButton: View {
    @ObservedObject private var tresor = PuckTresor.shared

    var body: some View {
        if tresor.waiting {
            PuckWaitingRow(title: String(format: AppLocalized("%@ is waiting for you"), NanoMuseHomeView.currentAgentName()),
                           detail: AppLocalized("May Puck use a saved login?")) { tresor.open() }
        }
    }
}
