//
//  PuckReaderRows.swift
//  nanoMuse
//
//  The conversation as VoiceOver walks through it: one row per message, however many blocks a
//  reply was written in, and what stands on its own beside the words, a card, an error, the line
//  that says the agent is at work. Which rows there are, what they say and what can be done with
//  them; the elements themselves are in PuckReader.swift.
//

import UIKit

/// One stop in the conversation.
@MainActor
enum PuckRow {
    /// A message of the person's.
    case mine(ChatMessage, MessageListItem)
    /// Everything one reply says. `items` are its cells from the first to the last, steps too.
    case reply(ChatMessage, blocks: [AssistantBlock], items: [MessageListItem])
    /// What brings elements of its own: a card, an error, a divider. `name` until its cell is there.
    case view(MessageListItem, name: String)
    /// The one line that says what the agent is doing. `items` are the steps it stands for.
    case working(ChatMessage, MessageListItem, items: [MessageListItem])

    /// Stays the same while a reply grows, so that the place in the conversation does.
    var key: String {
        switch self {
        case .mine(let message, _): return "m:\(message.id)"
        case .reply(let message, let blocks, _):
            return "r:\(message.id):\((blocks.first { $0.kind == .text } ?? blocks.first)?.id.uuidString ?? "")"
        case .view(let item, _): return "v:\(item)"
        case .working: return "working"
        }
    }

    var items: [MessageListItem] {
        switch self {
        case .mine(_, let item), .view(let item, _), .working(_, let item, _): return [item]
        case .reply(_, _, let items): return items
        }
    }

    /// Where a finger finds it: with the steps it stands for.
    var touched: [MessageListItem] {
        if case .working(_, let item, let steps) = self { return steps + [item] }
        return items
    }

    var message: ChatMessage? {
        switch self {
        case .mine(let message, _), .reply(let message, _, _), .working(let message, _, _): return message
        case .view: return nil
        }
    }

    // MARK: Which rows there are

    static func rows(_ items: [MessageListItem], message: (UUID) -> ChatMessage?, active: (ChatMessage) -> Bool,
                     resumes: (ChatMessage) -> Bool) -> [PuckRow] {
        var rows: [PuckRow] = []
        var at = 0
        while at < items.count {
            let item = items[at]
            at += 1
            guard let owner = message(item.messageId) else { continue }
            switch item {
            case .wholeMessage:
                if owner.role != .user {
                    rows.append(.view(item, name: owner.content))
                } else if PuckWords.says(owner) {
                    rows.append(.mine(owner, item))
                }
            case .assistantHeader:
                break // the message says whose it is
            case .assistantBlock:
                var own = [item]
                while at < items.count, case .assistantBlock(owner.id, _) = items[at] {
                    own.append(items[at])
                    at += 1
                }
                rows += replies(owner, own, active: active(owner))
            case .assistantFooter:
                if owner.error != nil {
                    rows.append(.view(item, name: AppLocalized("Error")))
                } else if active(owner), owner.nmShowsWorkingLine {
                    rows.append(.working(owner, item, items: silent(owner, items)))
                } else if resumes(owner) {
                    rows.append(.view(item, name: AppLocalized("Resume")))
                }
            }
        }
        return rows
    }

    private static func id(_ item: MessageListItem) -> UUID? {
        if case .assistantBlock(_, let block) = item { return block }
        return nil
    }

    private static func replies(_ message: ChatMessage, _ items: [MessageListItem], active: Bool) -> [PuckRow] {
        var rows: [PuckRow] = []
        let all = PuckSteps.replies(in: message.blocks)
        for (index, blocks) in all.enumerated() {
            let ids = Set(blocks.map(\.id))
            let own = items.filter { id($0).map(ids.contains) ?? false }
            guard !own.isEmpty else { continue }
            let texts = blocks.filter { $0.kind == .text && NanoMuseSteps.hasVisibleText($0.content) }
            let running = active && index == all.count - 1
            let finishedWithoutWords = texts.isEmpty && !running && message.error == nil
            if texts.contains(where: { PuckWords.facts($0).words })
                || finishedWithoutWords && blocks.contains(where: { $0.toolStatus != nil || $0.kind == .info }) {
                rows.append(.reply(message, blocks: blocks, items: own))
            }
            for block in texts where PuckWords.facts(block).card != nil {
                guard let item = own.first(where: { id($0) == block.id }) else { continue }
                rows.append(.view(item, name: PuckWords.facts(block).card ?? ""))
            }
        }
        return rows
    }

