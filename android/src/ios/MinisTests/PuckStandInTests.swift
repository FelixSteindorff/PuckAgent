import XCTest
@testable import Minis

/// A model at home that did not answer: what the phone says, keeps and sends.
@MainActor
final class PuckStandInTests: XCTestCase {
    private let names = ["model": "small{other}", "other": "big"]
    private let sentences = ["{model} at home does not answer right now.", "This is too long for {model} at home.",
                             "{model} at home refused the request.", "{model} at home is no longer set up."]
        .map { $0 + " {other} on the internet could answer, but was not asked: you have not allowed that." }

    func testTheReasonIsSaidWithTheNamesInIt() throws {
        for sentence in sentences {
            let words = try XCTUnwrap(PuckStandIn.words(["error": "home_only", "say": sentence, "names": names]))
            XCTAssertTrue(words.contains("small{other}") && words.contains("big"), words)
            XCTAssertFalse(words.contains("{model}"))
        }
        XCTAssertNil(PuckStandIn.words(["error": "provider", "say": sentences[0]]))
        XCTAssertNil(PuckStandIn.words(["error": "home_only", "text": "from another server"]))
    }

    func testTheSentencesAreInEveryLanguage() throws {
        for code in ["de", "es", "fr", "ja", "ko", "ru", "zh-Hans", "zh-Hant"] {
            let path = try XCTUnwrap(Bundle.main.path(forResource: code, ofType: "lproj"))
            let bundle = try XCTUnwrap(Bundle(path: path))
            for sentence in sentences + ["Allow this time", "Always allow", "Answered by {model}, because {instead} did not answer"] {
                XCTAssertNotEqual(bundle.localizedString(forKey: sentence, value: sentence, table: nil), sentence, code)
            }
        }
    }

    func testWhatWasAllowedStaysWithThatAttempt() throws {
        var message = NanoMuseServerOutbox.Message(mid: "m", account: "a", session: "s", text: "hello", language: "en", createdAt: Date(timeIntervalSince1970: 1))
        // from an app before this one: nothing is said of either
        let old = try JSONDecoder().decode(NanoMuseServerOutbox.Message.self, from: JSONEncoder().encode(message))
        XCTAssertNil(old.internet)
        XCTAssertNil(old.held)
        message.internet = true
        message.held = true
        XCTAssertEqual(try JSONDecoder().decode(NanoMuseServerOutbox.Message.self, from: JSONEncoder().encode(message)), message)
    }

    func testAWaitingRoutineSaysWhy() throws {
        func facts(_ held: String) throws -> [String] {
            let json = #"{"id":"r","kind":"routine","title":"News","state":"queued"\#(held)}"#
            return NanoMuseNowView.facts(try JSONDecoder().decode(NanoMuseServerTask.self, from: Data(json.utf8)))
        }
        XCTAssertTrue(try facts(#","held":true"#).contains(AppLocalized("Waits for its model")))
        XCTAssertTrue(try facts("").contains(AppLocalized("Next in line")))
    }
}
