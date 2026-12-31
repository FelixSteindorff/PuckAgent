//
//  PuckConfirmSheet.swift
//  nanoMuse
//
//  "Buy this?" or "Delete this for good?": what the step is, how much and where, and only then the
//  ways to confirm it. The text behind it is good for five minutes and is replaced before that,
//  without a word and without moving the cursor; only when the step itself has changed is that
//  said. Magic tap and escape mean "Later", and during a call the magic tap hangs up. The no takes no proof.
//

import SwiftUI
import UIKit

/// One thing that is to be confirmed, and how it goes.
@MainActor
final class PuckProof: ObservableObject {
    enum Place: Hashable { case title, failure, pin }

    @Published private(set) var step: PuckConfirmText.Step
    @Published private(set) var busy = false
    @Published private(set) var failure = ""
    @Published private(set) var over = false
    @Published private(set) var ways: (face: Bool, pin: Bool)
    /// Where the cursor belongs after something went wrong; counted, because the same can happen twice.
    @Published private(set) var stumbled: (count: Int, place: Place) = (0, .title)

    private(set) var text: PuckConfirmText
    private let again: () async throws -> PuckConfirmText
    private let submit: (PuckConfirmText, [String: Any]) async throws -> Void
    private let reason: String
    /// The password vault confirms: the PIN is the vault's.
    let vault: Bool

    /// How long before its end a text is replaced.
    nonisolated static let early: TimeInterval = 20

    init(_ text: PuckConfirmText, ways: (face: Bool, pin: Bool), reason: String, vault: Bool = false, again: @escaping () async throws -> PuckConfirmText,
         submit: @escaping (PuckConfirmText, [String: Any]) async throws -> Void) {
        (self.text, step, self.ways, self.reason, self.vault, self.again, self.submit) = (text, text.step, ways, reason, vault, again, submit)
    }

    /// As long as the sheet is there. A phone that slept meanwhile gets a new text with the proof.
    func keep() async {
        while !Task.isCancelled {
            try? await Task.sleep(nanoseconds: UInt64(max(1, text.until.timeIntervalSinceNow - Self.early) * 1_000_000_000))
            guard !Task.isCancelled, !over else { return }
            if busy { continue }
            do { try await fresh() } catch {
                guard ["changed", "too_late"].contains((error as? PuckTresorError)?.code) else {
                    try? await Task.sleep(nanoseconds: 5_000_000_000)
                    continue
                }
                stumble(error)
            }
        }
    }

    func fresh(now: Date = Date()) async throws {
        guard now >= text.until.addingTimeInterval(-Self.early) else { return }
        let next = try await again()
        let same = next.step == text.step
        text = next
        guard same else {
            // what was read is not what would be confirmed
            step = next.step
            throw PuckTresorError("changed")
        }
    }

    func face() async { await prove { try await PuckConfirm.shared.faceProof($0, reason: self.reason) } }

    func pin(_ typed: String) async { await prove { _ in ["kind": "pin", "pin": typed] } }

    private func prove(_ make: (PuckConfirmText) async throws -> [String: Any]) async {
        guard !busy, !over else { return }
        busy = true
        failure = ""
        do {
            try await fresh()
            let now = text
            try await submit(now, try await make(now))
        } catch { stumble(error) }
        busy = false
    }

    private func stumble(_ error: Error) {
        let code = (error as? PuckTresorError)?.code
        if ["pin_locked", "code_needed", "web_off"].contains(code) { ways.pin = false }
        failure = PuckConfirm.words(error, vault: vault)
        over = PuckConfirm.over(error)
        stumbled = (stumbled.count + 1, code == "wrong_pin" ? .pin : .failure)
    }
}

