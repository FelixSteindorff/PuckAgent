//
//  NanoMuseVoiceNote.swift
//  nanoMuse
//
//  A voice message as this phone keeps it: one file in the list of attached files of the person's
//  row, marked with its length, and the words that were heard in it as the row's text. The row in
//  the store is the one place that says what is so; the chat, the outbox and the sync read it here
//  (docs/hub.md, "A voice message").
//

import Foundation

struct NanoMuseVoiceNote: Equatable {
    /// The row's id, lowercase, once there is one.
    var mid = ""
    /// Where the chat keeps the recording (`/var/minis/attachments/uploads/…`). It may not be here.
    var path = ""
    var seconds: Double = 0
    /// The file's hash: its name on the relay.
    var sha = ""
    /// Why there are no words (`silent`, `busy`, …); empty while nothing went wrong.
    var code = ""
    /// The recording was deleted. Its words stay.
    var gone = false
    var words = ""

    static let folder = "/var/minis/attachments/uploads/"
    static let mime = "audio/wav"

    var name: String { (path as NSString).lastPathComponent }

    // MARK: In the row

    /// The row's text. Upstream's reader of attached files does not take an entry with these
    /// marks for an ordinary file, so the chat shows it once.
    var row: String {
        var file = "<file path=\"\(Self.escaped(path))\" voice=\"\(Self.number(seconds))\""
        if !sha.isEmpty { file += " sha=\"\(sha)\"" }
        if !code.isEmpty { file += " code=\"\(Self.escaped(code))\"" }
        if gone { file += " gone=\"1\"" }
        let list = "<user-attached-files>\n\(file) />\n</user-attached-files>"
        return words.isEmpty ? list : words + "\n\n" + list
    }

    private static let entry = try? NSRegularExpression(
        pattern: #"<file path="([^"]*)" voice="([^"]*)"(?: sha="([0-9a-f]*)")?(?: code="([^"]*)")?( gone="1")? />"#)

    init(mid: String = "", path: String = "", seconds: Double = 0, sha: String = "", code: String = "", gone: Bool = false, words: String = "") {
        (self.mid, self.path, self.seconds, self.sha) = (mid, path, seconds, sha)
        (self.code, self.gone, self.words) = (code, gone, words)
    }

    /// nil for a row that is no voice message.
    init?(row text: String) {
        guard text.contains(" voice=\""), let hit = Self.entry?.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) else { return nil }
        func part(_ at: Int) -> String { Range(hit.range(at: at), in: text).map { String(text[$0]) } ?? "" }
        self.init(path: Self.plain(part(1)), seconds: Double(part(2)) ?? 0, sha: part(3), code: Self.plain(part(4)),
                  gone: !part(5).isEmpty, words: NanoMuseUserRow.words(text))
    }

    init?(_ message: RawMessage) {
        guard message.role == .user else { return nil }
        for case .text(let text) in message.parts {
            guard let note = NanoMuseVoiceNote(row: text) else { continue }
            self = note
            mid = message.id.lowercased()
            return
        }
        return nil
    }

    static func number(_ seconds: Double) -> String { String(format: "%.1f", locale: Locale(identifier: "en_US_POSIX"), seconds) }

