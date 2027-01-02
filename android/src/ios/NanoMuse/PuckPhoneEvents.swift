//
//  PuckPhoneEvents.swift
//  Puck
//
//  What this iPhone tells the account's server by itself, also while the app is closed: for now what
//  a shortcut says with *Tell Puck* (docs/hub.md, "Events of the iPhone"). Each event is sealed for
//  the server, so the relay passes on what it cannot read. What does not arrive waits here for up
//  to a week, with the time it happened, and goes with the next chance: the next event, the app
//  opening, a message from the server.
//
//  The same way it fetches what the server wants to know of this iPhone, and answers ("Questions to
//  the iPhone" there): told to have a look by the hub, or by a silent push while it is closed.
//

import AppIntents
import SwiftUI
import UIKit

struct PuckPhoneEvent: Codable, Equatable {
    static let shortcuts = "phone.shortcuts"
    /// What the server takes of one text, and what fits through the relay with the seal around it.
    static let signs = 6000
    static let bytes = 20_000

    let id: String
    let source: String
    let at: Double
    let text: String
    /// Of a place (PuckPlaces): arrive, leave or move.
    var kind: String?
    var place: String?
    var lat: Double?
    var lon: Double?
    var motion: String?
    /// Of a night or a workout (PuckHealth).
    var name: String?
    var numbers: [String: Double]?

    init(kind: String, source: String = PuckPlaces.source, place: String? = nil, lat: Double? = nil, lon: Double? = nil, at: Date = Date()) {
        (id, self.source, self.at, text) = (UUID().uuidString, source, at.timeIntervalSince1970, "")
        (self.kind, self.place, self.lat, self.lon) = (kind, place, lat, lon)
    }

    init(source: String, text: String, at: Date = Date()) {
        (id, self.source, self.at) = (UUID().uuidString, source, at.timeIntervalSince1970)
        var clipped = String(text.prefix(Self.signs))
        while Self.size(clipped) > Self.bytes { clipped.removeLast(200) }
        self.text = clipped
    }

    var body: [String: Any] {
        let more: [String: Any?] = ["kind": kind, "place": place, "lat": lat, "lon": lon, "motion": motion, "name": name]
        return (["id": id, "source": source, "at": at, "text": text] as [String: Any]).merging(more.compactMapValues { $0 }) { $1 }.merging(numbers ?? [:]) { $1 }
    }
    var size: Int { Self.size(text) + 350 }

    private static func size(_ text: String) -> Int { (try? JSONEncoder().encode(text))?.count ?? 0 }
}

/// What keeps an event from the server, in words that a shortcut's error shows too.
enum PuckPhoneProblem: Error, Equatable, CustomLocalizedStringResourceConvertible {
    case empty, off, signedOut, locked, oldServer, otherServer
    /// The server was not reached; the event waits, and nobody has to do anything.
    case away

    var words: String {
        switch self {
        case .empty: return AppLocalized("There is no text to tell Puck.")
        case .off: return AppLocalized("Shortcuts are switched off under Sources in Puck's settings. Nothing was told.")
        case .signedOut: return AppLocalized("Sign in to your server in Puck first.")
        case .locked: return AppLocalized("Unlock the iPhone once after it was restarted. Nothing was told.")
        case .oldServer: return AppLocalized("Your server does not take this yet. Update it; what was told waits here for up to 7 days.")
        case .otherServer: return AppLocalized("Your server has another key than before. What was told waits until you have looked under Sources in Puck's settings.")
        case .away: return AppLocalized("The server could not be reached. What was told waits here for up to 7 days.")
        }
    }

    var localizedStringResource: LocalizedStringResource { "\(words)" }
}

@MainActor
final class PuckPhoneEvents: ObservableObject {
    static let shared = PuckPhoneEvents()

    /// What is kept on the phone for the account that is signed in.
    struct Kept: Codable, Equatable {
        /// The server's key as it was the first time.
        var key: String?
        var waiting: [PuckPhoneEvent] = []
        /// The levels of the phone's sources, as the server last said them.
        var reach: [String: String] = [:]
    }