/// The ways to confirm, and what went wrong with the last one. The PIN has a field of its own; it is not kept.
struct PuckProve: View {
    @ObservedObject var proof: PuckProof
    /// A finger that was already on its way must not meet a button.
    let ready: Bool
    let focus: AccessibilityFocusState<PuckProof.Place?>.Binding
    @State private var pin = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            if !proof.failure.isEmpty {
                Text(proof.failure).bold().accessibilityFocused(focus, equals: .failure)
            }
            if !proof.over {
                if proof.ways.face {
                    Button { Task { await proof.face() } } label: {
                        PuckWideText(proof.busy ? AppLocalized("One moment…") : String(format: AppLocalized("Confirm with %@"), BiometricAuth.biometryDisplayName))
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(!ready || proof.busy)
                }
                if proof.ways.pin {
                    SecureField(proof.vault ? AppLocalized("PIN of the password vault") : AppLocalized("PIN for buying and deleting"), text: $pin)
                        .textFieldStyle(.roundedBorder)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .submitLabel(.done)
                        .onSubmit(send)
                        .accessibilityFocused(focus, equals: .pin)
                    Button(action: send) { PuckWideText(AppLocalized("Confirm with PIN")) }
                        .buttonStyle(.bordered)
                        .disabled(!ready || proof.busy || pin.isEmpty)
                }
            }
        }
        .controlSize(.large)
        .tint(NanoMuseTones.action)
        .nmOnChange(of: proof.stumbled.count) { _ in
            let place = proof.stumbled.place, words = proof.failure
            Task { @MainActor in
                // the question for the face has just closed
                try? await Task.sleep(nanoseconds: 700_000_000)
                focus.wrappedValue = place
                guard place == .pin else { return }
                // back in the field at once, and what was wrong is said there
                try? await Task.sleep(nanoseconds: 500_000_000)
                NanoMuseVoiceOver.say(words)
            }
        }
    }

    private func send() {
        guard ready, !pin.isEmpty else { return }
        let typed = pin
        pin = ""
        Task { await proof.pin(typed) }
    }
}

/// On a button as wide as the page.
struct PuckWideText: View {
    let text: String
    init(_ text: String) { self.text = text }
    var body: some View { Text(text).multilineTextAlignment(.center).frame(maxWidth: .infinity) }
}

/// One line of what is confirmed, heard as one.
struct PuckFact: View {
    let title: String
    let text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title).font(.footnote).foregroundStyle(.secondary)
            Text(text)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text("\(title): \(text)"))
    }
}

struct PuckConfirmSheet: View {
    let ask: PuckConfirmAsk
    let confirmed: () -> Void
    let refuse: () -> Void
    let later: () -> Void

    @State private var proof: PuckProof?

    init(ask: PuckConfirmAsk, confirmed: @escaping () -> Void, refuse: @escaping () -> Void, later: @escaping () -> Void) {
        (self.ask, self.confirmed, self.refuse, self.later) = (ask, confirmed, refuse, later)
        let ways = PuckConfirm.ways(ask.view, PuckConfirm.shared.kept, PuckConfirm.shared.pairing)
        guard let text = ask.text else { return }
        let step = text.step
        _proof = State(initialValue: PuckProof(
            text, ways: ways, reason: String(([step.title, String(step.summary.prefix(120)), step.amount].filter { !$0.isEmpty }).joined(separator: " ")), vault: ask.view?.tresor != nil,
            again: { try await PuckConfirm.shared.text(ask.card) },
            submit: { try await PuckConfirm.shared.confirm(ask.card, $0, $1); confirmed() }))
    }

    var body: some View {
        if let proof {
            PuckConfirmStep(proof: proof, elsewhere: !proof.ways.face && !proof.ways.pin && proof.failure.isEmpty ? ask.view.map { PuckConfirm.elsewhere($0, PuckConfirm.shared.pairing) } ?? "" : "", refuse: refuse, later: later)
        } else {
            PuckConfirmStep(proof: nil, elsewhere: ask.problem, refuse: refuse, later: later)
        }
    }
}

private struct PuckConfirmStep: View {
    let proof: PuckProof?
    let elsewhere: String
    let refuse: () -> Void
    let later: () -> Void

