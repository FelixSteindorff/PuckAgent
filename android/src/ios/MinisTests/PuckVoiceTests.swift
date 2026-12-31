import AVFoundation
import XCTest
@testable import Minis

/// Voice messages: what a finger means, what becomes of a recording, and what is read aloud.
final class PuckVoiceTouchTests: XCTestCase {
    private typealias Touch = NanoMuseVoiceTouch
    private let from = CGPoint(x: 300, y: 700)
    private func to(_ x: CGFloat, _ y: CGFloat) -> CGPoint { CGPoint(x: from.x + x, y: from.y + y) }

    func testHoldingAndLettingGoSends() {
        var touch = Touch()
        XCTAssertEqual(touch.began(from, at: 10, running: false), .start)
        XCTAssertEqual(touch.moved(to(-20, -30)), .none, "a finger is never quite still")
        XCTAssertEqual(touch.ended(at: 13, inside: false), .send)
        XCTAssertEqual(touch.ended(at: 14, inside: true), .none)
    }

    func testUpLocksAndTheFingerIsFree() {
        var touch = Touch()
        _ = touch.began(from, at: 0, running: false)
        XCTAssertEqual(touch.moved(to(10, -60)), .lock)
        XCTAssertEqual(touch.moved(to(-200, -60)), .none, "what comes after means nothing")
        XCTAssertEqual(touch.ended(at: 5, inside: true), .none, "letting go does not send a locked one")
    }

    func testToTheSideDiscards() {
        for side in [-80.0, 80.0] {
            var touch = Touch()
            _ = touch.began(from, at: 0, running: false)
            XCTAssertEqual(touch.moved(to(side, -20)), .discard)
            XCTAssertEqual(touch.ended(at: 5, inside: false), .none)
        }
        var touch = Touch()
        _ = touch.began(from, at: 0, running: false)
        XCTAssertEqual(touch.moved(to(-120, -70)), .discard, "the way it went further")
    }

    func testATapLocksAndTheNextOneSends() {
        var touch = Touch()
        XCTAssertEqual(touch.began(from, at: 0, running: false), .start)
        XCTAssertEqual(touch.ended(at: 0.1, inside: true), .lock)
        XCTAssertEqual(touch.began(from, at: 4, running: true), .none)
        XCTAssertEqual(touch.ended(at: 4.1, inside: true), .send)
        XCTAssertEqual(touch.began(from, at: 5, running: true), .none)
        XCTAssertEqual(touch.ended(at: 5.1, inside: false), .none, "slid off the button: as with every button")
    }

    func testATouchTheSystemTakesIsNoLettingGo() {
        var touch = Touch()
        _ = touch.began(from, at: 0, running: false)
        XCTAssertEqual(touch.cancelled(), .interrupt)
        _ = touch.began(from, at: 0, running: true)
        XCTAssertEqual(touch.cancelled(), .none, "a locked one goes on")
    }
}

/// What VoiceOver finds in the button's place, before anything is recorded.
@MainActor
final class PuckVoiceControlTests: XCTestCase {
    func testTheButtonIsOneElementThatBeginsWithoutHolding() {
        let control = NanoMuseVoiceControl(frame: CGRect(x: 0, y: 0, width: 44, height: 44))
        XCTAssertTrue(control.isAccessibilityElement)
        XCTAssertEqual(control.accessibilityLabel, AppLocalized("Record a voice message"))
        XCTAssertTrue(control.accessibilityTraits.contains(.button) && control.accessibilityTraits.contains(.startsMediaSession), "VoiceOver falls silent for it")
        XCTAssertEqual(control.accessibilityCustomActions?.map(\.name), [AppLocalized("Record hands-free")])
        XCTAssertFalse(control.accessibilityPerformEscape(), "nothing to discard: the gesture is for the page")
        if NanoMuseVoiceControl.shown == nil { XCTAssertFalse(NanoMuseVoiceControl.magicTap(), "no button on the screen, no recording") }
        XCTAssertTrue(control.gestureRecognizers?.isEmpty ?? true)
    }
}

