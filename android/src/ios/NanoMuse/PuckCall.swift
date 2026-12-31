//
//  PuckCall.swift
//  Puck
//
//  A call with Puck (docs/voice.md). For the system it is a call like any other: it stands on the
//  lock screen, a phone call can put it on hold, and AirPods mute it. The conversation is the
//  server's; what happens there comes over the hub (docs/hub.md, `call.`), the sound comes
//  directly (PuckCallSound). One call for the whole app, whichever page is open. That the app is
//  inactive for a moment, for Face ID for instance, changes nothing.
//

import AVFoundation
import CallKit
import Combine
import UIKit

@MainActor
final class PuckCall: NSObject, ObservableObject {
    static let shared = PuckCall()

    enum Phase: Equatable { case idle, opening, on, away, held }
    enum Doing: String { case nothing = "on", listening, thinking }
    /// Why a call ended by itself, or never began.
    enum Why: String {
        case denied, system, silent, unreachable
        case server_gone
        case lost, replaced, silence, listen, speak, service, busy, gone, server
        /// The server was there and did not take the call.
        case refused
        /// A voice message is being recorded.
        case recording
    }

    /// A question that was read to its end and takes a yes from here.
    struct Question: Equatable {
        let card: String, seen: String
        /// Its first line, as it was read out.
        var about = ""
    }

    @Published private(set) var phase = Phase.idle
    @Published private(set) var doing = Doing.nothing
    @Published private(set) var muted = false
    @Published private(set) var question: Question? { didSet { if question == nil { PuckPlace.shared.barLost(.yes, .no) } } }
    /// A step that takes more than a yes waits: its sheet comes up, and the bar leads there again.
    @Published private(set) var proof: Question? { didSet { if proof == nil { PuckPlace.shared.barLost(.proof) } } }
    /// A secret is typed; the call hears nothing meanwhile (PuckCallConfirm).
    @Published private(set) var typing = false { didSet { sound?.muted = silent } }
    private var typed: PuckTyping?
    /// The sheet of such a step is open and can be read: the call hears nothing of that either.
    @Published private(set) var reading = false { didSet { sound?.muted = silent } }
    private var silent: Bool { muted || typing || reading }
    /// The sheet of such a step is open.
    var confirming = false { didSet { tell(); read() } }
    private var told = PuckCallOutput()
    private var front: [AnyCancellable] = []
    /// Said once, and shown for a moment.
    @Published private(set) var said: String?
    /// Why the last call ended by itself or never began. It stays until it is put away or the next call.
    @Published private(set) var ending: String?
    /// How often there was one: the same reason twice is told twice.
    @Published private(set) var endings = 0
    private static let log = AppLogger(category: "PuckCall")
    /// The bar's, so that the page keeps clear of it.
    @Published var height: CGFloat = 0

    /// The server waits as long for a device that is away.
    private static let away: TimeInterval = 30
    /// The system hands the sound over within this time, or the call would be silent.
    private static let handover: TimeInterval = 5
    /// One `call.watch`; the server ends it after ten minutes.
    private static let watch: TimeInterval = 11 * 60

    // Both made with the first call: whoever never calls has nothing of the system's calls in the app.
    private lazy var controller = CXCallController()
    private lazy var provider: CXProvider = {
        let how = CXProviderConfiguration()
        how.maximumCallGroups = 1
        how.maximumCallsPerCallGroup = 1
        how.supportsVideo = false
        how.supportedHandleTypes = [.generic]
        how.includesCallsInRecents = false
        let provider = CXProvider(configuration: how)
        provider.setDelegate(self, queue: nil)
        return provider
    }()

    private var id: UUID?
    private var session = ""
    /// The server's name for it; empty while there is none on its side.
    private var call = ""
    private var server = ""
    private var sound: PuckCallSound?
    private var sounding = false
    /// The system was told that somebody is there.
    private var connected = false
    /// Back from hold and not connected yet. The server may have ended its side meanwhile.
    @Published private(set) var returning = false
    /// When the way of the sound was lost last.
    private var lostAt = Date.distantPast
    /// A question from before the hub was gone. The server says it again if it still waits.
    private var doubted: String?
    /// Goes up when a call begins, ends or is held: what was started before is not wanted any more.
    private var turn = 0
    private var route: NSObjectProtocol?
    private var reset: NSObjectProtocol?