    /// The cells of the reply that is being worked on, while it has no words yet.
    private static func silent(_ message: ChatMessage, _ items: [MessageListItem]) -> [MessageListItem] {
        guard let last = PuckSteps.replies(in: message.blocks).last,
              !last.contains(where: { $0.kind == .text && NanoMuseSteps.hasVisibleText($0.content) }) else { return [] }
        let ids = Set(last.map(\.id))
        return items.filter { id($0).map(ids.contains) ?? false }
    }
}

// MARK: - What a row says

@MainActor
enum PuckWords {
    /// A message of the person's without what the app wrote into it for the agent.
    static func text(_ message: ChatMessage) -> String {
        var text = message.content
        if let start = text.range(of: "<user-attached-files>") {
            let end = text.range(of: "</user-attached-files>")?.upperBound ?? text.endIndex
            text = String(text[..<start.lowerBound] + text[max(end, start.lowerBound)...])
        }
        return text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// What was sent along, by name.
    static func attached(_ message: ChatMessage) -> [String] {
        guard message.nmVoice == nil else { return [] }
        if !message.attachments.isEmpty { return message.attachments.map(\.nmSpoken) }
        return message.inputAttachments.map { PuckLink.spoken($0.kind == .image ? .image : $0.kind == .video ? .video : .file, $0.fileName) }
    }

    /// Without who says it; empty when there is nothing to say.
    static func mine(_ message: ChatMessage) -> String {
        if let wake = message.nmRoutine { return NanoMuseRoutineWakes.caption(label: wake.label, at: wake.at) }
        if let about = message.nmReplyTo { return about.words + ". " + said(message) }
        return said(message)
    }

    private static func said(_ message: ChatMessage) -> String {
        if let note = message.nmVoice { return NanoMuseVoiceBubble.spoken(note) }
        let words = text(message)
        return ([words.isEmpty ? "" : NanoMuseMessagePart.spoken(words)] + attached(message)).filter { !$0.isEmpty }.joined(separator: "\n")
    }

    /// Whether there is anything to say, without working it out for a thousand messages at a time.
    static func says(_ message: ChatMessage) -> Bool {
        if message.nmRoutine == nil, message.nmVoice == nil, text(message).contains(where: \.isLetter) { return true }
        return !mine(message).isEmpty
    }

    /// Whether a block has words and which card it has. Kept, because the list asks for every block
    /// whenever anything changes; the text itself decides whether the answer still holds.
    static func facts(_ block: AssistantBlock) -> (words: Bool, card: String?) {
        if let known = known[block.id], known.text == block.content { return (known.words, known.card) }
        let text = block.content
        let facts = (words: NanoMuseSteps.hasVisibleText(NanoMuseFences.strip(text)), card: card(text))
        if known.count > 5000 { known = [:] }
        known[block.id] = (text, facts.words, facts.card)
        return facts
    }

    private static var known: [UUID: (text: String, words: Bool, card: String?)] = [:]

    /// The words of a whole reply as they were written, the cards left out.
    static func markdown(_ blocks: [AssistantBlock]) -> String {
        blocks.filter { $0.kind == .text }.map { NanoMuseFences.strip($0.content) }
            .filter(NanoMuseSteps.hasVisibleText).joined(separator: "\n\n")
    }

    static func reply(_ blocks: [AssistantBlock]) -> String {
        let words = markdown(blocks)
        // Another model stepped in, or the like: a line of the app's among the blocks.
        let notes = blocks.filter { $0.kind == .info }.flatMap { $0.content.components(separatedBy: "\n") }
            .map { $0.trimmingCharacters(in: CharacterSet(charactersIn: "⚠️✅ ")) }.filter { !$0.isEmpty }
        let said = words.isEmpty ? (blocks.contains { $0.toolStatus != nil } ? [AppLocalized("No answer in words, only steps")] : [])
            : [NanoMuseMessagePart.spoken(words)]
        return (said + notes).joined(separator: "\n")
    }

    /// The name of the card in a text, nil when there is none to see.
    static func card(_ text: String) -> String? {
        for case .block(let kind, let json) in NanoMuseFences.pieces(text) where kind != NanoMuseFirstConversation.block {
            let object = json.data(using: .utf8).flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
            let title = [object?["title"], object?["note"], object?["name"]].compactMap { $0 as? String }.first { !$0.isEmpty }
            return title ?? AppLocalized("Details")
        }
        return nil
    }
}

// MARK: - What the agent is doing

/// The words of the one line that stands under the conversation while the agent works. The steps,
/// the writing and the waiting are said here and nowhere else.
@MainActor
enum PuckWorking {
    static func words(_ message: ChatMessage, waiting: Bool? = nil) -> String {
        if waiting ?? waits { return AppLocalized("Waiting for you") }
        let reply = PuckSteps.replies(in: message.blocks).last ?? []
        let running = reply.last { block in
            switch block.toolStatus {
            case .running, .streaming: return true
            default: return false
            }
        }
        if let running { return PuckSteps.name(running) }
        switch reply.last?.kind {
        case .text: return AppLocalized("Writing the reply")
        case .thinking: return AppLocalized("Thinking about it")
        default: return ""
        }
    }

