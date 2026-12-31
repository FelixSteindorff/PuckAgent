//
//  NanoMuseVoiceCues.swift
//  nanoMuse
//
//  What the eye would see while a message is recorded, as sounds and vibrations: nothing is said
//  while the microphone is open, because it would be in the recording. Each can be heard under
//  Settings › Voice messages. The tones are the web app's (web/src/voice/sounds.ts).
//

import AVFoundation
import UIKit

enum NanoMuseVoiceCue: String, CaseIterable, Identifiable {
    case start, lock, send, discard, short, kept
    var id: String { rawValue }

    /// Pitch in Hz, begin and length in seconds.
    var tones: [(pitch: Double, begin: Double, length: Double)] {
        switch self {
        case .start: return [(880, 0, 0.09)]
        case .lock: return [(880, 0, 0.06), (880, 0.1, 0.06)]
        case .send: return [(660, 0, 0.08), (990, 0.08, 0.12)]
        case .discard: return [(520, 0, 0.09), (330, 0.09, 0.14)]
        case .short: return [(220, 0, 0.16)]
        case .kept: return [(440, 0, 0.1), (440, 0.2, 0.1), (440, 0.4, 0.1)]
        }
    }

    /// When the phone taps, in seconds, and how hard.
    var taps: [(at: Double, style: UIImpactFeedbackGenerator.FeedbackStyle)] {
        switch self {
        case .start: return [(0, .medium)]
        case .lock: return [(0, .rigid), (0.1, .rigid)]
        case .send: return [(0, .light), (0.08, .heavy)]
        case .discard: return [(0, .soft), (0.09, .soft), (0.18, .soft)]
        case .short: return [(0, .heavy)]
        case .kept: return [(0, .heavy), (0.2, .heavy), (0.4, .heavy)]
        }
    }

    var length: Double { tones.map { $0.begin + $0.length }.max() ?? 0 }

    /// What it means, as the settings name it.
    var words: String {
        switch self {
        case .start: return AppLocalized("Recording begins, speak now")
        case .lock: return AppLocalized("Locked, it goes on without a finger")
        case .send: return AppLocalized("Sent")
        case .discard: return AppLocalized("Discarded")
        case .short: return AppLocalized("Too short, nothing was sent")
        case .kept: return AppLocalized("Interrupted or not sent, the recording waits")
        }
    }

    /// The tones as a sound file.
    var sound: Data {
        let rate = 44_100
        var samples = [Double](repeating: 0, count: Int((length + 0.02) * Double(rate)))
        for tone in tones {
            let from = Int(tone.begin * Double(rate)), count = Int(tone.length * Double(rate))
            for n in 0..<count where from + n < samples.count {
                let t = Double(n) / Double(rate)
                // Soft at both ends, or every tone would click.
                let loud = min(1, t / 0.01, (tone.length - t) / 0.02)
                samples[from + n] += 0.3 * max(0, loud) * sin(2 * .pi * tone.pitch * t)
            }
        }
        return NanoMuseVoiceWav.file(samples.map { Int16(max(-1, min(1, $0)) * 32_767) }, rate: rate)
    }
}

@MainActor
final class NanoMuseVoiceCues {
    static let shared = NanoMuseVoiceCues()
    private var players: [NanoMuseVoiceCue: AVAudioPlayer] = [:]

    func play(_ cue: NanoMuseVoiceCue) {
        let player = players[cue] ?? (try? AVAudioPlayer(data: cue.sound))
        players[cue] = player
        player?.currentTime = 0
        player?.play()
        for tap in cue.taps {
            Task { @MainActor in
                if tap.at > 0 { try? await Task.sleep(nanoseconds: UInt64(tap.at * 1_000_000_000)) }
                UIImpactFeedbackGenerator(style: tap.style).impactOccurred()
            }
        }
    }

    /// From the settings: heard also when the phone is switched to silent, as during a recording.
    func sample(_ cue: NanoMuseVoiceCue) {
        AudioSessionCoordinator.shared.beginAndWait(.mediaAttachment)
        play(cue)
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: UInt64((cue.length + 0.3) * 1_000_000_000))
            if !NanoMuseVoicePlayer.shared.usesMedia { AudioSessionCoordinator.shared.end(.mediaAttachment) }
        }
    }
}