@MainActor
final class PuckVoiceRecorderTests: XCTestCase {
    private typealias Recorder = NanoMuseVoiceRecorder
    private final class World {
        var seconds = 5.0
        var lost: () -> Void = {}
        var dropped = 0, account = "a"
        var cues: [NanoMuseVoiceCue] = [], told: [Recorder.News] = [], sent: [Recorder.Kept] = []
        var refusal: Error?
        var openError: Error?
        var opening: (() async -> Void)?
        var delivering: (() async -> Void)?
    }

    private var world = World()
    private var folder = URL(fileURLWithPath: "/")

    override func setUp() async throws {
        world = World()
        folder = FileManager.default.temporaryDirectory.appendingPathComponent("puck-voice-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    }

    override func tearDown() async throws { try? FileManager.default.removeItem(at: folder) }

    private func recorder() -> Recorder {
        let world = world
        return Recorder(folder: folder, hooks: .init(
            open: { url, lost in
                world.lost = lost
                await world.opening?()
                if let error = world.openError { throw error }
                try NanoMuseVoiceWav.file([Int16](repeating: 7, count: 32_000)).write(to: url)
                return Recorder.Take(seconds: { world.seconds }, finish: { world.seconds }, drop: { world.dropped += 1 })
            },
            cue: { world.cues.append($0) },
            deliver: { item, url in
                await world.delivering?()
                if let error = world.refusal { throw error }
                XCTAssertTrue(FileManager.default.fileExists(atPath: url.path))
                world.sent.append(item)
            },
            tell: { world.told.append($0) },
            account: { world.account }))
    }

    private var files: [String] { ((try? FileManager.default.contentsOfDirectory(atPath: folder.path)) ?? []).sorted() }

    func testLettingGoSendsWithNothingInBetween() async {
        let recorder = recorder()
        await recorder.start("main", .hold)
        XCTAssertEqual(files.count, 2, "the note is there before the first word")
        recorder.send()
        XCTAssertEqual(recorder.phase, .idle)
        await recorder.settled()
        XCTAssertEqual(world.sent.map(\.chat), ["main"])
        XCTAssertEqual(world.sent.map(\.seconds), [5])
        XCTAssertTrue(recorder.kept.isEmpty && files.isEmpty)
        XCTAssertEqual(world.cues, [.send])
        XCTAssertEqual(world.told, [.sent])
    }

    func testNothingShorterThanASecondIsSent() async {
        world.seconds = 0.6
        let recorder = recorder()
        await recorder.start("main", .hold)
        recorder.send()
        await recorder.settled()
        XCTAssertTrue(world.sent.isEmpty && files.isEmpty)
        XCTAssertEqual(world.dropped, 1)
        XCTAssertEqual(world.cues, [.short])
        XCTAssertEqual(world.told, [.short])
    }

    /// iOS asks for the microphone while the finger is long gone.
    func testNothingIsRecordedWhenTheFingerWasGoneBeforeTheMicrophoneCame() async {
        let recorder = recorder()
        world.opening = { recorder.send() }
        await recorder.start("main", .hold)
        XCTAssertEqual(recorder.phase, .idle)
        XCTAssertEqual(world.dropped, 1)
        XCTAssertEqual(world.told, [.ready])
        XCTAssertTrue(files.isEmpty)
    }

    func testALockedOneGoesOnAndADoubleTapDoesNotEndIt() async {
        let recorder = recorder()
        world.opening = {
            recorder.lock()
            recorder.send()
        }
        await recorder.start("main", .hold)
        XCTAssertTrue(recorder.phase == .recording && recorder.mode == .locked)
        world.seconds = 0.2
        recorder.send()
        XCTAssertEqual(recorder.phase, .recording)
        world.seconds = 3
        recorder.send()
        await recorder.settled()
        XCTAssertEqual(world.sent.count, 1)
        XCTAssertEqual(world.cues, [.lock, .send])
    }

    func testDiscardedIsGone() async {
        let recorder = recorder()
        await recorder.start("main", .locked)
        recorder.discard()
        await recorder.settled()
        XCTAssertTrue(world.sent.isEmpty && recorder.kept.isEmpty && files.isEmpty)
        XCTAssertEqual(world.cues, [.discard])
        XCTAssertEqual(world.told, [.discarded])
    }

    func testAnInterruptionSendsNothingAndLosesNothing() async throws {
        for mode in [Recorder.Mode.hold, .locked] {
            for leaves in [true, false] {
                world = World()
                let recorder = recorder()
                await recorder.start("t1", mode)
                if leaves {
                    NotificationCenter.default.post(name: UIApplication.didEnterBackgroundNotification, object: nil)
                } else {
                    world.lost()
                }
                XCTAssertEqual(recorder.phase, .idle)
                await recorder.settled()
                XCTAssertTrue(world.sent.isEmpty)
                let kept = try XCTUnwrap(recorder.waiting(in: "t1").first)
                XCTAssertTrue(kept.why == .interrupted && !kept.sending)
                XCTAssertEqual(world.cues, [.kept])
                XCTAssertEqual(world.told, [.interrupted])
                XCTAssertTrue(recorder.waiting(in: "t2").isEmpty)
                recorder.sendKept(kept.id, in: "t1")
                recorder.dropKept(kept.id)
                await recorder.settled()
                XCTAssertEqual(world.sent.count, 1, "on its way it cannot be discarded")
                XCTAssertTrue(recorder.kept.isEmpty && files.isEmpty)
            }
        }
    }

    func testEightMinutesAreTheMost() async throws {
        let recorder = recorder()
        await recorder.start("main", .locked)
        world.seconds = Recorder.mostSeconds
        try await Task.sleep(nanoseconds: 600_000_000)
        XCTAssertEqual(recorder.phase, .idle)
        XCTAssertEqual(recorder.kept.map(\.why), [.limit])
        XCTAssertTrue(world.sent.isEmpty)
    }

    func testWhatTheChatDidNotTakeIsKeptWithTheReason() async {
        let recorder = recorder()
        world.refusal = NanoMuseVoiceFailure(code: "unreachable")
        await recorder.start("main", .hold)
        recorder.send()
        await recorder.settled()
        let why = NanoMuseVoiceNote.reason("unreachable")
        XCTAssertEqual(recorder.kept.map(\.detail), [why])
        XCTAssertEqual(world.told, [.unsent(why)])
        recorder.dropKept(recorder.kept[0].id)
        XCTAssertTrue(recorder.kept.isEmpty && files.isEmpty)
    }

    func testNothingIsSaidWhileTheMicrophoneIsOpen() async {
        let recorder = recorder()
        world.delivering = { await recorder.start("main", .locked) }
        await recorder.start("main", .hold)
        recorder.send()
        await recorder.settled()
        XCTAssertEqual(world.sent.count, 1)
        XCTAssertEqual(world.told, [])
        recorder.discard()
        XCTAssertEqual(world.told, [.sent, .discarded])
    }

    func testWhyThereIsNoMicrophoneIsSaid() async {
        let recorder = recorder()
        world.openError = NanoMuseMicrophoneError.denied
        await recorder.start("main", .hold)
        XCTAssertEqual(world.told, [.denied])
        XCTAssertTrue(files.isEmpty)
        world.openError = nil
        await recorder.start("main", .locked)
        XCTAssertEqual(recorder.phase, .recording)
        recorder.discard()
    }

    /// The app was closed in the middle: the recording is found again, whole, by its own account.
    func testARecordingOutlivesTheApp() async throws {
        let first = recorder()
        await first.start("chat-1", .locked)
        let next = recorder()
        XCTAssertEqual(next.waiting(in: "chat-1").map(\.seconds), [2], "as long as what is in the file")
        XCTAssertTrue(next.waiting(in: "chat-2").isEmpty)
        world.account = "b"
        XCTAssertTrue(next.waiting(in: "chat-1").isEmpty)
        world.account = "a"
        next.sendKept(try XCTUnwrap(next.kept.first).id, in: "chat-1")
        await next.settled()
        XCTAssertEqual(world.sent.map(\.chat), ["chat-1"])
        XCTAssertTrue(files.isEmpty)
        first.discard()
    }

    func testARecordingFollowsItsChatToItsRealName() async {
        let draft = NanoMuseMainChat.draftPrefix + "1"
        let recorder = recorder()
        await recorder.start(draft, .locked)
        recorder.interrupt()
        await recorder.start(draft, .locked)
        recorder.rebind(from: draft, to: "real")
        XCTAssertEqual(recorder.chat, "real")
        recorder.interrupt()
        XCTAssertEqual(recorder.waiting(in: "real").count, 2)
        // One whose chat never got a name is shown in every chat.
        await recorder.start(draft, .locked)
        let next = self.recorder()
        XCTAssertEqual(next.waiting(in: "anywhere").count, 1)
        recorder.discard()
    }
}

final class PuckVoiceSoundTests: XCTestCase {
    private var url = URL(fileURLWithPath: "/")
    override func setUp() { url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".wav") }
    override func tearDown() { try? FileManager.default.removeItem(at: url) }

    func testAFileWhoseEndIsMissingCanBeRead() throws {
        let writer = try NanoMuseVoiceWriter(url)
        let second = [Int16](repeating: 100, count: NanoMuseVoiceWav.rate)
        second.withUnsafeBufferPointer { writer.add($0) }
        XCTAssertEqual(writer.seconds, 1)
        // Cut off in the middle of a sample, with no length in the header yet.
        let handle = try FileHandle(forWritingTo: url)
        try handle.seekToEnd()
        try handle.write(contentsOf: Data([1]))
        try handle.close()
        XCTAssertEqual(NanoMuseVoiceWav.repair(url), 1)
        XCTAssertEqual(try Data(contentsOf: url), NanoMuseVoiceWav.file(second))
        XCTAssertEqual(try AVAudioPlayer(contentsOf: url).duration, 1, accuracy: 0.01)
        try Data([1, 2]).write(to: url)
        XCTAssertEqual(NanoMuseVoiceWav.repair(url), 0)
    }

    /// Whatever a microphone gives becomes 16 kHz, one channel, in pieces that fit together.
    func testEveryMicrophoneBecomesTheOneFormat() throws {
        for (rate, channels) in [(48_000.0, 1), (44_100.0, 2), (24_000.0, 1), (16_000.0, 1)] {
            let writer = try NanoMuseVoiceWriter(url)
            let format = try XCTUnwrap(AVAudioFormat(standardFormatWithSampleRate: rate, channels: AVAudioChannelCount(channels)))
            let gate = NanoMuseVoiceGate()
            let converter = try XCTUnwrap(NanoMuseVoiceConverter(from: format, into: writer, gate: gate))
            let size = 2048
            func piece(_ at: Int) throws -> AVAudioPCMBuffer {
                let buffer = try XCTUnwrap(AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(size)))
                buffer.frameLength = AVAudioFrameCount(size)
                for channel in 0..<channels {
                    for i in 0..<size { buffer.floatChannelData?[channel][i] = 0.5 * sin(2 * .pi * 440 * Float(at * size + i) / Float(rate)) }
                }
                return buffer
            }
            converter.take(try piece(0))
            XCTAssertEqual(writer.seconds, 0, "the start sound is not in it")
            gate.opens(after: -1)
            let count = Int(2 * rate) / size
            for at in 0..<count { converter.take(try piece(at)) }
            writer.close()
            XCTAssertEqual(writer.seconds, Double(count * size) / rate, accuracy: 0.03, "\(rate)")
            let samples = try Data(contentsOf: url).dropFirst(NanoMuseVoiceWav.headerSize).withUnsafeBytes { Array($0.bindMemory(to: Int16.self)) }
            let middle = samples[4000..<20_000]
            XCTAssertEqual(Double(middle.max() ?? 0), 16_384, accuracy: 900, "\(rate)")
            // 440 a second, with no gap or click where two pieces meet.
            let rises = zip(middle, middle.dropFirst()).filter { $0 < 0 && $1 >= 0 }.count
            XCTAssertEqual(rises, 440, accuracy: 2, "\(rate)")
            let jump = zip(middle, middle.dropFirst()).map { abs(Int($0) - Int($1)) }.max() ?? 0
            XCTAssertLessThan(jump, 3400, "\(rate)")
        }
    }

