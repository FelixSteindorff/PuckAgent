//
//  NanoMuseVoiceSettings.swift
//  nanoMuse
//
//  Settings › Voice messages: what this phone reads aloud, how long recordings stay for all
//  devices, and the sounds of a recording. Which service recognises and which one speaks is chosen
//  under Models, like every other model.
//

import SwiftUI

struct NanoMuseVoiceSettingsView: View {
    @ObservedObject private var server = NanoMuseServerPlan.shared
    @ObservedObject private var aloud = NanoMuseReadAloud.shared
    @ObservedObject private var output = VoiceOutputState.shared
    @State private var asked: Int?
    /// The choice on its way to the server.
    @State private var sending: Int?
    @State private var problem = ""

    var body: some View {
        NanoMusePage(title: AppLocalized("Voice messages")) {
            if let voice = server.plan.voice {
                if !voice.listen || !voice.speak { NanoMuseCaption(text: missing(voice)) }
                reading(voice)
                keeping(voice)
            } else {
                NanoMuseCaption(text: AppLocalized("Puck Server does not know voice messages yet. Update it to use them."))
                reading(nil)
            }
            sounds
        }
    }

    private func missing(_ voice: NanoMuseServerPlan.Voice) -> String {
        !voice.listen && !voice.speak
            ? AppLocalized("Choose under Models what recognises speech and what reads aloud. Until then there are no voice messages.")
            : voice.listen ? AppLocalized("No voice for reading aloud is chosen under Models. Until then the voice of this iPhone reads.")
            : AppLocalized("Nothing that recognises speech is chosen, so there is no button for voice messages. Choose it under Models.")
    }

    private func reading(_ voice: NanoMuseServerPlan.Voice?) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            NanoMuseCard {
                row(AppLocalized("Read answers aloud"), aloud.choice.words, selection: Binding(get: { aloud.choice }, set: { aloud.choice = $0 })) {
                    ForEach(NanoMuseReadAloud.Choice.allCases) { Text($0.words).tag($0) }
                }
                if voice?.speak == true {
                    NanoMuseRowDivider()
                    NanoMuseActionRow(title: AppLocalized("Hear the voice"), titleColor: NanoMuseTones.action, chevron: false) { sample() }
                }
            }
            NanoMuseCaption(text: problem.isEmpty
                ? AppLocalized("On this iPhone. VoiceOver is not also told the text then. Something very personal is read by itself only with headphones; otherwise Puck asks first. A Bluetooth loudspeaker counts as headphones, because iOS does not tell them apart.")
                : problem)
        }
    }

    private func keeping(_ voice: NanoMuseServerPlan.Voice) -> some View {
        VStack(alignment: .leading, spacing: 0) {
            NanoMuseCard {
                row(AppLocalized("Keep recordings"), NanoMuseServerPlan.Voice.words(sending ?? asked ?? voice.keep_days), selection: Binding(get: { sending ?? asked ?? voice.keep_days }, set: { choose($0, voice) })) {
                    ForEach(NanoMuseServerPlan.Voice.choices, id: \.self) { Text(NanoMuseServerPlan.Voice.words($0)).tag($0) }
                }
            }
            NanoMuseCaption(text: AppLocalized("For all your devices. The words always stay. A backup of the server keeps its recordings."))
        }
        .alert(AppLocalized("Delete older recordings?"), isPresented: Binding(get: { asked != nil }, set: { if !$0 { asked = nil } }), presenting: asked) { days in
            Button(AppLocalized("Delete"), role: .destructive) { send(days) }
            Button(AppLocalized("Cancel"), role: .cancel) {}
        } message: { days in
            Text(voice.question(days) ?? "")
        }
    }

    private var sounds: some View {
        VStack(alignment: .leading, spacing: 0) {
            NanoMuseCard {
                ForEach(NanoMuseVoiceCue.allCases) { cue in
                    if cue != .start { NanoMuseRowDivider() }
                    Button { NanoMuseVoiceCues.shared.sample(cue) } label: {
                        Text(cue.words)
                            .multilineTextAlignment(.leading)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.horizontal, 16)
                            .padding(.vertical, 13)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                        // The sound itself is the answer; VoiceOver does not talk over it.
                        .accessibilityAddTraits(.startsMediaSession)
                }
            }
            NanoMuseCaption(text: AppLocalized("The sounds of a recording"))
        }
    }

    private func row<Value: Hashable, Choices: View>(_ title: String, _ now: String, selection: Binding<Value>, @ViewBuilder choices: () -> Choices) -> some View {
        // The choice stands under its name: some of them are a whole sentence.
        Menu {
            Picker(title, selection: selection, content: choices).pickerStyle(.inline).labelsHidden()
        } label: {
            HStack(spacing: 14) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.body).foregroundStyle(Color.primary)
                    Text(now).font(.subheadline).foregroundStyle(NanoMuseTones.action)
                }
                .multilineTextAlignment(.leading)
                Spacer(minLength: 8)
                Image(systemName: "chevron.up.chevron.down").font(.footnote).foregroundStyle(NanoMuseTones.action)
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 11)
            .contentShape(Rectangle())
        }
        .accessibilityLabel(Text(title))
        .accessibilityValue(Text(now))
    }

    private func sample() {
        problem = ""
        Task { @MainActor in
            do {
                try await NanoMuseVoicePlayer.shared.read("read:sample", AppLocalized("This is how your answers sound."))
            } catch {
                say(AppLocalized("The answer could not be read aloud.") + " " + error.localizedDescription)
            }
        }
    }

    private func choose(_ days: Int, _ voice: NanoMuseServerPlan.Voice) {
        guard sending == nil, days != voice.keep_days else { return }
        if voice.question(days) != nil { asked = days } else { send(days) }
    }

    private func send(_ days: Int) {
        (asked, sending, problem) = (nil, days, "")
        Task { @MainActor in
            defer { sending = nil }
            do {
                try await server.change(["op": "voice_keep_set", "days": days])
            } catch {
                say(String(format: AppLocalized("The setting was not changed: %@"), NanoMuseServerRooms.words(error)))
            }
        }
    }

    private func say(_ text: String) {
        problem = text
        NanoMuseVoiceOver.say(text)
    }
}
