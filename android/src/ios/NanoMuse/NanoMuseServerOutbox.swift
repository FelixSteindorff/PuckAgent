//
//  NanoMuseServerOutbox.swift
//  nanoMuse
//
//  What this phone still owes the account's server, and what it still waits for: every message
//  of the person's from the moment it is sent until its answer is in the chat. A message has one
//  id for its whole life (the id of its row, which the synced chat uses too), so a message whose
//  receipt got lost is asked about first and never put to work twice (docs/hub.md, "The
//  account's server"). Nothing here talks to anybody; NanoMuseServerChat does.
//

import Foundation

struct NanoMuseServerOutbox: Codable, Equatable {
    enum Stage: String, Codable {
        /// Not known to be on the server.
        case waiting
        /// The server has it and works on it.
        case accepted
        /// It ended without an answer; *Retry* asks again.
        case failed
    }

    struct File: Codable, Equatable {
        var name: String
        /// Where the chat keeps it (`/var/minis/attachments/uploads/…`).
        var path: String
        /// Known once it is on the relay.
        var sha256: String?
        var mime: String?
        var size: Int?
        /// A recording of a voice message, and its length.
        var voice: Double?
    }

    /// The answer `n` to the question `id`.
    struct Choice: Codable, Equatable {
        var id: String
        var n: Int
    }

    struct Message: Codable, Equatable {
        var mid: String
        var account: String
        var session: String
        var text: String
        var files: [File] = []
        var language: String
        var createdAt: Date
        var stage: Stage = .waiting
        /// Goes up when the person asks for the same message again.
        var attempt = 0
        /// The server it may already have reached; from then on it is that server's.
        var server: String?
        /// The person pressed stop before the server could be told.
        var stop = false
        var reason: String?
        /// It failed because only a model on the internet could answer, and that is not allowed.
        var held: Bool?
        /// *Allow this time*: a model on the internet may answer this attempt.
        var internet: Bool?
        /// What it answers.
        var replyTo: PuckReplyTo?
        /// It is a tapped answer.
        var choice: Choice?

        var open: Bool { stage != .failed }
    }

    /// What to do next with a message, from what the server says of it.
    enum Step: Equatable {
        case send
        case watch
        case finish
        case tellStop
        case drop
    }

    private(set) var messages: [Message] = []
    /// Message id to the last attempt asked for: what *Retry* counts on from.
    private(set) var attempts: [String: Int] = [:]

    /// `state` and `attempt` are the server's (`chat.status`, `chat.send`, `chat.watch`).
    static func next(for message: Message, state: String, attempt: Int) -> Step {
        let over = ["completed", "failed", "cancelled", "interrupted"].contains(state) && attempt >= message.attempt
        // Unknown there may only mean that the message is still on its way: the server hears of
        // the stop all the same, and the message finds it when it comes.
        if message.stop { return over ? .drop : .tellStop }
        if over { return .finish }
        return state == "accepted" ? .watch : .send
    }

    func open(in session: String, account: String) -> [Message] {
        messages.filter { $0.session == session && $0.account == account && $0.open }
    }

    func sessions(account: String) -> [String] {
        var seen = Set<String>()
        return messages.filter { $0.account == account && $0.open && seen.insert($0.session).inserted }.map(\.session)
    }

    func message(_ mid: String) -> Message? { messages.first { $0.mid == mid } }

    /// A new message, or the same one asked again; its place in the order stays.
    mutating func put(_ message: Message) {
        if let at = messages.firstIndex(where: { $0.mid == message.mid }) {
            messages[at] = message
        } else {
            messages.append(message)
        }
        attempts[message.mid] = message.attempt
        if attempts.count > 400 {
            let keep = Set(messages.map(\.mid))
            for mid in attempts.keys where !keep.contains(mid) { attempts.removeValue(forKey: mid) }
        }
    }

    mutating func change(_ mid: String, _ edit: (inout Message) -> Void) {
        guard let at = messages.firstIndex(where: { $0.mid == mid }) else { return }
        edit(&messages[at])
    }

    mutating func remove(_ mid: String) { messages.removeAll { $0.mid == mid } }

