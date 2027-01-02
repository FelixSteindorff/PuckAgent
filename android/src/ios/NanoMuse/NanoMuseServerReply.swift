//
//  NanoMuseServerReply.swift
//  nanoMuse
//
//  The answer of the account's server as it comes in, drawn in the ordinary chat: the steps, the
//  words as they are written, a question, and at the end the answer. Every card of the server has
//  an id, and a card that comes a second time (after a lost connection) changes what is there
//  instead of adding to it. When the run is over the steps are stored with the chat on this
//  phone; the answer is stored under the id it has on every device.
//

import Foundation

@MainActor
final class NanoMuseServerReply {
    /// The hub call that is waiting right now, so that stop does not wait for it.
    var callId: String?
    private(set) var stopped = false
    private weak var vm: AIChatViewModel?
    /// The bubble that is being written; nil until there is something to show.
    private var message: ChatMessage?
    private var cards: [String: (message: ChatMessage, block: AssistantBlock)] = [:]
    private var order: [String] = []
    private var stored = Set<String>()
    private var note: (message: ChatMessage, block: AssistantBlock)?
    private var asking = Set<String>()
    private var spoken = Set<String>()

    init(vm: AIChatViewModel) { self.vm = vm }

    // MARK: What the server says

    /// The typing indicator, at once.
    func open() {
        guard message == nil, let vm else { return }
        let bubble = ChatMessage(role: .assistant, content: "", blocks: [])
        bubble.isAwaitingModelResponse = true
        vm.messages.append(bubble)
        message = bubble
        vm.publishUnlessTransitioning()
        vm.scrollToBottomSignal.send()
    }

    /// The person wrote in between: what comes from here on stands under their message.
    func split() {
        message?.isAwaitingModelResponse = false
        if let message, message.blocks.isEmpty { vm?.messages.removeAll { $0 === message } }
        message = nil
    }

    func apply(_ body: [String: Any], from server: HubDevice, connection: @escaping @MainActor @Sendable () -> NanoMuseHub?) {
        guard !stopped, let stage = body["stage"] as? String else { return }
        clearNote()
        let id = body["id"].map { "\($0)" } ?? ""
        switch stage {
        case "tool":
            let name = body["name"] as? String ?? ""
            let summary = Self.trimmed(body["summary"])
            let title = Self.trimmed(body["title"])
            let block = card(id) { AssistantBlock(kind: NanoMuseDeviceReply.kind(of: name, summary), content: "", toolStatus: .running, toolUseId: "server:\(id)") }
            block.toolSummary = title.isEmpty ? (summary.isEmpty ? name : summary) : title
            if block.toolStartTime == nil { block.toolStartTime = Date() }
        case "tool_result":
            guard let block = cards[id]?.block, block.toolStatus == .running else { return }
            let summary = body["summary"] as? String ?? ""
            block.content = summary
            block.toolStatus = (body["ok"] as? Bool ?? true) ? .success : .failed(message: summary)
            if let start = block.toolStartTime { block.toolDuration = Date().timeIntervalSince(start) }
            vm?.publishUnlessTransitioning()
        case "text":
            if let pictures = body["pictures"] as? [String], !pictures.isEmpty {
                open()
                if let message { PuckPictures.shared.learn(pictures, in: message.id) }
            }
            write(Self.trimmed(body["text"]), in: id, done: body["growing"] as? Bool != true)
        case "question":
            let text = Self.trimmed(body["text"])
            write(text, in: id, done: true)
            let pending = body["pending"] as? Bool == true
            // Now it is the person's turn: no "is on it" under the question.
            cards[id]?.message.isAwaitingModelResponse = !pending
            vm?.publishUnlessTransitioning()
            if pending, spoken.insert(id).inserted, !PuckReaderView.followsTheWork, PuckCall.shared.phase != .on { NanoMuseVoiceOver.say(text) }
        case "approval":
            ask(body, server: server, connection: connection)
        case "approval_result":
            if let approval = body["approval_id"] as? String { NanoMuseRemoteApprovals.shared.settled(approval) }
        default:
            break
        }
    }

