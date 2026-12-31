//
//  PuckStandIn.swift
//  nanoMuse
//
//  A model at home that did not answer. The server asks nobody on the internet in its place unless
//  the person allowed it, and says so: here is that message in the chat, with the ways on (this
//  time, always, try again), and the line under an answer another model gave (docs/models.md,
//  "When a model at home does not answer").
//

import SwiftUI

enum PuckStandIn {
    /// Only a model on the internet could answer, and it was not asked.
    static let held = "home_only"

    /// The server's sentence in the language of the phone, with the names in it.
    static func words(_ outcome: [String: Any]) -> String? {
        guard outcome["error"] as? String == held, let sentence = outcome["say"] as? String, !sentence.isEmpty else { return nil }
        return NanoMuseModelsPage.fill(AppLocalized(String.LocalizationValue(sentence)), outcome["names"] as? [String: String] ?? [:])
    }

    /// `stood_in` of an answer, as the person reads it.
    static func line(_ names: [String: String]) -> String {
        NanoMuseModelsPage.fill(AppLocalized("Answered by {model}, because {instead} did not answer"), names)
    }

    /// The line for the answer with this id; "" for an answer of the model that was asked.
    @MainActor static func line(of mid: String?) -> String {
        guard let mid, let names = NanoMuseSync.shared.stoodIn(mid) else { return "" }
        return line(names)
    }

    /// The line that belongs under a whole message: that of its last words.
    @MainActor static func line(under message: ChatMessage) -> String {
        line(of: message.blocks.last { $0.nmMid != nil }?.nmMid)
    }
}

/// What stands where the answer would be: ordinary text and three buttons. Nothing here moves the
/// focus of VoiceOver; the chat reads the sentence once, as it does with any failure.
struct PuckAllowInternet: View {
    let error: String
    let message: ChatMessage
    var onRetry: (() -> Void)?
    @State private var busy = false
    @State private var trouble = ""

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(error)
            // Only under the last message of the chat; further up there is nothing to send again.
            if let onRetry {
                VStack(alignment: .leading, spacing: 8) {
                    Button(AppLocalized("Allow this time")) { press(always: false) }
                    Button(AppLocalized("Always allow")) { press(always: true) }
                    Button(AppLocalized("Retry"), action: onRetry)
                }
                .buttonStyle(.bordered)
                .disabled(busy)
            }
            if !trouble.isEmpty { Text(trouble) }
        }
        .font(.footnote)
        .foregroundStyle(ChatColors.primaryText)
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.secondary.opacity(0.12))
        .clipShape(RoundedRectangle(cornerRadius: 10))
    }

    private func press(always: Bool) {
        busy = true
        trouble = ""
        Task { @MainActor in
            trouble = await NanoMuseServerChat.shared.allow(message, always: always)
            busy = false
            if !trouble.isEmpty { NanoMuseVoiceOver.say(trouble) }
        }
    }
}

/// The small line under an answer. With VoiceOver the answer itself ends with it.
struct PuckStoodInLine: View {
    let line: String
    @ObservedObject private var voiceOver = NanoMuseVoiceOver.shared

    var body: some View {
        Text(line)
            .font(.system(size: FontSettings.shared.scaledMessage(11.5)))
            .foregroundStyle(ChatColors.secondaryText)
            .accessibilityHidden(voiceOver.running)
    }
}
