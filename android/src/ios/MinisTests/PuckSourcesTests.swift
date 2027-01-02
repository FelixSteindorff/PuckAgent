import XCTest
@testable import Minis

/// The page *Sources* and what goes by it (PuckSources.swift). The answer is the one of
/// `Connections.sources_view` on the server.
final class PuckSourcesTests: XCTestCase {
    private let answer: [String: Any] = [
        "groups": [
            ["id": "mail", "reach": "automatic", "sources": [
                ["id": "mail", "name": "", "reach": "on_request", "own": "on_request", "resting": ["Landlord", ""]],
            ]],
            ["id": "messages", "reach": "on_request", "sources": [
                ["id": "mcp:chats#messages", "name": "Chats", "reach": "on_request", "own": "group", "reads": false],
            ]],
            ["id": "phone", "reach": "off", "sources": [
                ["id": "phone.calendar", "name": "", "reach": "off", "own": "group"],
                ["id": "phone.photos", "name": "", "reach": "sometimes", "own": "group"],
            ]],
            ["id": "other", "reach": "automatic", "sources": [
                ["id": "mcp:chats", "name": "Chats", "reach": "automatic", "own": "group", "exceptions": ["old_archive"]],
            ]],
            ["id": "no level"],
        ],
        "taken": ["mail", "gone"],
    ]

    func testWhatTheServerSays() {
        let list = PuckSourceList(answer)
        XCTAssertEqual(list.groups.map(\.title), [AppLocalized("Mail"), AppLocalized("Private messages"), "iPhone", AppLocalized("Other services")])
        XCTAssertEqual(list.groups.flatMap(\.sources).map(\.title), [AppLocalized("Mailboxes"), "Chats", AppLocalized("Calendar and reminders"), "Chats"])
        XCTAssertEqual(list.groups[0].sources[0].own, .onRequest)
        XCTAssertNil(list.groups[3].sources[0].own)
        XCTAssertEqual(list.reach("phone.calendar"), .off)
        XCTAssertNil(list.reach("phone.photos"), "a level this app does not know is not shown as another one")
        XCTAssertEqual(list.taken.map(\.id), ["mail"])
        XCTAssertEqual(PuckSourceList([:]).groups, [])
    }

    /// A pick shows at once and stays usable; one request at a time, and a failed one shows what is saved.
    @MainActor
    func testPickingWhileItSaves() async throws {
        var asked: [String] = []
        var open: [CheckedContinuation<PuckSourceList, Error>] = []
        let saved = PuckSourceList(answer)
        let sources = PuckSources { action, args in
            guard action == "source.set" else { return saved }
            asked.append("\(args["id"] ?? "") \(args["reach"] ?? "")")
            return try await withCheckedThrowingContinuation { open.append($0) }
        }
        func until(_ done: () -> Bool) async throws {
            for _ in 0..<500 where !done() { try await Task.sleep(nanoseconds: 2_000_000) }
            XCTAssertTrue(done())
        }
        await sources.load()
        let first = Task { await sources.choose("group:mail", .off) }
        try await until { open.count == 1 }
        await sources.choose("mail", .off)
        await sources.choose("mail", nil)
        XCTAssertEqual(asked, ["group:mail off"])
        XCTAssertEqual(sources.picked["group:mail"], .some(.some(.off)))
        XCTAssertEqual(sources.picked["mail"], .some(.none))
        open[0].resume(throwing: HubError(code: "timeout", message: ""))
        try await until { open.count == 2 }
        XCTAssertEqual(asked, ["group:mail off", "mail group"])
        XCTAssertNotNil(sources.failure)
        XCTAssertNil(sources.picked["group:mail"])
        XCTAssertEqual(sources.list, saved)
        open[1].resume(returning: saved)
        await first.value
        XCTAssertTrue(sources.picked.isEmpty)
        XCTAssertNil(sources.failure)
    }

    func testWhatIsSaidBesidesTheLevel() {
        let sources = PuckSourceList(answer).groups.flatMap(\.sources)
        XCTAssertEqual(sources[0].notes, String(format: AppLocalized("These routines rest because of it: %@."), "Landlord, " + AppLocalized("Mail and calendar watch")))
        XCTAssertTrue(sources[1].notes.contains(AppLocalized("This service does not say which of its tools read messages. They count under Other services.")))
        XCTAssertEqual(sources[2].notes, "")
        XCTAssertTrue(sources[3].notes.contains("old_archive"))
    }

    func testARoutineSaysThatItRests() throws {
        func detail(_ more: String) throws -> String {
            let json = #"{"id": "t", "kind": "mail", "title": "Landlord", "match": ""\#(more)}"#
            return try JSONDecoder().decode(NanoMuseServerRoomsData.Trigger.self, from: Data(json.utf8)).detail
        }
        let when = AppLocalized("On new mail")
        let rests = AppLocalized("Rests for %@: not read automatically. You can change that under Sources in the settings.")
        XCTAssertEqual(try detail(""), when)
        XCTAssertEqual(try detail(#", "rests": ["mail"]"#),
                       when + ". " + String(format: rests, AppLocalized("Mailboxes")))
        XCTAssertEqual(try detail(#", "status": "paused", "rests": ["mail"]"#), AppLocalized("Paused") + " · " + when)
    }

    @MainActor
    func testWithoutAServerTheLastAnswerCountsForTheCalendar() async {
        let key = "puck.sources.calendarShut"
        defer { UserDefaults.standard.removeObject(forKey: key) }
        UserDefaults.standard.removeObject(forKey: key)
        let open = await PuckSources.calendarIsAutomatic()
        XCTAssertTrue(open)
        UserDefaults.standard.set(NanoMuseAccountData.dirName(NanoMuseAccountData.shared.current), forKey: key)
        let shut = await PuckSources.calendarIsAutomatic()
        XCTAssertFalse(shut)
        UserDefaults.standard.set("another account", forKey: key)
        XCTAssertTrue(PuckSources.calendarWasAutomatic)
    }

    func testWhatTheIPhoneToldIsListedWithHowLongItStays() {
        let list = PuckSourceList(["groups": [["id": "phone", "reach": "automatic", "sources": [["id": "phone.shortcuts", "reach": "automatic", "own": "group", "kept": 3]]]],
                                   "keep": ["days": 30, "would_go": ["0": 3, "7": 1, "30": 0]]])
        XCTAssertEqual(list.groups[0].sources[0].kept, 3)
        XCTAssertEqual(list.groups[0].sources[0].title, AppLocalized("Shortcuts"))
        XCTAssertEqual(list.keep?.days, 30)
        XCTAssertEqual(list.keep?.question(7), AppLocalized("1 entry is older and is deleted at once."))
        XCTAssertEqual(list.keep?.question(0), String(format: AppLocalized("%lld entries are older and are deleted at once."), 3))
        XCTAssertNil(list.keep?.question(-1))
        XCTAssertNil(PuckSourceList(["groups": []]).keep)
    }
}
