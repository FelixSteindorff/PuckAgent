// The server writes the Feed. What stays here is whether a card an earlier version prepared
// from a chat may still be shown.
import CryptoKit
import Foundation

@MainActor
enum NanoMuseFeedWriter {
    private typealias Signal = NanoMuseFeedPreparation.Signal
    private static var generation = UUID()
    private static var switching = false

    static var accountEpoch: UUID? { switching ? nil : generation }

    static func accountChanging(_ changing: Bool) {
        switching = changing
        NanoMuseFeedChatIndex.invalidate()
        generation = UUID()
    }

    private static func digest(_ value: String) -> String {
        let canonical = value.precomposedStringWithCanonicalMapping.lowercased().split(whereSeparator: \.isWhitespace).joined(separator: " ")
        return SHA256.hash(data: Data(canonical.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// Read only the bounded part used by the prompt, under the existing private memory folder.
    private static func notes(day: Date) -> [Signal] {
        var signals: [Signal] = []
        var contents = Set<String>()
        func add(_ filename: String, limit: Int, daysAgo: Int?) {
            let file = NanoMuseDirs.memory.appendingPathComponent(filename)
            guard let values = try? file.resourceValues(forKeys: [.isRegularFileKey, .isSymbolicLinkKey]),
                  values.isRegularFile == true, values.isSymbolicLink != true,
                  let handle = try? FileHandle(forReadingFrom: file) else { return }
            defer { try? handle.close() }
            // memory_write prepends a timestamp comment and the newest entry. Read from the
            // beginning and discard a truncated final line instead of treating it as evidence.
            let byteLimit = 12_288
            guard let data = try? handle.read(upToCount: byteLimit + 1) else { return }
            var lines = String(decoding: data.prefix(byteLimit), as: UTF8.self).components(separatedBy: .newlines)
            if data.count > byteLimit { lines.removeLast() }
            var count = 0
            for line in lines {
                let text = String(line.trimmingCharacters(in: .whitespaces).prefix(400))
                guard (6...400).contains(text.count), !text.hasPrefix("#"), !text.hasPrefix("<!--"),
                      !text.hasPrefix("```"), !text.contains("{{vault:") else { continue }
                // Keep later corrections even beyond the normal excerpt limit.
                let correction = daysAgo != nil && NanoMuseFeedPreparation.isClosed(text)
                guard count < limit || correction else { continue }
                let version = digest(text.trimmingCharacters(in: CharacterSet(charactersIn: "-*• ")))
                guard contents.insert(version).inserted else { continue }
                signals.append(Signal(id: filename, version: version, label: filename, text: text, timely: daysAgo != nil, daysAgo: daysAgo))
                if !correction { count += 1 }
            }
        }
        for offset in 0..<7 {
            if let date = Calendar.current.date(byAdding: .day, value: -offset, to: day) {
                add(NanoMuseDay.key(date) + ".md", limit: 4, daysAgo: offset)
            }
        }
        add("USER.md", limit: 6, daysAgo: nil)
        add("GLOBAL.md", limit: 6, daysAgo: nil)
        return signals
    }

    private static func chatSignals(at now: Date) async -> [Signal] {
        let epoch = NanoMuseFeedChatIndex.epoch
        let refs = NanoMuseFeedChatIndex.references(now: now)
        guard !switching, !refs.isEmpty else { return [] }
        let turns = await ChatStore.shared.nmFeedTurns(refs)
        guard !switching, epoch == NanoMuseFeedChatIndex.epoch else { return [] }
        guard refs == NanoMuseFeedChatIndex.references(now: now) else { return [] }
        return NanoMuseFeedChatContext.outstanding(turns, now: now).map { item in
            let due = NanoMuseDay.key(item.due)
            let text = [item.request, item.update].compactMap { $0 }.joined(separator: "\n")
            return Signal(id: item.ref.session, version: digest([item.ref.session, item.ref.message, item.revision, due, text].joined(separator: "\n")),
                          label: AppLocalized("Chat"), text: text, timely: true, role: .chat, eventDay: due)
        }
    }

    static func liveChatKeys() async -> Set<String> {
        guard !switching, let sid = NanoMuseFeedFlow.sessionId, !SessionLockStore.shared.isLocked(sid),
              await ChatStore.shared.getMemoryEnabled(sessionId: sid) else { return [] }
        let now = Date()
        let chats = await chatSignals(at: now)
        guard !chats.isEmpty, !switching, NanoMuseFeedFlow.sessionId == sid, !SessionLockStore.shared.isLocked(sid) else { return [] }
        let pairs = NanoMuseFeedPreparation.candidates(primaries: chats, notes: notes(day: now), seen: [], limit: Int.max)
        return Set(pairs.map(\.key))
    }
}
