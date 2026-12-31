//
//  PuckSteps.swift
//  nanoMuse
//
//  The steps of one reply for VoiceOver. The bar above the composer pages through the steps of
//  the whole chat one at a time, which is four stops on the way to the text field and no way to
//  tell which reply a step belongs to. With VoiceOver the bar is out of the reading order, and
//  every reply that took steps offers "Show steps" in the rotor: a list, one stop per step with
//  its name, how it went and how long it took. A double tap opens what it did.
//  The bar itself looks and works as before.
//

import SwiftUI
import UIKit

@MainActor
enum PuckSteps {
    /// What one reply did, in its order: the reply `block` belongs to, or the last one in the message.
    /// What it thought is among it, where it was kept.
    static func of(_ message: ChatMessage, around block: AssistantBlock? = nil) -> [AssistantBlock] {
        reply(in: message.blocks, around: block).filter { $0.toolStatus != nil || $0.kind == .thinking && NanoMuseSteps.hasVisibleText($0.content) }
    }

    /// After a restart, replies nobody wrote in between (a routine's, after an answer) are one
    /// message. Within a reply there is a step between two texts, so two texts in a row are two.
    static func replies(in blocks: [AssistantBlock], keeping block: AssistantBlock? = nil) -> [[AssistantBlock]] {
        var replies: [[AssistantBlock]] = [[]]
        var afterText = false
        for next in blocks {
            if next.kind == .text {
                guard NanoMuseSteps.hasVisibleText(next.content) || next === block else { continue }
                if afterText { replies.append([]) }
                afterText = true
            } else if next.toolStatus != nil {
                afterText = false
            }
            replies[replies.count - 1].append(next)
        }
        return replies
    }

    static func reply(in blocks: [AssistantBlock], around block: AssistantBlock?) -> [AssistantBlock] {
        let replies = replies(in: blocks, keeping: block)
        guard let block else { return replies.last ?? [] }
        return replies.first { $0.contains { $0 === block } } ?? []
    }

    /// "Show steps (7)", nil when there are none.
    static func action(for message: ChatMessage, around block: AssistantBlock? = nil, snapshots: @escaping @MainActor () -> [ToolSnapshotItem]) -> NanoMuseMessageAction? {
        let count = of(message, around: block).count
        guard count > 0 else { return nil }
        return NanoMuseMessageAction(title: String(format: AppLocalized("Show steps (%lld)"), count)) {
            PuckStepsList.present(message, around: block, snapshots: snapshots())
        }
    }

    /// With the last words of a finished reply, since nothing else would say it: "1 step failed".
    static func failures(in message: ChatMessage, endingWith block: AssistantBlock) -> String {
        let reply = reply(in: message.blocks, around: block)
        guard reply.last(where: { $0.kind == .text }) === block else { return "" }
        return failed(reply)
    }

    static func failed(_ steps: [AssistantBlock]) -> String {
        let count = steps.filter { if case .failed = $0.toolStatus { return true } else { return false } }.count
        switch count {
        case 0: return ""
        case 1: return AppLocalized("1 step failed")
        default: return String(format: AppLocalized("%lld steps failed"), count)
        }
    }

    /// A finished reply without a word, only steps: the last of them speaks for it, since the
    /// steps themselves are no stops for VoiceOver.
    static func standsIn(_ block: AssistantBlock, in message: ChatMessage, active: Bool) -> Bool {
        guard block.toolStatus != nil, !active, message.error == nil else { return false }
        let reply = reply(in: message.blocks, around: block)
        return reply.last { $0.toolStatus != nil } === block
            && !reply.contains { $0.kind == .text && NanoMuseSteps.hasVisibleText($0.content) }
    }

