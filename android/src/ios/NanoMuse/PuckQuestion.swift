//
//  PuckQuestion.swift
//  nanoMuse
//
//  A question of Puck's with answers to tap (docs/app.md, "A question with answers to tap"). It is
//  an ordinary message; while it is open its words stand there without the list at their end, and
//  under them every answer is a button. At most one question of a chat is open. It is closed by
//  whatever the person says next, here or on another device, and never opens again.
//

import SwiftUI

struct PuckAsked: Codable, Equatable {
    static let block = "question"

    /// The message's id on every device.
    var mid: String
    /// The question without the list of answers.
    var text: String
    var options: [String]
    /// When it was asked, in seconds, by the server's clock.
    var at: Double

    init?(_ raw: Any?, mid: String, at: Double) {
        guard !mid.isEmpty, let raw = raw as? [String: Any], let text = raw["text"] as? String, !text.isEmpty else { return nil }
        (self.mid, self.text, self.at) = (mid.lowercased(), text, at)
        options = raw["options"] as? [String] ?? []
    }

    /// The message while the question is open: its words and a card that holds the buttons.
    var shown: String {
        text + "\n\n" + NanoMuseFences.fence(Self.block, ["mid": mid, "title": AppLocalized("Answers to tap")])
    }
}

/// Which question is open in which chat of this phone. Kept with the synced chats of the account.
struct PuckAskedBook: Codable, Equatable {
    /// Local session id to the question that is open there.
    private(set) var open: [String: PuckAsked] = [:]
    /// Those that were open once. A message that comes again does not open them.
    private(set) var closed: [String] = []

    mutating func ask(_ question: PuckAsked, in session: String) {
        guard !closed.contains(question.mid) else { return }
        if let old = open[session], old.mid != question.mid {
            guard question.at >= old.at else { return close(question.mid) }
            close(old.mid)
        }
        open[session] = question
    }

    /// The person said something: `at` when it was written elsewhere, which may be before the question.
    @discardableResult
    mutating func said(in session: String, at: Double? = nil) -> Bool {
        guard let question = open[session], at ?? question.at >= question.at else { return false }
        open[session] = nil
        close(question.mid)
        return true
    }

    /// The question itself was deleted.
    mutating func gone(_ mid: String) {
        guard let session = open.first(where: { $0.value.mid == mid })?.key else { return }
        open[session] = nil
        close(mid)
    }

    private mutating func close(_ mid: String) {
        closed.append(mid)
        if closed.count > 200 { closed.removeFirst(closed.count - 200) }
    }
}

/// The open questions as the chats on the screen show them.
@MainActor
final class PuckQuestions: ObservableObject {
    static let shared = PuckQuestions()

    @Published private(set) var open: [String: PuckAsked] = [:]
    /// The whole words of a message whose list is buttons now.
    private var written: [String: String] = [:]

    func asked(_ mid: String?) -> PuckAsked? {
        guard let mid else { return nil }
        return open.values.first { $0.mid == mid && !$0.options.isEmpty }
    }

    func show(_ now: [String: PuckAsked]) {
        guard now != open else { return }
        let chats = Set(now.keys).union(open.keys).filter { now[$0] != open[$0] }
        open = now
        for vm in chats.flatMap(NanoMuseServerChat.shared.open(in:)) { refresh(vm) }
    }

    /// A message that was just read from the store.
    func dress(_ message: ChatMessage) {
        for block in message.blocks { if let words = words(block) { block.content = words } }
    }

    /// The messages of a chat on the screen: the buttons come, or make room for the list again.
    func refresh(_ vm: AIChatViewModel) {
        for (m, message) in vm.messages.enumerated() {
            for (b, block) in message.blocks.enumerated() {
                guard let words = words(block) else { continue }
                vm.setStreamingTextBlockContent(msgIdx: m, blockIdx: b, text: words, parsedMarkdown: MarkdownContent(prepareMarkdownForRender(words)),
                                                cacheAttributedString: true, requestScroll: true)
                // Further up in the chat nobody else measures the cell again.
                vm.blockContentFilledSignal.send((message.id, block.id))
            }
        }
    }

    /// What a block has to say instead of what it says now; nil when that is right.
    func words(_ block: AssistantBlock) -> String? {
        guard block.kind == .text, let mid = block.nmMid else { return nil }
        let dressed = NanoMuseFences.contains(block.content, kind: PuckAsked.block)
        if let question = asked(mid) {
            guard !dressed else { return nil }
            written[mid] = block.content
            return question.shown
        }
        return dressed ? written[mid] ?? NanoMuseFences.strip(block.content) : nil
    }

    /// To the question in its chat, which may only be opening.
    func find(_ mid: String?) {
        guard let mid = mid?.lowercased(), !mid.isEmpty else { return }
        Task { @MainActor in
            for _ in 0..<20 {
                try? await Task.sleep(nanoseconds: 400_000_000)
                if PuckReaderView.goes(toAnswer: mid) { return }
            }
        }
    }
}

/// The answers, each a button of its own. VoiceOver comes to them after the question.
struct PuckAnswers: View {
    let mid: String
    @ObservedObject private var questions = PuckQuestions.shared

    var body: some View {
        if let question = questions.asked(mid) {
            VStack(alignment: .leading, spacing: 8) {
                ForEach(Array(question.options.enumerated()), id: \.offset) { n, option in
                    Button { NanoMuseServerChat.shared.tapped(question, n) } label: {
                        Text(verbatim: option)
                            .font(.body.weight(.medium))
                            .foregroundStyle(NanoMuseTones.action)
                            .multilineTextAlignment(.leading)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.horizontal, 16)
                            .padding(.vertical, 11)
                            .background(NanoMuseTones.surface, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
                            .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).stroke(NanoMuseTones.action.opacity(0.5)))
                            .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding(.vertical, 4)
        }
    }
}
