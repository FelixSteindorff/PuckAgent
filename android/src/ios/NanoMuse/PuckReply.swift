//
//  PuckReply.swift
//  nanoMuse
//
//  A message that answers another one, or a post of the Feed. What is answered is chosen with an
//  action on the message or the post, stands over the message field and goes with the next message
//  of that chat. The server looks the words up by the id (docs/hub.md, `chat.reply`); only a post
//  this phone keeps to itself brings its own.
//

import SwiftUI
import UIKit

struct PuckReplyTo: Codable, Equatable {
    enum Kind: String, Codable { case message, post }

    var kind: Kind
    /// The message's id on every device, or the post's.
    var id: String
    /// `puck` or `user`, who wrote a message.
    var by: String?
    var title: String?
    var text: String?
    /// `text` is all of it, for a post the server may not have.
    var whole: Bool?

    static let excerpt = 280
    static let most = 8000

    /// An answer's words or the person's own, by the id of the row.
    init?(message id: String?, by: String, text: String) {
        guard let id, !id.isEmpty else { return nil }
        let words = Self.short(NanoMuseSpoken.plain(text), Self.excerpt)
        guard !words.isEmpty else { return nil }
        self.init(kind: .message, id: id.lowercased(), by: by, title: nil, text: words, whole: nil)
    }

    init(post id: String, title: String, text: String) {
        self.init(kind: .post, id: id, by: nil, title: title, text: String(text.prefix(Self.most)), whole: true)
    }

    /// As the relay keeps it with a message.
    init?(_ raw: Any?) {
        guard let raw = raw as? [String: Any], let kind = (raw["kind"] as? String).flatMap(Kind.init), let id = raw["id"] as? String, !id.isEmpty else { return nil }
        self.init(kind: kind, id: id, by: raw["by"] as? String, title: raw["title"] as? String, text: raw["text"] as? String, whole: nil)
    }

    private init(kind: Kind, id: String, by: String?, title: String?, text: String?, whole: Bool?) {
        (self.kind, self.id, self.by, self.title, self.text, self.whole) = (kind, id, by, title, text, whole)
    }

    /// For the server (`chat.reply`).
    var asked: [String: Any] {
        var out: [String: Any] = ["kind": kind.rawValue, "id": id]
        if whole == true {
            out["whole"] = true
            out["title"] = title ?? ""
            out["text"] = text ?? ""
        }
        return out
    }

    /// For the relay, which shows it on the other devices.
    var kept: [String: Any] {
        var out: [String: Any] = ["kind": kind.rawValue, "id": id]
        out["by"] = by
        if let title, !title.isEmpty { out["title"] = Self.short(title, 200) }
        if let text, !text.isEmpty { out["text"] = Self.short(text, Self.excerpt) }
        return out
    }

    /// What is answered in one line, for the eye and the ear alike.
    @MainActor var words: String {
        let said = Self.short(NanoMuseSpoken.plain((title ?? "").isEmpty ? text ?? "" : title ?? ""), 100)
        switch kind {
        case .post: return said.isEmpty ? AppLocalized("Reply to a post") : String(format: AppLocalized("Reply to the post “%@”"), said)
        case .message:
            if said.isEmpty { return AppLocalized("Reply to an earlier message") }
            return by == "user" ? String(format: AppLocalized("Reply to your message “%@”"), said)
                : String(format: AppLocalized("Reply to %1$@: “%2$@”"), NanoMuseSpeaker.agent, said)
        }
    }

    static func short(_ text: String, _ most: Int) -> String {
        let line = text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        return line.count <= most ? line : line.prefix(most - 1).trimmingCharacters(in: .whitespaces) + "…"
    }
}

/// What the next message of each chat answers.
@MainActor
final class PuckReplies: ObservableObject {
    static let shared = PuckReplies()

    @Published private(set) var next: [String: PuckReplyTo] = [:]
    /// The chat whose message field is wanted; it takes the keyboard once it is on the screen.
    @Published private(set) var field: String?
    private var says = ""

    private init() {
        NotificationCenter.default.addObserver(forName: .nanoMuseAccountSwitched, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { PuckReplies.shared.next = [:] }
        }
    }

    func set(_ about: PuckReplyTo?, in chat: String) {
        guard next[chat] != about else { return }
        next[chat] = about
    }

    /// For the message that goes out now.
    func take(_ chat: String) -> PuckReplyTo? {
        guard let about = next[chat] else { return nil }
        next[chat] = nil
        return about
    }

    /// A draft became a session.
    func rebind(from draft: String, to real: String) {
        guard draft != real else { return }
        if field == draft { field = real }
        guard let about = take(draft) else { return }
        next[real] = about
    }

    /// Chosen: into the message field, which says what is answered. A text begun there stays.
    /// `said` when the chat is another one than before.
    func begin(_ about: PuckReplyTo, in chat: String, said: String = "") {
        set(about, in: chat)
        says = said
        field = chat
    }

