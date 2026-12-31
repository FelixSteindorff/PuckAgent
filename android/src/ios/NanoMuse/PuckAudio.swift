//
//  PuckAudio.swift
//  nanoMuse
//
//  Where a recording is, for VoiceOver: in words, and to be moved with a swipe up or down.
//

import SwiftUI

@MainActor
enum PuckAudio {
    static let step: TimeInterval = 10

    private static func words(_ seconds: TimeInterval) -> String {
        guard seconds.isFinite, seconds >= 1 else {
            return Duration.seconds(0).formatted(.units(allowed: [.seconds], width: .wide, zeroValueUnits: .show(length: 1)).locale(PuckSteps.locale))
        }
        return PuckSteps.duration(seconds.rounded(.down))
    }

    /// "35 seconds of 3 minutes, 20 seconds".
    static func place(_ time: TimeInterval, of duration: TimeInterval) -> String {
        String(format: AppLocalized("%1$@ of %2$@"), words(time), words(duration))
    }
}

/// The bar of a player as one adjustable element.
struct PuckAudioPlace: ViewModifier {
    let time: TimeInterval
    let duration: TimeInterval
    let seek: (TimeInterval) -> Void

    func body(content: Content) -> some View {
        content
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(AppLocalized("Playback position")))
            .accessibilityValue(Text(verbatim: PuckAudio.place(time, of: duration)))
            .accessibilityAdjustableAction { direction in
                let step = direction == .increment ? PuckAudio.step : -PuckAudio.step
                seek(min(max(time + step, 0), duration))
            }
    }
}
