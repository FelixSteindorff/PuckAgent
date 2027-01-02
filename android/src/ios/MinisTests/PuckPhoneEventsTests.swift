import CryptoKit
import XCTest
@testable import Minis

/// What the iPhone tells the server by itself: sealed, kept while the server is away, and sent once.
@MainActor
final class PuckPhoneEventsTests: XCTestCase {
    /// The server's side of it.
    private final class Server {
        var key = P256.KeyAgreement.PrivateKey()
        var got: [[String: Any]] = []
        var reach = "automatic"
        var away = false
        var old = false
        var calls: [String] = []
        var questions: [[String: Any]] = []
        var answers: [[String: Any]] = []

        func take(_ body: [String: Any]) throws -> [String: Any] {
            let op = body["op"] as? String ?? ""
            calls.append(op)
            if away { throw NanoMuseCloudError(code: "offline", message: "", status: 0, neverLeft: true) }
            if old { throw NanoMuseCloudError(code: "bad_request", message: "", status: 400) }
            let mine = key.publicKey.x963Representation
            if op == "phone_key" { return ["key": PuckTresorSeal.b64(mine)] }
            func part(_ name: String) throws -> Data { try XCTUnwrap(PuckTresorSeal.unb64(XCTUnwrap(body[name] as? String))) }
            let sender = try part("key")
            let both = try key.sharedSecretFromKeyAgreement(with: .init(x963Representation: sender)).hkdfDerivedSymmetricKey(
                using: SHA256.self, salt: Data(), sharedInfo: Data("puck-phone-1".utf8) + sender + mine, outputByteCount: 64)
            let raw = both.withUnsafeBytes { Data($0) }
            guard let plain = try? AES.GCM.open(.init(combined: part("nonce") + part("data")), using: .init(data: raw.prefix(32))),
                  let said = try JSONSerialization.jsonObject(with: plain) as? [String: Any] else {
                throw NanoMuseCloudError(code: "bad_request", message: "", status: 400)
            }
            let events = said["events"] as? [[String: Any]] ?? []
            answers += said["answers"] as? [[String: Any]] ?? []
            let ids = events.compactMap { $0["id"] as? String }
            if reach != "off" { got += events }
            let answer: [String: Any] = ["taken": reach == "off" ? [] : ids, "refused": reach == "off" ? Dictionary(uniqueKeysWithValues: ids.map { ($0, "off") }) : [:],
                                         "reach": ["phone.shortcuts": reach], "questions": said["call"] as? String == "questions" ? questions : []]
            let box = try AES.GCM.seal(JSONSerialization.data(withJSONObject: answer), using: .init(data: raw.suffix(32)))
            return ["sealed": ["nonce": PuckTresorSeal.b64(Data(box.nonce)), "data": PuckTresorSeal.b64(box.ciphertext + box.tag)]]
        }

        var texts: [String] { got.compactMap { $0["text"] as? String } }
    }

    private let server = Server()
    private var folder: URL!
    private var events: PuckPhoneEvents!
    private var asked: [String] = []

    override func setUp() async throws {
        folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        events = again()
    }

    override func tearDown() async throws { try? FileManager.default.removeItem(at: folder) }

    /// The app after it was closed.
    private func again() -> PuckPhoneEvents {
        PuckPhoneEvents(url: folder.appendingPathComponent("events.json"), owner: { "me" }, send: { [server] in try server.take($0) }, run: { [weak self] in
            self?.asked.append($0["area"] as? String ?? "")
            if $0["area"] as? String == "maps" { throw HubError(code: "usage", message: "no such area") }
            return ["ok": true, "output": $0["area"] as? String == "health" ? String(repeating: "x", count: 30_000) : "here", "files": []]
        })
    }

    private func problem(_ work: () async throws -> Void) async -> PuckPhoneProblem? {
        do { try await work() } catch { return error as? PuckPhoneProblem }
        return nil
    }

    func testNobodyIsThereOnlyWhileASilentPushIsWorkedOnAndPuckIsNotOpen() {
        XCTAssertFalse(PuckPhoneEvents.closed)
        PuckPhoneEvents.woken(by: 1, behind: true)
        PuckPhoneEvents.woken(by: 1, behind: true)
        PuckPhoneEvents.woken(by: -1, behind: true)
        XCTAssertTrue(PuckPhoneEvents.closed, "the second one is still worked on")
        PuckPhoneEvents.woken(by: 0, behind: false) // somebody opens Puck
        XCTAssertFalse(PuckPhoneEvents.closed)
        PuckPhoneEvents.woken(by: -1, behind: false)
        PuckPhoneEvents.woken(by: 0, behind: true)
        XCTAssertFalse(PuckPhoneEvents.closed)
        XCTAssertEqual(PuckPhoneEvents.woken, 0)
    }

    func testItArrivesAndNothingStays() async throws {
        try await events.tell("  The washing machine is done \n")
        try await events.tell("And dry")
        XCTAssertEqual(server.texts, ["The washing machine is done", "And dry"])
        XCTAssertEqual(server.calls, ["phone_key", "phone_sealed", "phone_sealed"])
        XCTAssertTrue(events.kept.waiting.isEmpty)
        let empty = await problem { try await events.tell(" \n") }
        XCTAssertEqual(empty, .empty)
    }

