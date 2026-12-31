//
//  NanoMuseMicrophone.swift
//  nanoMuse
//
//  The microphone of a voice message, into a WAV file as it is spoken. Open only from the start
//  sound until the finger lets go: iOS shows its orange dot for the same time.
//

import AVFoundation
import UIKit

enum NanoMuseMicrophoneError: Error {
    case denied, missing, failed
    var news: NanoMuseVoiceRecorder.News {
        switch self {
        case .denied: return .denied
        case .missing: return .missing
        case .failed: return .failed
        }
    }
}

@MainActor
final class NanoMuseMicrophone {
    /// So long the sound that says "speak" takes to be over; it is not part of the recording.
    private static let cueTime = 0.16
    /// The session stays for the sound that ends a recording.
    private static var using = 0

    private let engine = AVAudioEngine()
    private let writer: NanoMuseVoiceWriter
    private let onLost: @MainActor () -> Void
    private var watchers: [NSObjectProtocol] = []
    private var open = true

    static func open(_ file: URL, onLost: @escaping @MainActor () -> Void) async throws -> NanoMuseVoiceRecorder.Take {
        guard await allowed() else { throw NanoMuseMicrophoneError.denied }
        VoiceOutputPlayer.shared.stopAll()
        VoiceOutputState.shared.activeController?.stopSpeech()
        GlobalAudioPlayer.shared.stop()
        using += 1
        AudioSessionCoordinator.shared.beginAndWait(.voiceMessage)
        // Without this the phone does not vibrate while its microphone is open.
        try? AVAudioSession.sharedInstance().setAllowHapticsAndSystemSoundsDuringRecording(true)
        do {
            let microphone = NanoMuseMicrophone(try NanoMuseVoiceWriter(file), onLost: onLost)
            try microphone.start()
            return NanoMuseVoiceRecorder.Take(
                seconds: { microphone.writer.seconds },
                finish: {
                    microphone.close()
                    return microphone.writer.seconds
                },
                drop: { microphone.close() }
            )
        } catch {
            release()
            throw error as? NanoMuseMicrophoneError ?? .failed
        }
    }

    private static func allowed() async -> Bool {
        if AVAudioSession.sharedInstance().recordPermission == .granted { return true }
        return await withCheckedContinuation { answer in
            AVAudioSession.sharedInstance().requestRecordPermission { answer.resume(returning: $0) }
        }
    }

    private static func release() {
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 700_000_000)
            using -= 1
            if using == 0 { AudioSessionCoordinator.shared.end(.voiceMessage) }
        }
    }

    private init(_ writer: NanoMuseVoiceWriter, onLost: @escaping @MainActor () -> Void) {
        (self.writer, self.onLost) = (writer, onLost)
    }

    private func start() throws {
        // The engine first: it takes a moment, and "speak now" must be true when it is heard.
        let gate = NanoMuseVoiceGate()
        try listen(gate)
        NanoMuseVoiceCues.shared.play(.start)
        gate.opens(after: Self.cueTime)
        let center = NotificationCenter.default
        watchers.append(center.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { [weak self] note in
            let began = note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt == AVAudioSession.InterruptionType.began.rawValue
            MainActor.assumeIsolated { if began { self?.lost() } }
        })
        watchers.append(center.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.lost() }
        })
        // Another microphone or a cable: the engine stops, and goes on with what there is now.
        watchers.append(center.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, self.open, !self.engine.isRunning else { return }
                self.engine.inputNode.removeTap(onBus: 0)
                do { try self.listen(gate) } catch { self.lost() }
            }
        })
    }

    private func listen(_ gate: NanoMuseVoiceGate) throws {
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.channelCount > 0, format.sampleRate > 0 else { throw NanoMuseMicrophoneError.missing }
        guard let tap = NanoMuseVoiceConverter(from: format, into: writer, gate: gate) else { throw NanoMuseMicrophoneError.failed }
        input.installTap(onBus: 0, bufferSize: 2048, format: format, block: tap.block)
        engine.prepare()
        do { try engine.start() } catch {
            input.removeTap(onBus: 0)
            throw NanoMuseMicrophoneError.failed
        }
    }

    private func lost() { if open { onLost() } }

    private func close() {
        guard open else { return }
        open = false
        for watcher in watchers { NotificationCenter.default.removeObserver(watcher) }
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        writer.close()
        Self.release()
    }
}

/// Lets the sound through from a moment on.
final class NanoMuseVoiceGate: @unchecked Sendable {
    private let lock = NSLock()
    private var from: TimeInterval = .infinity
    func opens(after seconds: Double) { lock.withLock { from = ProcessInfo.processInfo.systemUptime + seconds } }
    var isOpen: Bool { lock.withLock { ProcessInfo.processInfo.systemUptime >= from } }
}

/// What the microphone gives, as 16 kHz, one channel, 16 bit. Used from the audio thread alone.
final class NanoMuseVoiceConverter: @unchecked Sendable {
    private let converter: AVAudioConverter
    private let format: AVAudioFormat
    private let writer: NanoMuseVoiceWriter
    private let gate: NanoMuseVoiceGate

    init?(from input: AVAudioFormat, into writer: NanoMuseVoiceWriter, gate: NanoMuseVoiceGate) {
        guard let format = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: Double(NanoMuseVoiceWav.rate), channels: 1, interleaved: true),
              let converter = AVAudioConverter(from: input, to: format) else { return nil }
        (self.converter, self.format, self.writer, self.gate) = (converter, format, writer, gate)
    }

    var block: AVAudioNodeTapBlock { { @Sendable [self] buffer, _ in take(buffer) } }

    func take(_ buffer: AVAudioPCMBuffer) {
        guard gate.isOpen, buffer.frameLength > 0 else { return }
        let room = AVAudioFrameCount(Double(buffer.frameLength) * format.sampleRate / buffer.format.sampleRate) + 32
        guard let out = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: room) else { return }
        var given = false
        var problem: NSError?
        converter.convert(to: out, error: &problem) { _, status in
            if given {
                status.pointee = .noDataNow
                return nil
            }
            given = true
            status.pointee = .haveData
            return buffer
        }
        guard problem == nil, let samples = out.int16ChannelData else { return }
        writer.add(UnsafeBufferPointer(start: samples[0], count: Int(out.frameLength)))
    }
}
