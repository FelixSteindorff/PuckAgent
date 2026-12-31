//
//  PuckComposer.swift
//  nanoMuse
//
//  What VoiceOver finds around the message field: the field first, then what is attached, then the
//  buttons. An attachment is one element that says what it is and how far it is; a double tap shows
//  it and removing it is an action, so there is no small cross to find.
//

import SwiftUI

/// One attachment that has not been sent yet.
struct PuckChip: ViewModifier {
    let attachment: InputAttachment
    var open: (() -> Void)?
    var remove: (() -> Void)?

    static func name(_ attachment: InputAttachment) -> String {
        switch attachment.kind {
        case .image: return PuckLink.spoken(.image, attachment.fileName)
        case .video: return PuckLink.spoken(.video, attachment.fileName)
        case .document: return PuckLink.spoken(.file, attachment.fileName)
        }
    }

    static func state(_ attachment: InputAttachment) -> String {
        switch attachment.loadState {
        case .ready: return ""
        case .loading: return AppLocalized("Loading…")
        case .failed: return AppLocalized("Failed")
        }
    }

    func body(content: Content) -> some View {
        content
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(verbatim: Self.name(attachment)))
            .accessibilityValue(Text(verbatim: Self.state(attachment)))
            .modifier(Opens(open: open))
            .accessibilityActions {
                if let remove { Button(AppLocalized("Remove"), action: remove) }
            }
    }
}

/// An action alone would make a button of it, even with nothing behind it.
private struct Opens: ViewModifier {
    let open: (() -> Void)?

    @ViewBuilder
    func body(content: Content) -> some View {
        if let open {
            content.accessibilityAddTraits(.isButton).accessibilityAction { open() }
        } else {
            content
        }
    }
}

/// VoiceOver at the message field: whoever is there no longer reads further up, so the list goes
/// along with what comes in again.
struct PuckAtTheField: ViewModifier {
    let typing: Bool
    @AccessibilityFocusState private var here: Bool

    func body(content: Content) -> some View {
        content
            .accessibilityFocused($here)
            .nmOnChange(of: here || typing) { if $0 { PuckReaderView.readsOn() } }
    }
}

/// When the keyboard may come by itself.
@MainActor
enum PuckKeyboard {
    /// After a reply never with VoiceOver: it would take the place from whoever is reading.
    static func comesAfterReply(wanted: Bool) -> Bool { wanted && !NanoMuseVoiceOver.shared.running }
}
