//
//  NanoMuseServerChat.swift
//  nanoMuse
//
//  The chat lives on the account's own server: it thinks, uses its tools and keeps the
//  conversation. This phone shows it, takes what the person writes and lends what only a phone
//  has (NanoMuseDeviceTools). A message goes to the server over the hub (`chat.send`), its run
//  is followed (`chat.watch`) and the answer lands in the same synced chat the other devices
//  show (docs/hub.md, "The account's server"). There is no second way: without the server the
//  message is kept, the chat says so, and it goes out once when the server is back. After a lost
//  connection the server is asked what became of a message before anything is sent again.
//
//  The server is the device that offers `chat.send`. Only a runtime set up as the account's
//  always-on server does; a computer that merely runs Puck does not.
//

import CryptoKit
import Foundation
import UIKit

@MainActor
final class NanoMuseServerChat {
    static let shared = NanoMuseServerChat()

    /// Where a message is answered. The agent loop of the phone is still in the tree, but no
    /// path of the chat leads to it any more.
    nonisolated static var thinks: Bool { true }
    /// The hub action that makes a device the account's server.
    nonisolated static let action = "chat.send"

    /// How long a message waits for a connection before the chat says that it is kept.
    private static let patience: TimeInterval = 8
    private static let retryAfter: UInt64 = 30_000_000_000

    private enum Keys { static let server = "nanomuse.server_chat.device" }

    private enum End {
        /// The next message of the chat may go.
        case done
        /// No connection; the message stays in the outbox.
        case waiting(String)
        case stopped
    }

    private struct OpenChat { weak var vm: AIChatViewModel? }

    private(set) var outbox: NanoMuseServerOutbox
    private var chats: [ObjectIdentifier: OpenChat] = [:]
    /// The answers being drawn, by session.
    private var replies: [String: NanoMuseServerReply] = [:]
    private let passes = NanoMuseServerPasses()
    /// How often a chat was stopped: a line written before the last stop is not put to work after it.
    private var stops: [String: Int] = [:]
    private var retryTimer: Task<Void, Never>?

    private init() {
        outbox = (try? Data(contentsOf: Self.file)).flatMap { try? JSONDecoder().decode(NanoMuseServerOutbox.self, from: $0) } ?? NanoMuseServerOutbox()
    }

    // MARK: The server

    /// The online device that takes chats: the one used last when there are several.
    nonisolated static func server(among devices: [HubDevice], remembered: String?, bound: String? = nil) -> HubDevice? {
        let able = devices.filter { $0.online && $0.actions.contains(action) }
        // A message a server may already have is only that server's.
        if let bound, devices.contains(where: { $0.id == bound }) { return able.first { $0.id == bound } }
        return able.first { $0.id == remembered } ?? able.first
    }

    var server: HubDevice? { Self.server(among: NanoMuseHub.shared.others, remembered: remembered) }

    private var remembered: String? {
        get { UserDefaults.standard.string(forKey: Keys.server) }
        set { UserDefaults.standard.set(newValue, forKey: Keys.server) }
    }

    /// A row of the account's server needs no "From …" in the chat it runs.
    func isServer(_ deviceId: String?) -> Bool { deviceId != nil && deviceId == remembered }

    private var account: String { NanoMuseAccountData.shared.current }

    /// Why nothing can be sent right now, in the person's language.
    private var unreachable: String {
        guard NanoMuseCloud.isSignedIn else {
            return AppLocalized("Puck is not connected to a server. Your message is kept; it is sent when you have signed in.")
        }
        let hub = NanoMuseHub.shared
        if hub.connected, remembered == nil || !hub.devices.contains(where: { $0.id == remembered }) {
            return AppLocalized("No server of this account answers chats yet. Your message is kept; it is sent as soon as one does.")
        }
        return AppLocalized("Puck Server cannot be reached right now. Your message is kept and is sent once as soon as the connection is back.")
    }

    // MARK: From the chat

