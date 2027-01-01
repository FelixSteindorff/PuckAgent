import AppIntents
import XCTest
@testable import Minis

/// Every way into a chat leads to the account's server and to nothing else: from the message
/// field, Shortcuts, routines, a repeated message. Without a server, and with one that does not
/// take chats yet, the message is kept, the chat says why, and nothing on the phone works on it.
@MainActor
final class PuckOneWayTests: XCTestCase {
    private var sessions: [String] = []
    private var chats: [AIChatViewModel] = []

    override func tearDown() async throws {
        NanoMuseHub.shared.connected = false
        NanoMuseHub.shared.devices = []
        for id in sessions {
            NanoMuseServerChat.shared.forget(session: id)
            await ChatStore.shared.deleteSession(id)
        }
        sessions = []
        chats = []
    }

    private func keep(_ vm: AIChatViewModel) -> AIChatViewModel {
        chats.append(vm)
        if let id = vm.sessionId, !sessions.contains(id) { sessions.append(id) }
        return vm
    }

    private func chat() async -> AIChatViewModel {
        let vm = ViewModelCache.shared.createDraft()
        let id = await vm.ensureSessionReturningId()
        ViewModelCache.shared.cacheDraft(vm, sessionId: id)
        return keep(vm)
    }

    private func entity(_ vm: AIChatViewModel) -> SessionEntity {
        SessionEntity(id: vm.sessionId ?? "", displayName: "Test", modelId: "")
    }

    private func found(_ id: String?) throws -> AIChatViewModel {
        keep(try XCTUnwrap(id.flatMap { ViewModelCache.shared.get(for: $0) }))
    }

    private func ended(_ vms: [AIChatViewModel]) async throws {
        let began = Date()
        while vms.contains(where: \.isProcessing), Date().timeIntervalSince(began) < 20 { try await Task.sleep(nanoseconds: 100_000_000) }
        XCTAssertFalse(vms.contains(where: \.isProcessing))
    }

    private func waiting(_ vm: AIChatViewModel) -> [NanoMuseServerOutbox.Message] {
        NanoMuseServerChat.shared.outbox.messages.filter { $0.session == vm.sessionId }
    }

    private let kept = AppLocalized("Puck is not connected to a server. Your message is kept; it is sent when you have signed in.")

    /// The words wait for the server, the chat says so, and the phone has done nothing with them.
    private func expectKept(_ vm: AIChatViewModel, _ texts: [String], attempt: Int = 0, why: String? = nil, _ line: UInt = #line) {
        XCTAssertEqual(waiting(vm).map(\.text), texts, line: line)
        XCTAssertEqual(waiting(vm).last?.attempt, attempt, line: line)
        XCTAssertTrue(waiting(vm).allSatisfy { $0.open && !$0.stop }, line: line)
        XCTAssertEqual(vm.messages.last?.role, .assistant, line: line)
        XCTAssertEqual(vm.messages.last?.error, why ?? kept, line: line)
        XCTAssertEqual(vm.messages.last?.blocks.count, 0, line: line)
        XCTAssertNil(vm.errorMessage, line: line)
        XCTAssertFalse(vm.canResume, line: line)
    }

    func testShortcuts() async throws {
        let send = SendPromptIntent()
        send.prompt = "from Shortcuts"
        send.waitForResult = false
        send.sendCompletionNotification = false
        let one = try found(try await send.perform().value?.sessionId)

        let quick = QuickTaskIntent()
        quick.task = .checkWeather
        quick.waitForResult = false
        quick.sendCompletionNotification = false
        let two = try found(try await quick.perform().value?.sessionId)

        let text = SendToNanoMuseIntent()
        text.text = "to Puck"
        text.waitForResult = false
        let three = try found(try await text.perform().value ?? nil)

        let four = await chat()
        let ask = AskMinisIntent()
        ask.prompt = "by Siri"
        ask.session = entity(four)
        _ = try await ask.perform()

        try await ended([one, two, three, four])
        expectKept(one, ["from Shortcuts"])
        XCTAssertEqual(waiting(two).count, 1)
        expectKept(two, waiting(two).map(\.text))
        expectKept(three, ["to Puck"])
        expectKept(four, ["by Siri"])

        let more = FollowUpSessionIntent()
        more.session = entity(one)
        more.prompt = "and more"
        more.waitForResult = false
        more.sendCompletionNotification = false
        _ = try await more.perform()

        let again = RetryRunIntent()
        again.session = entity(three)
        again.waitForResult = false
        again.sendCompletionNotification = false
        _ = try await again.perform()

        try await ended([one, three])
        expectKept(one, ["from Shortcuts", "and more"])
        expectKept(three, ["to Puck"])
    }

