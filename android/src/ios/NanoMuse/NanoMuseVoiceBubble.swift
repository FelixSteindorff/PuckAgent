//
//  NanoMuseVoiceBubble.swift
//  nanoMuse
//
//  A voice message in the chat: a tap plays it, another one pauses it, and the words stand below.
//  With VoiceOver it is one element; a double tap plays, and what else can be done is in the rotor.
//

import SwiftUI
import UIKit

struct NanoMuseVoiceBubble: View {
    /// What the player's row adds above the words, for the list's own measuring.
    static let playerHeight: CGFloat = 36
    static let gap: CGFloat = 6
    static let small: CGFloat = 14

    let message: ChatMessage
    let note: NanoMuseVoiceNote
    /// What the chat offers for any message of the person's.
    let actions: [NanoMuseMessageAction]
    @ObservedObject private var player = NanoMuseVoicePlayer.shared
    @ObservedObject private var voiceOver = NanoMuseVoiceOver.shared
    @State private var sure = false

    private static func key(_ message: ChatMessage, _ note: NanoMuseVoiceNote) -> String { "play:" + (note.mid.isEmpty ? message.id.uuidString : note.mid) }
    private var key: String { Self.key(message, note) }
    private var state: NanoMuseVoicePlayer.State? { player.now?.key == key ? player.now?.state : nil }

    /// What stands below when there are no words.
    @MainActor
    static func line(_ note: NanoMuseVoiceNote) -> String {
        if !note.words.isEmpty { return note.words }
        if !note.code.isEmpty { return NanoMuseVoiceNote.reason(note.code) }
        return note.mid.isEmpty || NanoMuseServerChat.shared.hearing(note.mid) ? AppLocalized("Being turned into words…") : ""
    }

    private var ink: Color { NanoMuseShellPrefs.shell ? NanoMuseTones.onInk : ChatColors.primaryText }

    var body: some View {
        let line = Self.line(note)
        VStack(alignment: .leading, spacing: Self.gap) {
            HStack(spacing: 10) {
                Image(systemName: note.gone ? "waveform.slash" : state == .playing || state == .loading ? "pause.fill" : "play.fill")
                    .font(.system(size: 17))
                    .frame(width: 24)
                TimelineView(.periodic(from: .now, by: state == .playing ? 0.5 : 60)) { _ in
                    Text(verbatim: state == nil ? NanoMuseVoiceNote.clock(note.seconds) : NanoMuseVoiceNote.clock(player.at) + " / " + NanoMuseVoiceNote.clock(note.seconds))
                        .monospacedDigit()
                }
                if note.gone { Text(AppLocalized("Recording deleted")).font(.system(size: Self.small)).lineLimit(1) }
            }
            .frame(height: Self.playerHeight)
            if !line.isEmpty {
                Text(verbatim: line)
                    .font(.system(size: FontSettings.shared.scaledMessage(16.5)))
                    .opacity(note.words.isEmpty ? 0.75 : 1)
            }
        }
        .foregroundStyle(ink)
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .contentShape(Rectangle())
        .onTapGesture { play() }
        .modifier(Spoken(on: voiceOver.running, label: NanoMuseSpeaker.from(message.nmFromDevice, NanoMuseSpeaker.person) + ": " + Self.spoken(note), value: Self.value(message), playable: !note.gone, actions: Self.rotor(message, actions), play: play))
        .confirmationDialog(AppLocalized("Delete the recording on every device? Its words stay."), isPresented: $sure, titleVisibility: .visible) {
            Button(AppLocalized("Delete recording"), role: .destructive) { remove() }
        }
        .onReceive(NotificationCenter.default.publisher(for: .nanoMuseVoiceDelete)) { if $0.object as? String == note.mid, !note.mid.isEmpty { sure = true } }
    }

    // MARK: With VoiceOver, here and in PuckReader

    static func spoken(_ note: NanoMuseVoiceNote) -> String {
        let line = line(note)
        return note.title + (line.isEmpty ? "" : ". " + line)
    }

