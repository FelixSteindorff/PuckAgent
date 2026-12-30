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
    @Published private(set) var running = UIAccessibility.isVoiceOverRunning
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

        for raw in markdown.components(separatedBy: "\n") {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if code != nil {
                if line.hasPrefix(fence), line.allSatisfy({ $0 == fence.first }) {
                    add(.code, code!.joined(separator: "\n"))
                    code = nil
                } else { code!.append(raw) }
                continue
            }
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

    /// The links in it, each once, in their order: what to call it and where it goes.
    static func links(_ markdown: String) -> [(title: String, url: URL)] {
        var found: [(title: String, url: URL)] = []
        func add(_ title: String, _ address: String) {
            guard let url = URL(string: address), let scheme = url.scheme?.lowercased(), ["http", "https", "mailto", "tel", "minis"].contains(scheme),
                  !found.contains(where: { $0.url == url }) else { return }
            let name = NanoMuseSpoken.plain(title).trimmingCharacters(in: .whitespacesAndNewlines)
            found.append((name.isEmpty ? (url.host ?? address) : name, url))
        }
        let ns = markdown as NSString
        guard let regex = try? NSRegularExpression(pattern: #"(!?)\[([^\]\n]*)\]\(<?([^)\s>]+)[^)\n]*\)|https?://[^\s<>()\[\]"'`*|]+"#) else { return [] }
        for match in regex.matches(in: markdown, range: NSRange(location: 0, length: ns.length)) {
            if match.range(at: 3).location != NSNotFound {
                if match.range(at: 1).length == 0 { add(ns.substring(with: match.range(at: 2)), ns.substring(with: match.range(at: 3))) }
            } else {
                let address = ns.substring(with: match.range).trimmingCharacters(in: CharacterSet(charactersIn: ".,;:!?"))
                add("", address)
            }
        }
        return found
    }

    private static func isRule(_ line: String) -> Bool {
        line.count >= 3 && Set(line.filter { $0 != " " }).count == 1 && "-*_=".contains(line.first!)
    }

    private static func after(_ pattern: String, in line: String) -> String? {
        guard let range = line.range(of: pattern, options: .regularExpression) else { return nil }
        return String(line[range.upperBound...])
    }
}

// MARK: - One element per message

struct NanoMuseMessageAction {
    let title: String
    /// What removes something comes after everything else.
    var last = false
    let run: () -> Void
}

struct NanoMuseSpokenMessage: ViewModifier {
    let speaker: String
    /// As the message was written, Markdown and all.
    let markdown: String
    var note = ""
    /// Besides copy, the links and the parts.
    let actions: [NanoMuseMessageAction]
    /// "Show steps", when the reply took any (PuckSteps.swift).
    var steps: NanoMuseMessageAction?
    @ObservedObject private var voiceOver = NanoMuseVoiceOver.shared

    private static let maxLinks = 6

    private func read() { NanoMuseMessageReader.present(speaker: speaker, markdown: markdown) }

    private var all: [NanoMuseMessageAction] {
        let copy = NanoMuseMessageAction(title: AppLocalized("Copy")) {
            UIPasteboard.general.string = markdown
            NanoMuseVoiceOver.say(AppLocalized("Copied"))
        }
        let links = NanoMuseMessagePart.links(markdown).prefix(Self.maxLinks).map { link in
            NanoMuseMessageAction(title: String(format: AppLocalized("Open link: %@"), link.title)) { UIApplication.shared.open(link.url) }
        }
        let parts = NanoMuseMessageAction(title: AppLocalized("Read in parts")) { read() }
        return [copy] + actions.filter { !$0.last } + links + [parts] + [steps].compactMap { $0 } + actions.filter(\.last)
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
}

// MARK: - A message in parts

struct NanoMuseMessageReader: View {
    let speaker: String
    let markdown: String
    let close: () -> Void

    /// From a chat cell, which has no sheet of its own: over whatever is on screen.
    @MainActor
    static func present(speaker: String, markdown: String) {
        let scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first { $0.activationState == .foregroundActive }
        guard var top = scene?.keyWindow?.rootViewController else { return }
        while let next = top.presentedViewController { top = next }
        weak var shown: UIViewController?
        let host = UIHostingController(rootView: NanoMuseMessageReader(speaker: speaker, markdown: markdown) { shown?.dismiss(animated: true) })
        shown = host
        top.present(host, animated: true)
    }

    var body: some View {
        let links = NanoMuseMessagePart.links(markdown)
        NavigationStack {
            List {
                Section {
                    ForEach(NanoMuseMessagePart.split(markdown)) { part in row(part) }
                }
                if !links.isEmpty {
                    Section(AppLocalized("Links")) {
                        ForEach(Array(links.enumerated()), id: \.offset) { _, link in
                            Button(link.title) { UIApplication.shared.open(link.url) }
                                .accessibilityAddTraits(.isLink)
                        }
                    }
                }
            }
            .listStyle(.plain)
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