    func testEveryCueSoundsDifferent() {
        XCTAssertEqual(Set(NanoMuseVoiceCue.allCases.map { "\($0.tones)" }).count, NanoMuseVoiceCue.allCases.count)
    }
}

@MainActor
final class PuckVoicePlayerTests: XCTestCase {
    private let sound = NanoMuseVoiceWav.file([Int16](repeating: 0, count: 1600))

    func testAnAnswerIsReadPieceByPiece() async throws {
        var asked: [Int] = []
        let sound = sound
        let player = NanoMuseVoicePlayer(speak: { _, part, _ in
            asked.append(part)
            return (3, sound)
        }, silent: true)
        try await player.read("read:1", "One. Two. Three.", language: "en")
        XCTAssertEqual(asked, [0, 1, 2])
        XCTAssertNil(player.now)
    }

    func testAnAnswerWithNothingToSayIsNoFailure() async throws {
        let player = NanoMuseVoicePlayer(speak: { _, _, _ in (0, Data()) }, silent: true)
        try await player.read("read:1", "```\ncode\n```", language: "en")
        XCTAssertNil(player.now)
    }

    func testAFailureIsToldAndAStopIsNone() async {
        let failing = NanoMuseVoicePlayer(speak: { _, _, _ in throw NanoMuseVoiceFailure(code: "none") }, silent: true)
        do {
            try await failing.read("read:1", "One.", language: "en")
            XCTFail("the phone's own voice has to know")
        } catch { XCTAssertEqual((error as? NanoMuseVoiceFailure)?.code, "none") }
        XCTAssertNil(failing.now)

        var player: NanoMuseVoicePlayer?
        player = NanoMuseVoicePlayer(speak: { _, _, _ in
            await MainActor.run { player?.stop() }
            throw NanoMuseVoiceFailure(code: "timeout")
        }, silent: true)
        do { try await player?.read("read:1", "One.", language: "en") } catch { XCTFail("the person stopped it") }
    }

