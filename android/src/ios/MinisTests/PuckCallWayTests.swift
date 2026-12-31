import CallKit
import WebRTC
import XCTest
@testable import Minis

/// The way of the sound with a real other side in the same simulator: what the call says when it
/// is lost, comes back, or gives no sound. CallKit's part, giving the sound, is played.
@MainActor
final class PuckCallWayTests: XCTestCase {
    private let call = PuckCall.shared
    private let far = Far()
    private var yes: ([String: Any]) throws -> [String: Any] = { _ in ["ok": true] }

    override func setUp() async throws {
        call.probe = { [far] action, args in
            switch action {
            case "call.again", "call.begin": return ["call": "test", "sdp": try await far.answer(args["sdp"] as? String ?? "")]
            case "call.yes": return try self.yes(args)
            default: return ["ok": true]
            }
        }
        call.pretend()
        call.pretendSound(true)
    }

    override func tearDown() async throws {
        call.fail(nil)
        call.putAway()
        call.probe = nil
        far.close()
    }

    private var line: String { call.said ?? PuckCallBar.state(call) }

    private func hold(_ on: Bool) {
        call.provider(CXProvider(configuration: CXProviderConfiguration()), perform: CXSetHeldCallAction(call: UUID(), onHold: on))
    }

    private func wait(_ seconds: Double, until there: () -> Bool) async throws -> Double {
        let began = Date()
        while !there(), Date().timeIntervalSince(began) < seconds { try await Task.sleep(nanoseconds: 50_000_000) }
        XCTAssertTrue(there(), "not within \(seconds) seconds: \(call.phase), \(line)")
        return Date().timeIntervalSince(began)
    }

    private func standing() async throws {
        hold(true)
        XCTAssertEqual(call.phase, .held)
        hold(false)
        _ = try await wait(8) { call.phase == .on }
    }

    func testBackFromAPhoneCallItSaysSoAndNotThatTheConnectionWasLost() async throws {
        hold(true)
        hold(false)
        XCTAssertEqual(line, AppLocalized("The call with Puck comes back"))
        _ = try await wait(8) { call.phase == .on }
        XCTAssertEqual(line, AppLocalized("On a call with Puck"))
    }

    func testACallThatGetsNoSoundBackEnds() async throws {
        hold(true)
        call.pretendSound(false)
        hold(false)
        _ = try await wait(8) { call.phase == .on }
        _ = try await wait(7) { call.phase == .idle }
        XCTAssertEqual(call.ending, PuckCall.words(.silent))
    }

    /// Nothing is heard from there any more: found soon, said while it lasts, and not a moment longer.
    /// A question that waits for its yes stays where it is.
    func testALossIsFoundSoonAndForgottenWhenItIsOver() async throws {
        try await standing()
        call.take(["state": "ready", "card": "c", "seen": "s", "about": "Send it?"])
        call.take(["state": "proof", "card": "p", "about": "Buy it?", "yes": false])
        far.close()
        let took = try await wait(8) { call.phase == .away }
        XCTAssertLessThan(took, 7)
        XCTAssertEqual(line, AppLocalized("Connection lost, trying again…"))
        _ = try await wait(8) { call.phase == .on }
        XCTAssertEqual(line, AppLocalized("On a call with Puck"))
        XCTAssertEqual(call.question?.card, "c")
        XCTAssertEqual(call.proof?.card, "p")
    }

    /// A weak network: connecting anew every time would be worse than the gap.
    func testAGapSoonAfterALossIsWaitedOut() async throws {
        try await standing()
        far.close()
        _ = try await wait(8) { call.phase == .away }
        _ = try await wait(8) { call.phase == .on }
        far.close()
        for _ in 0..<60 {
            try await Task.sleep(nanoseconds: 100_000_000)
            guard call.phase == .on else { return XCTFail("it connected again within six seconds") }
        }
    }

    /// The hub is gone for a moment: the question stays, unless the server does not know it any more.
    func testAQuestionStaysWhileTheHubIsGone() async throws {
        var watches = 0, open = true
        call.probe = { [far] action, args in
            switch action {
            case "call.begin", "call.again": return ["call": "new", "sdp": try await far.answer(args["sdp"] as? String ?? "")]
            case "call.watch":
                watches += 1
                if watches % 2 == 1 {
                    try await Task.sleep(nanoseconds: 300_000_000)
                    throw HubError(code: "disconnected", message: "")
                }
                self.call.hear(["state": "on"])
                if open { self.call.hear(["state": "ready", "card": "c", "seen": "s2", "about": "Send it?"]) }
                try await Task.sleep(nanoseconds: 2_500_000_000)
                return ["state": "on"]
            default: return ["ok": true]
            }
        }
        call.take(["state": "ready", "card": "c", "seen": "s", "about": "Send it?"])
        call.watchAgain()
        for _ in 0..<25 {
            XCTAssertNotNil(call.question)
            try await Task.sleep(nanoseconds: 100_000_000)
        }
        XCTAssertEqual(call.question?.seen, "s2")
        open = false
        _ = try await wait(6) { call.question == nil }
    }

