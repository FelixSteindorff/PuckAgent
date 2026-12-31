//
//  NanoMuseComposer.swift
//  nanoMuse
//
//  Muse's composer, used by AIChatView when the Muse shell is on: the field
//  over a row of plus, mic and send (stop while the agent answers) on one
//  white card. Bare glyphs for plus and mic; send and stop sit on the
//  chat's blue disc. The buttons keep their places, so they are always
//  where VoiceOver left them.
//

import SwiftUI
import UIKit

/// The pill's row. AIChatView hands it the text field it already builds and
/// the actions its own buttons run, so the behaviour is upstream's and only
/// the look is Muse's.
struct NanoMuseComposerPill<Field: View>: View {
    var isProcessing: Bool
    var canSend: Bool
    var canEnqueue: Bool
    var onCamera: () -> Void
    var onPhotos: () -> Void
    var onFile: () -> Void
    /// An image on the pasteboard, as an attachment. The pill's field is SwiftUI's (0.1.38) and
    /// does not take an image paste the way upstream's text view did; the plus menu offers it
    /// whenever the pasteboard holds one.
    var onPasteImage: (UIImage) -> Void
    /// The slash commands: the "/" button has no seat in the pill, so they open from the plus menu.
    var onCommands: () -> Void
    var onMic: () -> Void
    var onSend: () -> Void
    var onEnqueue: () -> Void
    var onStop: () -> Void
    /// Shows the built-in voice panel mic glyph when the composer is empty. Defaults off so
    /// keyboard dictation is preferred instead of the built-in online recognizer.
    var showMicButton: Bool = NanoMuseVoicePrefs.defaultShowVoiceInput
    /// Shows a compact expand button above the trailing action when the prompt spans multiple lines.
    var showExpand: Bool = false
    var onExpand: (() -> Void)? = nil
    /// The chat voice messages are recorded in; without one there is no button for them.
    var voice: AIChatViewModel? = nil
    @ViewBuilder var field: () -> Field

    @State private var showAttachMenu = false
    /// When something was sent last; it does not stop by the same tap.
    @State private var sentAt = Date.distantPast
    private static var pause: TimeInterval { 1.2 }
    @ObservedObject private var server = NanoMuseServerPlan.shared

    private let glyph: CGFloat = 44
    /// The send disc's diameter, the size the `arrow.up.circle.fill` glyph had.
    private let disc: CGFloat = 32

    var body: some View {
        // The field has the width to itself; under it plus on the left, mic and send on the right.
        VStack(spacing: 0) {
            if let voice { NanoMuseVoiceBar(vm: voice, chat: voice.nmSessionKey) }
            HStack(alignment: .top, spacing: 2) {
                field()
                    .accessibilitySortPriority(PuckReading.field)
                    .padding(.top, 8)
                    .padding(.leading, 10)
                if showExpand, let onExpand {
                    Button(action: onExpand) {
                        Image(systemName: "arrow.up.left.and.arrow.down.right")
                            .font(.system(size: 13, weight: .medium))
                            .foregroundStyle(.secondary)
                            .frame(width: glyph, height: glyph)
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(Text(AppLocalized("Expand editor")))
                }
            }
            HStack(spacing: 2) {
                plusButton
                Spacer(minLength: 0)
                if let voice, server.listens {
                    // Also while Puck works: what is said then goes to it at once, like a written line.
                    NanoMuseVoiceButton(chat: voice.nmSessionKey).frame(width: glyph, height: glyph)
                } else if showMicButton, !isProcessing {
                    micButton
                }
                trailingButton
            }
        }
        .padding(.horizontal, 6)
        .padding(.bottom, 4)
    }

    // MARK: Plus

    /// iOS 16's Menu misaligns inside an HStack with the keyboard up (upstream's note), so the
    /// sheet form is used there and the Menu from iOS 17 on.
    @ViewBuilder
    private var plusButton: some View {
        let icon = Image(systemName: "plus")
            .font(.system(size: 22, weight: .regular))
            .foregroundStyle(Color.primary)
            .frame(width: glyph, height: glyph)
            .contentShape(Circle())
            .accessibilityLabel(Text("Add attachment", comment: "VoiceOver label for the attachment button"))
        if #available(iOS 17, *) {
            Menu {
                attachItems
            } label: {
                icon
            }
        } else {
            Button { showAttachMenu = true } label: { icon }
                .buttonStyle(.plain)
                .confirmationDialog("Add Attachment", isPresented: $showAttachMenu) {
                    attachItems
                }
        }
    }

    @ViewBuilder
    private var attachItems: some View {
        Button(action: onCamera) { Label("Take Photo", systemImage: "camera") }
        Button(action: onPhotos) { Label("Choose Photos & Videos", systemImage: "photo.on.rectangle") }
        Button(action: onFile) { Label("Add File", systemImage: "doc") }
        // `hasImages` reads only the pasteboard's types, so no paste banner; the image itself is
        // read when the person asks for it.
        if UIPasteboard.general.hasImages {
            Button {
                if let image = UIPasteboard.general.image { onPasteImage(image) }
            } label: {
                Label(AppLocalized("Paste image"), systemImage: "doc.on.clipboard")
            }
        }
        Button(action: onCommands) { Label(AppLocalized("Commands"), systemImage: "terminal") }
    }

    // MARK: Mic · send · stop

    /// A glyph on the ink disc: the send arrow, and the stop square while the agent answers.
    /// A grey disc while there is nothing to send.
    private func inkDisc(_ symbol: String, enabled: Bool) -> some View {
        ZStack {
            Circle()
                .fill(enabled ? NanoMuseTones.ink : NanoMuseTones.inkOff)
            Image(systemName: symbol)
                .font(.system(size: 15, weight: .semibold))
                .foregroundStyle(enabled ? NanoMuseTones.onInk : Color.secondary)
        }
        .frame(width: disc, height: disc)
        .frame(width: glyph, height: glyph)
    }

    private enum Act { case send, queue, stop }
    private var act: Act { !isProcessing ? .send : canEnqueue ? .queue : .stop }

    private var actName: Text {
        switch act {
        case .send: return Text("Send", comment: "VoiceOver label for the send button")
        // With the server at work the words go to it right away, as an addition or as the answer to its question.
        case .queue: return NanoMuseServerChat.thinks
            ? Text("Send", comment: "VoiceOver label for the send button")
            : Text("Add to queue", comment: "VoiceOver label for the send button while a reply is generating")
        case .stop: return Text("Stop generating", comment: "VoiceOver label for the stop button")
        }
    }

    /// One button that changes what it does, so that VoiceOver stays on it when a message is sent.
    private var trailingButton: some View {
        Button {
            switch act {
            case .send: sentAt = Date(); onSend()
            case .queue: sentAt = Date(); onEnqueue()
            // a second tap that was still meant for *Send*
            case .stop: if Date().timeIntervalSince(sentAt) > Self.pause { onStop() }
            }
        } label: {
            inkDisc(act == .stop ? "stop.fill" : "arrow.up", enabled: act != .send || canSend)
        }
        .buttonStyle(.plain)
        .disabled(act == .send && !canSend)
        .keyboardShortcut(act == .stop ? nil : KeyboardShortcut(.return, modifiers: .command))
        .accessibilityLabel(actName)
    }

    private var micButton: some View {
        Button(action: onMic) {
            Image(systemName: "mic")
                .font(.system(size: 20, weight: .regular))
                .foregroundStyle(Color.primary)
                .frame(width: glyph, height: glyph)
                .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel(Text("Voice input", comment: "Mic button opens voice panel"))
    }
}