    /// The stop button: what never left the phone is not sent any more; what may have arrived is
    /// kept until the server has heard of the stop.
    mutating func stop(session: String, account: String) -> [Message] {
        messages.removeAll { $0.session == session && $0.account == account && $0.open && $0.server == nil }
        for at in messages.indices where messages[at].session == session && messages[at].account == account && messages[at].open {
            messages[at].stop = true
        }
        return messages.filter { $0.session == session && $0.account == account && $0.stop }
    }

    /// A chat that is gone, or a failure a newer message has left behind.
    mutating func forget(session: String, failedOnly: Bool = false) {
        messages.removeAll { $0.session == session && (!failedOnly || !$0.open) }
    }
}

/// One pass at a time over the messages of a chat. Whoever asks during a pass gets another one
/// after it, so what changed meanwhile, such as a stop, does not wait for the next connection.
@MainActor
final class NanoMuseServerPasses {
    /// Chat under way, and whether it was asked for again since the pass began.
    private var running: [String: Bool] = [:]

    func run(_ session: String, _ pass: () async -> Void) async {
        guard running[session] == nil else {
            running[session] = true
            return
        }
        defer { running[session] = nil }
        repeat {
            running[session] = false
            await pass()
        } while running[session] == true
    }
}

// MARK: - The person's words and files in a stored row

/// A stored user row carries notes for a model that ran on the phone: a list of the attached
/// files, a marker per picture, reminders. The server and the other devices get the person's
/// words and the files themselves.
enum NanoMuseUserRow {
    private static let block = try? NSRegularExpression(pattern: #"<user-attached-files>[\s\S]*?(</user-attached-files>|$)"#)
    private static let path = try? NSRegularExpression(pattern: #"<file[^>]*?\spath="([^"]+)""#)

    static func words(_ text: String) -> String {
        var out = text
        if let block {
            out = block.stringByReplacingMatches(in: out, range: NSRange(out.startIndex..., in: out), withTemplate: "")
        }
        out = RawMessage.stripAttachmentMarkers(RawMessage.stripSystemReminders(out))
        return out.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    static func paths(_ text: String) -> [String] {
        guard let block, let path else { return [] }
        var out: [String] = []
        for list in block.matches(in: text, range: NSRange(text.startIndex..., in: text)) {
            for hit in path.matches(in: text, range: list.range) {
                guard let range = Range(hit.range(at: 1), in: text) else { continue }
                out.append(String(text[range]).replacingOccurrences(of: "&quot;", with: "\"").replacingOccurrences(of: "&amp;", with: "&"))
            }
        }
        return out
    }

    static func read(_ parts: [ContentPart]) -> (text: String, paths: [String]) {
        var words: [String] = []
        var files: [String] = []
        for part in parts {
            guard case .text(let text) = part else { continue }
            files += paths(text)
            let said = Self.words(text)
            if !said.isEmpty { words.append(said) }
        }
        return (words.joined(separator: "\n"), files)
    }

    struct Payload {
        let name: String
        let mime: String
        let data: Data
    }

    enum Failure: Error {
        case missing(String)
        case tooLarge(String)
    }

    /// The relay takes no larger file.
    static let maxBytes = 25 * 1024 * 1024

    /// The file as it travels. A picture becomes one every model and browser can read.
    static func payload(path: String, session: String) throws -> Payload {
        let name = (path as NSString).lastPathComponent
        guard let url = NanoMuseSync.resolveLocalMediaURL(path, sessionId: session),
              let size = (try? FileManager.default.attributesOfItem(atPath: url.path))?[.size] as? Int else { throw Failure.missing(name) }
        let ext = (name as NSString).pathExtension.lowercased()
        let picture = ["jpg", "jpeg", "png", "gif", "webp", "heic", "heif"].contains(ext)
        guard picture || size <= maxBytes else { throw Failure.tooLarge(name) }
        guard let data = try? Data(contentsOf: url, options: .mappedIfSafe) else { throw Failure.missing(name) }
        guard picture else { return Payload(name: name, mime: NanoMuseSync.inferMime(name), data: data) }
        let ready = AIChatViewModel.prepareImageForUpload(data, fileExtension: ext, targetMaxBytes: 5 * 1024 * 1024)
        guard ready.data.count <= maxBytes else { throw Failure.tooLarge(name) }
        let stem = (name as NSString).deletingPathExtension
        let renamed = ready.mimeType == "image/jpeg" && !["jpg", "jpeg"].contains(ext) ? stem + ".jpg" : name
        return Payload(name: renamed, mime: ready.mimeType, data: ready.data)
    }
}