    /// Carries out one command of this phone (NanoMuseDeviceTools).
    typealias Run = @MainActor ([String: Any]) async throws -> [String: Any]
    typealias Send = @MainActor ([String: Any]) async throws -> [String: Any]

    nonisolated static let file = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("puck-phone-events.json")
    nonisolated static let label = "puck-phone-1"
    private static let week: TimeInterval = 7 * 86_400

    @Published private(set) var kept = Kept()
    @Published private(set) var problem: PuckPhoneProblem?

    private let url: URL
    private let send: Send
    private let owner: @MainActor () -> String
    private let run: Run
    private var running: Task<PuckPhoneProblem?, Never>?

    init(url: URL = PuckPhoneEvents.file, owner: @escaping @MainActor () -> String = { NanoMuseAccountData.shared.current },
         send: @escaping Send = { try await NanoMuseCloud.changePlan($0, timeout: 10) },
         run: @escaping Run = { try await NanoMuseDeviceTools.run($0) }) {
        (self.url, self.owner, self.send, self.run) = (url, owner, send, run)
        kept = read()
    }

    // MARK: On the phone

    /// Readable after the first unlock, so that an automation works with the phone locked; not in a backup.
    private func read() -> Kept {
        guard let data = try? Data(contentsOf: url), var found = try? JSONDecoder().decode(Kept.self, from: data) else { return Kept() }
        let oldest = Date().timeIntervalSince1970 - Self.week
        found.waiting.removeAll { $0.at < oldest }
        return found
    }

    private func save(_ now: Kept) throws {
        kept = now
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try JSONEncoder().encode(now).write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        var (place, values) = (url, URLResourceValues())
        values.isExcludedFromBackup = true
        try? place.setResourceValues(values)
    }

    // MARK: Telling

    /// Ends once the server has it, or once it waits here safely. Throws what the person has to know.
    func tell(_ text: String) async throws {
        let text = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { throw PuckPhoneProblem.empty }
        let event = PuckPhoneEvent(source: PuckPhoneEvent.shortcuts, text: text)
        var now = read()
        now.waiting.append(event)
        do { try save(now) } catch { throw PuckPhoneProblem.locked }
        switch await flush() {
        case .away: return
        case let problem?: throw problem
        case nil: if reach(event.source) == .off { throw PuckPhoneProblem.off }
        }
    }

    /// The same for what comes by itself: nobody is there to be told of a problem.
    func add(_ event: PuckPhoneEvent) async {
        var now = read()
        now.waiting.append(event)
        try? save(now)
        await flush()
    }

    /// Without a word of the server a source is as it is at the start.
    func reach(_ source: String) -> PuckReach { kept.reach[source].flatMap(PuckReach.init(rawValue:)) ?? .automatic }

    /// What the page *Sources* or an answer said.
    func levels(_ said: [String: String]) {
        guard !said.isEmpty, said != kept.reach else { return }
        var now = read()
        now.reach = said
        try? save(now)
        if self === Self.shared { PuckPlaces.shared.start(); PuckHealth.shared.start() }
    }

    /// Sends what waits. Nil when nothing waits any more.
    @discardableResult
    func flush() async -> PuckPhoneProblem? {
        while let running { _ = await running.value }
        let task = Task {
            defer { running = nil } // before it is over: who waits for it must not find it again
            problem = await sendAll()
            return problem
        }
        running = task
        return await task.value
    }

    /// Asks for the levels too, when nothing waits.
    private func sendAll() async -> PuckPhoneProblem? {
        let account = owner()
        kept = read()
        repeat {
            var (batch, size) = ([PuckPhoneEvent](), 0)
            for event in kept.waiting.prefix(50) {
                size += event.size
                guard batch.isEmpty || size <= PuckPhoneEvent.bytes else { break }
                batch.append(event)
            }
            do {
                let key = try await serverKey(account)
                let answer = try await ask(["call": "events", "device": UIDevice.current.name, "events": batch.map(\.body)], key)
                guard owner() == account else { return nil }
                let refused = answer["refused"] as? [String: String] ?? [:]
                let done = Set(answer["taken"] as? [String] ?? []).union(refused.keys)
                guard batch.isEmpty || batch.contains(where: { done.contains($0.id) }) else { return .away }
                var now = read()
                now.waiting.removeAll { done.contains($0.id) }
                try save(now)
                levels(answer["reach"] as? [String: String] ?? [:])
            } catch let problem as PuckPhoneProblem {
                return problem
            } catch {
                return (error as? NanoMuseCloudError)?.status == 401 ? .signedOut : .away
            }
        } while !kept.waiting.isEmpty
        return nil
    }

