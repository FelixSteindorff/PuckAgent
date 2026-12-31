//
//  PuckCallConfirm.swift
//  Puck
//
//  Buying and deleting for good during a call (docs/voice.md): the sheet comes up over whatever page
//  is open and the call goes on behind it. *Hang up* stands above the sheet, and the two-finger
//  double tap still hangs up. While that sheet is open, and while a password or a PIN is typed anywhere
//  in the app, the call hears nothing: VoiceOver reads the sheet and speaks the keys, and how much of
//  that the echo filter takes out is not certain.
//

import Combine
import SwiftUI
import UIKit

/// What the server is told of this phone during a call, always all of it.
struct PuckCallOutput: Equatable {
    /// Only the person hears it.
    var `private` = false
    /// Nothing can be shown just now: another app is in front, or the phone is locked.
    var away = false
    /// Somebody reads what they confirm, or types their PIN. They are there, though they say nothing.
    var confirming = false

    var args: [String: Any] { ["private": `private`, "away": away, "confirming": confirming && !away] }
}

/// Knows whether a secret is being typed in one of the app's fields.
@MainActor
final class PuckTyping {
    /// VoiceOver finishes its word after the field was left.
    static let tail: UInt64 = 1_000_000_000

    private(set) var on = false
    private let changed: @MainActor (Bool) -> Void
    private var seen: AnyCancellable?
    private var watch: Task<Void, Never>?

    init(_ changed: @escaping @MainActor (Bool) -> Void) {
        self.changed = changed
        seen = NotificationCenter.default.publisher(for: UITextField.textDidBeginEditingNotification)
            .compactMap { $0.object as? UITextField }
            .sink { field in MainActor.assumeIsolated { [weak self] in self?.began(field) } }
        // the call may begin while the field is open
        if let field = UIApplication.shared.connectedScenes.compactMap({ ($0 as? UIWindowScene)?.keyWindow }).lazy.compactMap(Self.field).first { began(field) }
    }

    private static func field(in view: UIView) -> UITextField? {
        if let field = view as? UITextField, field.isFirstResponder { return field }
        return view.subviews.lazy.compactMap(field).first
    }

    /// The field is asked, not waited for: one that goes away with its page may say nothing.
    private func began(_ field: UITextField) {
        guard field.isSecureTextEntry else { return }
        watch?.cancel()
        if !on { on = true; changed(true) }
        watch = Task { @MainActor [weak self, weak field] in
            while field?.isFirstResponder == true {
                try? await Task.sleep(nanoseconds: 200_000_000)
                if Task.isCancelled { return }
            }
            try? await Task.sleep(nanoseconds: Self.tail)
            guard !Task.isCancelled, let self else { return }
            on = false
            changed(false)
        }
    }

    func stop() {
        watch?.cancel()
        seen = nil
        on = false
    }
}

/// *Hang up*, and how the call stands, above a sheet that hides the call's bar.
struct PuckCallOnSheet: ViewModifier {
    @ObservedObject private var call = PuckCall.shared

    func body(content: Content) -> some View {
        content.safeAreaInset(edge: .top, spacing: 0) {
            if call.phase != .idle {
                VStack(spacing: 6) {
                    Button { call.hangUp() } label: {
                        Label(AppLocalized("Hang up"), systemImage: "phone.down.fill").frame(maxWidth: .infinity, minHeight: 32)
                    }
                    .buttonStyle(.borderedProminent)
                    .tint(.red)
                    Text(PuckCallBar.state(call)).font(.footnote).multilineTextAlignment(.center).frame(maxWidth: .infinity)
                }
                .padding(10)
                .background(.bar)
                .accessibilityElement(children: .contain)
                .accessibilitySortPriority(PuckReading.call)
            }
        }
    }
}

extension View {
    /// The two-finger double tap on a sheet: it hangs up while a call is on, else it means "Later".
    func puckMagicTap(_ later: @escaping () -> Void) -> some View {
        accessibilityAction(.magicTap) { if !PuckCall.shared.magicTap() { later() } }
    }
}