    func testTheMessageField() async throws {
        let one = await chat(), two = await chat(), three = await chat()
        one.inputText = "first"
        one.send(fromFeedComposer: true)
        XCTAssertTrue(one.isProcessing)
        while waiting(one).isEmpty { try await Task.sleep(nanoseconds: 50_000_000) }
        // Written while an answer is under way.
        one.inputText = "second"
        one.enqueuePrompt()
        XCTAssertEqual(one.inputText, "")
        XCTAssertFalse(one.messages.contains(where: \.isQueued))
        two.nmSendNow("for the person")
        three.inputText = "stopped"
        three.send()
        while waiting(three).isEmpty { try await Task.sleep(nanoseconds: 50_000_000) }
        three.cancel()
        XCTAssertFalse(three.isProcessing)
        XCTAssertEqual(waiting(three).count, 0, "it never left")
        try await ended([one, two])
        expectKept(one, ["first", "second"])
        expectKept(two, ["for the person"])
        XCTAssertFalse(three.isProcessing)
        XCTAssertNil(three.messages.last?.error)

        // *Retry* and *Resume* under it: what is kept is tried again, once.
        one.retry()
        XCTAssertTrue(one.isProcessing)
        two.canResume = true
        two.resume()
        XCTAssertTrue(two.isProcessing)
        try await ended([one, two])
        expectKept(one, ["first", "second"])
        expectKept(two, ["for the person"])

        // Changed and sent again: the old words are gone.
        let written = try XCTUnwrap(two.messages.first { $0.role == .user })
        two.editMessage(written.id)
        XCTAssertEqual(two.inputText, "for the person")
        two.inputText = "changed"
        two.send(fromFeedComposer: true)
        try await ended([two])
        XCTAssertEqual(two.messages.filter { $0.role == .user }.map(\.content), ["changed"])
        XCTAssertEqual(waiting(two).last?.text, "changed")
    }

    /// An older chat, with steps the phone once took itself: asked again from the message, from a step and at the end.
    func testAnOlderChatIsAskedAgain() async throws {
        for way in ["message", "step", "retry", "resume"] {
            let id = await chat().sessionId ?? ""
            let old = try found(id)
            await old.nmRecord([
                AgentMessage(role: .user, parts: [.text("How warm is it?")]),
                AgentMessage(role: .assistant, parts: [.text("I look."), .toolUse(id: "t1", name: "shell_execute", input: ["command": "date"])]),
                AgentMessage(role: .user, parts: [.toolResult(id: "t1", name: "shell_execute", content: "today", isError: false)]),
                AgentMessage(role: .assistant, parts: [.text("Mild.")]),
            ])
            ViewModelCache.shared.remove(sessionId: id)
            let vm = keep(ViewModelCache.shared.getOrCreate(for: id).vm)
            await vm.loadSession()
            XCTAssertEqual(vm.messages.first?.content, "How warm is it?")
            switch way {
            case "message": vm.retryFromMessage(try XCTUnwrap(vm.messages.first).id)
            case "step":
                let step = try XCTUnwrap(vm.messages.flatMap(\.blocks).first { $0.toolUseId == "t1" })
                vm.retryFromToolBlock(blockId: step.id)
            case "retry": vm.retry()
            default:
                vm.canResume = true
                vm.resume()
            }
            XCTAssertTrue(vm.isProcessing, way)
            try await ended([vm])
            XCTAssertEqual(waiting(vm).map(\.text), ["How warm is it?"], way)
            XCTAssertEqual(waiting(vm).last?.attempt, way == "resume" ? 0 : 1, way)
            XCTAssertEqual(vm.messages.last?.error, kept, way)
            let rows = await ChatStore.shared.loadMessages(sessionId: id).count
            XCTAssertEqual(rows, ["message": 1, "step": 2][way] ?? 4, way)
        }
    }

    func testRoutinesAndASignedInPhoneWithAnOldServer() async throws {
        let out = await NanoMuseHeadless.run(prompt: "check", sessionId: nil, title: "R", source: "nanomuse-routine", routine: "R")
        XCTAssertFalse(out.ok)
        XCTAssertNil(out.sessionId)
        XCTAssertEqual(out.note, AppLocalized("Sign in to your server first; it does the thinking."))

        // Signed in, and the server's program is from before chats were its own.
        let key = "nanomuse.cloud.instance_id", before = UserDefaults.standard.string(forKey: key)
        let relay = ProviderInstance(label: "Puck Server", providerType: .openAI, credentialType: .apiKey, customBaseURL: "http://127.0.0.1:9")
        ProviderConfigStore.shared.addInstance(relay)
        ProviderKeychainHelper.saveAPIKey("test", instanceId: relay.id)
        UserDefaults.standard.set(relay.id, forKey: key)
        NanoMuseCloud.invalidateSessionCaches()
        defer {
            UserDefaults.standard.set(before, forKey: key)
            ProviderConfigStore.shared.removeInstance(relay.id)
            NanoMuseCloud.invalidateSessionCaches()
        }
        XCTAssertTrue(NanoMuseCloud.isSignedIn)
        let old = try XCTUnwrap(HubDevice(["id": "old", "name": "old", "kind": "computer", "online": true, "actions": ["info", "shell", "task"]]))
        NanoMuseHub.shared.devices = [old]
        NanoMuseHub.shared.connected = true
        let routine = await NanoMuseHeadless.run(prompt: "check", sessionId: nil, title: "R", source: "nanomuse-routine", routine: "R")
        XCTAssertFalse(routine.ok)
        let vm = try found(routine.sessionId)
        expectKept(vm, ["check"], why: AppLocalized("No server of this account answers chats yet. Your message is kept; it is sent as soon as one does."))
        NanoMuseHub.shared.connected = false
        let gone = await chat()
        XCTAssertTrue(gone.isReady)
        gone.inputText = "nobody there"
        gone.send()
        try await ended([gone])
        expectKept(gone, ["nobody there"], why: AppLocalized("Puck Server cannot be reached right now. Your message is kept and is sent once as soon as the connection is back."))
    }
}
