//
//  PuckCallSound.swift
//  Puck
//
//  The way of the sound on a call: from this phone straight to the voice service beside the
//  account's server (docs/voice.md). Knows WebRTC and nothing else of the call. The system opens
//  the audio session (CallKit), so nothing sounds before `activated`.
//

import AVFoundation
@preconcurrency import WebRTC

@MainActor
final class PuckCallSound: NSObject {
    enum Failure: Error { case offer, unreachable }

    /// The way stands within this time, or it does not.
    private static let patience: TimeInterval = 12
    /// Addresses for the offer are there at once; a search that finds no more is not waited for.
    private static let gathering: TimeInterval = 1.5
    /// The voice service takes a device for gone after three seconds without a sign.
    private static let ping: TimeInterval = 1
    /// So long a gap may be, before the way counts as lost.
    private static let gap: TimeInterval = 2
    /// The service answers every ping. So many without anything at all from there, and the way is lost,
    /// which WebRTC itself says only after about ten seconds.
    private static let unanswered = 4
    private let patient: @MainActor () -> Bool

    private static let factory: RTCPeerConnectionFactory = {
        RTCInitializeSSL()
        return RTCPeerConnectionFactory()
    }()

    private var connection: RTCPeerConnection?
    private var microphone: RTCAudioTrack?
    private var pings: RTCDataChannel?
    private var pinging: Task<Void, Never>?
    private var stood = false
    private let onLost: @MainActor () -> Void

    /// What the system is told before the call begins: both ways, echo taken out, loudspeaker
    /// unless headphones are there.
    static func prepare() throws {
        let wanted = RTCAudioSessionConfiguration.webRTC()
        wanted.category = AVAudioSession.Category.playAndRecord.rawValue
        wanted.mode = AVAudioSession.Mode.voiceChat.rawValue
        wanted.categoryOptions = [.allowBluetoothHFP, .defaultToSpeaker]
        RTCAudioSessionConfiguration.setWebRTC(wanted)
        let session = RTCAudioSession.sharedInstance()
        session.useManualAudio = true
        session.isAudioEnabled = false
        session.lockForConfiguration()
        defer { session.unlockForConfiguration() }
        try session.setConfiguration(wanted)
    }

    /// The system opened or closed the session.
    static func activated(_ on: Bool, _ system: AVAudioSession) {
        let session = RTCAudioSession.sharedInstance()
        if on {
            session.audioSessionDidActivate(system)
        } else {
            session.audioSessionDidDeactivate(system)
        }
        session.isAudioEnabled = on
    }

    /// While `patient`, a gap is left to WebRTC, which finds back by itself when it is short.
    init(muted: Bool, patient: @escaping @MainActor () -> Bool = { false }, onLost: @escaping @MainActor () -> Void) {
        self.onLost = onLost
        self.patient = patient
        super.init()
        let plain = RTCMediaConstraints(mandatoryConstraints: nil, optionalConstraints: nil)
        let how = RTCConfiguration()
        how.sdpSemantics = .unifiedPlan
        how.iceServers = [] // no server on the internet is asked for this phone's address
        connection = Self.factory.peerConnection(with: how, constraints: plain, delegate: self)
        let track = Self.factory.audioTrack(with: Self.factory.audioSource(with: plain), trackId: "microphone")
        track.isEnabled = !muted
        microphone = track
        connection?.add(track, streamIds: ["puck"])
        pings = connection?.dataChannel(forLabel: "pings", configuration: RTCDataChannelConfiguration())
    }

    var muted: Bool {
        get { microphone?.isEnabled != true }
        set { microphone?.isEnabled = !newValue }
    }

    func offer() async throws -> String {
        guard let connection else { throw Failure.offer }
        let plain = RTCMediaConstraints(mandatoryConstraints: nil, optionalConstraints: nil)
        let offer = try await connection.offer(for: plain)
        try await connection.setLocalDescription(offer)
        _ = await until(Self.gathering) { connection.iceGatheringState == .complete }
        guard let sdp = connection.localDescription?.sdp else { throw Failure.offer }
        return sdp
    }

