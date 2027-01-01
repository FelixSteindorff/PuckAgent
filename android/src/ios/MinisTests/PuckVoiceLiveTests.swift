import UIKit
import XCTest
@testable import Minis

/// A voice message all the way: this app, a relay, a server, and a service that recognises and
/// speaks (docs/ios.md, "Voice messages"). Runs only against throwaway ones whose addresses are in
/// the environment: PUCK_LIVE_RELAY, PUCK_LIVE_SERVER with the token `tok`, and PUCK_LIVE_SPEECH,
/// which also takes `/set {words, delay, status}`, `/relay/down` and `/relay/up`. A file stands in
/// for the microphone.
@MainActor
final class PuckVoiceLiveTests: XCTestCase {
    private static var environment: [String: String] { ProcessInfo.processInfo.environment }
    private var folder = URL(fileURLWithPath: "/")
    private var told: [NanoMuseVoiceRecorder.News] = []

    override func setUp() async throws {
        guard let relay = Self.environment["PUCK_LIVE_RELAY"] else { throw XCTSkip("no throwaway server") }
        folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        try await speech("/set", ["words": "Water the plants.", "delay": 0, "status": 200])
        if NanoMuseCloud.baseURL != relay || !NanoMuseCloud.isSignedIn {
            // Signed in twice without this, the hub turns the second key away: the first has the phone's id.
            if NanoMuseCloud.isSignedIn { await NanoMuseCloud.signOut() }
            NanoMuseCloud.setBaseURL(relay)
            try await NanoMuseCloud.requestCode(identifier: "rig@example.com")
            _ = try await NanoMuseCloud.verify(identifier: "rig@example.com", code: "123456")
        }
        NanoMuseSync.shared.start()
        NanoMuseHub.shared.autoStart()
        try await until("the server is there", 30) { NanoMuseHub.shared.connected && NanoMuseServerChat.shared.server != nil }
    }

    // MARK: Helpers

