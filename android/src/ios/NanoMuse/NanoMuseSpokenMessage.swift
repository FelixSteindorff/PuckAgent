//
//  NanoMuseSpokenMessage.swift
//  nanoMuse
//
//  With VoiceOver a chat message is one element: who says it, then the text, and what can be done
//  with it as actions in the rotor (copy, read aloud, open a link, edit, …). A double tap opens it
//  in parts, one stop per paragraph, heading, list entry or piece of code, for long answers.
//  Without VoiceOver the chat is as it was.
//

import SwiftUI
import UIKit

/// Whether VoiceOver runs. The chat's cells are hosted one by one, outside the chat view's
/// environment, so they watch this instead.
@MainActor
final class NanoMuseVoiceOver: ObservableObject {
    static let shared = NanoMuseVoiceOver()
    /// Set by nothing but this watcher and the tests.
    @Published var running = UIAccessibility.isVoiceOverRunning
    private var watcher: NSObjectProtocol?

    private init() {
        watcher = NotificationCenter.default.addObserver(forName: UIAccessibility.voiceOverStatusDidChangeNotification, object: nil, queue: .main) { [weak self] _ in
            Task { @MainActor in self?.running = UIAccessibility.isVoiceOverRunning }
        }
    }

    static func say(_ words: String) { UIAccessibility.post(notification: .announcement, argument: words) }
}

// MARK: - Markdown in parts (pure)

struct NanoMuseMessagePart: Identifiable, Equatable {
    enum Kind: Equatable { case text, heading, item, code }
    let id: Int
    let kind: Kind
    let text: String

