import XCTest
@testable import Minis

/// The questions of the server in the app's language (Resources/reasons.json).
final class PuckReasonsTests: XCTestCase {
    private func said(_ text: String, _ language: String = "de") throws -> String {
        try XCTUnwrap(PuckReasons.shared).said(text, in: language)
    }

    func testAReasonIsSaidInTheLanguageOfTheApp() throws {
        XCTAssertEqual(try said("it runs a command"), "es führt einen Befehl aus")
        XCTAssertEqual(try said("it runs a command", "en"), "it runs a command")
        XCTAssertEqual(try said("it runs a command", "fr"), "it runs a command", "no words in French yet")
        XCTAssertEqual(try said("it buys or books", "zh-Hans"), try said("it buys or books", "zh"))
        XCTAssertNotEqual(try said("it buys or books", "zh-Hant"), "it buys or books")
    }

    func testWhatIsFilledInStays() throws {
        XCTAssertEqual(try said("'homelab__mail_senden' is in always_ask_tools"), "homelab__mail_senden steht auf deiner Liste „Immer fragen“")
        XCTAssertEqual(try said("command looks dangerous: recursive force delete"), "gefährlicher Befehl: löscht Ordner samt Inhalt ohne Nachfrage")
        XCTAssertEqual(try said("Routine: {title} am Montag"), "Routine: {title} am Montag")
        XCTAssertEqual(try said("Working on your goal: 10 km laufen"), "Arbeitet an deinem Ziel: 10 km laufen")
    }

    func testSeveralReasonsInOneText() throws {
        XCTAssertEqual(try said("command looks dangerous: privilege escalation (sudo)\nit deletes for good or can do damage"),
                       "gefährlicher Befehl: verlangt Verwalterrechte (sudo)\nes löscht endgültig oder kann Schaden anrichten")
        let typed = "this types and submits in one step; the text goes out (a message, a search, an order) before anyone sees the screen"
        XCTAssertEqual(try said("it runs a command; " + typed), "es führt einen Befehl aus; " + (try said(typed)))
        XCTAssertNotEqual(try said(typed), typed)
    }

    /// The everyday words of a question (nanomuse/server/ask_note.py) come finished; a mail stands in
    /// the step, the reasons above it, and neither is said twice.
    func testTheEverydayWordsAreNotTranslatedOrRepeated() throws {
        for words in ["Puck möchte mit dem Dienst Homelab eine Mail senden.", "Nicht im Adressbuch: ben@example.com.", "An anna@example.com.\nBetreff: „Freitag“."] {
            XCTAssertEqual(try said(words), words)
        }
        let row = try JSONDecoder().decode(NanoMuseServerTask.self, from: Data(#"""
        {"id": "ap_1", "kind": "approval", "title": "send_email to=anna@example.com", "whole": "An anna@example.com.\nBetreff: „Freitag“.\n\nUm sieben?",
         "detail": "ben@example.com is not in the address book\nit runs a command"}
        """#.utf8))
        let step = PuckServerApprovals.preview(row).components(separatedBy: "\n").filter { !$0.isEmpty }
        let why = try said(XCTUnwrap(row.detail)).components(separatedBy: "\n")
        XCTAssertEqual(why.last, "es führt einen Befehl aus")
        XCTAssertEqual(why.count, 2)
        XCTAssertTrue(Set(step).isDisjoint(with: why))
        XCTAssertFalse(step.contains { $0.contains("send_email") }, "the technical line is not there beside the mail")
    }

    func testAPersonsOwnWordsStay() throws {
        XCTAssertEqual(try said("Senden nur mit meiner Zustimmung"), "Senden nur mit meiner Zustimmung")
        XCTAssertEqual(try said("Räum auf; dann ruf an\n\nDanke"), "Räum auf; dann ruf an\n\nDanke")
        XCTAssertEqual(try said(""), "")
    }
}