    /// The person's line is stored: put it to work and show the answer. Runs inside the chat's
    /// own turn (`AIChatViewModel.send`), which ends when this returns.
    func answer(row id: String, in vm: AIChatViewModel) async {
        register(vm)
        if let session = vm.sessionId { outbox.forget(session: session, failedOnly: true) }
        await enter(row: id, again: false, stops: stops(vm.sessionId))
        await drive(vm)
    }

    /// Written while an answer is under way: it goes to the server at once, which takes it into
    /// the running work (or as the answer to its question).
    func interject(_ text: String, attachments: [InputAttachment], in vm: AIChatViewModel) {
        guard let session = vm.sessionId else { return }
        let stopsBefore = stops(session)
        let line = ChatMessage(role: .user, content: text)
        line.inputAttachments = attachments
        replies[session]?.split()
        vm.messages.append(line)
        vm.scrollToBottomSignal.send()
        Task { @MainActor in
            await replies[session]?.store()
            var parts: [AgentContentPart] = []
            if !attachments.isEmpty {
                let folder = AIChatViewModel.minisUploadsDir(for: session)
                try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
                let ready = vm.processAttachments(attachments, uploadsDir: folder, nowStr: ISO8601DateFormatter().string(from: Date()))
                AIChatViewModel.cleanupAttachmentFiles(attachments)
                parts = ready.parts
                line.attachments = ready.metas
                NotificationCenter.default.post(name: .minisUserAttachmentsMounted, object: line.id)
            }
            if !text.isEmpty { parts.append(.text(text)) }
            let before = vm.agentHistory.count
            await vm.nmRecord([AgentMessage(role: .user, parts: parts)])
            guard vm.agentHistory.count > before, let id = vm.agentHistory[before...].last(where: { $0.role == .user })?.dbMessageId else { return }
            await enter(row: id, again: false, stops: stopsBefore)
            NanoMuseSync.shared.messageWritten(session: session)
            guard outbox.message(id.lowercased()) != nil else { return } // stopped before it was ready
            // When the running turn ended meanwhile, this message gets one of its own.
            if vm.isProcessing { await deliver(session) } else { begin(vm) }
        }
    }

    /// *Retry*, *Resume* and asking an older message again.
    func again(_ vm: AIChatViewModel, asked: Bool) {
        guard !vm.isProcessing, let session = vm.sessionId else { return }
        register(vm)
        let stopsBefore = stops(session)
        if let last = vm.messages.last, last.role == .assistant {
            last.error = nil
            if last.blocks.isEmpty { vm.messages.removeLast() }
        }
        if outbox.open(in: session, account: account).contains(where: { !$0.stop }) {
            begin(vm)
            return
        }
        begin(vm) { [self] in
            while vm.isTruncatingForRetry { try? await Task.sleep(nanoseconds: 50_000_000) }
            guard let row = vm.agentHistory.last(where: { AIChatViewModel.isUserBubbleEntry($0) })?.dbMessageId else { return }
            await enter(row: row, again: asked, stops: stopsBefore)
        }
    }

    /// The stop button (`AIChatViewModel.cancel`).
    func stop(in vm: AIChatViewModel) {
        guard let session = vm.sessionId else { return }
        stops[session, default: 0] += 1
        let told = outbox.stop(session: session, account: account)
        save()
        let reply = replies.removeValue(forKey: session)
        reply?.stop()
        Task { @MainActor in
            await reply?.store()
            if !told.isEmpty { await deliver(session) }
        }
    }

    /// A chat was read from the store: what is still open in it goes on where it was.
    func loaded(_ vm: AIChatViewModel) {
        guard let session = vm.sessionId, !vm.isProcessing else { return }
        register(vm)
        if outbox.open(in: session, account: account).contains(where: { !$0.stop }) {
            begin(vm)
        } else if let failed = outbox.messages.last(where: { $0.session == session && $0.account == account && !$0.open }),
                  vm.agentHistory.last(where: { AIChatViewModel.isUserBubbleEntry($0) })?.dbMessageId?.lowercased() == failed.mid,
                  vm.messages.last?.error == nil {
            vm.canResume = false
            let bubble = ChatMessage(role: .assistant, content: "", blocks: [])
            bubble.error = failed.reason
            vm.messages.append(bubble)
        }
    }