    /// A message as it is read: headings, paragraphs, list entries and table rows one by one,
    /// a fenced block of code as one.
    static func split(_ markdown: String) -> [NanoMuseMessagePart] {
        var parts: [NanoMuseMessagePart] = []
        var lines: [String] = []
        var code: [String]?
        var fence = ""

        func add(_ kind: Kind, _ text: String) {
            let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
            if !trimmed.isEmpty { parts.append(NanoMuseMessagePart(id: parts.count, kind: kind, text: trimmed)) }
        }
        func flush() {
            add(.text, NanoMuseSpoken.plain(lines.joined(separator: " ")))
            lines = []
        }

        let all = markdown.components(separatedBy: "\n")
        var table = 0
        for (index, raw) in all.enumerated() {
            if index < table { continue }
            var line = raw.trimmingCharacters(in: .whitespaces)
            if code != nil {
                if line.hasPrefix(fence), line.allSatisfy({ $0 == fence.first }) {
                    add(.code, code!.joined(separator: "\n"))
                    code = nil
                } else { code!.append(raw) }
                continue
            }
            if let found = PuckTable.at(index, in: all) {
                flush()
                add(.item, found.table.names)
                found.table.rows.forEach { add(.item, found.table.spoken($0)) }
                table = index + found.lines
                continue
            }
            line = PuckLinks.naming(line)
            if line.hasPrefix("```") || line.hasPrefix("~~~") {
                flush()
                fence = String(line.prefix(3))
                code = []
            } else if line.isEmpty || isRule(line) {
                flush()
            } else if let heading = after(#"^#{1,6}\s+"#, in: line) {
                flush()
                add(.heading, NanoMuseSpoken.plain(heading.replacingOccurrences(of: #"\s+#+$"#, with: "", options: .regularExpression)))
            } else if line.hasPrefix("|") {
                flush()
                if !line.allSatisfy({ "|-: ".contains($0) }) {
                    let cells = line.split(separator: "|").map { NanoMuseSpoken.plain($0.trimmingCharacters(in: .whitespaces)) }.filter { !$0.isEmpty }
                    add(.item, cells.joined(separator: ", "))
                }
            } else if let item = after(#"^([-*+]|\d+[.)])\s+"#, in: line) {
                flush()
                let number = line.first?.isNumber == true ? line.prefix { $0.isNumber } + ". " : ""
                add(.item, number + NanoMuseSpoken.plain(item))
            } else {
                lines.append(after(#"^>\s?"#, in: line) ?? line)
            }
        }
        if let code { add(.code, code.joined(separator: "\n")) }
        flush()
        return parts
    }

    /// The whole message as one text for the ear, the pauses where the parts end.
    static func spoken(_ markdown: String) -> String {
        split(markdown).map { part in
            part.kind == .code ? AppLocalized("Code") + ": " + part.text : part.text
        }.joined(separator: "\n")
    }

    /// The links in it, each once, in their order. What the message shows itself is not among them.
    static func links(_ markdown: String) -> [PuckLink] { PuckLinks.all(markdown).filter { $0.source == nil } }

    private static func isRule(_ line: String) -> Bool {
        line.count >= 3 && Set(line.filter { $0 != " " }).count == 1 && "-*_=".contains(line.first!)
    }

    private static func after(_ pattern: String, in line: String) -> String? {
        guard let range = line.range(of: pattern, options: .regularExpression) else { return nil }
        return String(line[range.upperBound...])
    }
}

// MARK: - One element per cell

struct NanoMuseMessageAction {
    let title: String
    /// What removes something comes after everything else.
    var last = false
    let run: () -> Void
}

/// The cell's own way to be one element. The whole message, over all its cells, is PuckReader's.
struct NanoMuseSpokenMessage: ViewModifier {
    let speaker: String
    /// As the message was written, Markdown and all.
    let markdown: String
    var note = ""
    /// Besides copy, the links and the parts.
    let actions: [NanoMuseMessageAction]
    /// "Show steps", when the reply took any (PuckSteps.swift).
    var steps: NanoMuseMessageAction?
    /// Whose pictures the chat's viewer pages through.
    var message: UUID?
    @ObservedObject private var voiceOver = NanoMuseVoiceOver.shared

    private var links: [PuckLink] { PuckLinks.all(markdown) }

    private func read() { PuckMessageActions.read(markdown, links: links, speaker: speaker, message: message) }

    private var all: [NanoMuseMessageAction] {
        PuckMessageActions.arrange(actions, markdown: markdown, links: links, speaker: speaker, steps: steps, message: message)
    }

    @ViewBuilder
    func body(content: Content) -> some View {
        if voiceOver.running {
            content
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(Text(verbatim: "\(speaker): \(NanoMuseMessagePart.spoken(markdown))"))
                .accessibilityValue(Text(verbatim: note))
                .accessibilityAction { read() }
                .accessibilityRemoveTraits(.isButton)
                .nanoMuseRotorActions(all)
        } else {
            content
        }
    }
}

extension View {
    /// The actions in the order given. SwiftUI hands them to VoiceOver last first (seen on iOS 26),
    /// which would put "Delete" in front.
    func nanoMuseRotorActions(_ actions: [NanoMuseMessageAction]) -> some View {
        accessibilityActions {
            ForEach(Array(actions.enumerated().reversed()), id: \.offset) { _, action in Button(action.title, action: action.run) }
        }
    }
}

/// "You" and the agent's name, as VoiceOver says them before a message.
@MainActor
enum NanoMuseSpeaker {
    static var person: String { AppLocalized("You") }
    static var agent: String {
        let name = SoulStore.cachedMetadata.name
        return name.isEmpty ? "Puck" : name
    }
    /// "You, from Linux computer": only for a message another device wrote.
    static func from(_ device: String?, _ speaker: String) -> String {
        guard let device, !device.isEmpty else { return speaker }
        // The server can carry the agent's name: "You, from Puck" would sound like its words.
        if device == agent { return String(format: AppLocalized("%@, from the server"), speaker) }
        return String(format: AppLocalized("%1$@, from %2$@"), speaker, device)
    }
}

// MARK: - A message in parts

struct NanoMuseMessageReader: View {
    let speaker: String
    let markdown: String
    var links: [PuckLink] = []
    var message: UUID?
    @State private var turn = 0
    var open: (PuckLink) -> Void = { PuckLinks.open($0) }
    let close: () -> Void

    /// From a chat cell, which has no sheet of its own: over whatever is on screen.
    @MainActor
    static func present(speaker: String, markdown: String, links: [PuckLink]? = nil, message: UUID? = nil) {
        let scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first { $0.activationState == .foregroundActive }
        guard var top = scene?.keyWindow?.rootViewController else { return }
        while let next = top.presentedViewController { top = next }
        weak var shown: UIViewController?
        let host = UIHostingController(rootView: NanoMuseMessageReader(speaker: speaker, markdown: markdown, links: links ?? PuckLinks.all(markdown), message: message) { link in
            // Loaded where it stands: this page stays.
            if link.offer(in: message) != nil { return PuckLinks.open(link, in: message) }
            // What the chat shows comes up from the chat, so this page goes first.
            if link.kind == .image || NanoMuseOwnScheme.isOwn(link.url.scheme) {
                shown?.dismiss(animated: true) { PuckLinks.open(link, in: message) }
            } else {
                PuckLinks.open(link)
            }
        } close: { shown?.dismiss(animated: true) })
        shown = host
        top.present(host, animated: true)
    }

    var body: some View {
        let parts = NanoMuseMessagePart.split(markdown)
        NavigationStack {
            List {
                if !parts.isEmpty {
                    Section {
                        ForEach(parts) { part in row(part) }
                    }
                }
                if !links.isEmpty {
                    Section(AppLocalized("Links")) {
                        ForEach(Array(links.enumerated()), id: \.offset) { _, link in
                            let offer = turn >= 0 ? link.offer(in: message) : nil
                            Button { open(link) } label: {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(verbatim: offer?.title ?? link.title)
                                    Text(verbatim: link.address)
                                        .font(.footnote)
                                        .foregroundStyle(.secondary)
                                }
                            }
                            .accessibilityElement(children: .ignore)
                            .accessibilityLabel(Text(verbatim: offer?.action ?? PuckLink.spoken(link.kind, link.title)))
                            .accessibilityValue(Text(verbatim: link.title == link.address ? "" : link.address))
                            .accessibilityAddTraits(link.kind == .link ? .isLink : .isButton)
                            .accessibilityAction { open(link) }
                            .accessibilityAction(named: Text(AppLocalized("Copy link"))) {
                                UIPasteboard.general.string = link.url.absoluteString
                                NanoMuseVoiceOver.say(AppLocalized("Copied"))
                            }
                        }
                    }
                }
            }
            .listStyle(.plain)
            .onReceive(NotificationCenter.default.publisher(for: PuckPictures.changed)) { _ in turn += 1 }
            .navigationTitle(speaker)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button(AppLocalized("Close"), action: close) } }
        }
        .accessibilityAction(.escape, close)
    }

    @ViewBuilder
    private func row(_ part: NanoMuseMessagePart) -> some View {
        Text(verbatim: part.text)
            .font(part.kind == .heading ? .headline : part.kind == .code ? .system(.footnote, design: .monospaced) : .body)
            .textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(verbatim: part.kind == .code ? AppLocalized("Code") + ": " + part.text : part.text))
            .accessibilityAddTraits(part.kind == .heading ? .isHeader : .isStaticText)
            .accessibilityAction(named: Text(AppLocalized("Copy"))) {
                UIPasteboard.general.string = part.text
                NanoMuseVoiceOver.say(AppLocalized("Copied"))
            }
    }
}