    static func name(_ block: AssistantBlock) -> String {
        let summary = (block.toolSummary ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let name = !summary.isEmpty ? summary : block.kind == .thinking ? AppLocalized("Thinking") : block.toolDescription
        return name.replacingOccurrences(of: "\n", with: " ")
    }

    static func state(_ status: ToolBlockStatus?) -> String {
        switch status {
        case .streaming, .running: return AppLocalized("Running")
        case .success: return AppLocalized("Done")
        case .failed: return AppLocalized("Did not work")
        case .cancelled: return AppLocalized("Stopped")
        case nil: return ""
        }
    }

    /// In words, "2 minutes, 5 seconds": "2m 5s" is read as letters.
    static func duration(_ seconds: TimeInterval?, locale: Locale? = nil) -> String {
        guard let seconds, seconds.isFinite, seconds >= 0 else { return "" }
        if seconds < 1 { return AppLocalized("less than a second") }
        let units: Set<Duration.UnitsFormatStyle.Unit> = seconds < 60 ? [.seconds] : seconds < 3600 ? [.minutes, .seconds] : [.hours, .minutes]
        return Duration.seconds(seconds.rounded()).formatted(.units(allowed: units, width: .wide).locale(locale ?? Self.locale))
    }

    /// The language the app is set to, which need not be the phone's.
    static var locale: Locale {
        let own = UserDefaults.standard.string(forKey: "appLanguage") ?? ""
        return own.isEmpty ? .current : Locale(identifier: own)
    }

    static func facts(_ block: AssistantBlock, fallback: TimeInterval? = nil) -> String {
        [state(block.toolStatus), duration(block.toolDuration ?? fallback)].filter { !$0.isEmpty }.joined(separator: ", ")
    }

    /// What it was told to do, when that says more than its name.
    static func order(_ block: AssistantBlock) -> String {
        let text: String
        switch block.kind {
        case .shellTool(let command): text = command
        case .fileReadTool(let path), .fileWriteTool(let path), .fileEditTool(let path), .readImageTool(let path): text = path
        case .browserTool(let action), .memoryTool(let action): text = action
        case .text, .thinking, .info: text = ""
        }
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed == name(block) ? "" : trimmed
    }

    /// A long result in pieces, so that one swipe is not a thousand lines.
    static func pieces(_ text: String, lines: Int = 20) -> [String] {
        let all = text.trimmingCharacters(in: .whitespacesAndNewlines).components(separatedBy: "\n")
        return stride(from: 0, to: all.count, by: lines)
            .map { all[$0..<min($0 + lines, all.count)].joined(separator: "\n") }
            .filter { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
    }
}

// MARK: - The list

struct PuckStepsList: View {
    @ObservedObject var message: ChatMessage
    var block: AssistantBlock?
    let snapshots: [ToolSnapshotItem]
    let close: () -> Void

    /// From a chat cell, which has no sheet of its own: over whatever is on screen.
    static func present(_ message: ChatMessage, around block: AssistantBlock?, snapshots: [ToolSnapshotItem]) {
        let scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first { $0.activationState == .foregroundActive }
        guard var top = scene?.keyWindow?.rootViewController else { return }
        while let next = top.presentedViewController { top = next }
        weak var shown: UIViewController?
        let host = UIHostingController(rootView: PuckStepsList(message: message, block: block, snapshots: snapshots) { shown?.dismiss(animated: true) })
        shown = host
        top.present(host, animated: true)
    }

    private func snapshot(_ block: AssistantBlock) -> ToolSnapshot? {
        guard let id = block.toolUseId else { return nil }
        return snapshots.first { $0.id == id }?.snapshot
    }

    var body: some View {
        NavigationStack {
            List(PuckSteps.of(message, around: block)) { block in
                NavigationLink {
                    PuckStepDetail(block: block, snapshot: snapshot(block))
                } label: {
                    PuckStepRow(block: block, fallback: snapshot(block)?.duration)
                }
            }
            .listStyle(.plain)
            .navigationTitle(AppLocalized("Steps"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button(AppLocalized("Close"), action: close) } }
        }
        .accessibilityAction(.escape, close)
    }
}

private struct PuckStepRow: View {
    @ObservedObject var block: AssistantBlock
    let fallback: TimeInterval?

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: NanoMuseToolBar.symbol(for: block.kind))
                .frame(width: 24)
            VStack(alignment: .leading, spacing: 2) {
                Text(verbatim: PuckSteps.name(block))
                Text(verbatim: PuckSteps.facts(block, fallback: fallback))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(verbatim: PuckSteps.name(block)))
        .accessibilityValue(Text(verbatim: PuckSteps.facts(block, fallback: fallback)))
    }
}

