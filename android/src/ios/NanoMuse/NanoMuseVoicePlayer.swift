//
//  NanoMuseVoicePlayer.swift
//  nanoMuse
//
//  What is heard: a voice message, or an answer read aloud with the server's voice. One at a time;
//  pressing the same one again pauses it, another one takes its place. An answer comes from the
//  server in pieces, and the next is fetched while one plays, so the voice begins with the first
//  sentence (`voice.speak`, docs/hub.md).
//

import AVFoundation
import Foundation

@MainActor
final class NanoMuseVoicePlayer: NSObject, ObservableObject {
    static let shared = NanoMuseVoicePlayer()

    enum State { case loading, playing, paused }
    struct Playing: Equatable {
        /// The message, and what of it is heard: `play:<mid>`, `read:<mid>`.
        var key: String
        var state: State
    }

    typealias Speak = @MainActor (_ text: String, _ part: Int, _ language: String) async throws -> (parts: Int, sound: Data)

    @Published private(set) var now: Playing?
    /// How far the sound that plays is, in seconds.
    var at: Double { player?.currentTime ?? 0 }
    /// Holds the session as a recording that is played.
    var usesMedia: Bool { intent == .mediaAttachment && now != nil }

    private let speak: Speak
    /// Whether real sound comes out; the tests have none.
    private let silent: Bool
    private var player: AVAudioPlayer?
    private var intent: AudioSessionCoordinator.Intent?
    private var ended: CheckedContinuation<Void, Never>?
    private var turn = 0
    private var watcher: NSObjectProtocol?

    init(speak: @escaping Speak = { try await NanoMuseServerChat.shared.voice($0, part: $1, language: $2) }, silent: Bool = false) {
        (self.speak, self.silent) = (speak, silent)
        super.init()
        watcher = NotificationCenter.default.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
            let began = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt == AVAudioSession.InterruptionType.began.rawValue
            MainActor.assumeIsolated { if began, self?.now?.state == .playing { self?.pause() } }
        }
    }

    // MARK: Pressed

    /// Plays, pauses or goes on. The file may have to be fetched first.
    func toggle(_ key: String, file: @escaping @MainActor () async throws -> URL) async throws {
        try await press(key, .mediaAttachment) { alive in
            let data = try Data(contentsOf: try await file())
            guard alive() else { return }
            try await self.play(data)
        }
    }

    /// An answer, piece by piece.
    func read(_ key: String, _ text: String, language: String = NanoMuseLocale.tag) async throws {
        try await read(key, text, language: language, speak: speak)
    }

    /// A few words with a voice that need not be saved yet.
    func read(_ key: String, _ text: String, voice: String, speed: Double?) async throws {
        try await read(key, text, language: NanoMuseLocale.tag) {
            try await NanoMuseServerChat.shared.voice($0, part: $1, language: $2, voice: voice, speed: speed)
        }
    }

    private func read(_ key: String, _ text: String, language: String, speak: @escaping Speak) async throws {
        try await press(key, .replyTTS) { alive in
            let load: @MainActor (Int) -> Task<(parts: Int, sound: Data), Error> = { number in Task { try await speak(text, number, language) } }
            var next = load(0)
            var part = 0
            while true {
                let piece = try await next.value
                guard alive(), part < piece.parts else { return } // nothing in it can be said
                part += 1
                if part < piece.parts { next = load(part) }
                try await self.play(piece.sound)
                guard alive(), part < piece.parts else { return }
            }
        }
    }

    private func press(_ key: String, _ intent: AudioSessionCoordinator.Intent, _ run: (@escaping @MainActor () -> Bool) async throws -> Void) async throws {
        if let now, now.key == key {
            switch now.state {
            case .loading: stop()
            case .playing: pause()
            case .paused: resume()
            }
            return
        }
        guard silent || !PuckCall.shared.keepsQuiet() else { return }
        stop()
        let mine = turn
        self.intent = intent
        now = Playing(key: key, state: .loading)
        defer { if mine == turn { stop() } }
        do {
            try await run { [weak self] in self?.turn == mine }
        } catch {
            // Stopped or replaced meanwhile: that is no failure.
            if mine == turn { throw error }
        }
    }

    private func play(_ data: Data) async throws {
        guard let intent else { return }
        if !silent {
            VoiceOutputState.shared.activeController?.stopSpeech()
            GlobalAudioPlayer.shared.stop()
            AudioSessionCoordinator.shared.beginAndWait(intent)
        }
        let next = try AVAudioPlayer(data: data)
        next.delegate = self
        player = next
        // Paused while the next piece was on its way: it waits.
        if now?.state != .paused {
            guard silent || next.play() else { throw NanoMuseVoiceFailure(code: "other") }
            now?.state = .playing
        }
        await withCheckedContinuation { done in
            ended = done
            if silent { finished() }
        }
    }

    private func finished() {
        ended?.resume()
        ended = nil
    }

    func pause() {
        player?.pause()
        now?.state = .paused
    }

    private func resume() {
        if let intent, !silent { AudioSessionCoordinator.shared.beginAndWait(intent) }
        player?.play()
        now?.state = .playing
    }

    func stop() {
        turn += 1
        player?.stop()
        player = nil
        now = nil
        if let intent, !silent { AudioSessionCoordinator.shared.end(intent) }
        intent = nil
        finished()
    }
}

extension NanoMuseVoicePlayer: AVAudioPlayerDelegate {
    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        let which = ObjectIdentifier(player)
        Task { @MainActor in
            if let now = self.player, ObjectIdentifier(now) == which { self.finished() }
        }
    }
}
