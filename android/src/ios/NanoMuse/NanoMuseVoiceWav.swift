//
//  NanoMuseVoiceWav.swift
//  nanoMuse
//
//  The one format a recording has on every device: WAV, 16 kHz, one channel, 16 bit
//  (docs/voice.md). Written piece by piece, so what was said is on disk while it is being said,
//  and a file whose end is missing can still be read.
//

import Foundation

enum NanoMuseVoiceWav {
    static let rate = 16_000
    static let headerSize = 44

    static func header(bytes: Int, rate: Int = rate) -> Data {
        var out = Data()
        func text(_ s: String) { out.append(contentsOf: s.utf8) }
        func int32(_ n: Int) { withUnsafeBytes(of: UInt32(clamping: n).littleEndian) { out.append(contentsOf: $0) } }
        func int16(_ n: Int) { withUnsafeBytes(of: UInt16(clamping: n).littleEndian) { out.append(contentsOf: $0) } }
        text("RIFF"); int32(36 + bytes); text("WAVE")
        text("fmt "); int32(16); int16(1); int16(1); int32(rate); int32(rate * 2); int16(2); int16(16)
        text("data"); int32(bytes)
        return out
    }

    static func file(_ samples: [Int16], rate: Int = rate) -> Data {
        header(bytes: samples.count * 2, rate: rate) + samples.withUnsafeBytes { Data($0) }
    }

    /// Puts the right length into the header of a file whose writing may have been cut off.
    /// Answers the seconds in it.
    @discardableResult
    static func repair(_ url: URL) -> Double {
        guard let size = (try? FileManager.default.attributesOfItem(atPath: url.path))?[.size] as? Int, size > headerSize,
              let handle = try? FileHandle(forUpdating: url) else { return 0 }
        defer { try? handle.close() }
        let bytes = (size - headerSize) / 2 * 2
        do {
            try handle.seek(toOffset: 0)
            try handle.write(contentsOf: header(bytes: bytes))
            try handle.truncate(atOffset: UInt64(headerSize + bytes))
        } catch { return 0 }
        return Double(bytes / 2) / Double(rate)
    }
}

/// A recording being written. Used from the audio thread alone until `close`.
final class NanoMuseVoiceWriter: @unchecked Sendable {
    let url: URL
    private let handle: FileHandle
    private let lock = NSLock()
    private var samples = 0
    private var open = true

    init(_ url: URL) throws {
        self.url = url
        try NanoMuseVoiceWav.header(bytes: 0).write(to: url, options: .completeFileProtectionUntilFirstUserAuthentication)
        handle = try FileHandle(forWritingTo: url)
        try handle.seekToEnd()
    }

    var seconds: Double { lock.withLock { Double(samples) / Double(NanoMuseVoiceWav.rate) } }

    func add(_ piece: UnsafeBufferPointer<Int16>) {
        lock.withLock {
            guard open, !piece.isEmpty, (try? handle.write(contentsOf: Data(buffer: piece))) != nil else { return }
            samples += piece.count
        }
    }

    /// The file is whole.
    func close() {
        lock.withLock {
            guard open else { return }
            open = false
            try? handle.close()
        }
        NanoMuseVoiceWav.repair(url)
    }
}