    /// A chat is deleted: nothing of it is sent any more.
    func forget(session: String) {
        outbox.forget(session: session)
        save()
    }

    // MARK: From the hub

    /// Joined, or the list of devices changed: what waited goes out, in the order it was written.
    func connectionChanged() {
        guard let server else { return }
        remembered = server.id
        for session in outbox.sessions(account: account) {
            if let vm = chat(session), !vm.isProcessing, !vm.isLoadingSession,
               outbox.open(in: session, account: account).contains(where: { !$0.stop }) {
                begin(vm)
            } else {
                Task { @MainActor in await deliver(session) }
            }
        }
    }

    // MARK: A turn

    private func stops(_ session: String?) -> Int { session.flatMap { stops[$0] } ?? 0 }

    private func register(_ vm: AIChatViewModel) {
        chats = chats.filter { $0.value.vm != nil }
        chats[ObjectIdentifier(vm)] = OpenChat(vm: vm)
    }

    private func chat(_ session: String) -> AIChatViewModel? {
        let open = chats.values.compactMap(\.vm).filter { $0.sessionId == session }
        return open.first(where: \.isProcessing) ?? open.first
    }

    private func begin(_ vm: AIChatViewModel, first: (@MainActor () async -> Void)? = nil) {
        guard !vm.isProcessing else { return }
        vm.canResume = false
        vm.userDidCancel = false
        vm.errorMessage = nil
        // The bubble that said "kept" makes room for the answer.
        if let last = vm.messages.last, last.role == .assistant, last.error != nil {
            last.error = nil
            if last.blocks.isEmpty { vm.messages.removeLast() }
        }
        vm.isProcessing = true
        vm.currentTask = Task { @MainActor in
            await first?()
            await drive(vm)
            await vm.nmServerTurnEnded()
        }
    }

    /// The open messages of one chat, one after the other.
    private func drive(_ vm: AIChatViewModel) async {
        guard let session = vm.sessionId else { return }
        while !Task.isCancelled, let next = outbox.open(in: session, account: account).first(where: { !$0.stop }) {
            let reply = NanoMuseServerReply(vm: vm)
            replies[session] = reply
            // One that may be done already shows nothing until the server has said so.
            if next.server == nil { reply.open() }
            let end = await follow(next.mid, reply: reply)
            if replies[session] === reply { replies.removeValue(forKey: session) }
            switch end {
            case .done:
                continue
            case .waiting(let why):
                reply.failed(why)
                scheduleRetry()
                return
            case .stopped:
                vm.userDidCancel = false
                return
            }
        }
    }

    /// One message, until its answer is in the chat.
    private func follow(_ mid: String, reply: NanoMuseServerReply) async -> End {
        var state: [String: Any]?
        var misses = 0
        while let message = outbox.message(mid) {
            if reply.stopped || Task.isCancelled { return .stopped }
            guard let server = await reach(message, reply: reply) else {
                return reply.stopped ? .stopped : .waiting(unreachable)
            }
            do {
                guard let known = state else {
                    state = try await first(message, on: server, reply: reply)
                    continue
                }
                switch NanoMuseServerOutbox.next(for: message, state: known["state"] as? String ?? "unknown", attempt: known["attempt"] as? Int ?? 0) {
                case .send:
                    state = try await send(message, to: server, reply: reply)
                    misses = 0
                case .watch:
                    reply.open()
                    if message.stage != .accepted { change(mid) { $0.stage = .accepted } }
                    let connection = NanoMuseHub.shared.connectionScope()
                    state = try await call(server, "chat.watch", ["mid": mid], timeout: 660, reply: reply) { body in
                        reply.apply(body, from: server, connection: connection)
                    }
                    misses = 0
                case .finish:
                    return await finish(message, known, server: server, reply: reply)
                case .tellStop, .drop:
                    return .stopped
                }
            } catch {
                if reply.stopped || Task.isCancelled { return .stopped }
                guard Self.passing(error) else {
                    fail(message, Self.describe(error), reply: reply)
                    await reply.store()
                    return .done
                }
                // Whatever got through, the server knows; ask before anything else.
                state = nil
                misses += 1
                if misses > 4, outbox.message(mid)?.stage != .accepted { return .waiting(unreachable) }
                try? await Task.sleep(nanoseconds: 1_000_000_000)
            }
        }
        return .done
    }

