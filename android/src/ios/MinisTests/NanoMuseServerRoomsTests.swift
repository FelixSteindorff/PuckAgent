import XCTest
@testable import Minis

final class NanoMuseServerRoomsTests: XCTestCase {
    private func task(_ json: String) throws -> NanoMuseServerTask {
        try JSONDecoder().decode(NanoMuseServerTask.self, from: Data(json.utf8))
    }

    func testTheRoomsAreReadAndDamagedEntriesLeftOut() throws {
        let data = NanoMuseServerRoomsData.parse([
            "stamp": "s1",
            "tasks": ["waiting": [["id": "c1", "kind": "approval", "title": "Send"], ["title": "no id"], 3], "done": []],
            "ideas": ["ideas": [["id": "i1", "title": "Compare trains"]], "answered": ["cat:a", 4], "busy": false],
            "triggers": ["items": [["id": "t1", "kind": "event", "lead_minutes": 30, "match": "review"]], "available": ["mail": true]],
            "posts": [["id": "p1", "title": "One", "body": "Text"]],
        ])
        XCTAssertEqual(data?.tasks.waiting.items.map(\.id), ["c1"])
        XCTAssertEqual(data?.tasks.running.items.count, 0, "a list an older server does not send")
        XCTAssertEqual(data?.ideas.answered.items, ["cat:a"])
        XCTAssertEqual(data?.triggers.items.items.first?.lead_minutes, 30)
        XCTAssertEqual(data?.posts.items.count, 1)
    }