    private static func trimmed(_ value: Any?) -> String {
        (value as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// A step the server may not take on its own: the card, on this chat.
    private func ask(_ body: [String: Any], server: HubDevice, connection: @escaping @MainActor @Sendable () -> NanoMuseHub?) {
        guard let id = body["approval_id"] as? String, var question = NanoMuseRemoteQuestion(body: body), let vm,
              asking.insert(id).inserted else { return }
        let session = vm.nmSessionKey
        Task { @MainActor [weak self] in
            // A card that went away with the connection comes again with the next one.
            defer { self?.asking.remove(id) }
            while true {
                let outcome = await NanoMuseRemoteApprovals.shared.decide(question, from: server, sessionId: session)
                guard let allow = outcome.allow else { return }
                var args: [String: Any] = ["approval_id": id, "allow": allow]
                if let reason = outcome.declineReason { args["reason"] = reason }
                let answer = try? await connection()?.call(to: server.id, action: "approve", args: args, timeout: 30)
                // a plain yes was not enough after all: the same question, with what it takes
                guard allow, answer?["error"] as? String == "confirm_needed", !question.byHand else { return }
                question.byHand = true
            }
        }
    }

    // MARK: Cards

    @discardableResult
    private func card(_ id: String, make: () -> AssistantBlock) -> AssistantBlock {
        if let known = cards[id] { return known.block }
        open()
        let block = make()
        guard let message, let vm else { return block }
        message.blocks.append(block)
        cards[id] = (message, block)
        order.append(id)
        vm.publishUnlessTransitioning()
        vm.scrollToBottomSignal.send()
        return block
    }

    private func write(_ text: String, in id: String, done: Bool) {
        if text.isEmpty {
            // A draft the server threw away.
            guard let known = cards.removeValue(forKey: id) else { return }
            known.message.blocks.removeAll { $0 === known.block }
            order.removeAll { $0 == id }
            vm?.publishUnlessTransitioning()
            return
        }
        let block = card(id) { AssistantBlock(kind: .text, content: "") }
        guard block.content != text || done, let bubble = cards[id]?.message else { return }
        set(block, of: bubble, text, final: done)
    }

    /// Through the stream's own path, so the cell resizes and the markdown is read as for any reply.
    private func set(_ block: AssistantBlock, of bubble: ChatMessage, _ text: String, final: Bool) {
        guard let vm, let m = vm.messages.firstIndex(where: { $0 === bubble }),
              let b = bubble.blocks.firstIndex(where: { $0 === block }) else {
            block.content = text
            return
        }
        vm.setStreamingTextBlockContent(
            msgIdx: m, blockIdx: b, text: text,
            parsedMarkdown: MarkdownContent(prepareMarkdownForRender(text)),
            cacheAttributedString: final, requestScroll: true
        )
    }

    // MARK: Between and after

    /// A line about the connection, gone with the next word from the server.
    func say(_ text: String) {
        guard note == nil else { return }
        open()
        guard let message else { return }
        let block = AssistantBlock(kind: .text, content: "")
        message.blocks.append(block)
        note = (message, block)
        set(block, of: message, text, final: true)
        NanoMuseVoiceOver.say(text)
    }

    func clearNote() {
        guard let old = note else { return }
        note = nil
        old.message.blocks.removeAll { $0 === old.block }
        vm?.publishUnlessTransitioning()
    }

    /// The steps so far into the store, each with the words that led to it, as a turn on this
    /// phone was stored: the other devices have them from the server and are not sent these.
    func store() async {
        guard let vm else { return }
        var words: [String] = []
        for id in order where !stored.contains(id) {
            guard let block = cards[id]?.block else { continue }
            if block.kind == .text {
                words.append(block.content)
                continue
            }
            guard block.toolStatus != .running else { break }
            let use = "server:\(id)"
            var parts: [AgentContentPart] = words.isEmpty ? [] : [.text(words.joined(separator: "\n\n"))]
            words = []
            let (name, input) = Self.call(block)
            parts.append(.toolUse(id: use, name: name, input: input))
            var failed = false
            if case .failed = block.toolStatus { failed = true }
            if let at = order.firstIndex(of: id) { stored.formUnion(order[...at]) }
            await vm.nmRecord([
                AgentMessage(role: .assistant, parts: parts),
                AgentMessage(role: .user, parts: [.toolResult(id: use, name: name, content: block.content, isError: failed)]),
            ], snapshots: [use: (toolName: name, snapshot: ToolSnapshot(type: .text, text: block.content, mediaRef: nil, duration: block.toolDuration))])
        }
    }

    private static func call(_ block: AssistantBlock) -> (String, [String: Any]) {
        let title = block.toolSummary ?? ""
        switch block.kind {
        case .fileReadTool(let path): return ("file_read", ["path": path, "tool_title": title])
        case .fileWriteTool(let path): return ("file_write", ["path": path, "tool_title": title])
        case .fileEditTool(let path): return ("file_edit", ["path": path, "tool_title": title])
        case .browserTool(let action): return ("browser_use", ["action": action, "tool_title": title])
        case .shellTool(let command): return ("shell_execute", ["command": command, "tool_title": title])
        default: return ("shell_execute", ["command": title, "tool_title": title])
        }
    }

    /// The words the person hears, when the answer is read to them.
    func readAloud(_ text: String, mid: String, spoken: Bool, personal: Bool) {
        guard let vm else { return }
        NanoMuseReadAloud.shared.answered(text, mid: mid, spoken: spoken, personal: personal, in: vm)
    }

    /// The run is over with an answer: it takes the place of the words after the last step.
    func answered(_ text: String, mid: String) {
        clearNote()
        settleSteps(.answered)
        message?.nmPictures(of: mid)
        guard !text.isEmpty else {
            if let last = message?.blocks.last, last.kind == .text { last.nmMid = mid }
            if let vm { PuckQuestions.shared.refresh(vm) }
            close()
            return
        }
        open()
        guard let message else { return }
        message.nmPictures(of: mid)
        if let last = message.blocks.last, last.kind == .text {
            set(last, of: message, text, final: true)
        } else {
            let block = AssistantBlock(kind: .text, content: "")
            message.blocks.append(block)
            set(block, of: message, text, final: true)
        }
        message.blocks.last?.nmMid = mid
        if let vm { PuckQuestions.shared.refresh(vm) }
        close()
    }

    /// The answer's row into the history the chat keeps beside its bubbles.
    func remember(answer id: String, text: String) {
        guard let vm else { return }
        var row = AgentMessage(role: .assistant, parts: [.text(text)])
        row.dbMessageId = id
        vm.agentHistory.append(row)
    }

    /// No answer, or none yet. The bubble says why and offers *Retry*.
    func failed(_ reason: String, held: Bool = false) {
        clearNote()
        settleSteps(.failed(reason))
        open()
        message?.nmHeld = held
        message?.error = reason
        close()
        // After the chat's own "Reply failed", which would cut this off.
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 1_500_000_000)
            // On a call the server says it; two voices at once are none.
            guard PuckCall.shared.phase != .on else { return }
            NanoMuseVoiceOver.say(reason)
        }
    }

    func stop() {
        stopped = true
        clearNote()
        settleSteps(.stopped)
        close()
        if let callId { NanoMuseHub.shared.abandon(callId) }
    }

    private func settleSteps(_ completion: NanoMuseDeviceReply.Completion) {
        NanoMuseDeviceReply.finishSteps(order.compactMap { cards[$0]?.block }, completion: completion)
    }

    private func close() {
        guard let message else { return }
        message.isAwaitingModelResponse = false
        if message.blocks.isEmpty, message.error == nil { vm?.messages.removeAll { $0 === message } }
        vm?.publishUnlessTransitioning()
        vm?.scrollToBottomSignal.send()
    }
}