    func testItAnswersWhatTheServerAsks() async throws {
        server.questions = ["location", "maps", "health"].map { ["id": "q-" + $0, "area": $0, "args": ["current"]] }
        await events.look()
        XCTAssertEqual(asked, ["location", "maps", "health"])
        XCTAssertEqual(server.answers.map { $0["id"] as? String }, ["q-location", "q-maps", "q-health"])
        XCTAssertEqual(server.answers.map { $0["ok"] as? Bool }, [true, false, false])
        XCTAssertEqual(server.answers[0]["output"] as? String, "here")
        XCTAssertNil(server.answers[0]["files"])
        // more than the relay passes on is no answer, and not half of one
        XCTAssertTrue((server.answers[2]["error"] as? String ?? "").contains("--limit"))
        server.away = true
        await events.look()
        XCTAssertEqual(asked.count, 3)
    }

    func testWithoutTheServerItWaitsWithItsTime() async throws {
        server.away = true
        try await events.tell("Parked on level 3") // no error: the person has nothing to do
        XCTAssertEqual(events.problem, .away)
        let at = try XCTUnwrap(events.kept.waiting.first).at
        server.away = false
        let later = again()
        XCTAssertEqual(later.kept.waiting.count, 1)
        let left = await later.flush()
        XCTAssertNil(left)
        XCTAssertEqual(try XCTUnwrap(server.got.first?["at"] as? Double), at, accuracy: 0.001)
        XCTAssertTrue(again().kept.waiting.isEmpty)
    }

    func testAfterAWeekItIsGone() async throws {
        let file = folder.appendingPathComponent("events.json")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let day: TimeInterval = 86_400
        let old = PuckPhoneEvent(source: PuckPhoneEvent.shortcuts, text: "old", at: Date() - 7.1 * day)
        let young = PuckPhoneEvent(source: PuckPhoneEvent.shortcuts, text: "young", at: Date() - 6.9 * day)
        try JSONEncoder().encode(PuckPhoneEvents.Kept(waiting: [old, young])).write(to: file)
        await again().flush()
        XCTAssertEqual(server.texts, ["young"])
    }

    func testOffIsSaid() async {
        server.reach = "off"
        let said = await problem { try await events.tell("Hello") }
        XCTAssertEqual(said, .off)
        XCTAssertTrue(events.kept.waiting.isEmpty)
        server.reach = "on_request"
        let then = await problem { try await events.tell("Hello") }
        XCTAssertNil(then)
    }

    func testAnotherKeyIsNotTakenSilently() async throws {
        try await events.tell("one")
        server.key = .init()
        let said = await problem { try await events.tell("two") }
        XCTAssertEqual(said, .otherServer)
        XCTAssertEqual(server.texts, ["one"])
        await events.useThisServer()
        XCTAssertNil(events.problem)
        XCTAssertEqual(server.texts, ["one", "two"])
    }

    func testAnOldServerIsNamed() async {
        server.old = true
        let said = await problem { try await events.tell("one") }
        XCTAssertEqual(said, .oldServer)
        XCTAssertEqual(events.kept.waiting.count, 1)
    }

    /// The relay takes 32,768 bytes of one request.
    func testItFitsThroughTheRelay() async throws {
        server.away = true
        for text in [String(repeating: "界", count: 9000), String(repeating: "👩‍👩‍👧", count: 3000), String(repeating: "\"\n", count: 4000)] { try await events.tell(text) }
        XCTAssertTrue(events.kept.waiting.allSatisfy { $0.size <= PuckPhoneEvent.bytes + 150 && $0.text.count <= PuckPhoneEvent.signs })
        let biggest = try PuckTresorSeal.seal(JSONSerialization.data(withJSONObject: ["call": "events", "events": [events.kept.waiting[0].body]]), for: server.key.publicKey.x963Representation, label: PuckPhoneEvents.label)
        XCTAssertLessThan(try JSONSerialization.data(withJSONObject: biggest.message).count, 31_000)
        server.away = false
        await events.flush()
        XCTAssertEqual(server.got.count, 3)
    }

    func testTwoAtOnceAreSentOnce() async throws {
        let events = try XCTUnwrap(events)
        let both = ["one", "two"].map { text in Task { try await events.tell(text) } }
        for task in both { try await task.value }
        XCTAssertEqual(server.texts.sorted(), ["one", "two"])
        XCTAssertTrue(events.kept.waiting.isEmpty)
    }

    func testTheLevelsComeWithEveryAnswer() async {
        XCTAssertEqual(events.reach("phone.shortcuts"), .automatic)
        server.reach = "on_request"
        await events.flush() // nothing waits, and it asks all the same
        XCTAssertEqual(again().reach("phone.shortcuts"), .onRequest)
        XCTAssertTrue(server.got.isEmpty)
    }
}