    func testAPressPlaysAndIsOverAtTheEnd() async throws {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".wav")
        try sound.write(to: url)
        defer { try? FileManager.default.removeItem(at: url) }
        let player = NanoMuseVoicePlayer(silent: true)
        try await player.toggle("play:1") {
            XCTAssertEqual(player.now, .init(key: "play:1", state: .loading))
            return url
        }
        XCTAssertNil(player.now)
    }
}

@MainActor
final class PuckVoiceNoteTests: XCTestCase {
    func testARowKeepsEverything() throws {
        for note in [
            NanoMuseVoiceNote(path: NanoMuseVoiceNote.folder + "voice-1.wav", seconds: 12.3),
            NanoMuseVoiceNote(path: NanoMuseVoiceNote.folder + "a \"b\" & c.wav", seconds: 480, sha: "ab12", code: "busy", gone: true, words: "Two lines\n\nof words"),
        ] {
            let back = try XCTUnwrap(NanoMuseVoiceNote(row: note.row))
            XCTAssertEqual(back, note)
            let read = NanoMuseUserRow.read([.text(note.row)])
            XCTAssertEqual(read.text, note.words)
            XCTAssertEqual(read.paths, [note.path])
        }
        XCTAssertNil(NanoMuseVoiceNote(row: "I like my voice=\"1\""))
        XCTAssertNil(NanoMuseVoiceNote(row: "<user-attached-files>\n  <file path=\"/a.wav\" url=\"x\" size=\"1\" modified=\"x\" />\n</user-attached-files>"))
    }

