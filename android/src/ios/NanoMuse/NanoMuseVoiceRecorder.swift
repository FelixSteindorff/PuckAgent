//
//  NanoMuseVoiceRecorder.swift
//  nanoMuse
//
//  One recording at a time for the whole app. Holding, locking, letting go and discarding are the
//  button's (NanoMuseVoiceButton); what becomes of the recording is decided here: it is sent, it
//  is gone because the person said so, or it is kept. An interruption is not letting go: nothing
//  is sent then and nothing is lost, also when the app is closed in between. The web app decides
//  the same way (web/src/voice/recorder.ts).
//

import Foundation
import UIKit

@MainActor
final class NanoMuseVoiceRecorder: ObservableObject {
    static let shared = NanoMuseVoiceRecorder()

    /// The sync takes files up to 16 MB, and a minute has 1.9.
    nonisolated static let mostSeconds: Double = 8 * 60
    /// Shorter is a slip of the finger.
    nonisolated static let leastSeconds: Double = 1

    enum Phase { case idle, starting, recording }
    enum Mode { case hold, locked }
    enum Why: String, Codable { case interrupted, limit, unsent }

    enum News: Equatable {
        case sent, discarded, short, ready, interrupted, limit
        case unsent(String)
        /// The microphone: not allowed, not there, or it did not open.
        case denied, missing, failed
    }

    /// A recording that was not sent, or is on its way.
    struct Kept: Codable, Identifiable, Equatable {
        var id = UUID().uuidString.lowercased()
        /// The chat it was spoken in; empty when that chat was never begun.
        var chat: String
        var account: String
        var seconds: Double = 0
        var why = Why.interrupted
        var at = Date()
        /// On its way into the chat.
        var sending = false
        /// Why it did not get there.
        var detail = ""

        enum CodingKeys: String, CodingKey { case id, chat, account, seconds, why, at }
    }

    /// One recording under way.
    struct Take {
        let seconds: @MainActor () -> Double
        /// The microphone is closed and the file is whole. Answers its length.
        let finish: @MainActor () -> Double
        /// The microphone is closed; the file does not matter any more.
        let drop: @MainActor () -> Void
    }

    struct Hooks {
        /// Opens the microphone into a file. The closure: it was taken away.
        var open: @MainActor (URL, @escaping @MainActor () -> Void) async throws -> Take
        var cue: @MainActor (NanoMuseVoiceCue) -> Void
        /// Puts it into its chat as the person's message.
        var deliver: @MainActor (Kept, URL) async throws -> Void
        /// A word to the person; never said while the microphone is open.
        var tell: @MainActor (News) -> Void
        var account: @MainActor () -> String
    }

    @Published private(set) var phase = Phase.idle { didSet { UIApplication.shared.isIdleTimerDisabled = phase != .idle } }
    @Published private(set) var mode = Mode.hold
    @Published private(set) var chat = ""
    @Published private(set) var kept: [Kept] = []
    /// The last news, for the eye; gone after a while.
    @Published private(set) var said: News?

    var seconds: Double { take?.seconds() ?? 0 }

    private let hooks: Hooks
    private let folder: URL
    private var take: Take?
    private var current: Kept?
    /// Goes up with every recording, and when one that is still opening is not wanted any more.
    private var turn = 0
    private var clock: Task<Void, Never>?
    private var line: Task<Void, Never>?
    private var later: [News] = []
    private var saidUntil: Task<Void, Never>?

