import XCTest
@testable import Minis

/// The public sources live on the server (`/v1/me/watches`); what the phone followed itself is handed over.
@MainActor
final class NanoMusePublicWatchesTests: XCTestCase {
    private var defaults: UserDefaults!
    private var steps: [[String: Any]] = []
    private var answer: [String: Any] = [:]
    private var failure: Error?
    private var owner = "a"

    override func setUp() async throws {
        defaults = UserDefaults(suiteName: "watches-tests")
        defaults.removePersistentDomain(forName: "watches-tests")
        steps = []; answer = [:]; failure = nil; owner = "a"
    }

    private func watches() -> NanoMusePublicWatches {
        NanoMusePublicWatches(ask: { [self] step in
            if let step { steps.append(step) }
            if let failure { throw failure }
            return answer
        }, defaults: defaults, owner: { [self] in owner })
    }

    private func store(_ rows: [[String: Any]], enabled: Bool = true) throws {
        let data = try JSONSerialization.data(withJSONObject: ["enabled": enabled, "revision": 7, "rows": rows])
        defaults.set(data, forKey: NanoMusePublicWatches.storage)
    }

    private let row: [String: Any] = ["id": "x1", "kind": "github_repo", "target": "sample/draw", "label": "sample/draw", "status": "active", "origin": "chat", "seen": ["k"]]
    private var feed: [String: Any] { ["id": "x2", "kind": "feed", "target": "https://example.org/n", "label": "n", "status": "paused"] }

    func testTheListIsHandedOverAndGoesOnlyWhenTheServerHasIt() async throws {
        try store([row, feed, ["id": "gone", "status": "dismissed"]])
        let model = watches()
        XCTAssertEqual(model.kept.count, 2)

        failure = NanoMuseCloudError(code: "too_old", message: "", status: 404)
        await model.handOver()
        XCTAssertEqual(model.obstacle, .tooOld)
        XCTAssertNotNil(defaults.data(forKey: NanoMusePublicWatches.storage), "an older server: everything stays")
        await model.handOver()
        XCTAssertEqual(steps.count, 1, "not again at once")

        failure = nil
        answer = ["enabled": true, "revision": "r", "watches": []]
        await model.handOver(now: true)
        XCTAssertEqual(model.kept.count, 2, "an answer without a word about each proves nothing")

        answer["results"] = ["taken", "full"]
        await model.handOver(now: true)
        XCTAssertEqual(model.kept.map(\.target), ["https://example.org/n"])
        let sent = try XCTUnwrap(steps.last?["watches"] as? [[String: Any]])
        XCTAssertEqual(sent.count, 2)
        XCTAssertNil(sent[0]["seen"], "what was read here stays here")

        answer["results"] = ["known"]
        await model.handOver(now: true)
        XCTAssertTrue(model.kept.isEmpty)
        XCTAssertNil(defaults.data(forKey: NanoMusePublicWatches.storage))
        let count = steps.count
        await model.handOver(now: true)
        XCTAssertEqual(steps.count, count, "nothing left to say")
    }

    func testAListThatWasOffDoesNotStartLookingThere() throws {
        let given = NanoMuseWatchHandover.given(["enabled": false, "rows": [row, feed]])
        XCTAssertEqual(given.map { $0["status"] as? String }, ["paused", "paused"])
    }

    func testAnotherAccountMeanwhileLosesNothing() async throws {
        try store([row])
        let model = NanoMusePublicWatches(ask: { [self] _ in
            owner = "b"
            return ["watches": [], "results": ["taken"]]
        }, defaults: defaults, owner: { [self] in owner })
        await model.handOver()
        XCTAssertNotNil(defaults.data(forKey: NanoMusePublicWatches.storage))
    }

    func testAChangeCarriesTheRevisionAndSaysWhenItWasRefused() async {
        let model = watches()
        let early = await model.edit(["enabled": false])
        XCTAssertFalse(early, "nothing is changed before the list was seen")
        answer = ["enabled": true, "revision": "r1", "watches": [["id": "s", "kind": "github_repo", "target": "a/b", "label": "a/b", "status": "active", "last_checked": "2026-11-05T08:30+01:00"]]]
        await model.load()
        XCTAssertNotNil(model.rows.first?.lastChecked)
        answer["error"] = ""
        let ok = await model.edit(["watch_id": "s", "action": "pause"])
        XCTAssertTrue(ok)
        XCTAssertEqual(steps.last?["revision"] as? String, "r1")
        XCTAssertEqual(steps.last?["op"] as? String, "edit")
        answer["error"] = "changed"
        let refused = await model.edit(["watch_id": "s", "action": "pause"])
        XCTAssertFalse(refused)
        XCTAssertNil(model.obstacle)
    }
}
