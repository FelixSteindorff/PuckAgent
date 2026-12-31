//
//  PuckTable.swift
//  nanoMuse
//
//  A table of a message for the ear. Its rows are read one by one, and every cell after the first
//  says which column it stands in: "Monday, Rain: none, Wind: weak". A comma apart they were a list
//  of words nobody could place, and an empty cell moved all that followed one column up.
//

import Foundation

struct PuckTable: Equatable {
    var headers: [String]
    var rows: [[String]]
    var markdown: String

    /// The column names, as the first line says them.
    var names: String { AppLocalized("Table") + ": " + headers.filter { !$0.isEmpty }.joined(separator: ", ") }

    /// One row; what is empty is left out, the names say what is missing.
    func spoken(_ row: [String]) -> String {
        row.enumerated().compactMap { index, cell in cell.isEmpty ? nil : index == 0 ? cell : self.cell(cell, index) }.joined(separator: ", ")
    }

    /// A cell with its column's name.
    func cell(_ cell: String, _ column: Int) -> String {
        guard !cell.isEmpty, headers.indices.contains(column), !headers[column].isEmpty else { return cell }
        return headers[column] + ": " + cell
    }

    /// The table that begins at this line, and how many lines it takes.
    static func at(_ index: Int, in lines: [String]) -> (table: PuckTable, lines: Int)? {
        guard index + 1 < lines.count, lines[index].contains("|"), isRule(lines[index + 1]) else { return nil }
        let headers = cells(lines[index])
        guard headers.count == cells(lines[index + 1]).count else { return nil }
        var end = index + 2
        while end < lines.count, lines[end].contains("|"), !lines[end].trimmingCharacters(in: .whitespaces).isEmpty { end += 1 }
        return (PuckTable(headers: headers, rows: lines[(index + 2)..<end].map(cells), markdown: lines[index..<end].joined(separator: "\n")), end - index)
    }

    /// All tables of a message; what stands in a block of code is none.
    static func all(_ markdown: String) -> [PuckTable] {
        let lines = markdown.components(separatedBy: "\n")
        var found: [PuckTable] = [], fence: String?, index = 0
        while index < lines.count {
            let line = lines[index].trimmingCharacters(in: .whitespaces)
            if let open = fence {
                if line.hasPrefix(open), line.allSatisfy({ $0 == open.first }) { fence = nil }
            } else if line.hasPrefix("```") || line.hasPrefix("~~~") {
                fence = String(line.prefix(3))
            } else if let next = at(index, in: lines) {
                found.append(next.table)
                index += next.lines
                continue
            }
            index += 1
        }
        return found
    }

    private static func isRule(_ line: String) -> Bool {
        line.contains("|") && line.range(of: #"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$"#, options: .regularExpression) != nil
    }

    static func cells(_ line: String) -> [String] {
        var text = line.trimmingCharacters(in: .whitespaces).replacingOccurrences(of: "\\|", with: "\u{1}")
        if text.hasPrefix("|") { text.removeFirst() }
        if text.hasSuffix("|") { text.removeLast() }
        return text.components(separatedBy: "|").map {
            NanoMuseSpoken.plain(PuckLinks.naming($0.trimmingCharacters(in: .whitespaces)).replacingOccurrences(of: "\u{1}", with: "|"))
        }
    }

    /// The table alone on the screen, as its button in the message opens it.
    @MainActor
    func open() {
        NanoMuseTableViewerBus.shared.active = NanoMuseTableSnapshot(headers: headers, rows: rows, alignments: [], markdown: markdown)
    }

    @MainActor
    static func actions(_ markdown: String) -> [NanoMuseMessageAction] {
        guard markdown.contains("|") else { return [] }
        let tables = all(markdown)
        return tables.map { table in
            let title = AppLocalized("View table full screen")
            let which = table.headers.filter { !$0.isEmpty }.joined(separator: ", ")
            return NanoMuseMessageAction(title: tables.count > 1 ? title + ": " + which : title) { table.open() }
        }
    }
}