    func testWhatTheServerHeard() {
        var note = NanoMuseVoiceNote(seconds: 3)
        XCTAssertFalse(note.take(heard: ["state": "hearing"]))
        XCTAssertTrue(note.take(heard: ["state": "failed", "code": "busy"]))
        XCTAssertEqual(note.code, "busy")
        XCTAssertTrue(note.take(heard: ["state": "hearing"]), "asked again: the old reason is gone")
        XCTAssertTrue(note.take(heard: ["state": "done", "text": " Hello. "]))
        XCTAssertEqual([note.words, note.code], ["Hello.", ""])
        XCTAssertFalse(note.take(heard: ["state": "something newer"]))
        XCTAssertTrue(note.take(heard: ["state": "silent"]))
        XCTAssertEqual(note.code, "silent")
    }

    func testLengthsAndReasons() {
        XCTAssertEqual([0.4, 12, 65, 480].map(NanoMuseVoiceNote.clock), ["0:00", "0:12", "1:05", "8:00"])
        XCTAssertTrue(NanoMuseVoiceNote.spoken(125).contains("2") && NanoMuseVoiceNote.spoken(125).contains("5"))
        let known = ["silent", "none", "key", "model", "busy", "timeout", "unreachable", "too_large", "gone", "restart", "stopped", "other"]
        XCTAssertEqual(Set(known.map(NanoMuseVoiceNote.reason)).count, known.count)
        XCTAssertEqual(NanoMuseVoiceNote.reason("from a newer server"), NanoMuseVoiceNote.reason("other"))
    }