    /// The account's server takes calls, and one can begin.
    static var possible: Bool { NanoMuseServerChat.shared.server?.actions.contains("call.begin") == true }

    #if DEBUG
    /// Tests stand in for the server, and for the system that lets a call begin.
    var probe: ((_ action: String, _ args: [String: Any]) async throws -> [String: Any])?

    func pretend() {
        // a name of its own, as from the server: what still follows the call before ends then
        (phase, call, sound) = (.on, UUID().uuidString, PuckCallSound(muted: false) {})
        watchFront()
    }

    var hears: Bool { sound?.muted == false }
    func watchAgain() { follow(call) }
    /// The system gave the sound, which a simulator does not.
    func pretendSound(_ on: Bool) { sounding = on }

    func fail(_ why: Why?) { finish(why) }
    #endif

    // MARK: From the person

    func start(session: String) {
        guard phase == .idle else { return }
        ending = nil
        guard NanoMuseVoiceRecorder.shared.phase == .idle else { return tellWhy(.recording) }
        turn += 1
        (phase, doing, muted, question, call) = (.opening, .nothing, false, nil, "")
        proof = nil
        (said, connected, returning) = (nil, false, false)
        self.session = session
        let mine = turn
        Task { @MainActor in
            guard await Self.microphoneAllowed() else { return over(.denied) }
            guard mine == turn else { return }
            NanoMuseVoicePlayer.shared.stop()
            VoiceOutputPlayer.shared.stopAll()
            VoiceOutputState.shared.activeController?.stopSpeech()
            GlobalAudioPlayer.shared.stop()
            AudioSessionCoordinator.shared.hold(true)
            let id = UUID()
            self.id = id
            _ = provider // made with the first call; the system refuses one of an app it does not know
            do {
                try await Self.begin(id, wanted: { mine == turn }) { try await controller.request($0) }
            } catch {
                Self.log.warning("the system refused a call: \((error as NSError).code)")
                if mine == turn { over(.system) }
            }
        }
    }

    /// Asks the system for a call. It knows the app's calls only a moment after `provider` was made;
    /// until then it says that there is no such app, or that the app may have no call.
    static func begin(_ id: UUID, wanted: () -> Bool, pause: TimeInterval = 0.25, request: (CXTransaction) async throws -> Void) async throws {
        let early = [CXErrorCodeRequestTransactionError.unknownCallProvider, .maximumCallGroupsReached].map(\.rawValue)
        for left in (0..<12).reversed() {
            do {
                return try await request(CXTransaction(action: CXStartCallAction(call: id, handle: CXHandle(type: .generic, value: "Puck"))))
            } catch let error as NSError {
                guard left > 0, error.domain == CXErrorDomainRequestTransaction, early.contains(error.code) else { throw error }
            }
            try await Task.sleep(nanoseconds: UInt64(pause * 1_000_000_000))
            guard wanted() else { return }
        }
    }

    func hangUp() {
        guard phase != .idle else { return }
        guard let id else { return finish(nil) }
        controller.request(CXTransaction(action: CXEndCallAction(call: id))) { error in
            guard error != nil else { return }
            Task { @MainActor in PuckCall.shared.over(nil) }
        }
    }

    /// By the system, so that its call screen, AirPods and this page say the same.
    func mute(_ on: Bool) {
        guard let id else { return }
        controller.request(CXTransaction(action: CXSetMutedCallAction(call: id, muted: on))) { _ in }
    }

    /// The yes to the question that was just read out. One that takes more waits in the chat.
    func yes() {
        guard let question else { return }
        self.question = nil
        let call = call
        Task { @MainActor in
            do {
                let answer = try await ask("call.yes", ["call": call, "card": question.card, "seen": question.seen])
                guard answer["ok"] as? Bool != true else { return }
                say(answer["message"] as? String ?? AppLocalized("Confirm it in the chat. The call goes on."))
            } catch {
                guard self.call == call else { return }
                // It may have arrived all the same. The server takes one yes for a card, so asking again does nothing twice.
                if self.question == nil { self.question = question }
                say(AppLocalized("Your answer did not reach the server. Try again."))
            }
        }
    }

