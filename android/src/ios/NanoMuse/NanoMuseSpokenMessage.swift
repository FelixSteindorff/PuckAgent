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
    /// As it is shown and copied.
    let text: String
    /// Without the marks that mean nothing to the ear: a line break written as `<br>`, a footnote's number.
    let said: String
    /// What the eye sees around it, where it makes a difference: "Level 2", "done", "Quote".
    var lead = ""

    /// So many lines of code are not read in the middle of an answer.
    private static let longCode = 5

    /// The part by itself, as VoiceOver reads it.
    var spoken: String {
        kind == .code ? AppLocalized("Code") + ": " + text : lead.isEmpty ? said : lead + ": " + said
    }

    /// The part among the others.
    private var brief: String {
        let lines = text.components(separatedBy: "\n").count
        return kind == .code && lines >= Self.longCode ? String(format: AppLocalized("Code, %lld lines"), lines) : spoken
    }

    /// A message as it is read: headings, paragraphs, list entries and table rows one by one,
    /// a fenced block of code as one.
    static func split(_ markdown: String) -> [NanoMuseMessagePart] {
        var parts: [NanoMuseMessagePart] = []
        var lines: [String] = []
        var quoted = false, quoting = false
        var code: [String]?
        var fence = ""
        // How far the lists that are open are set in, and the level said last.
        var levels: [Int] = [], level = 1

        let all = markdown.components(separatedBy: "\n")
        let notes = Set(all.compactMap { line in
            line.range(of: #"^\s*\[\^[^\]]+\]:"#, options: .regularExpression).map { String(line[$0].dropLast()).trimmingCharacters(in: .whitespaces) }
        })

        func add(_ kind: Kind, _ text: String, said: String? = nil, lead: [String] = []) {
            let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
            let said = (said ?? text).trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty, !said.isEmpty else { return }
            parts.append(NanoMuseMessagePart(id: parts.count, kind: kind, text: trimmed, said: said, lead: lead.joined(separator: ", ")))
        }
        func addPlain(_ kind: Kind, _ raw: String, before: String = "", lead: [String] = []) {
            add(kind, before + NanoMuseSpoken.plain(raw), said: before + NanoMuseSpoken.plain(forTheEar(raw, notes)), lead: lead)
        }
        func flush() {
            guard !lines.isEmpty else { return }
            addPlain(.text, lines.joined(separator: " "), lead: quoted && !quoting ? [AppLocalized("Quote")] : [])
            quoting = quoted
            lines = []
        }
        func listEnds() { (levels, level) = ([], 1) }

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
                listEnds()
                add(.item, found.table.names, said: forTheEar(found.table.names, notes))
                found.table.rows.forEach { row in
                    let words = found.table.spoken(row)
                    add(.item, words, said: forTheEar(words, notes))
                }
                table = index + found.lines
                continue
            }
            line = PuckLinks.naming(line)
            let quote = after(#"^(>\s?)+"#, in: line)
            if (quote != nil) != quoted {
                flush()
                quoted = quote != nil
                quoting = false
            }
            if line.hasPrefix("```") || line.hasPrefix("~~~") {
                flush()
                listEnds()
                fence = String(line.prefix(3))
                code = []
            } else if line.isEmpty || isRule(line) || quote?.isEmpty == true {
                flush()
            } else if let heading = after(#"^#{1,6}\s+"#, in: line) {
                flush()
                listEnds()
                addPlain(.heading, heading.replacingOccurrences(of: #"\s+#+$"#, with: "", options: .regularExpression))
            } else if line.hasPrefix("|") {
                flush()
                if !line.allSatisfy({ "|-: ".contains($0) }) {
                    let cells = line.split(separator: "|").map { NanoMuseSpoken.plain($0.trimmingCharacters(in: .whitespaces)) }.filter { !$0.isEmpty }
                    add(.item, cells.joined(separator: ", "))
                }
            } else if let item = after(#"^([-*+]|\d+[.)])\s+"#, in: line) {
                flush()
                let number = line.first?.isNumber == true ? line.prefix { $0.isNumber } + ". " : ""
                let inset = raw.prefix { $0 == " " || $0 == "\t" }.reduce(0) { $0 + ($1 == "\t" ? 4 : 1) }
                while let last = levels.last, inset < last { levels.removeLast() }
                if levels.last.map({ inset > $0 + 1 }) ?? true { levels.append(inset) }
                var lead = levels.count == level ? [] : [String(format: AppLocalized("Level %lld"), levels.count)]
                level = levels.count
                if let task = after(#"^\[[ xX]\]\s+"#, in: item) {
                    lead.append(item.hasPrefix("[ ]") ? AppLocalized("task.open") : AppLocalized("task.done"))
                    add(.item, number + NanoMuseSpoken.plain(item), said: number + NanoMuseSpoken.plain(forTheEar(task, notes)), lead: lead)
                } else {
                    addPlain(.item, item, before: number, lead: lead)
                }
            } else {
                if raw.first?.isWhitespace != true { listEnds() }
                lines.append(quote ?? line)
            }
        }
        if let code { add(.code, code.joined(separator: "\n")) }
        flush()
        return parts
    }

    /// Without `<br>` and the numbers of footnotes; what stands in code is left alone.
    private static func forTheEar(_ raw: String, _ notes: Set<String>) -> String {
        guard raw.contains("<") || !notes.isEmpty else { return raw }
        return raw.components(separatedBy: "`").enumerated().map { index, piece in
            guard index.isMultiple(of: 2) else { return piece }
            var piece = piece.replacingOccurrences(of: #"([.,:;!?])?\s*<br\s*/?>\s*"#, with: "$1 ", options: [.regularExpression, .caseInsensitive])
            for note in notes { piece = piece.replacingOccurrences(of: note + ":", with: "").replacingOccurrences(of: note, with: "") }
            return piece
        }.joined(separator: "`")
    }

    /// The whole message as one text for the ear, the pauses where the parts end.
    static func spoken(_ markdown: String) -> String { split(markdown).map(\.brief).joined(separator: "\n") }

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

// MARK: - Actions

struct NanoMuseMessageAction {
    let title: String
    /// What removes something comes after everything else.
    var last = false
    let run: () -> Void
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
    /// The first part, not *Close*: that is what one came for.
    @AccessibilityFocusState private var atFirst: Int?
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
        .task {
            try? await Task.sleep(nanoseconds: 600_000_000)
            atFirst = parts.first?.id
        }
    }

    @ViewBuilder
    private func row(_ part: NanoMuseMessagePart) -> some View {
        Text(verbatim: part.text)
            .font(part.kind == .heading ? .headline : part.kind == .code ? .system(.footnote, design: .monospaced) : .body)
            .textSelection(.enabled)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(verbatim: part.spoken))
            .accessibilityFocused($atFirst, equals: part.id)
            .accessibilityAddTraits(part.kind == .heading ? .isHeader : .isStaticText)
            .accessibilityAction(named: Text(AppLocalized("Copy"))) {
                UIPasteboard.general.string = part.text
                NanoMuseVoiceOver.say(AppLocalized("Copied"))
            }
    }
}