    func testAPulledMessageThatWasSpoken() throws {
        let sha = String(repeating: "a", count: 64)
        let files = NanoMuseSync.attachments(from: [["name": "v.wav", "mime": "audio/wav", "size": 9, "sha256": sha, "voice": true, "seconds": 4.5]])
        let note = try XCTUnwrap(NanoMuseSync.voice(mid: "m", text: " Hello. ", files))
        XCTAssertEqual(note, NanoMuseVoiceNote(mid: "m", path: NanoMuseVoiceNote.folder + "voice-m.wav", seconds: 4.5, sha: sha, words: "Hello."))
        let gone = NanoMuseSync.attachments(from: [["name": "v.wav", "mime": "audio/wav", "size": 0, "voice": true, "seconds": 4, "gone": true]])
        XCTAssertEqual(NanoMuseSync.voice(mid: "m", text: "", gone)?.gone, true)
        let song = NanoMuseSync.attachments(from: [["name": "song.wav", "mime": "audio/wav", "size": 9, "sha256": sha]])
        XCTAssertNil(NanoMuseSync.voice(mid: "m", text: "", song))
    }

    func testAVoiceMessageWaitsInTheOutboxAsOne() throws {
        let file = NanoMuseServerOutbox.File(name: "v.wav", path: "/v.wav", voice: 4.5)
        XCTAssertEqual(try JSONDecoder().decode(NanoMuseServerOutbox.File.self, from: JSONEncoder().encode(file)), file)
    }
}