    // MARK: The server's key

    private func fetchKey() async throws -> String {
        do {
            guard let key = try await send(["op": "phone_key"])["key"] as? String else { throw PuckPhoneProblem.oldServer }
            return key
        } catch let error as NanoMuseCloudError where error.status == 400 || error.status == 404 {
            throw PuckPhoneProblem.oldServer
        }
    }

    /// Remembered the first time. Another one later is never taken silently: whoever stands between could have put it there.
    private func serverKey(_ account: String) async throws -> String {
        if let key = kept.key { return key }
        let key = try await fetchKey()
        guard owner() == account else { throw PuckPhoneProblem.away }
        var now = read()
        now.key = key
        try save(now)
        return key
    }

    private func ask(_ body: [String: Any], _ key: String) async throws -> [String: Any] {
        guard let bytes = PuckTresorSeal.unb64(key) else { throw PuckPhoneProblem.otherServer }
        let sealed = try PuckTresorSeal.seal(JSONSerialization.data(withJSONObject: body), for: bytes, label: Self.label)
        do {
            let answer = try await send(sealed.message.filter { $0.key != "pair" }.merging(["op": "phone_sealed"]) { $1 })
            guard let inner = answer["sealed"] as? [String: Any], let plain = try? sealed.open(inner),
                  let out = try? JSONSerialization.jsonObject(with: plain) as? [String: Any] else { throw PuckPhoneProblem.otherServer }
            return out
        } catch let error as NanoMuseCloudError where error.status == 400 {
            throw try await fetchKey() == key ? PuckPhoneProblem.away : PuckPhoneProblem.otherServer
        }
    }

    /// The person knows why the server has another key: what waits goes to this one.
    func useThisServer() async {
        var now = read()
        now.key = nil
        try? save(now)
        await flush()
    }

    // MARK: What the server asks

    nonisolated static let nobodyThere = "Puck is closed on the iPhone, so nobody can allow this there now. The user has to open Puck and allow it first."

    /// Fetches the open questions and answers each. Nothing is left over for later when this fails: the
    /// server waits half a minute and then says that no answer came.
    func look() async {
        let account = owner()
        do {
            let key = try await serverKey(account)
            let open = try await ask(["call": "questions", "device_id": NanoMuseInstallation.deviceId], key)["questions"] as? [[String: Any]] ?? []
            for question in open {
                guard owner() == account, let id = question["id"] as? String else { return }
                var answer: [String: Any]
                do { answer = try await run(question) } catch {
                    answer = ["ok": false, "error": (error as? HubError)?.message ?? error.localizedDescription]
                }
                let output = answer["output"] as? String ?? ""
                if Data(output.utf8).count > PuckPhoneEvent.bytes {
                    answer = ["ok": false, "error": "that is too much for one answer; ask for fewer days or a smaller --limit"]
                }
                guard owner() == account else { return }
                _ = try await ask(["call": "answers", "answers": [answer.filter { $0.key != "files" }.merging(["id": id, "device": UIDevice.current.name]) { $1 }]], key)
            }
        } catch {
            return
        }
    }

    /// How many silent pushes are being worked on. While one is and nobody looks at Puck, nothing may ask
    /// for a permission; as soon as somebody opens it, it may.
    private(set) static var woken = 0
    static var closed: Bool { nm_app_is_closed }
    static func woken(by more: Int, behind: Bool? = nil) {
        woken += more
        nm_app_is_closed = woken > 0 && (behind ?? (UIApplication.shared.applicationState == .background))
    }