    /// What the server knows of the message; a message that never left is simply unknown.
    private func first(_ message: NanoMuseServerOutbox.Message, on server: HubDevice, reply: NanoMuseServerReply?) async throws -> [String: Any] {
        guard message.server != nil else { return ["state": "unknown"] }
        return try await call(server, "chat.status", ["mid": message.mid], timeout: 20, reply: reply)
    }

    private func send(_ message: NanoMuseServerOutbox.Message, to server: HubDevice, reply: NanoMuseServerReply?) async throws -> [String: Any] {
        let files = try await upload(message)
        let chat = await NanoMuseSync.shared.conversation(for: message.session)
        // Stopped while its files went up: it does not leave. Nothing waits from here to the call.
        guard let current = outbox.message(message.mid), !current.stop, current.attempt == message.attempt else {
            throw HubError(code: "cancelled", message: "stopped")
        }
        // Before it leaves: from here on the server may have it.
        change(message.mid) { $0.server = server.id }
        remembered = server.id
        var args: [String: Any] = [
            "mid": message.mid, "text": message.text, "language": message.language, "attempt": message.attempt,
            "chat": ["cid": chat.cid, "kind": chat.kind, "title": chat.title],
        ]
        if !files.isEmpty { args["attachments"] = files }
        // Leaving the app right after *Send* must not leave the message behind.
        let time = UIApplication.shared.beginBackgroundTask(withName: "puck-send")
        defer { UIApplication.shared.endBackgroundTask(time) }
        let state = try await call(server, "chat.send", args, timeout: 120, reply: reply)
        if state["state"] as? String == "accepted" { change(message.mid) { $0.stage = .accepted } }
        return state
    }

    private func call(_ server: HubDevice, _ action: String, _ args: [String: Any], timeout: TimeInterval, reply: NanoMuseServerReply?,
                      onEvent: (@MainActor ([String: Any]) -> Void)? = nil) async throws -> [String: Any] {
        let id = NanoMuseHub.newCallId()
        reply?.callId = id
        defer { if reply?.callId == id { reply?.callId = nil } }
        return try await NanoMuseHub.shared.call(to: server.id, action: action, args: args, timeout: timeout, id: id) { body in
            // The hub hands events over on the main actor, in order.
            MainActor.assumeIsolated { onEvent?(body) }
        }
    }

    /// The server, waited for: a message that is under way there is waited for as long as the
    /// chat is open, any other for a few seconds.
    private func reach(_ message: NanoMuseServerOutbox.Message, reply: NanoMuseServerReply) async -> HubDevice? {
        let since = Date()
        while !reply.stopped, !Task.isCancelled {
            if NanoMuseHub.shared.connected,
               let server = Self.server(among: NanoMuseHub.shared.others, remembered: remembered, bound: message.server) {
                reply.clearNote()
                return server
            }
            if Date().timeIntervalSince(since) > Self.patience {
                guard message.stage == .accepted else { return nil }
                if UIApplication.shared.applicationState == .active {
                    reply.say(AppLocalized("The connection to Puck Server is gone. It goes on working there; the answer appears here when the connection is back."))
                }
            }
            try? await Task.sleep(nanoseconds: 300_000_000)
        }
        return nil
    }