// MARK: - One step

private struct PuckStepDetail: View {
    @ObservedObject var block: AssistantBlock
    let snapshot: ToolSnapshot?

    private var result: String {
        block.content.isEmpty ? (snapshot?.text ?? "") : block.content
    }

    var body: some View {
        let order = PuckSteps.order(block)
        List {
            Section {
                Text(verbatim: PuckSteps.facts(block, fallback: snapshot?.duration))
                if !order.isEmpty { mono(order) }
            }
            Section(AppLocalized("Result")) {
                let pieces = PuckSteps.pieces(result)
                ForEach(Array(pieces.enumerated()), id: \.offset) { _, piece in mono(piece) }
                if let path = block.imageFilePath, let image = UIImage(contentsOfFile: path) {
                    Image(uiImage: image)
                        .resizable()
                        .scaledToFit()
                        .accessibilityLabel(Text(AppLocalized("Image")))
                } else if pieces.isEmpty {
                    Text(AppLocalized("Nothing to show"))
                        .foregroundStyle(.secondary)
                }
            }
        }
        .navigationTitle(PuckSteps.name(block))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if !result.isEmpty {
                ToolbarItem(placement: .primaryAction) {
                    Button(AppLocalized("Copy")) {
                        UIPasteboard.general.string = result
                        NanoMuseVoiceOver.say(AppLocalized("Copied"))
                    }
                }
            }
        }
    }

    private func mono(_ text: String) -> some View {
        Text(verbatim: text)
            .font(.system(.footnote, design: .monospaced))
            .textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

// MARK: - Where it hangs

/// The bar above the composer, out of the way of VoiceOver only: Voice Control and the keyboard
/// still find it.
struct PuckStepsBarSilence: ViewModifier {
    @ObservedObject private var voiceOver = NanoMuseVoiceOver.shared
    func body(content: Content) -> some View { content.accessibilityHidden(voiceOver.running) }
}

/// A step in the chat. With VoiceOver it is no stop: the reply has the steps among its actions,
/// and while the agent works one line says so.
struct PuckStepSilence: ViewModifier {
    @ObservedObject var message: ChatMessage
    let block: AssistantBlock
    let active: Bool
    let snapshots: @MainActor () -> [ToolSnapshotItem]
    @ObservedObject private var voiceOver = NanoMuseVoiceOver.shared

    @ViewBuilder
    func body(content: Content) -> some View {
        if voiceOver.running, PuckSteps.standsIn(block, in: message, active: active) {
            content
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(Text(verbatim: NanoMuseSpeaker.from(message.nmFromDevice, NanoMuseSpeaker.agent) + ": " + AppLocalized("No answer in words, only steps")))
                .accessibilityValue(Text(verbatim: PuckSteps.failed(PuckSteps.of(message, around: block))))
                .nanoMuseRotorActions([PuckSteps.action(for: message, around: block, snapshots: snapshots)].compactMap { $0 })
        } else {
            content.accessibilityHidden(voiceOver.running)
        }
    }
}

extension ChatMessage {
    /// The line "… is on it". With VoiceOver it stands for as long as the agent works, also
    /// while a step runs: the steps are no stops there, and a line that comes and goes with
    /// each of them would take the focus with it.
    @MainActor var nmShowsWorkingLine: Bool {
        if shouldShowTypingIndicator { return true }
        guard NanoMuseVoiceOver.shared.running else { return false }
        return isAwaitingModelResponse || blocks.contains {
            switch $0.toolStatus {
            case .running, .streaming: return true
            default: return false
            }
        }
    }
}

/// "Show steps" on what is neither the reply's text nor a step: a card, the line that says the
/// agent is on it.
struct PuckStepsAction: ViewModifier {
    @ObservedObject var message: ChatMessage
    var block: AssistantBlock?
    let snapshots: @MainActor () -> [ToolSnapshotItem]

    @ViewBuilder
    func body(content: Content) -> some View {
        if let action = PuckSteps.action(for: message, around: block, snapshots: snapshots) {
            content.accessibilityAction(named: Text(verbatim: action.title), action.run)
        } else {
            content
        }
    }
}