    private static func escaped(_ text: String) -> String {
        text.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "\"", with: "&quot;")
    }

    private static func plain(_ text: String) -> String {
        text.replacingOccurrences(of: "&quot;", with: "\"").replacingOccurrences(of: "&amp;", with: "&")
    }

    // MARK: What the server says of it (`heard`)

    /// Takes over what was recognised, or why nothing was. False when nothing changed.
    mutating func take(heard: [String: Any]) -> Bool {
        let before = self
        switch heard["state"] as? String {
        case "done":
            words = (heard["text"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            code = ""
        case "hearing": code = ""
        case "silent": code = "silent"
        case "failed": code = (heard["code"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? "other"
        case "stopped": code = "stopped"
        default: break
        }
        return self != before
    }

    // MARK: In words

    /// "12 seconds", "2 minutes 5 seconds": a length as it is said.
    static func spoken(_ seconds: Double) -> String {
        let all = max(1, Int(seconds.rounded()))
        let (m, s) = (all / 60, all % 60)
        let minutes = m == 1 ? AppLocalized("1 minute") : String(format: AppLocalized("%lld minutes"), m)
        let rest = s == 1 ? AppLocalized("1 second") : String(format: AppLocalized("%lld seconds"), s)
        return m == 0 ? rest : s == 0 ? minutes : minutes + " " + rest
    }

    /// "0:12", for the eye.
    static func clock(_ seconds: Double) -> String {
        let all = max(0, Int(seconds))
        return "\(all / 60):" + String(format: "%02d", all % 60)
    }

    var title: String { String(format: AppLocalized("Voice message, %@"), Self.spoken(seconds)) }

    /// Why a recording has no words, or an answer no voice (docs/app.md, "Voice messages").
    static func reason(_ code: String) -> String {
        switch code {
        case "silent": return AppLocalized("Nothing was heard in this recording.")
        case "none": return AppLocalized("No model for this is chosen. Choose one under Models.")
        case "key": return AppLocalized("The service did not accept its key. Check it under Models.")
        case "model": return AppLocalized("The service does not have the chosen model. Choose another one under Models.")
        case "busy": return AppLocalized("The service has too much to do right now.")
        case "timeout": return AppLocalized("The service took too long.")
        case "unreachable": return AppLocalized("The service cannot be reached.")
        case "too_large": return AppLocalized("The recording is too long for the service.")
        case "gone": return AppLocalized("The recording is no longer there.")
        case "restart": return AppLocalized("Puck was restarted in between.")
        case "stopped": return AppLocalized("Stopped before it was turned into words.")
        default: return AppLocalized("The service could not do it.")
        }
    }
}

// MARK: - The rows in the store

@MainActor
enum NanoMuseVoiceRows {
    /// The row is read, changed and written, and every open chat that shows it is told.
    /// False when there is no such voice message here, or nothing changed.
    @discardableResult
    static func change(_ mid: String, _ edit: (inout NanoMuseVoiceNote) -> Void) async -> Bool {
        guard let (row, note) = await find(mid) else { return false }
        var next = note
        edit(&next)
        guard next != note else { return false }
        await ChatStore.shared.updateMessageParts(messageId: row.id, parts: [.text(next.row)])
        NanoMuseServerChat.shared.show(next, session: row.sessionId)
        return true
    }

    static func find(_ mid: String) async -> (row: RawMessage, note: NanoMuseVoiceNote)? {
        // A row written here has its id in capitals, one that came down in small letters.
        for id in [mid, mid.uppercased()] {
            if let row = await ChatStore.shared.loadSingleMessage(id: id) {
                return NanoMuseVoiceNote(row).map { (row, $0) }
            }
        }
        return nil
    }

    /// The recording is deleted: the file goes from this phone, the words stay.
    static func removeRecording(_ mid: String) async {
        guard let (row, note) = await find(mid) else { return }
        if let file = NanoMuseSync.resolveLocalMediaURL(note.path, sessionId: row.sessionId) { try? FileManager.default.removeItem(at: file) }
        await change(mid) { $0.gone = true }
    }

    /// The recording as a file here; fetched from the relay when this phone does not have it.
    static func file(_ note: NanoMuseVoiceNote, session: String) async throws -> URL {
        if let here = NanoMuseSync.resolveLocalMediaURL(note.path, sessionId: session) { return here }
        guard !note.sha.isEmpty, !note.gone, let blob = try await NanoMuseRelayMedia.getBlob(note.sha), !blob.data.isEmpty else {
            throw NanoMuseVoiceFailure(code: "gone")
        }
        let folder = AIChatViewModel.minisUploadsDir(for: session)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let to = folder.appendingPathComponent(note.name)
        try blob.data.write(to: to, options: .atomic)
        return to
    }
}

/// Something about a voice did not work; `code` as in `NanoMuseVoiceNote.reason`.
/// `detail`: the service's own word, "" when it gave none.
struct NanoMuseVoiceFailure: LocalizedError {
    let code: String
    var detail = ""
    var errorDescription: String? { NanoMuseVoiceNote.reason(code) }
}

extension NanoMuseVoiceFailure {
    /// What the server answered to `voice.speak`; anything but a word about the voice is the way there.
    init(_ error: HubError) {
        let voice = error.code.hasPrefix("voice_")
        self.init(code: voice ? String(error.code.dropFirst(6)) : "unreachable", detail: voice ? error.message : "")
    }
}