    /// Nobody speaks and the microphone is off: that alone is no loss.
    func testAQuietCallIsNotTakenForALostOne() async throws {
        try await standing()
        call.pretendSound(true)
        for _ in 0..<80 {
            try await Task.sleep(nanoseconds: 100_000_000)
            XCTAssertEqual(call.phase, .on)
            if call.phase != .on { return }
        }
    }

    func testAYesThatDidNotArriveCanBeSaidAgain() async throws {
        var asked: [String] = []
        yes = { args in
            asked.append(args["card"] as? String ?? "")
            if asked.count == 1 { throw HubError(code: "disconnected", message: "") }
            return ["ok": true]
        }
        call.take(["state": "ready", "card": "c", "seen": "s", "about": "Send it?"])
        call.yes()
        XCTAssertNil(call.question, "one tap, one yes")
        _ = try await wait(2) { call.question != nil }
        XCTAssertEqual(line, AppLocalized("Your answer did not reach the server. Try again."))
        call.yes()
        try await Task.sleep(nanoseconds: 200_000_000)
        XCTAssertNil(call.question)
        XCTAssertEqual(asked, ["c", "c"])
    }

    func testNothingIsReadAloudMeanwhile() async throws {
        let vm = AIChatViewModel(), was = NanoMuseReadAloud.shared.choice, active = AIChatViewModel.activeSessionId
        defer { NanoMuseReadAloud.shared.choice = was; AIChatViewModel.activeSessionId = active }
        NanoMuseReadAloud.shared.choice = .always
        AIChatViewModel.activeSessionId = vm.sessionId
        XCTAssertFalse(NanoMuseReadAloud.shared.answered("Hello.", mid: "m", spoken: true, personal: false, in: vm))
        XCTAssertNil(NanoMuseVoicePlayer.shared.now)
        NanoMuseReadAloud.shared.read("Hello.", mid: "m", in: vm)
        XCTAssertNil(NanoMuseVoicePlayer.shared.now)
        XCTAssertEqual(line, AppLocalized("During a call nothing else is played."), "whoever asked for it hears why")
        vm.speakQueued("Hello.")
        XCTAssertFalse(vm.isReadingAloud)
    }
}

/// What the voice service is on a real call.
private final class Far: NSObject, RTCPeerConnectionDelegate {
    private let factory = RTCPeerConnectionFactory()
    private var connection: RTCPeerConnection?

    @MainActor func answer(_ sdp: String) async throws -> String {
        close()
        let plain = RTCMediaConstraints(mandatoryConstraints: nil, optionalConstraints: nil), how = RTCConfiguration()
        how.sdpSemantics = .unifiedPlan
        let new = try XCTUnwrap(factory.peerConnection(with: how, constraints: plain, delegate: self))
        connection = new
        try await new.setRemoteDescription(RTCSessionDescription(type: .offer, sdp: sdp))
        try await new.setLocalDescription(try await new.answer(for: plain))
        for _ in 0..<20 where new.iceGatheringState != .complete { try await Task.sleep(nanoseconds: 50_000_000) }
        return try XCTUnwrap(new.localDescription).sdp
    }

    func close() {
        connection?.close()
        connection = nil
    }

    func peerConnection(_: RTCPeerConnection, didChange _: RTCSignalingState) {}
    func peerConnection(_: RTCPeerConnection, didAdd _: RTCMediaStream) {}
    func peerConnection(_: RTCPeerConnection, didRemove _: RTCMediaStream) {}
    func peerConnectionShouldNegotiate(_: RTCPeerConnection) {}
    func peerConnection(_: RTCPeerConnection, didChange _: RTCIceConnectionState) {}
    func peerConnection(_: RTCPeerConnection, didChange _: RTCIceGatheringState) {}
    func peerConnection(_: RTCPeerConnection, didGenerate _: RTCIceCandidate) {}
    func peerConnection(_: RTCPeerConnection, didRemove _: [RTCIceCandidate]) {}
    func peerConnection(_: RTCPeerConnection, didOpen _: RTCDataChannel) {}
}