    /// The field is there and takes the keyboard.
    func arrived(in chat: String) {
        guard field == chat else { return }
        field = nil
        Self.say(says)
        says = ""
    }

    func giveUp(_ chat: String) {
        guard take(chat) != nil else { return }
        Self.say(AppLocalized("No longer a reply. Your text is still there."))
    }

    /// After what VoiceOver reads of the new place, not instead of it.
    private static func say(_ words: String) {
        guard !words.isEmpty else { return }
        UIAccessibility.post(notification: .announcement, argument: NSAttributedString(string: words, attributes: [.accessibilitySpeechQueueAnnouncement: true]))
    }

    /// *Reply* on a message of the open chat; nil where there is nothing to answer.
    static func action(_ about: PuckReplyTo?) -> NanoMuseMessageAction? {
        guard let about else { return nil }
        return NanoMuseMessageAction(title: AppLocalized("Reply")) {
            guard let chat = AIChatViewModel.activeSessionId else { return }
            shared.begin(about, in: chat)
        }
    }

    /// A message of the person's that is stored and has words.
    static func about(_ message: ChatMessage) -> PuckReplyTo? {
        guard message.role == .user, message.nmRoutine == nil, !message.isQueued else { return nil }
        let spoken = message.nmVoice.map { $0.mid.isEmpty ? nil : $0.mid } ?? nil
        return PuckReplyTo(message: spoken ?? message.nmRow, by: "user", text: message.nmVoice?.words ?? PuckWords.text(message))
    }

    /// A reply, once it is finished.
    static func about(_ blocks: [AssistantBlock]) -> PuckReplyTo? {
        guard let mid = blocks.last(where: { $0.kind == .text && $0.nmMid != nil })?.nmMid else { return nil }
        return PuckReplyTo(message: mid, by: "puck", text: PuckWords.markdown(blocks))
    }
}

// MARK: - Views

/// Over the message field: what the next message answers, and a button that takes it away. The
/// words are part of the field's name, so VoiceOver finds only the button here.
struct PuckReplyBar: View {
    let chat: String
    @ObservedObject private var replies = PuckReplies.shared

    var body: some View {
        if let about = replies.next[chat] {
            HStack(spacing: 8) {
                Image(systemName: "arrowshape.turn.up.left").font(.system(size: 13)).foregroundStyle(NanoMuseTones.action)
                Text(verbatim: about.words).font(.footnote).lineLimit(1).frame(maxWidth: .infinity, alignment: .leading)
                Button { replies.giveUp(chat) } label: {
                    Image(systemName: "xmark").font(.system(size: 13, weight: .medium)).foregroundStyle(.secondary)
                        .frame(width: 44, height: 36).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityHidden(true)
            }
            .padding(.leading, 16)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(Text(AppLocalized("Do not send as a reply")))
            .accessibilityAddTraits(.isButton)
            .accessibilityAction { replies.giveUp(chat) }
            .accessibilitySortPriority(PuckReading.attached)
        }
    }
}

/// The message field with what it answers in its name, and the keyboard when *Reply* asks for it.
struct PuckReplyField: ViewModifier {
    let chat: String
    let name: String
    let empty: Bool
    let focus: () -> Void
    @ObservedObject private var replies = PuckReplies.shared

    /// Empty, VoiceOver reads the placeholder; with a draft in it the field still has a name.
    static func label(_ name: String, empty: Bool, about: PuckReplyTo?) -> String {
        if let about { return name + ", " + about.words }
        return empty ? "" : name
    }

    func body(content: Content) -> some View {
        content
            .accessibilityLabel(Text(verbatim: Self.label(name, empty: empty, about: replies.next[chat])))
            .task(id: replies.field == chat) {
                guard replies.field == chat else { return }
                // The page or the sheet it was chosen on is still going away.
                try? await Task.sleep(nanoseconds: 700_000_000)
                guard !Task.isCancelled else { return }
                focus()
                replies.arrived(in: chat)
            }
    }
}

/// Over a sent message: what it answered.
struct PuckReplyLine: View {
    let about: PuckReplyTo
    static let height: CGFloat = 18
    /// With the space to the bubble, for the list, which reckons a row's height before it is drawn.
    static func takes(_ message: ChatMessage) -> CGFloat { message.nmReplyTo == nil ? 0 : height + 6 }

    var body: some View {
        HStack(spacing: 5) {
            Image(systemName: "arrowshape.turn.up.left").font(.system(size: 11))
            Text(verbatim: about.words).font(.system(size: 12.5)).lineLimit(1)
        }
        .foregroundStyle(ChatColors.secondaryText)
        .frame(height: Self.height)
    }
}

/// *Reply* in the menu of a message.
struct PuckReplyItem: View {
    let about: PuckReplyTo?

    var body: some View {
        if let action = PuckReplies.action(about) {
            Button(action: action.run) { Label(action.title, systemImage: "arrowshape.turn.up.left") }
        }
    }
}