    static func value(_ message: ChatMessage) -> String {
        guard let note = message.nmVoice else { return "" }
        if note.gone { return AppLocalized("Recording deleted") }
        let now = NanoMuseVoicePlayer.shared.now
        switch now?.key == key(message, note) ? now?.state : nil {
        case .playing, .loading: return AppLocalized("Playing")
        case .paused: return AppLocalized("Paused")
        case nil: return message.nmWorkingDevice ?? ""
        }
    }

    static func rotor(_ message: ChatMessage, _ actions: [NanoMuseMessageAction]) -> [NanoMuseMessageAction] {
        guard let note = message.nmVoice else { return actions }
        var all: [NanoMuseMessageAction] = []
        if !note.words.isEmpty {
            all.append(.init(title: AppLocalized("Read the words")) { NanoMuseMessageReader.present(speaker: note.title, markdown: note.words) })
            all.append(.init(title: AppLocalized("Copy")) {
                UIPasteboard.general.string = note.words
                NanoMuseVoiceOver.say(AppLocalized("Copied"))
            })
        }
        all += actions.filter { !$0.last }
        if canTryAgain(note, message) { all.append(.init(title: AppLocalized("Try again")) { NanoMuseServerChat.shared.again(voice: note.mid) }) }
        if !note.gone, !note.mid.isEmpty {
            all.append(.init(title: AppLocalized("Delete recording")) { NotificationCenter.default.post(name: .nanoMuseVoiceDelete, object: note.mid) })
        }
        return all + actions.filter(\.last)
    }

    /// Without words, and spoken on this phone, which is the one that can send it again.
    static func canTryAgain(_ note: NanoMuseVoiceNote, _ message: ChatMessage) -> Bool {
        note.words.isEmpty && !note.code.isEmpty && !note.gone && !note.mid.isEmpty && message.nmFromDevice == nil
    }

    private func play() { Self.play(message) }

    static func play(_ message: ChatMessage) {
        guard let note = message.nmVoice, !note.gone else { return }
        let key = key(message, note)
        let session = AIChatViewModel.activeSessionId ?? ""
        Task { @MainActor in
            do {
                try await NanoMuseVoicePlayer.shared.toggle(key) { try await NanoMuseVoiceRows.file(note, session: session) }
            } catch {
                NanoMuseVoiceOver.say(AppLocalized("The recording could not be played."))
                AppLogger(category: "Voice").error("play: \(error.localizedDescription)")
            }
        }
    }

    private func remove() {
        let mid = note.mid
        Task { @MainActor in
            do {
                if player.now?.key == key { player.stop() }
                try await NanoMuseServerChat.shared.deleteRecording(mid)
                NanoMuseVoiceOver.say(AppLocalized("Recording deleted"))
            } catch {
                NanoMuseVoiceOver.say(AppLocalized("The recording was not deleted.") + " " + error.localizedDescription)
            }
        }
    }

    private struct Spoken: ViewModifier {
        let on: Bool
        let label: String
        let value: String
        let playable: Bool
        let actions: [NanoMuseMessageAction]
        let play: () -> Void

        @ViewBuilder
        func body(content: Content) -> some View {
            if on {
                content
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(Text(verbatim: label))
                    .accessibilityValue(Text(verbatim: value))
                    .accessibilityAddTraits(playable ? [.isButton, .startsMediaSession] : [])
                    .accessibilityAction { play() }
                    .nanoMuseRotorActions(actions)
            } else {
                content
            }
        }
    }
}

extension Notification.Name {
    /// *Delete recording* in the long-press menu; `object` is the message's id.
    static let nanoMuseVoiceDelete = Notification.Name("puck.voiceDelete")
}

/// The voice message's own rows of the long-press menu.
struct NanoMuseVoiceMenu: View {
    @ObservedObject var message: ChatMessage

    var body: some View {
        if let note = message.nmVoice, !note.mid.isEmpty {
            if NanoMuseVoiceBubble.canTryAgain(note, message) {
                Button { NanoMuseServerChat.shared.again(voice: note.mid) } label: { Label(AppLocalized("Try again"), systemImage: "arrow.clockwise") }
            }
            if !note.gone {
                Button(role: .destructive) { NotificationCenter.default.post(name: .nanoMuseVoiceDelete, object: note.mid) } label: {
                    Label(AppLocalized("Delete recording"), systemImage: "waveform.slash")
                }
            }
        }
    }
}
