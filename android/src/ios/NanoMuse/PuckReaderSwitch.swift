//
//  PuckReaderSwitch.swift
//  nanoMuse
//
//  FOR THE TEST ONLY, to be removed before the official version: the way back when the chat cannot
//  be read with VoiceOver any more, without a new build and without the chat. It stands first in the
//  settings. To take it out: delete this file, the line `PuckReaderSwitchCard()` in
//  NanoMuseSettings.swift, its two texts in Localizable.xcstrings, `isOn` in PuckSaidElsewhere, its test and its lines in docs/ios.md and
//  docs/zh/ios.md, and let `PuckReaderView.on` be a plain `static var on = true` again.
//

import SwiftUI
import UIKit

@MainActor
final class PuckReaderSwitch: ObservableObject {
    static let shared = PuckReaderSwitch()
    static let key = "puck.voiceover.whole_messages"

    @Published var on: Bool {
        didSet {
            guard on != oldValue else { return }
            UserDefaults.standard.set(on, forKey: Self.key)
            PuckReaderView.switched()
        }
    }

    private init() { on = Self.stored() }

    static func stored(in defaults: UserDefaults = .standard) -> Bool { defaults.object(forKey: key) as? Bool ?? true }
}

/// First on the settings page, so that it is the first thing VoiceOver comes to there.
struct PuckReaderSwitchCard: View {
    @ObservedObject private var reader = PuckReaderSwitch.shared

    var body: some View {
        NanoMuseCard {
            Toggle(AppLocalized("With VoiceOver a message is one element"), isOn: $reader.on)
                .padding(.horizontal, 16)
                .padding(.vertical, 12)
        }
        NanoMuseCaption(text: AppLocalized("Switch this off if VoiceOver can no longer read the chat. Every part of a message is then an element of its own, as before. It works at once. The switch is only here for the test."))
    }
}