    func no() {
        guard let question else { return }
        self.question = nil
        Task { @MainActor in _ = try? await ask("call.no", ["call": call, "card": question.card]) }
    }

    /// The two-finger double tap always hangs up during a call.
    func magicTap() -> Bool {
        guard phase != .idle else { return false }
        hangUp()
        return true
    }

    private static func microphoneAllowed() async -> Bool {
        if AVAudioSession.sharedInstance().recordPermission == .granted { return true }
        return await withCheckedContinuation { answer in
            AVAudioSession.sharedInstance().requestRecordPermission { answer.resume(returning: $0) }
        }
    }

    // MARK: The connection

    /// Offer, answer, sound. `call` is empty for the first one, and when the server's side ended
    /// while a phone call was on: then it begins again in the same chat.
    private func connect(_ mine: Int) async throws {
        let sound = PuckCallSound(muted: silent, patient: { [weak self] in self?.shaky == true }) { [weak self] in
            guard let self, self.turn == mine, self.phase == .on else { return }
            self.lost()
        }
        do {
            var args: [String: Any] = ["sdp": try await sound.offer()]
            let first = call.isEmpty
            if first {
                guard let there = NanoMuseServerChat.shared.server else { throw HubError(code: "disconnected", message: "no server") }
                server = there.id
                let chat = await NanoMuseSync.shared.conversation(for: session)
                args["chat"] = ["cid": chat.cid, "kind": chat.kind, "title": chat.title]
                args["language"] = NanoMuseLocale.tag
                args["private"] = NanoMuseReadAloud.headphones
            } else {
                args["call"] = call
            }
            let answer = try await ask(first ? "call.begin" : "call.again", args)
            if first {
                let made = answer["call"] as? String ?? ""
                guard mine == turn else {
                    // hung up while the server was still answering
                    _ = try? await ask("call.end", ["call": made])
                    throw CancellationError()
                }
                call = made
                follow(made)
            }
            guard mine == turn else { throw CancellationError() }
            try await sound.answer(answer["sdp"] as? String ?? "")
            guard mine == turn else { throw CancellationError() }
            sound.muted = silent
            self.sound = sound
            phase = .on
            if !connected, let id { provider.reportOutgoingCall(with: id, connectedAt: nil) }
            (connected, returning) = (true, false)
            tell(again: true)
            NanoMuseVoiceCues.shared.play(.send)
            expectSound(mine)
        } catch {
            sound.close()
            throw error
        }
    }

    private func open(_ mine: Int) async {
        do {
            try await connect(mine)
        } catch {
            if mine == turn { over(Self.reason(error, first: true)) }
        }
    }