    /// Something in this app or on the server needs the person's yes.
    static var waits: Bool {
        OffloadPermissionManager.shared.pendingRequest != nil || !PuckServerApprovals.shared.waiting.isEmpty
    }
}

// MARK: - What can be done with it

/// The same in the elements of PuckReader and in the single cells, should those be read.
@MainActor
enum PuckMessageActions {
    /// In the order they are offered: copying first, then what is quick, what the message carries,
    /// its parts and steps; `last` after everything else. Only what one does with this very message:
    /// what is about the whole chat has its place in the chat's menu.
    static func arrange(_ actions: [NanoMuseMessageAction], markdown: String, links: [PuckLink], speaker: String,
                        steps: NanoMuseMessageAction?, message: UUID?) -> [NanoMuseMessageAction] {
        var first: [NanoMuseMessageAction] = [], parts: [NanoMuseMessageAction] = []
        if NanoMuseSteps.hasVisibleText(markdown) {
            first = [NanoMuseMessageAction(title: AppLocalized("Copy")) {
                UIPasteboard.general.string = markdown
                NanoMuseVoiceOver.say(AppLocalized("Copied"))
            }]
            if NanoMuseMessagePart.split(markdown).count > 1 {
                parts = [NanoMuseMessageAction(title: AppLocalized("Read in parts")) { read(markdown, links: links, speaker: speaker, message: message) }]
            }
        }
        return first + actions.filter { !$0.last } + PuckLinks.actions(links, speaker: speaker, message: message)
            + parts + PuckTable.actions(markdown) + [steps].compactMap { $0 } + actions.filter(\.last)
    }

    static func read(_ markdown: String, links: [PuckLink], speaker: String, message: UUID?) {
        NanoMuseMessageReader.present(speaker: speaker, markdown: markdown, links: links, message: message)
    }

    /// A reply: what its long-press menu offers, and how it was.
    static func reply(_ mid: String?, about: PuckReplyTo? = nil, bridge: CellStateBridgeV2) -> [NanoMuseMessageAction] {
        var all = [PuckReplies.action(about)].compactMap { $0 }
        if let read = bridge.onReadAloud, !bridge.isStreaming { all.append(.init(title: AppLocalized("Read from Start"), run: read)) }
        if let mid { all += NanoMuseReplyRating.actions(for: mid).map { .init(title: $0.title, last: true, run: $0.run) } }
        if let shot = bridge.onCopyScreenshot { all.append(.init(title: AppLocalized("Copy Screenshot"), last: true, run: shot)) }
        return all
    }

    /// A message of the person's, as its long-press menu has it.
    static func mine(_ message: ChatMessage, withdraw: (() -> Void)?, edit: (() -> Void)?, retry: (() -> Void)?,
                     screenshot: (() -> Void)?, delete: (() -> Void)?) -> [NanoMuseMessageAction] {
        var all: [NanoMuseMessageAction] = []
        if let reply = PuckReplies.action(PuckReplies.about(message)) { all.append(reply) }
        if message.isQueued, let withdraw { all.append(.init(title: AppLocalized("Withdraw message"), run: withdraw)) }
        if message.nmFromDevice == nil {
            if let edit { all.append(.init(title: AppLocalized("Edit"), run: edit)) }
            if let retry { all.append(.init(title: AppLocalized("Retry"), run: retry)) }
        }
        if let delete { all.append(.init(title: AppLocalized("Delete From Here"), last: true, run: delete)) }
        if let screenshot { all.append(.init(title: AppLocalized("Copy Screenshot"), last: true, run: screenshot)) }
        return all
    }

    /// The question before a message and all after it go, as the message's own row asks it.
    static func confirmDelete(over view: UIView?, _ delete: @escaping () -> Void) {
        guard var top = view?.window?.rootViewController else { return }
        while let next = top.presentedViewController { top = next }
        let alert = UIAlertController(title: AppLocalized("Delete Message?"),
                                      message: AppLocalized("This message and all messages after it will be deleted. This cannot be undone."), preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: AppLocalized("Cancel"), style: .cancel))
        alert.addAction(UIAlertAction(title: AppLocalized("Delete"), style: .destructive) { _ in delete() })
        top.present(alert, animated: true)
    }
}