    /// Told once: what changes about the app while it runs.
    private static let watchers: [NSObjectProtocol] = [
        NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { woken(by: 0, behind: false) }
        },
        NotificationCenter.default.addObserver(forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { woken(by: 0, behind: true) }
        },
        // Low Power Mode too
        NotificationCenter.default.addObserver(forName: UIApplication.backgroundRefreshStatusDidChangeNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { PuckPlaces.shared.start(); PuckHealth.shared.start() }
        },
    ]

    /// Told by a silent push. iOS gives half a minute, and is told in time that it is over.
    static func woken(_ done: @escaping @MainActor () -> Void) {
        _ = watchers
        woken(by: 1)
        var over = false
        func end() {
            guard !over else { return }
            over = true
            woken(by: -1)
            done()
        }
        Task { @MainActor in
            await inBackground {
                await shared.look()
                _ = await shared.flush()
            }
            end()
        }
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 26_000_000_000)
            end()
        }
    }

    // MARK: From iOS

    /// Whenever the app runs for any reason; nothing happens when nothing waits and nothing comes by itself.
    static func wake() async {
        _ = watchers
        PuckPlaces.shared.start()
        PuckHealth.shared.start()
        guard NanoMuseCloud.apiKey != nil, !shared.read().waiting.isEmpty || PuckPlaces.shared.kept.background || PuckHealth.shared.kept.background else { return }
        await PuckHealth.shared.look()
        await inBackground { _ = await shared.flush() }
    }

    /// iOS lets it finish when the app is closed meanwhile.
    static func inBackground<T>(_ work: () async throws -> T) async rethrows -> T {
        let app = UIApplication.shared
        var time = UIBackgroundTaskIdentifier.invalid
        time = app.beginBackgroundTask(withName: "puck.phone.events") {
            app.endBackgroundTask(time)
            time = .invalid
        }
        defer { if time != .invalid { app.endBackgroundTask(time) } }
        return try await work()
    }
}

// MARK: - Shortcuts

/// *Tell Puck*: says something to the server without opening the app, and says nothing itself. What
/// Puck makes of it is a matter of its routines; *Send to Puck* starts a chat instead.
@available(iOS 17.0, *)
struct TellPuckIntent: AppIntent {
    static var title: LocalizedStringResource = "Tell Puck"
    static var description = IntentDescription(
        "Tells your server something without opening Puck, for example from an automation. A routine can wait for it. Without a connection it is sent later."
    )
    static var openAppWhenRun = false

    @Parameter(title: "Text", description: "What happened, in your words.", inputConnectionBehavior: .connectToPreviousIntentResult)
    var text: String

    static var parameterSummary: some ParameterSummary { Summary("Tell Puck \(\.$text)") }

    @MainActor
    func perform() async throws -> some IntentResult {
        guard NanoMuseCloud.apiKey != nil else {
            throw UIApplication.shared.isProtectedDataAvailable ? PuckPhoneProblem.signedOut : .locked
        }
        try await PuckPhoneEvents.inBackground { try await PuckPhoneEvents.shared.tell(text) }
        return .result()
    }
}

// MARK: - On the page Sources

/// What waits on this phone, and what stands in its way.
struct PuckPhoneEventsRows: View {
    @ObservedObject private var events = PuckPhoneEvents.shared

    var body: some View {
        Group {
            if !events.kept.waiting.isEmpty {
                Text(events.kept.waiting.count == 1 ? AppLocalized("1 message of this iPhone waits for the server.")
                     : String(format: AppLocalized("%lld messages of this iPhone wait for the server."), events.kept.waiting.count))
                if let problem = events.problem { Text(problem.words) }
                if events.problem == .otherServer {
                    Text(AppLocalized("That is so after the server was set up anew. If you know nothing of that, do not go on."))
                    Button(AppLocalized("Use this server")) { act { await events.useThisServer() } }
                } else {
                    Button(AppLocalized("Send now")) { act { await events.flush() } }
                }
            }
        }
    }

    /// The button may be gone afterwards, so what came of it is said.
    private func act(_ work: @escaping @MainActor () async -> Void) {
        Task { @MainActor in
            await work()
            UIAccessibility.post(notification: .announcement, argument: events.problem?.words ?? AppLocalized("Sent"))
        }
    }
}
