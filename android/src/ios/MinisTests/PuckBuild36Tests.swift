import XCTest
@testable import Minis

/// The first conversation, the sign-in without a server, the Feed's hint and the texts about the old agent.
final class PuckBuild36Tests: XCTestCase {
    private func conversation(_ json: [String: Any]) throws -> NanoMuseFirstConversation {
        try JSONDecoder().decode(NanoMuseFirstConversation.self, from: JSONSerialization.data(withJSONObject: json))
    }

    func testTheOpeningAsksOnlyForANameThatIsMissing() throws {
        let asks = try conversation(["phase": "ask_user_name", "opening": "user", "chips": ["Pip", "Wren"]]).lines(name: "Puck")
        XCTAssertEqual(asks.count, 2)
        XCTAssertTrue(asks[0].contains("Puck"))
        XCTAssertEqual(asks[1], AppLocalized("Before we start, what should I call you?"))
        XCTAssertEqual(try conversation(["phase": "ask_agent_name", "opening": "agent"]).lines(name: "Puck").last,
                       AppLocalized("Before we start, what would you like to call me?"))
        for phase in ["none", "done"] { XCTAssertEqual(try conversation(["phase": phase, "opening": "none"]).lines(name: "Puck"), []) }
    }

    func testNamesAreOfferedOnlyWhileOneIsChosen() throws {
        XCTAssertEqual(try conversation(["phase": "ask_agent_name", "chips": ["Pip", "Wren"]]).names, ["Pip", "Wren"])
        for phase in ["ask_user_name", "named", "done"] { XCTAssertEqual(try conversation(["phase": phase, "chips": ["Pip"]]).names, []) }
    }

    func testAnOlderServerHasNoFirstConversation() throws {
        var rooms: [String: Any] = [
            "stamp": "s", "tasks": ["waiting": [], "running": [], "planned": [], "done": []],
            "ideas": ["ideas": [], "answered": []], "triggers": ["items": []], "posts": [],
        ]
        XCTAssertNil(try XCTUnwrap(NanoMuseServerRoomsData.parse(rooms)).firstrun)
        rooms["firstrun"] = ["phase": "done", "opening": "none", "chips": [String]()] as [String: Any]
        XCTAssertEqual(try XCTUnwrap(NanoMuseServerRoomsData.parse(rooms)).firstrun?.phase, "done")
    }

    func testAccountEventsAreWords() {
        for kind in ["docs.put:plan", "sign_in.code", "sign_out.all", "providers.on", "sync.media.on", "pool.set"] {
            let words = NanoMuseAccountSections.words(kind)
            XCTAssertFalse(words.contains(kind.prefix(4)) && words.contains(":"), words)
        }
        XCTAssertEqual(NanoMuseAccountSections.words("docs.put:plan"), AppLocalized("Notes, goals and routines synced"))
        XCTAssertEqual(NanoMuseAccountSections.words("something_new.here"), "something new here")
    }

    /// Nobody reads the name of the app this one is built on, or of the Linux it no longer has.
    func testOldNamesAreGone() throws {
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        let top = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: root.appendingPathComponent("Localizable.xcstrings"))) as? [String: Any])
        let allowed = ["Based on OpenMinis", "Muse is a trademark", "Earlier versions of Puck had a Linux system"]
        let old = try NSRegularExpression(pattern: "\\b(Minis|OpenMinis|Muse|iSH)\\b|/var/minis")
        for (key, entry) in try XCTUnwrap(top["strings"] as? [String: [String: Any]]) where !allowed.contains(where: key.hasPrefix) {
            for (language, local) in entry["localizations"] as? [String: [String: Any]] ?? [:] {
                let value = (local["stringUnit"] as? [String: Any])?["value"] as? String ?? ""
                XCTAssertNil(old.firstMatch(in: value, range: NSRange(value.startIndex..., in: value)), "[\(language)] \(value.prefix(90))")
            }
        }
        let commands = root.appendingPathComponent("NativeOffloads")
        for name in try FileManager.default.contentsOfDirectory(atPath: commands.path) where name.hasSuffix(".m") {
            let text = try String(contentsOf: commands.appendingPathComponent(name), encoding: .utf8)
            for word in ["enable Minis", "Devices > Minis", "Notifications > Minis"] { XCTAssertFalse(text.contains(word), "\(name): \(word)") }
        }
    }

    /// Every language says what each permission is for; a key without its text here would show the English one.
    func testPermissionTextsAreCompleteAndTrue() throws {
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        let info = try XCTUnwrap(NSDictionary(contentsOf: root.appendingPathComponent("Info.plist")) as? [String: Any])
        let keys = Set(info.keys.filter { $0.hasSuffix("UsageDescription") })
        for language in ["de", "en", "es", "fr", "ja", "ko", "ru", "zh-Hans", "zh-Hant"] {
            let texts = try XCTUnwrap(NSDictionary(contentsOf: root.appendingPathComponent("\(language).lproj/InfoPlist.strings")) as? [String: String])
            XCTAssertEqual(Set(texts.keys.filter { $0.hasSuffix("UsageDescription") }), keys, language)
        }
        for (key, value) in info where keys.contains(key) { XCTAssertFalse("\(value)".contains("session history"), key) }
        // Places come by the events of iOS (PuckPlaces); Puck never follows the iPhone.
        XCTAssertFalse(keys.contains("NSLocationAlwaysUsageDescription"))
        XCTAssertFalse(try XCTUnwrap(info["UIBackgroundModes"] as? [String]).contains("location"))
    }

    func testACodeAskedForSurvivesARestartUntilItEnds() throws {
        let name = "PuckBuild36Tests.code"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: name))
        defer { defaults.removePersistentDomain(forName: name) }
        let sent = Date(timeIntervalSince1970: 1_000_000)
        let pending = NanoMusePendingCode(relay: "https://a.example", identifier: "kim@example.com", sentAt: sent)
        func kept(_ relay: String, _ seconds: TimeInterval) -> NanoMusePendingCode? {
            NanoMusePendingCode.current(relay: relay, now: sent.addingTimeInterval(seconds), defaults)
        }
        pending.save(defaults)
        XCTAssertEqual(kept("https://a.example", 599), pending)
        XCTAssertEqual(pending.wait(now: sent.addingTimeInterval(20)), 40)
        XCTAssertEqual(pending.wait(now: sent.addingTimeInterval(300)), 0)
        // Ended, or another server's: not offered, and the address is not kept either.
        for (relay, seconds) in [("https://a.example", 600.0), ("https://b.example", 5), ("https://a.example", -5)] {
            pending.save(defaults)
            XCTAssertNil(kept(relay, seconds))
            XCTAssertNil(kept("https://a.example", 5))
        }
    }
}