    private func finish(_ message: NanoMuseServerOutbox.Message, _ outcome: [String: Any], server: HubDevice, reply: NanoMuseServerReply) async -> End {
        let state = outcome["state"] as? String ?? ""
        let text = (outcome["text"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        switch state {
        case "completed":
            let answer = (outcome["mid"] as? String ?? "").lowercased()
            if !answer.isEmpty, await ChatStore.shared.loadSingleMessage(id: answer) != nil {
                // Two messages of one run have one answer, and the sync may have been faster.
                reply.answered("")
            } else {
                let row = await NanoMuseSync.shared.prepareAnswer(
                    mid: answer, text: text, attachments: outcome["attachments"] as? [[String: Any]] ?? [], session: message.session
                )
                guard !reply.stopped else { return .stopped }
                reply.answered(row.text)
                await reply.store()
                if await NanoMuseSync.shared.writeAnswer(row, session: message.session) { reply.remember(answer: row.mid, text: row.text) }
            }
            outbox.remove(message.mid)
            save()
            if UIApplication.shared.applicationState == .active, AIChatViewModel.activeSessionId == message.session {
                Task { _ = try? await NanoMuseHub.shared.call(to: server.id, action: "chat.seen", args: ["mid": message.mid], timeout: 15) }
            }
            return .done
        case "cancelled":
            outbox.remove(message.mid)
            save()
            reply.stop()
            await reply.store()
            return .done
        default:
            fail(message, Self.explain(state: state, code: outcome["error"] as? String ?? "", text: text), reply: reply)
            await reply.store()
            return .done
        }
    }

    private func fail(_ message: NanoMuseServerOutbox.Message, _ reason: String, reply: NanoMuseServerReply) {
        change(message.mid) {
            $0.stage = .failed
            $0.reason = reason
        }
        reply.failed(reason)
    }

    /// Without a chat to draw in: what waits is sent, what was stopped is stopped. The answer
    /// comes with the sync, or when the chat is opened.
    private func deliver(_ session: String) async {
        await passes.run(session) { await pass(session) }
    }

    private func pass(_ session: String) async {
        for mid in outbox.open(in: session, account: account).map(\.mid) {
            // Read anew each time: a stop may have come while the one before was on its way.
            guard var message = outbox.message(mid), message.open else { continue }
            guard NanoMuseHub.shared.connected,
                  let server = Self.server(among: NanoMuseHub.shared.others, remembered: remembered, bound: message.server) else { return }
            do {
                let known = try await first(message, on: server, reply: nil)
                guard let current = outbox.message(mid), current.open else { continue }
                message = current
                switch NanoMuseServerOutbox.next(for: message, state: known["state"] as? String ?? "unknown", attempt: known["attempt"] as? Int ?? 0) {
                case .send:
                    _ = try await send(message, to: server, reply: nil)
                case .tellStop:
                    _ = try await call(server, "chat.stop", ["mid": mid, "attempt": message.attempt], timeout: 30, reply: nil)
                    stopped(mid)
                case .drop:
                    stopped(mid)
                case .finish:
                    // In the store by way of the sync: nothing is left to do.
                    if let mid = known["mid"] as? String, await ChatStore.shared.loadSingleMessage(id: mid.lowercased()) != nil {
                        outbox.remove(message.mid)
                        save()
                    }
                case .watch:
                    break
                }
            } catch {
                guard !Self.passing(error) else {
                    // A stop that did not get through is told again, also without a new connection.
                    if outbox.message(mid)?.stop == true { scheduleRetry() }
                    return
                }
                guard outbox.message(mid)?.stop != true else {
                    stopped(mid)
                    continue
                }
                change(mid) {
                    $0.stage = .failed
                    $0.reason = Self.describe(error)
                }
            }
        }
    }

    /// The stop is settled. One asked again meanwhile is no longer a stopped message and stays.
    private func stopped(_ mid: String) {
        guard outbox.message(mid)?.stop == true else { return }
        outbox.remove(mid)
        save()
    }

    private func scheduleRetry() {
        retryTimer?.cancel()
        retryTimer = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: Self.retryAfter)
            guard !Task.isCancelled else { return }
            self?.connectionChanged()
        }
    }

    // MARK: The message