    private func ask(_ base: String, _ method: String, _ path: String, _ body: [String: Any]? = nil) async throws -> Any {
        var request = URLRequest(url: try XCTUnwrap(URL(string: (Self.environment[base] ?? "") + path)))
        request.httpMethod = method
        request.setValue("Bearer tok", forHTTPHeaderField: "Authorization")
        if let body {
            request.httpBody = try JSONSerialization.data(withJSONObject: body)
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        let (data, response) = try await URLSession.shared.data(for: request)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard status == 200 else { throw NanoMuseCloudError(code: "http", message: path, status: status) }
        return (try? JSONSerialization.jsonObject(with: data)) ?? data
    }

    private func speech(_ path: String, _ body: [String: Any] = [:]) async throws { _ = try await ask("PUCK_LIVE_SPEECH", "POST", path, body) }

    private func until(_ what: String, _ seconds: Double = 20, _ met: () async throws -> Bool) async throws {
        let end = Date().addingTimeInterval(seconds)
        while Date() < end {
            if try await met() { return }
            try await Task.sleep(nanoseconds: 150_000_000)
        }
        XCTFail("not in time: \(what)")
        throw CancellationError()
    }

    /// The person's voice messages in the web app's own view of all chats.
    private func web(_ mid: String) async throws -> [(thread: String, event: [String: Any])] {
        let answer = try await ask("PUCK_LIVE_SERVER", "GET", "/api/threads")
        let threads = answer as? [[String: Any]] ?? (answer as? [String: Any])?["threads"] as? [[String: Any]] ?? []
        var out: [(String, [String: Any])] = []
        for id in threads.compactMap({ $0["id"] as? String }) {
            let reply = try await ask("PUCK_LIVE_SERVER", "GET", "/api/threads/\(id)/events")
            let events = reply as? [[String: Any]] ?? (reply as? [String: Any])?["events"] as? [[String: Any]] ?? []
            out += events.filter { ($0["mid"] as? String)?.lowercased() == mid }.map { (id, $0) }
        }
        return out
    }

    private func playable(_ event: [String: Any]) -> [[String: Any]] {
        (event["files"] as? [[String: Any]] ?? []).filter { $0["gone"] as? Bool != true }
    }

    private func recorder(_ seconds: Double = 2) -> NanoMuseVoiceRecorder {
        NanoMuseVoiceRecorder(folder: folder, hooks: .init(
            open: { url, _ in
                let samples = (0..<Int(seconds * 16_000)).map { Int16(9000 * sin(Double($0) / 6)) }
                try NanoMuseVoiceWav.file(samples).write(to: url)
                return .init(seconds: { seconds }, finish: { seconds }, drop: {})
            },
            cue: { _ in },
            deliver: { item, file in try await NanoMuseServerChat.shared.speak(file, seconds: item.seconds, chat: item.chat) },
            tell: { [weak self] in self?.told.append($0) },
            account: { NanoMuseAccountData.shared.current }))
    }

    private func say(in vm: AIChatViewModel) async throws -> (mid: String, line: ChatMessage) {
        NanoMuseServerChat.shared.opened(vm)
        let recorder = recorder()
        await recorder.start(vm.nmSessionKey, .hold)
        recorder.send()
        await recorder.settled()
        XCTAssertEqual(told.last, .sent)
        XCTAssertTrue(recorder.kept.isEmpty)
        let line = try XCTUnwrap(vm.messages.last { $0.nmVoice != nil })
        return (try XCTUnwrap(line.nmVoice?.mid), line)
    }

    private func answered(_ vm: AIChatViewModel, after line: ChatMessage) -> Bool {
        guard let at = vm.messages.firstIndex(where: { $0.nmVoice?.mid == line.nmVoice?.mid }) else { return false }
        return !vm.isProcessing && vm.messages[(at + 1)...].contains { message in
            message.role == .assistant && (message.content + message.blocks.map(\.content).joined()).contains("The answer from the server.")
        }
    }

    // MARK: The way

    func testSpokenHeardAnsweredAndDeletedOnBothSides() async throws {
        NanoMuseDocsSync.shared.start()
        NanoMuseDocsSync.shared.pull()
        try await until("the plan says that voice messages work") { NanoMuseServerPlan.shared.listens }
        let vm = AIChatViewModel()
        let (mid, line) = try await say(in: vm)
        try await until("the words") { line.content == "Water the plants." }
        try await until("the answer") { answered(vm, after: line) }

        // The web app has the same message once, with the recording to be played.
        try await until("the web app has it") { try await web(mid).first?.event["voice"] as? String == "done" }
        var there = try await web(mid)
        XCTAssertEqual(there.count, 1)
        XCTAssertEqual(there[0].event["text"] as? String, "Water the plants.")
        XCTAssertFalse(playable(there[0].event).isEmpty, "\(there[0].event)")

        // Read aloud with the server's voice.
        let said = try await NanoMuseServerChat.shared.voice("One moment.", part: 0, language: "en")
        XCTAssertEqual(said.parts, 1)
        XCTAssertTrue(said.sound.starts(with: Data("RIFF".utf8)))

        // Deleted here: gone there, the words stay.
        try await NanoMuseServerChat.shared.deleteRecording(mid)
        there = try await web(mid)
        XCTAssertTrue(playable(there[0].event).isEmpty, "\(there[0].event)")
        XCTAssertEqual(there[0].event["text"] as? String, "Water the plants.")
        XCTAssertEqual(line.nmVoice?.gone, true)
        XCTAssertEqual(line.content, "Water the plants.")

        // Deleted there: gone here.
        let (second, other) = try await say(in: vm)
        try await until("the second answer") { answered(vm, after: other) }
        there = try await web(second)
        let place = try XCTUnwrap(there.first)
        let event = try XCTUnwrap(place.event["id"] as? String)
        _ = try await ask("PUCK_LIVE_SERVER", "DELETE", "/api/threads/\(place.thread)/voice/\(event)")
        try await until("it is gone on the phone", 40) {
            NanoMuseSync.shared.pull()
            return other.nmVoice?.gone == true
        }
        XCTAssertEqual(other.content, "Water the plants.")
        let row = await NanoMuseVoiceRows.find(second)
        XCTAssertNil(NanoMuseSync.resolveLocalMediaURL(try XCTUnwrap(row?.note.path), sessionId: try XCTUnwrap(vm.sessionId)), "the file too")
    }

    func testSpokenWhileTheRelayIsAway() async throws {
        let vm = AIChatViewModel()
        try await speech("/relay/down")
        try await until("the phone noticed", 30) { !NanoMuseHub.shared.connected }
        let (mid, line) = try await say(in: vm)
        try await Task.sleep(nanoseconds: 3_000_000_000)
        XCTAssertEqual(line.content, "")
        XCTAssertTrue(NanoMuseServerChat.shared.hearing(mid), "it waits")
        try await speech("/relay/up")
        try await until("the words", 90) { line.content == "Water the plants." }
        try await until("the answer") { answered(vm, after: line) }
        let there = try await web(mid)
        XCTAssertEqual(there.count, 1, "once")
        XCTAssertEqual(vm.messages.filter { $0.nmVoice != nil }.count, 1)
    }

    func testAServiceThatFailsIsAskedAgain() async throws {
        try await speech("/set", ["status": 503])
        let vm = AIChatViewModel()
        let (mid, line) = try await say(in: vm)
        try await until("the reason") { line.nmVoice?.code.isEmpty == false && !vm.isProcessing }
        XCTAssertEqual(line.content, "")
        try await speech("/set", ["status": 200])
        NanoMuseServerChat.shared.again(voice: mid)
        try await until("the words") { line.content == "Water the plants." }
        try await until("the answer") { answered(vm, after: line) }
        let there = try await web(mid)
        XCTAssertEqual(there.count, 1)
    }

    /// A reply (docs/ios.md, "Replies") on both ways. The stand-in model says when it was shown what
    /// is answered: the server put it there, the app sends the id.
    func testAReplyReachesTheModelAndTheOtherDevices() async throws {
        let vm = AIChatViewModel()
        NanoMuseServerChat.shared.opened(vm)
        func send(_ text: String, about: PuckReplyTo? = nil) async throws -> (line: ChatMessage, answer: ChatMessage) {
            PuckReplies.shared.set(about, in: vm.nmSessionKey)
            vm.inputText = text
            vm.send(fromFeedComposer: true)
            try await until("\(text): the answer", 40) {
                !vm.isProcessing && vm.messages.last?.role == .assistant && vm.messages.dropLast().last?.content == text
            }
            return (try XCTUnwrap(vm.messages.dropLast().last), try XCTUnwrap(vm.messages.last))
        }
        func words(_ message: ChatMessage) -> String { PuckWords.markdown(message.blocks) }

        let first = try await send("Hello")
        XCTAssertEqual(words(first.answer), "The answer from the server.")
        let about = try XCTUnwrap(PuckReplies.about(first.answer.blocks), "a finished answer can be replied to")
        let second = try await send("Say more", about: about)
        XCTAssertEqual(words(second.answer), "The answer from the server. It was quoted.")
        XCTAssertEqual(second.line.nmReplyTo, about)
        XCTAssertNil(PuckReplies.shared.next[vm.nmSessionKey], "for one message only")
        let post = PuckReplyTo(post: "phone:1", title: "Your day", text: "Only on this phone.")
        let third = try await send("Shorter, please", about: post)
        XCTAssertEqual(words(third.answer), "The answer from the server. The post was quoted.")
        let plain = try await send("Thanks")
        XCTAssertEqual(words(plain.answer), "The answer from the server.")

        // The web app shows the same.
        let mid = try XCTUnwrap(second.line.nmRow).lowercased()
        let there = try await web(mid)
        XCTAssertEqual(there.count, 1)
        let kept = try XCTUnwrap(there.first?.event["reply_to"] as? [String: Any])
        XCTAssertEqual(kept["id"] as? String, about.id)
        XCTAssertEqual(kept["by"] as? String, "puck")
        // And what is answered there is seen here.
        let chat = try XCTUnwrap(there.first?.thread), session = try XCTUnwrap(vm.sessionId)
        _ = try await ask("PUCK_LIVE_SERVER", "POST", "/api/threads/\(chat)/send", ["text": "From the web", "mid": UUID().uuidString.lowercased(), "reply_to": ["kind": "message", "id": mid]])
        let again = AIChatViewModel()
        again.sessionId = session
        try await until("the reply from the web app", 40) {
            NanoMuseSync.shared.pull()
            await again.loadSession()
            return again.messages.contains { $0.content == "From the web" && $0.nmReplyTo?.id == mid && $0.nmReplyTo?.by == "user" }
        }
        XCTAssertEqual(again.messages.first { $0.content == "Say more" }?.nmReplyTo, about, "after the chat was read anew")
    }

    // The app is closed between these two: they run one after the other, each in its own process.

    private static let left = "puck.test.voice_left"

    func testClosedBeforeTheWordsAreThere1() async throws {
        try await speech("/set", ["words": "Heard while the app was closed.", "delay": 12])
        let vm = AIChatViewModel()
        let (mid, line) = try await say(in: vm)
        try await until("it is with the server") { try await !web(mid).isEmpty }
        XCTAssertEqual(line.content, "")
        UserDefaults.standard.set([try XCTUnwrap(vm.sessionId), mid], forKey: Self.left)
    }

    func testClosedBeforeTheWordsAreThere2() async throws {
        let left = try XCTUnwrap(UserDefaults.standard.stringArray(forKey: Self.left))
        let vm = AIChatViewModel()
        vm.sessionId = left[0]
        await vm.loadSession()
        // The chat may be read anew meanwhile, so the line is looked up each time.
        func shown() -> ChatMessage? { vm.messages.first { $0.nmVoice?.mid == left[1] } }
        try await until("the words", 40) { shown()?.content == "Heard while the app was closed." }
        try await until("the answer") { shown().map { answered(vm, after: $0) } ?? false }
        let there = try await web(left[1])
        XCTAssertEqual(there.count, 1)
        XCTAssertEqual(vm.messages.filter { $0.nmVoice != nil }.count, 1)
    }
}