final class PuckReadAloudTests: XCTestCase {
    func testWhatIsReadByItself() {
        func what(_ choice: NanoMuseReadAloud.Choice, muted: Bool = false, spoken: Bool = false, personal: Bool = false, headphones: Bool = false) -> NanoMuseReadAloud.What {
            NanoMuseReadAloud.what(choice, muted: muted, spoken: spoken, personal: personal, headphones: headphones)
        }
        XCTAssertEqual(what(.never, spoken: true), .nothing)
        XCTAssertEqual(what(.spoken), .nothing)
        XCTAssertEqual(what(.spoken, spoken: true), .read)
        XCTAssertEqual(what(.always), .read)
        XCTAssertEqual(what(.always, muted: true), .nothing)
        XCTAssertEqual(what(.always, personal: true), .ask)
        XCTAssertEqual(what(.spoken, spoken: true, personal: true), .ask)
        XCTAssertEqual(what(.spoken, spoken: true, personal: true, headphones: true), .read)
        XCTAssertEqual(what(.spoken, personal: true), .nothing, "nothing to ask when it would not be read")
    }

    func testReadRepliesAndTheChoiceAreOne() {
        XCTAssertEqual(NanoMuseReadAloud.choice(always: false, never: false), .spoken)
        XCTAssertEqual(NanoMuseReadAloud.choice(always: false, never: true), .never)
        XCTAssertEqual(NanoMuseReadAloud.choice(always: true, never: true), .always, "switched on in the chat's menu")
    }

    func testAPhonesVoiceSaysNoSecret() {
        for secret in ["Dein Zugangscode lautet 4711.", "A7-B9-22", "Nimm Tiger2026! dafür.", "The password is: swordfish", "PIN 1234", "验证码：993311"] {
            XCTAssertTrue(NanoMuseSpokenText.holdsSecret(secret), secret)
        }
        for plain in ["Der Zug fährt um 16:30.", "Im Jahr 2026", "Eine 3-Zimmer-Wohnung", "Das Passwort liegt im Tresor.", "Es kostet 12,50 Euro.", "Um 9 Uhr in Raum B12"] {
            XCTAssertFalse(NanoMuseSpokenText.holdsSecret(plain), plain)
        }
    }

    func testTheCodeInTheNextLineIsNotSaidEither() {
        let pieces = NanoMuseSpokenText.pieces("Your train leaves at 16:30.\n\nThe code is:\n\nswordfish\n\nHave a good trip.\n\n```\nlet a = 1\n```")
        XCTAssertEqual(pieces.count, 3)
        XCTAssertEqual([pieces.first, pieces.last], ["Your train leaves at 16:30.", "Have a good trip."])
        XCTAssertFalse(pieces.joined().contains("swordfish") || pieces.joined().contains("let a"))
    }
}