    /// A stored line of the person's becomes a message for the server, under its own id.
    /// `stops` is the count from when the person sent it: after a later stop it stays out.
    private func enter(row id: String, again: Bool, stops before: Int) async {
        guard let row = await ChatStore.shared.loadSingleMessage(id: id), stops(row.sessionId) == before else { return }
        let (text, paths) = NanoMuseUserRow.read(row.parts)
        guard !text.isEmpty || !paths.isEmpty else { return }
        let mid = row.id.lowercased()
        var message = NanoMuseServerOutbox.Message(
            mid: mid, account: account, session: row.sessionId, text: text,
            files: paths.map { NanoMuseServerOutbox.File(name: ($0 as NSString).lastPathComponent, path: $0) },
            language: NanoMuseLocale.tag, createdAt: row.createdAt
        )
        if let before = outbox.message(mid) {
            message.files = before.files
            message.server = before.server
        }
        let last = outbox.attempts[mid]
        message.attempt = (last ?? 0) + (again ? 1 : 0)
        // Asked before, here or before a new install: the server may know it.
        if message.server == nil, again || last != nil || Date().timeIntervalSince(row.createdAt) > 60 { message.server = server?.id }
        outbox.put(message)
        save()
    }

    /// The files onto the relay, each under its hash; the server fetches them from there.
    private func upload(_ message: NanoMuseServerOutbox.Message) async throws -> [[String: Any]] {
        var out: [[String: Any]] = []
        for (at, file) in message.files.enumerated() {
            let session = message.session
            let ready = try await Task.detached(priority: .userInitiated) { () -> (NanoMuseUserRow.Payload, String) in
                let payload = try NanoMuseUserRow.payload(path: file.path, session: session)
                return (payload, SHA256.hash(data: payload.data).map { String(format: "%02x", $0) }.joined())
            }.value
            let (payload, sha) = ready
            do {
                if try await !NanoMuseRelayMedia.hasBlob(sha) { try await NanoMuseRelayMedia.putBlob(sha, mime: payload.mime, data: payload.data) }
            } catch let error as NanoMuseCloudError where error.status == 0 || error.status >= 500 {
                throw HubError(code: "disconnected", message: error.message)
            }
            change(message.mid) {
                guard $0.files.indices.contains(at) else { return }
                $0.files[at].sha256 = sha
                $0.files[at].mime = payload.mime
                $0.files[at].size = payload.data.count
            }
            out.append(["name": payload.name, "mime": payload.mime, "size": payload.data.count, "sha256": sha])
        }
        return out
    }

    // MARK: Words for what went wrong

    /// A failure of the connection, not of the message: it is tried again.
    nonisolated static func passing(_ error: Error) -> Bool {
        guard let hub = error as? HubError else { return false }
        return ["disconnected", "closed", "timeout", "device_offline", "no_device", "rate_limited", "cancelled"].contains(hub.code)
    }

    nonisolated static func describe(_ error: Error) -> String {
        if let file = error as? NanoMuseUserRow.Failure {
            switch file {
            case .missing(let name): return String(format: AppLocalized("%@ is not on this iPhone any more, so the message was not sent."), name)
            case .tooLarge(let name): return String(format: AppLocalized("%@ is larger than 25 MB, so the message was not sent."), name)
            }
        }
        if let hub = error as? HubError { return explain(state: "failed", code: hub.code, text: hub.message) }
        return error.localizedDescription
    }

    nonisolated static func explain(state: String, code: String, text: String) -> String {
        if state == "interrupted" { return AppLocalized("Puck Server was restarted while it worked on this. Nothing is running any more; Retry asks again.") }
        switch code {
        case "no_model": return AppLocalized("Puck Server has no model yet. Set one up there, then tap Retry.")
        case "file_missing", "file_too_large": return AppLocalized("Puck Server could not take one of the files.")
        case "unknown_action": return AppLocalized("Puck Server is too old for this app. Update it, then tap Retry.")
        case "empty_reply": return AppLocalized("Puck Server finished without an answer.")
        default: return text.isEmpty ? AppLocalized("Puck Server could not answer.") : text
        }
    }

    // MARK: On disk

    private func change(_ mid: String, _ edit: (inout NanoMuseServerOutbox.Message) -> Void) {
        outbox.change(mid, edit)
        save()
    }

    private static var file: URL {
        ((try? FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))
            ?? FileManager.default.temporaryDirectory).appendingPathComponent("nanomuse-server-outbox.json")
    }

    private func save() {
        guard let data = try? JSONEncoder().encode(outbox) else { return }
        try? data.write(to: Self.file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }
}