    @MainActor
    func testThePlanSaysWhatWaits() {
        XCTAssertEqual(NanoMuseServerPlan.parse(#"{"goals":[],"routines":[],"rooms":{"stamp":"s","waiting":2}}"#).rooms?.waiting, 2)
        XCTAssertNil(NanoMuseServerPlan.parse(#"{"goals":[],"routines":[]}"#).rooms, "an older server")
    }

    func testAnEventRoutineSaysItsNameAndWhenItRuns() throws {
        let data = NanoMuseServerRoomsData.parse([
            "stamp": "s1", "tasks": [:], "ideas": [:], "posts": [],
            "triggers": ["items": [
                ["id": "t1", "kind": "watch", "title": "", "status": "paused", "text": "My own words", "match": ""],
                ["id": "t2", "kind": "event", "title": "Briefing", "status": "active", "text": "Brief me", "lead_minutes": 30, "match": "review"],
                ["id": "t3", "kind": "mail", "text": "From an older server"],
            ], "available": ["watch": true]],
        ])
        let triggers = try XCTUnwrap(data?.triggers)
        let items = triggers.items.items
        XCTAssertEqual(items.map(\.name), [AppLocalized("Mail and calendar watch"), "Briefing", "From an older server"])
        XCTAssertEqual(items.map(\.paused), [true, false, false])
        XCTAssertTrue(items[0].detail.hasPrefix(AppLocalized("Paused")))
        XCTAssertTrue(items[1].when.contains("30") && items[1].when.contains("review"))
        XCTAssertFalse(triggers.suggestsWatch, "a paused one is there already")
        XCTAssertTrue(NanoMuseServerRoomsData.Triggers(items: .init(), available: ["watch": true]).suggestsWatch)
        XCTAssertFalse(NanoMuseServerRoomsData.Triggers(items: .init(), available: ["watch": false]).suggestsWatch)
        let body = NanoMuseEventChoice(kind: "event", match: " review ", lead: 45).body(name: "", text: "Brief me")
        XCTAssertEqual(body["op"] as? String, "trigger_new")
        XCTAssertEqual(body["match"] as? String, "review")
        XCTAssertEqual(body["lead_minutes"] as? Int, 45)
    }

    func testEachRowOffersWhatTheOtherDevicesOffer() throws {
        XCTAssertEqual(try task(#"{"id":"c","kind":"approval","state":"waiting","thread":"main","chat":"main"}"#).acts, [.allow, .decline, .openChat])
        XCTAssertEqual(try task(#"{"id":"q","kind":"question","state":"waiting","thread":"main","chat":"main"}"#).acts, [.answer])
        XCTAssertEqual(try task(#"{"id":"r","kind":"chat","state":"running","thread":"main","chat":"main"}"#).acts, [.stop, .openChat])
        XCTAssertEqual(try task(#"{"id":"e","kind":"chat","state":"elsewhere","thread":"main","chat":"main"}"#).acts, [.openChat])
        XCTAssertEqual(try task(#"{"id":"o","kind":"routine","state":"planned","routine_id":"r","repeat":"daily 09:00"}"#).acts, [.runNow, .pause])
        XCTAssertEqual(try task(#"{"id":"m","kind":"reminder","state":"paused","routine_id":"r"}"#).acts, [.resume, .delete])
        XCTAssertEqual(try task(#"{"id":"s","kind":"step","state":"planned","goal_id":"g"}"#).acts, [.workNow, .showGoal])
        XCTAssertEqual(try task(#"{"id":"d","kind":"chat","state":"done","thread":"hidden","chat":""}"#).acts, [], "a chat that is not synced has no way in")
        let answer = try task(#"{"id":"c","kind":"approval"}"#).change(.decline)
        XCTAssertEqual(answer?["op"] as? String, "approval_decide")
        XCTAssertEqual(answer?["approved"] as? Bool, false)
    }

    @MainActor
    func testStopNamesTheRunOfItsRowAndSaysWhenThatIsOver() throws {
        let stop = try task(#"{"id":"run:main","kind":"chat","state":"running","thread":"main","at":"2027-01-01T08:00:00.123+00:00"}"#).change(.stop)
        XCTAssertEqual(stop as? [String: String], ["op": "task_stop", "thread": "main", "at": "2027-01-01T08:00:00.123+00:00"])
        let over = NanoMuseCloudError(code: "gone", message: "", status: 410, refusal: .init(reason: "over"))
        XCTAssertEqual(NanoMuseServerRooms.words(over), AppLocalized("This task is already over."))
        let answered = NanoMuseCloudError(code: "gone", message: "", status: 410, refusal: .init(reason: "answered"))
        XCTAssertEqual(NanoMuseServerRooms.words(answered), AppLocalized("This has been answered already, perhaps on another device."))
    }

    @MainActor
    func testAnEventIsNamedInTheAppsLanguage() throws {
        XCTAssertEqual(NanoMuseNowView.name(try task(#"{"id":"e","kind":"event","title":"New mail: Rent: March"}"#)), AppLocalized("New mail") + ": Rent: March")
        XCTAssertEqual(NanoMuseNowView.name(try task(#"{"id":"c","kind":"chat","title":"New mail: x"}"#)), "New mail: x", "your own words stay")
    }

    @MainActor
    func testADayWithoutATimeIsSaidWithoutOne() throws {
        let row = try task(#"{"id":"g","kind":"step","state":"waiting_for","at":"2099-01-05"}"#)
        let day = try XCTUnwrap(NanoMuseServerRooms.day("2099-01-05"))
        XCTAssertEqual(Calendar.current.component(.day, from: day), 5)
        XCTAssertTrue(NanoMuseNowView.facts(row).joined().contains(day.formatted(date: .abbreviated, time: .omitted)))
        XCTAssertFalse(NanoMuseNowView.facts(row).joined().contains(":"))
    }

    @MainActor
    func testARoutineIsCalledByItsName() {
        let plan = NanoMuseServerPlan.parse(#"{"goals":[],"routines":[{"id":"a","text":"Look: at much","title":"Look"},{"id":"b","text":"Old"}]}"#)
        XCTAssertEqual(plan.routines.map(\.name), ["Look", "Old"])
    }

    func testTheGermanIdeasFollowTheEnglishOnes() throws {
        struct File: Decodable { struct Section: Decodable { let id: String; let ideas: [Row] }; struct Row: Decodable, Equatable { let id: String; let kind: String; let time: String?; let category: String? }; let sections: [Section] }
        func rows(_ name: String) throws -> [File.Row] {
            let url = try XCTUnwrap(Bundle.main.url(forResource: name, withExtension: "json"))
            return try JSONDecoder().decode(File.self, from: Data(contentsOf: url)).sections.flatMap(\.ideas)
        }
        XCTAssertEqual(try rows("ideas.de"), try rows("ideas.en"))
    }

    func testASearchGoesThroughEveryShelf() {
        let files = [NanoMuseServerFile(path: "out/trains.md", name: "trains.md", kind: "artifact"),
                     NanoMuseServerFile(path: "a.png", name: "a.png", kind: "media", thread_title: "Night Trains"),
                     NanoMuseServerFile(path: "b.html", name: "b.html", kind: "space", starred: true)]
        XCTAssertEqual(NanoMuseServerFile.shown(files, shelf: "media", query: "").map(\.name), ["a.png"])
        XCTAssertEqual(NanoMuseServerFile.shown(files, shelf: "starred", query: "").map(\.name), ["b.html"])
        XCTAssertEqual(NanoMuseServerFile.shown(files, shelf: "space", query: " trains ").count, 2)
    }

    @MainActor
    func testAnsweredBuiltInIdeasStayAway() {
        let sections = NanoMuseIdeas.load()
        guard let first = sections.first?.ideas.first else { return XCTFail("no built-in ideas") }
        let left = NanoMuseServerIdeasRoom.open(sections, answered: ["cat:" + first.id])
        XCTAssertFalse(left.flatMap(\.ideas).contains { $0.id == first.id })
        let few = NanoMuseServerIdeasRoom.first(5, of: left)
        XCTAssertEqual(few.count, 5)
        XCTAssertEqual(few.first?.id, left.first?.ideas.first?.id)
        XCTAssertEqual(Set(few.map(\.id)).count, 5)
    }

    func testTheAccentKeepsItsContrast() {
        func light(_ color: UIColor) -> Double {
            var (r, g, b, a): (CGFloat, CGFloat, CGFloat, CGFloat) = (0, 0, 0, 0)
            color.getRed(&r, green: &g, blue: &b, alpha: &a)
            let c = [r, g, b].map { v in Double(v) <= 0.03928 ? Double(v) / 12.92 : pow((Double(v) + 0.055) / 1.055, 2.4) }
            return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
        }
        func contrast(_ a: UIColor, _ b: UIColor) -> Double {
            let (x, y) = (max(light(a), light(b)), min(light(a), light(b)))
            return (x + 0.05) / (y + 0.05)
        }
        let dark = UIColor(red: 0.165, green: 0.165, blue: 0.18, alpha: 1)
        XCTAssertGreaterThan(contrast(NanoMuseTones.actionLight, UIColor(red: 0.945, green: 0.945, blue: 0.957, alpha: 1)), 4.5)
        XCTAssertGreaterThan(contrast(NanoMuseTones.actionDark, dark), 4.5)
        XCTAssertGreaterThan(contrast(.white, NanoMuseTones.actionLight), 4.5)
        XCTAssertGreaterThan(contrast(.white, NanoMuseTones.buttonDark), 4.5)
        XCTAssertGreaterThan(contrast(NanoMuseTones.waitingAmber, dark), 3)
    }
}
