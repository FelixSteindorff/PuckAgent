import AVFoundation
import Foundation

private let logger = AppLogger(category: "AIChatVM")

// MARK: - Speech Finished Delegate

/// Restarts silent audio keep-alive after TTS finishes speaking,
/// so the background audio session stays active between utterances.
final class SpeechFinishedDelegate: NSObject, AVSpeechSynthesizerDelegate {
    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        Task { @MainActor in
            let mgr = BackgroundKeepAliveManager.shared
            if mgr.backgroundSpeakEnabled && mgr.isActive {
                mgr.evaluateSilentAudioFromDelegate()
            }
        }
    }
}

// MARK: - Minis URL Capture Broker

/// Shared broker for the files and pages of a chat it offers to open (nanoMuse: PuckLinks).
/// `AIChatView` observes `pendingURL`, opens it and calls `consume()`.
@MainActor
final class MinisOpenURLBroker: ObservableObject {
    static let shared = MinisOpenURLBroker()
    @Published var pendingURL: URL?
    private init() {}

    func offer(_ url: URL) { pendingURL = url }
    func consume() { pendingURL = nil }
}