    var body: some View {
        if let proof { Shown(proof: proof, elsewhere: elsewhere, refuse: refuse, later: later) } else {
            PuckConfirmFrame(title: AppLocalized("This takes a confirmation"), later: later) { _, _ in
                Text(elsewhere)
                PuckConfirmStep.no(refuse, later, over: false)
            }
        }
    }

    private struct Shown: View {
        @ObservedObject var proof: PuckProof
        let elsewhere: String
        let refuse: () -> Void
        let later: () -> Void

        var body: some View {
            let step = proof.step
            PuckConfirmFrame(title: step.title, later: later) { ready, focus in
                Text(step.summary.isEmpty ? AppLocalized("No details were given.") : step.summary).font(.title3.bold())
                if !step.command.isEmpty, !step.summary.contains(step.command) { PuckFact(title: AppLocalized("Command"), text: step.command) }
                if step.cut { Text(AppLocalized("This is not the whole command: it is longer than 8,000 characters, and only the beginning is shown.")) }
                if !step.folder.isEmpty { PuckFact(title: AppLocalized("Folder"), text: step.folder) }
                if !step.device.isEmpty { PuckFact(title: AppLocalized("Computer"), text: NanoMuseHub.shared.devices.first { $0.id == step.device }?.name ?? step.device) }
                if !step.amount.isEmpty { PuckFact(title: AppLocalized("Amount on the page"), text: step.amount) }
                else if !step.deletes { Text(AppLocalized("Puck could not read an amount. Look at the page before you confirm.")) }
                if !step.place.isEmpty { PuckFact(title: AppLocalized("Where"), text: step.place) }
                if !step.purpose.isEmpty { PuckFact(title: AppLocalized("You asked for"), text: PuckReasons.said(step.purpose)) }
                Text(AppLocalized("This counts for this one step only.")).font(.footnote).foregroundStyle(.secondary)
                if !elsewhere.isEmpty { Text(elsewhere) }
                PuckProve(proof: proof, ready: ready, focus: focus)
                PuckConfirmStep.no(refuse, later, over: proof.over, busy: proof.busy)
            }
            .task { await proof.keep() }
        }
    }

    @ViewBuilder
    static func no(_ refuse: @escaping () -> Void, _ later: @escaping () -> Void, over: Bool, busy: Bool = false) -> some View {
        VStack(spacing: 12) {
            if over {
                Button(action: later) { PuckWideText(AppLocalized("Done")) }.buttonStyle(.borderedProminent)
            } else {
                Button(role: .destructive, action: refuse) { PuckWideText(AppLocalized("Refuse")) }.buttonStyle(.bordered).disabled(busy)
                Button(action: later) { PuckWideText(AppLocalized("Later")) }.buttonStyle(.bordered)
            }
        }
        .controlSize(.large)
        .tint(NanoMuseTones.action)
    }
}

/// A page that begins with its heading, scrolls, and shows nothing in the app switcher.
struct PuckConfirmFrame<Content: View>: View {
    let title: String
    let later: () -> Void
    @ViewBuilder let content: (_ ready: Bool, _ focus: AccessibilityFocusState<PuckProof.Place?>.Binding) -> Content

    @State private var ready = false
    @State private var hidden = false
    @AccessibilityFocusState private var focus: PuckProof.Place?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Text(title).font(.title2.bold()).accessibilityAddTraits(.isHeader).accessibilityFocused($focus, equals: .title)
                content(ready, $focus)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(20)
        }
        .accessibilityAction(.escape, later)
        .puckMagicTap(later)
        .opacity(hidden ? 0 : 1)
        .background(NanoMuseTones.canvas.ignoresSafeArea())
        .presentationDetents([.large])
        .interactiveDismissDisabled()
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didEnterBackgroundNotification)) { _ in hidden = true }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.willEnterForegroundNotification)) { _ in hidden = false }
        .task {
            try? await Task.sleep(nanoseconds: 600_000_000)
            focus = .title
            try? await Task.sleep(nanoseconds: 600_000_000)
            ready = true
        }
    }
}
