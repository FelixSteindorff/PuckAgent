//
//  PuckReasons.swift
//  nanoMuse
//
//  Why Puck asks, in the language of the app. The server gives its reasons in English; the
//  translations are the web app's own, copied into Resources/reasons.json by
//  scripts/reasons_json.py. The same rules as web/src/i18n/index.ts (`localReason`,
//  `localLabel`). What is not known there, a person's own words above all, stays as it came.
//

import Foundation

struct PuckReasons: Decodable, Sendable {
    /// A sentence with gaps: found with `like`, said as `say`.
    struct Shape: Decodable, Sendable {
        var like: String
        var say: String
        var parts: [String]
        /// The parts that are such sentences themselves.
        var words: [String]?
    }

    var shapes: [Shape]
    var labels: [Shape]
    /// The English sentence, then the language, then the sentence in it.
    var words: [String: [String: String]]

    static let shared: PuckReasons? = Bundle.main.url(forResource: "reasons", withExtension: "json")
        .flatMap { try? Data(contentsOf: $0) }
        .flatMap { try? JSONDecoder().decode(PuckReasons.self, from: $0) }

    /// What a card says about its question, line by line, in the app's language.
    static func said(_ text: String) -> String {
        shared?.said(text, in: language) ?? text
    }

    /// The language on screen: the one chosen in the app, or the system's.
    static var language: String {
        let bundle = AppBundle.current.bundleURL
        if bundle.pathExtension == "lproj" { return bundle.deletingPathExtension().lastPathComponent }
        return AppBundle.current.preferredLocalizations.first ?? "en"
    }

    func said(_ text: String, in language: String) -> String {
        text.components(separatedBy: "\n").map { line($0, language) }.joined(separator: "\n")
    }

    /// One line. Over the hub several reasons come as one, with semicolons between them, and a
    /// reason may hold one itself: the longest known piece first.
    private func line(_ line: String, _ language: String) -> String {
        if let whole = sentence(line, language) { return whole }
        let pieces = line.components(separatedBy: "; ")
        guard pieces.count > 1 else { return line }
        var out: [String] = [], at = 0
        while at < pieces.count {
            var next = at + 1, words = pieces[at]
            for end in stride(from: pieces.count, to: at, by: -1) {
                if let known = sentence(pieces[at..<end].joined(separator: "; "), language) {
                    (next, words) = (end, known)
                    break
                }
            }
            out.append(words)
            at = next
        }
        return out.joined(separator: "; ")
    }

    private func sentence(_ text: String, _ language: String) -> String? {
        if words[text] != nil { return word(text, language) }
        for shape in shapes + labels {
            guard let found = Self.match(shape.like, text), found.count == shape.parts.count else { continue }
            var said = word(shape.say, language)
            // from the back, so that what is filled in is never searched for a gap
            let gaps = zip(shape.parts, found).compactMap { part, value in
                said.range(of: "{\(part)}").map { (range: $0, value: shape.words?.contains(part) == true ? word(value, language) : value) }
            }
            for gap in gaps.sorted(by: { $0.range.lowerBound > $1.range.lowerBound }) {
                said.replaceSubrange(gap.range, with: gap.value)
            }
            return said
        }
        return nil
    }

    private func word(_ english: String, _ language: String) -> String {
        guard let known = words[english] else { return english }
        if let own = known[language] { return own }
        if language.hasPrefix("zh"), let simplified = known["zh-Hans"] {
            return language == "zh-Hant" ? simplified.applyingTransform(StringTransform("Hans-Hant"), reverse: false) ?? simplified : simplified
        }
        return language.split(separator: "-").first.flatMap { known[String($0)] } ?? english
    }

    private static func match(_ pattern: String, _ text: String) -> [String]? {
        guard let regex = try? NSRegularExpression(pattern: pattern),
              let found = regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) else { return nil }
        return (1..<found.numberOfRanges).map { Range(found.range(at: $0), in: text).map { String(text[$0]) } ?? "" }
    }
}