    /// Takes the server's answer; done when sound can go both ways.
    func answer(_ sdp: String) async throws {
        guard let connection else { throw Failure.unreachable }
        try await connection.setRemoteDescription(RTCSessionDescription(type: .answer, sdp: sdp))
        guard await until(Self.patience, { connection.connectionState == .connected }) else { throw Failure.unreachable }
        stood = true
        pinging = Task { @MainActor [weak self] in
            var (heard, quiet) = (0, 0)
            while !Task.isCancelled {
                guard let self, let connection = self.connection, let pings = self.pings else { return }
                if pings.readyState == .open { pings.sendData(RTCDataBuffer(data: Data("ping".utf8), isBinary: false)) }
                try? await Task.sleep(nanoseconds: UInt64(Self.ping * 1_000_000_000))
                let now = Self.received(await connection.statistics())
                guard self.stood, !Task.isCancelled else { return }
                (heard, quiet) = (now, now == heard ? quiet + 1 : 0)
                if quiet >= Self.unanswered, !self.patient() { return self.gone() }
            }
        }
    }

    /// All that came from the other side: sound, answers to pings, signs of life.
    private static func received(_ report: RTCStatisticsReport) -> Int {
        report.statistics.values.filter { $0.type == "candidate-pair" }.reduce(0) { sum, pair in
            ["bytesReceived", "requestsReceived", "responsesReceived"].reduce(sum) { $0 + ((pair.values[$1] as? NSNumber)?.intValue ?? 0) }
        }
    }

    private func gone() {
        close()
        onLost()
    }

    func close() {
        stood = false
        pinging?.cancel()
        pings?.close()
        connection?.close()
        (pinging, pings, microphone, connection) = (nil, nil, nil, nil)
    }

    private func until(_ seconds: TimeInterval, _ there: () -> Bool) async -> Bool {
        let end = Date().addingTimeInterval(seconds)
        while !there() {
            guard connection != nil, Date() < end, !Task.isCancelled else { return false }
            try? await Task.sleep(nanoseconds: 50_000_000)
        }
        return true
    }

    fileprivate func changed(_ state: RTCPeerConnectionState) async {
        guard stood else { return }
        if state == .disconnected {
            if await until(Self.gap, { [weak self] in self?.connection?.connectionState == .connected }) { return }
        } else if state != .failed {
            return
        }
        guard stood else { return }
        gone()
    }
}

// WebRTC calls these on a thread of its own.
extension PuckCallSound: RTCPeerConnectionDelegate {
    nonisolated func peerConnection(_: RTCPeerConnection, didChange state: RTCPeerConnectionState) {
        Task { @MainActor [weak self] in await self?.changed(state) }
    }

    nonisolated func peerConnection(_: RTCPeerConnection, didChange _: RTCSignalingState) {}
    nonisolated func peerConnection(_: RTCPeerConnection, didAdd _: RTCMediaStream) {}
    nonisolated func peerConnection(_: RTCPeerConnection, didRemove _: RTCMediaStream) {}
    nonisolated func peerConnectionShouldNegotiate(_: RTCPeerConnection) {}
    nonisolated func peerConnection(_: RTCPeerConnection, didChange _: RTCIceConnectionState) {}
    nonisolated func peerConnection(_: RTCPeerConnection, didChange _: RTCIceGatheringState) {}
    nonisolated func peerConnection(_: RTCPeerConnection, didGenerate _: RTCIceCandidate) {}
    nonisolated func peerConnection(_: RTCPeerConnection, didRemove _: [RTCIceCandidate]) {}
    nonisolated func peerConnection(_: RTCPeerConnection, didOpen _: RTCDataChannel) {}
}