    init(folder: URL = NanoMuseVoiceRecorder.place, hooks: Hooks? = nil) {
        (self.folder, self.hooks) = (folder, hooks ?? .phone)
        load()
        NotificationCenter.default.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.interrupt() }
        }
    }

    // MARK: A recording

    func start(_ chat: String, _ mode: Mode) async {
        // The microphone is the call's while one is on.
        guard phase == .idle, PuckCall.shared.phase == .idle else { return }
        turn += 1
        let mine = turn
        (phase, self.mode, self.chat, said) = (.starting, mode, chat, nil)
        let item = Kept(chat: chat, account: hooks.account())
        let opened: Take
        do {
            // Its note is on disk before the first word: what is cut off is found again.
            save(item)
            opened = try await hooks.open(file(item)) { [weak self] in
                guard let self, self.turn == mine else { return }
                self.interrupt()
            }
        } catch {
            remove(item)
            guard mine == turn else { return }
            phase = .idle
            tell((error as? NanoMuseMicrophoneError)?.news ?? .failed)
            return
        }
        guard mine == turn else {
            // Let go while the phone was still asking for the microphone.
            opened.drop()
            remove(item)
            if phase == .idle { tell(.ready) }
            return
        }
        (take, current, phase) = (opened, item, .recording)
        clock = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 250_000_000)
                guard !Task.isCancelled, let self else { return }
                if self.seconds >= Self.mostSeconds { self.interrupt(.limit) }
            }
        }
    }

    /// From here on it runs without a finger.
    func lock() {
        guard phase != .idle, mode == .hold else { return }
        mode = .locked
        hooks.cue(.lock)
    }

    /// The microphone is closed. What was recording, or nothing.
    private func end() -> (take: Take, item: Kept)? {
        let was = take.flatMap { take in current.map { (take, $0) } }
        (take, current) = (nil, nil)
        turn += 1
        clock?.cancel()
        phase = .idle
        return was
    }

    /// The finger lets go, or the button is pressed once more.
    func send() {
        if phase == .starting {
            // The phone was still asking for the microphone; a locked one goes on opening.
            if mode == .hold { _ = end() }
            return
        }
        guard phase == .recording else { return }
        guard seconds >= Self.leastSeconds else {
            if mode == .locked { return } // a double tap: the first one began it
            if let (take, item) = end() {
                take.drop()
                remove(item)
            }
            hooks.cue(.short)
            tell(.short)
            return
        }
        guard case (let take, var item)? = end() else { return }
        item.seconds = take.finish()
        (item.why, item.sending) = (.unsent, true)
        hooks.cue(.send)
        keep(item)
        deliver(item.id)
    }

    func discard() {
        guard phase != .idle else { return }
        if let (take, item) = end() {
            take.drop()
            remove(item)
        }
        hooks.cue(.discard)
        tell(.discarded)
    }

    /// A call, the app left, a touch the system took away: it stops and waits for the person.
    func interrupt(_ why: Why = .interrupted) {
        guard phase != .idle, case (let take, var item)? = end() else { return }
        guard take.seconds() >= Self.leastSeconds else {
            take.drop()
            remove(item)
            return
        }
        item.seconds = take.finish()
        item.why = why
        keep(item)
        hooks.cue(.kept)
        tell(why == .limit ? .limit : .interrupted)
    }

    // MARK: What waits

    /// What this chat shows above its field. A recording whose chat was never begun is shown in
    /// every chat, or nobody would find it.
    func waiting(in chat: String) -> [Kept] {
        let account = hooks.account()
        return kept.filter { ($0.chat == chat || $0.chat.isEmpty) && $0.account == account }
    }

    func sendKept(_ id: String, in chat: String) {
        guard let at = kept.firstIndex(where: { $0.id == id && !$0.sending }) else { return }
        (kept[at].chat, kept[at].sending, kept[at].detail) = (chat, true, "")
        save(kept[at])
        hooks.cue(.send)
        deliver(id)
    }

    func dropKept(_ id: String) {
        guard let item = kept.first(where: { $0.id == id }), !item.sending else { return }
        kept.removeAll { $0.id == id }
        remove(item)
        hooks.cue(.discard)
        tell(.discarded)
    }

    /// A chat got its real name.
    func rebind(from draft: String, to chat: String) {
        if self.chat == draft { self.chat = chat }
        if current?.chat == draft { current?.chat = chat }
        for at in kept.indices where kept[at].chat == draft {
            kept[at].chat = chat
            save(kept[at])
        }
    }

    private func keep(_ item: Kept) {
        kept.append(item)
        save(item)
    }

    /// One after the other: two messages keep their order.
    private func deliver(_ id: String) {
        let before = line
        line = Task { [weak self] in
            await before?.value
            guard let self, let item = self.kept.first(where: { $0.id == id }) else { return }
            do {
                try await self.hooks.deliver(item, self.file(item))
                self.kept.removeAll { $0.id == id }
                self.remove(item)
                self.tell(.sent)
            } catch {
                let detail = error.localizedDescription
                if let at = self.kept.firstIndex(where: { $0.id == id }) {
                    (self.kept[at].sending, self.kept[at].detail) = (false, detail)
                }
                self.hooks.cue(.kept)
                self.tell(.unsent(detail))
            }
        }
    }

    /// For the tests: everything that was on its way has arrived or failed.
    func settled() async { await line?.value }

    // MARK: Said

    /// What there is to say waits until the microphone is closed.
    private func tell(_ news: News) {
        later.append(news)
        guard phase == .idle else { return }
        for one in later { hooks.tell(one) }
        // What waits above the field says itself what became of it.
        said = later.last { ![.sent, .discarded, .interrupted, .limit].contains($0) }
        later = []
        saidUntil?.cancel()
        saidUntil = Task { [weak self] in
            try? await Task.sleep(nanoseconds: 8_000_000_000)
            if !Task.isCancelled { self?.said = nil }
        }
    }

    // MARK: On disk

    nonisolated static var place: URL {
        var folder = ((try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory).appendingPathComponent("puck-voice", isDirectory: true)
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        var out = URLResourceValues()
        out.isExcludedFromBackup = true
        try? folder.setResourceValues(out)
        return folder
    }

    func file(_ item: Kept) -> URL { folder.appendingPathComponent(item.id + ".wav") }
    private func note(_ item: Kept) -> URL { folder.appendingPathComponent(item.id + ".json") }

    private func save(_ item: Kept) {
        try? JSONEncoder().encode(item).write(to: note(item), options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }

    private func remove(_ item: Kept) {
        try? FileManager.default.removeItem(at: file(item))
        try? FileManager.default.removeItem(at: note(item))
    }

    /// What an earlier run of the app left: also a recording it was closed in the middle of.
    private func load() {
        let notes = (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? []
        for url in notes where url.pathExtension == "json" {
            guard let data = try? Data(contentsOf: url), var item = try? JSONDecoder().decode(Kept.self, from: data) else { continue }
            item.seconds = NanoMuseVoiceWav.repair(file(item))
            guard item.seconds >= Self.leastSeconds else {
                remove(item)
                continue
            }
            // A chat that was only a draft is not found again under that name.
            if item.chat.hasPrefix(NanoMuseMainChat.draftPrefix) || item.chat == "draft" { item.chat = "" }
            kept.append(item)
        }
        kept.sort { $0.at < $1.at }
    }
}

extension NanoMuseVoiceRecorder.Hooks {
    @MainActor
    static var phone: Self {
        Self(
            open: { file, lost in
                NanoMuseVoicePlayer.shared.stop()
                return try await NanoMuseMicrophone.open(file, onLost: lost)
            },
            cue: { NanoMuseVoiceCues.shared.play($0) },
            deliver: { item, file in try await NanoMuseServerChat.shared.speak(file, seconds: item.seconds, chat: item.chat) },
            tell: { news in
                guard UIAccessibility.isVoiceOverRunning else { return }
                // After the sound, and after what VoiceOver says of the touch.
                Task { @MainActor in
                    try? await Task.sleep(nanoseconds: 700_000_000)
                    guard NanoMuseVoiceRecorder.shared.phase == .idle else { return }
                    UIAccessibility.post(notification: .announcement,
                                         argument: NSAttributedString(string: news.words, attributes: [.accessibilitySpeechQueueAnnouncement: true]))
                }
            },
            account: { NanoMuseAccountData.shared.current }
        )
    }
}

extension NanoMuseVoiceRecorder.News {
    var words: String {
        switch self {
        case .sent: return AppLocalized("Voice message sent.")
        case .discarded: return AppLocalized("Recording discarded.")
        case .short: return AppLocalized("Too short, nothing was sent. Hold the button while you speak, or press it once and press it again to send.")
        case .ready: return AppLocalized("Nothing was recorded. The microphone is ready now.")
        case .interrupted: return AppLocalized("The recording was interrupted. Nothing was sent; it waits above the message field.")
        case .limit: return AppLocalized("Eight minutes are the most. The recording waits above the message field.")
        case .unsent(let why): return String(format: AppLocalized("The voice message was not sent and waits above the message field: %@"), why)
        case .denied: return AppLocalized("The microphone is not allowed. Allow it for Puck in the Settings app and try again.")
        case .missing: return AppLocalized("No microphone was found.")
        case .failed: return AppLocalized("The microphone could not be opened.")
        }
    }
}