    /// Also after a phone call: the system does not always give the sound back.
    private func expectSound(_ mine: Int) {
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: UInt64(Self.handover * 1_000_000_000))
            if mine == turn, phase == .on, !sounding { over(.silent) }
        }
    }

    /// The way of the sound is gone: for half a minute it tries again.
    private func lost() {
        NanoMuseVoiceCues.shared.play(.kept)
        // In a weak network the sound is enough after the first time.
        if !shaky { UIAccessibility.post(notification: .announcement, argument: AppLocalized("Connection lost, trying again…")) }
        lostAt = Date()
        comeBack()
    }

    /// It was lost a moment ago. A gap of a few seconds is waited out then, or the call would
    /// connect again and again where the network is weak.
    private var shaky: Bool { Date().timeIntervalSince(lostAt) < 60 }

    /// The system's sound service began anew (rare): nothing it was told holds any more.
    func soundBeganAnew() {
        guard phase == .on || phase == .away else { return }
        do {
            try PuckCallSound.prepare()
            try AVAudioSession.sharedInstance().setActive(true)
        } catch {
            return over(.silent)
        }
        PuckCallSound.activated(true, AVAudioSession.sharedInstance())
        if phase == .on { lost() }
    }

    private func comeBack() {
        // Where the network changed, the way to the server may be as dead as the sound's and not know it.
        NanoMuseHub.shared.wake()
        turn += 1
        let mine = turn
        sound?.close()
        sound = nil
        (phase, doing) = (.away, .nothing)
        Task { @MainActor in
            let until = Date().addingTimeInterval(Self.away)
            while mine == turn {
                do {
                    return try await connect(mine)
                } catch {
                    guard mine == turn else { return }
                    // Back from hold, how the server's side ended decides, and `follow` learns that.
                    let over = (error as? HubError)?.code == "over" && !returning
                    if over || Date() > until { return self.over(over ? .lost : Self.reason(error, first: false)) }
                }
                try? await Task.sleep(nanoseconds: 2_000_000_000)
            }
        }
    }

    /// What the server says of the call, for as long as it lasts there.
    private func follow(_ call: String) {
        Task { @MainActor in
            while self.call == call {
                do {
                    let end = try await ask("call.watch", ["call": call], timeout: Self.watch) { news in
                        if self.call == call { self.hear(news) }
                    }
                    guard self.call == call else { return }
                    if end["state"] as? String == "end" { return ended(end["reason"] as? String ?? "") }
                } catch {
                    guard self.call == call else { return }
                    // The server knows nothing of it any more: another call took its place, or it was restarted.
                    if (error as? HubError)?.code == "over" { return ended("") }
                    // It may be answered meanwhile. It stays until the server says how it stands.
                    doubted = question?.card
                    // the hub is gone for a moment; the sound does not need it
                    try? await Task.sleep(nanoseconds: 1_000_000_000)
                }
            }
        }
    }

    func hear(_ news: [String: Any]) {
        take(news)
        settleDoubt()
    }

    /// The server is heard again and first tells what still waits: a question that is not among it is over.
    private func settleDoubt() {
        guard let card = doubted else { return }
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 1_000_000_000)
            guard doubted == card else { return }
            doubted = nil
            if question?.card == card { question = nil }
        }
    }

    /// One thing that happened on the call.
    func take(_ news: [String: Any]) {
        let card = news["card"] as? String ?? ""
        switch news["state"] as? String {
        case "ready":
            if doubted == card { doubted = nil }
            question = Question(card: card, seen: news["seen"] as? String ?? "", about: news["about"] as? String ?? "")
        case "proof":
            guard !card.isEmpty else { return }
            // told again when the call is found again; only a spoken yes opens what was put off
            let new = proof?.card != card, yes = news["yes"] as? Bool == true
            proof = Question(card: card, seen: "", about: news["about"] as? String ?? "")
            if new || yes { PuckServerApprovals.shared.called(card, again: yes) }
        case "card_over":
            if question?.card == card { question = nil }
            if proof?.card == card { proof = nil }
        case let state?: doing = Doing(rawValue: state) ?? .nothing
        default: break
        }
    }

    /// Over on the server's side. When it only waited in vain during a phone call, the call begins
    /// anew after that; a call from another device is not taken away.
    static func beginsAnew(_ reason: String, onHold: Bool) -> Bool { onHold && reason == "lost" }

    private func ended(_ reason: String) {
        call = ""
        (question, proof) = (nil, nil)
        guard !Self.beginsAnew(reason, onHold: phase == .held || returning) else { return }
        over(reason == "hung_up" ? nil : Why(rawValue: reason) ?? .lost)
    }

    private func ask(_ action: String, _ args: [String: Any], timeout: TimeInterval = 20, onEvent: (@MainActor ([String: Any]) -> Void)? = nil) async throws -> [String: Any] {
        #if DEBUG
        if let probe { return try await probe(action, args) }
        #endif
        return try await NanoMuseHub.shared.call(to: server, action: action, args: args, timeout: timeout) { body in
            // The hub hands events over on the main actor, in order.
            MainActor.assumeIsolated { onEvent?(body) }
        }
    }

    static func reason(_ error: Error, first: Bool) -> Why {
        if let hub = error as? HubError {
            if !first { return Why(rawValue: hub.code) ?? .lost }
            let refused = ["not_ready", "usage", "denied", "not_allowed", "over", "unknown_action", "failed"].contains(hub.code)
            return refused ? .refused : Why(rawValue: hub.code) ?? .server_gone
        }
        return first ? .unreachable : .lost
    }

    // MARK: The end

    /// It ends from here or from the server, not by the system's button: the system is told.
    private func over(_ why: Why?) {
        guard phase != .idle else { return }
        if let id { provider.reportCall(with: id, endedAt: nil, reason: why == nil || why == .silence ? .remoteEnded : .failed) }
        finish(why)
    }

    private func finish(_ why: Why?) {
        guard phase != .idle else { return }
        turn += 1
        sound?.close()
        sound = nil
        let last = call
        (lostAt, doubted) = (.distantPast, nil)
        PuckPlace.shared.callEnds(stays: why != nil)
        (call, id, phase, question, sounding) = ("", nil, .idle, nil, false)
        PuckServerApprovals.shared.callIsOver()
        typed?.stop()
        (typed, typing, reading, proof, front, told) = (nil, false, false, nil, [], PuckCallOutput())
        if !last.isEmpty { Task { @MainActor in _ = try? await ask("call.end", ["call": last]) } }
        if let route { NotificationCenter.default.removeObserver(route) }
        if let reset { NotificationCenter.default.removeObserver(reset) }
        (route, reset) = (nil, nil)
        AudioSessionCoordinator.shared.hold(false)
        NanoMuseVoiceCues.shared.play(.discard)
        said = nil
        if let why { tellWhy(why) }
    }

    /// The bar tells it (PuckCallBar): an announcement at this moment is lost in the
    /// change of the sound, and on a locked phone nobody hears one.
    private func tellWhy(_ why: Why) {
        Self.log.notice("a call ended by itself: \(why.rawValue)")
        ending = Self.words(why)
        endings += 1
    }

    func putAway() {
        if ending != nil { PuckPlace.shared.barGoes() }
        ending = nil
    }

    /// Whether a call is on, so that nothing else may play. Whoever asked for it is told.
    func keepsQuiet() -> Bool {
        guard phase != .idle else { return false }
        say(AppLocalized("During a call nothing else is played."))
        return true
    }

    private func say(_ words: String) {
        UIAccessibility.post(notification: .announcement, argument: words)
        said = words
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 10_000_000_000)
            if said == words { said = nil }
        }
    }

    static func words(_ why: Why) -> String {
        switch why {
        case .denied: return AppLocalized("The microphone is not allowed. Allow it for Puck in the Settings app and try again.")
        case .system: return AppLocalized("The iPhone did not let the call begin. Is another call on?")
        case .silent: return AppLocalized("The iPhone gave the call no sound, so it ended. Call again.")
        case .unreachable: return AppLocalized("The sound did not reach your server. Away from home the VPN has to be on, and at home Puck needs the local network, in the iPhone's settings under Puck.")
        case .refused: return AppLocalized("Your server did not take the call. Wait a moment and call again.")
        case .recording: return AppLocalized("A voice message is being recorded. Send or discard it, then call.")
        case .server_gone: return AppLocalized("Puck Server cannot be reached right now.")
        case .lost, .gone, .server: return AppLocalized("The connection to the call was lost. What Puck was doing goes on, and the answer is in the chat.")
        case .replaced: return AppLocalized("The call ended here because another one began.")
        case .silence: return AppLocalized("The call ended because nobody spoke for a while.")
        case .listen: return AppLocalized("Speech is not recognised right now. Check it under Models.")
        case .speak: return AppLocalized("Puck's voice does not work right now. Check it under Models.")
        case .service, .busy: return AppLocalized("The voice service of your server does not answer.")
        }
    }

    /// Headphones, the app in front, the sheet: said when something changed, and after the line was gone.
    private func tell(again: Bool = false) {
        let now = PuckCallOutput(private: NanoMuseReadAloud.headphones, away: away, confirming: confirming)
        guard !call.isEmpty, again || now != told else { return }
        told = now
        let call = call
        Task { @MainActor in _ = try? await ask("call.output", now.args.merging(["call": call]) { $1 }) }
    }

    /// Not when Face ID asks: the app is only inactive then.
    private var away: Bool { UIApplication.shared.applicationState == .background || SessionLockStore.shared.appIsLocked }

    private func watchFront() {
        typed = PuckTyping { [weak self] in self?.typing = $0 }
        let center = NotificationCenter.default
        front = [
            center.publisher(for: UIApplication.didEnterBackgroundNotification).map { _ in }.eraseToAnyPublisher(),
            center.publisher(for: UIApplication.didBecomeActiveNotification).map { _ in }.eraseToAnyPublisher(),
            SessionLockStore.shared.$appIsLocked.dropFirst().removeDuplicates().map { _ in }.eraseToAnyPublisher(),
        ].map { news in
            // the value is set after it was announced
            news.receive(on: DispatchQueue.main).sink { MainActor.assumeIsolated { [weak self] in self?.cameOrWent() } }
        }
    }

    /// With the phone locked nothing is read, and Puck can be talked to again.
    private func read() {
        if confirming, !away, phase != .idle { return reading = true }
        guard reading else { return }
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: PuckTyping.tail)
            if !confirming || away { reading = false }
        }
    }

    private func cameOrWent() {
        tell()
        read()
        if !away, !confirming, let proof { PuckServerApprovals.shared.called(proof.card, again: false) }
    }

    private func watchRoute() {
        route = NotificationCenter.default.addObserver(forName: AVAudioSession.routeChangeNotification, object: nil, queue: .main) { _ in
            Task { @MainActor in
                PuckCall.shared.tell()
            }
        }
        reset = NotificationCenter.default.addObserver(forName: AVAudioSession.mediaServicesWereResetNotification, object: nil, queue: .main) { _ in
            Task { @MainActor in PuckCall.shared.soundBeganAnew() }
        }
    }
}