final class PuckVoicePlanTests: XCTestCase {
    func testThePlanSaysWhatIsChosen() throws {
        func plan(_ more: String) throws -> NanoMuseServerPlan.Plan {
            try JSONDecoder().decode(NanoMuseServerPlan.Plan.self, from: Data(#"{"goals":[],"routines":[]\#(more)}"#.utf8))
        }
        XCTAssertNil(try plan("").voice, "an older server")
        let voice = try XCTUnwrap(plan(#","voice":{"listen":true,"speak":false,"keep_days":30,"kept":3,"would_go":{"0":3,"7":1,"30":0}}"#).voice)
        XCTAssertTrue(voice.listen && !voice.speak && voice.keep_days == 30)
        XCTAssertNil(voice.question(30))
        XCTAssertNil(voice.question(-1))
        XCTAssertNotNil(voice.question(7))
        XCTAssertEqual(voice.question(0)?.contains("3"), true)
        XCTAssertEqual(Set(NanoMuseServerPlan.Voice.choices.map(NanoMuseServerPlan.Voice.words)).count, 5)
    }
}

/// From the recorder into a real chat and its store, as far as it goes without a server.
@MainActor
final class PuckVoiceChatTests: XCTestCase {
    func testARecordingBecomesAMessageAndGetsItsWords() async throws {
        let recording = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".wav")
        try NanoMuseVoiceWav.file([Int16](repeating: 0, count: 32_000)).write(to: recording)
        defer { try? FileManager.default.removeItem(at: recording) }
        let vm = AIChatViewModel()
        NanoMuseServerChat.shared.opened(vm)
        try await NanoMuseServerChat.shared.speak(recording, seconds: 2, chat: vm.nmSessionKey)

        let line = try XCTUnwrap(vm.messages.first { $0.nmVoice != nil })
        let mid = try XCTUnwrap(line.nmVoice?.mid)
        let session = try XCTUnwrap(vm.sessionId)
        XCTAssertFalse(mid.isEmpty)
        XCTAssertEqual(line.nmVoice?.sha.count, 64)
        let stored = await NanoMuseVoiceRows.find(mid)
        let note = try XCTUnwrap(stored?.note)
        XCTAssertEqual(note.seconds, 2)
        let file = try await NanoMuseVoiceRows.file(note, session: session)
        XCTAssertEqual(try Data(contentsOf: file), try Data(contentsOf: recording))

        let changed = await NanoMuseVoiceRows.change(mid) { _ = $0.take(heard: ["state": "done", "text": "Water the plants."]) }
        XCTAssertTrue(changed)
        XCTAssertEqual(line.content, "Water the plants.")
        XCTAssertEqual(vm.messages.filter { $0.role == .user }.count, 1)

        await NanoMuseVoiceRows.removeRecording(mid)
        XCTAssertFalse(FileManager.default.fileExists(atPath: file.path))
        XCTAssertEqual(line.nmVoice?.gone, true)
        XCTAssertEqual(line.content, "Water the plants.", "the words stay")
        await ChatStore.shared.deleteSession(session)
    }

    /// The words may come between reading the store and showing the chat.
    func testWordsThatCameWhileTheChatWasReadAreShown() async throws {
        let vm = AIChatViewModel()
        let note = NanoMuseVoiceNote(path: NanoMuseVoiceNote.folder + "voice-1.wav", seconds: 2, sha: "")
        await vm.nmRecord([AgentMessage(role: .user, parts: [.text(note.row)])])
        let session = try XCTUnwrap(vm.sessionId)
        await vm.loadSession()
        let line = try XCTUnwrap(vm.messages.first { $0.nmVoice != nil })
        var heard = try XCTUnwrap(line.nmVoice)
        heard.words = "Water the plants."
        let found = await NanoMuseVoiceRows.find(heard.mid)
        await ChatStore.shared.updateMessageParts(messageId: try XCTUnwrap(found?.row.id), parts: [.text(heard.row)])
        XCTAssertEqual(line.content, "")
        NanoMuseServerChat.shared.loaded(vm)
        for _ in 0..<50 where line.content.isEmpty { try await Task.sleep(nanoseconds: 20_000_000) }
        XCTAssertEqual(line.content, "Water the plants.")
        await ChatStore.shared.deleteSession(session)
    }

    /// The sync may bring the answer while the chat still asks for it.
    func testAnAnswerTheSyncBroughtDuringTheTurnIsShown() async throws {
        let vm = AIChatViewModel()
        await vm.nmRecord([AgentMessage(role: .user, parts: [.text("Is it raining?")])])
        let session = try XCTUnwrap(vm.sessionId)
        await vm.loadSession()
        vm.isProcessing = true
        await ChatStore.shared.appendMessage(RawMessage(
            id: UUID().uuidString.lowercased(), sessionId: session, role: .assistant, parts: [.text("It is dry.")], createdAt: Date()
        ))
        await vm.nmServerTurnEnded()
        XCTAssertFalse(vm.isProcessing)
        XCTAssertTrue(vm.messages.contains { $0.role == .assistant && ($0.content + $0.blocks.map(\.content).joined()).contains("It is dry.") })
        await ChatStore.shared.deleteSession(session)
    }

    func testAChatThatIsNotThereLosesNothing() async {
        do {
            try await NanoMuseServerChat.shared.speak(URL(fileURLWithPath: "/nowhere.wav"), seconds: 2, chat: "no such chat")
            XCTFail("the recorder has to keep it")
        } catch { XCTAssertTrue(error is NanoMuseVoiceNotStored) }
    }
}