// The provider was given no queue, so all of this comes on the main one.
extension PuckCall: CXProviderDelegate {
    nonisolated func providerDidReset(_: CXProvider) {
        MainActor.assumeIsolated { finish(.lost) }
    }

    nonisolated func provider(_: CXProvider, perform action: CXStartCallAction) {
        MainActor.assumeIsolated {
            guard action.callUUID == id else { return action.fail() }
            guard (try? PuckCallSound.prepare()) != nil else {
                action.fail()
                return over(.system)
            }
            action.fulfill()
            let what = CXCallUpdate()
            what.localizedCallerName = "Puck"
            what.hasVideo = false
            what.supportsHolding = true
            what.supportsGrouping = false
            what.supportsUngrouping = false
            what.supportsDTMF = false
            provider.reportCall(with: action.callUUID, updated: what)
            provider.reportOutgoingCall(with: action.callUUID, startedConnectingAt: nil)
            watchRoute()
            watchFront()
            let mine = turn
            Task { @MainActor in await open(mine) }
        }
    }

    /// The system waited too long for the answer to a step. Without the first one there is no call.
    nonisolated func provider(_: CXProvider, timedOutPerforming action: CXAction) {
        MainActor.assumeIsolated {
            if let begin = action as? CXStartCallAction, begin.callUUID == id { over(.system) }
        }
    }

    nonisolated func provider(_: CXProvider, perform action: CXEndCallAction) {
        MainActor.assumeIsolated {
            if action.callUUID == id { finish(nil) }
            action.fulfill()
        }
    }

    nonisolated func provider(_: CXProvider, perform action: CXSetMutedCallAction) {
        MainActor.assumeIsolated {
            muted = action.isMuted
            sound?.muted = silent
            action.fulfill()
        }
    }

    /// A phone call was taken, or is over.
    nonisolated func provider(_: CXProvider, perform action: CXSetHeldCallAction) {
        MainActor.assumeIsolated {
            if action.isOnHold {
                turn += 1
                sound?.close()
                sound = nil
                (phase, doing) = (.held, .nothing)
            } else if phase == .held {
                returning = true
                comeBack()
            }
            action.fulfill()
        }
    }

    nonisolated func provider(_: CXProvider, didActivate session: AVAudioSession) {
        MainActor.assumeIsolated {
            sounding = true
            PuckCallSound.activated(true, session)
        }
    }

    nonisolated func provider(_: CXProvider, didDeactivate session: AVAudioSession) {
        MainActor.assumeIsolated {
            sounding = false
            PuckCallSound.activated(false, session)
        }
    }
}
