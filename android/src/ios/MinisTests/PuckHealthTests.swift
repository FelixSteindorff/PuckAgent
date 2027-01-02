import XCTest
@testable import Minis

/// What the server hears of a night and of a workout.
@MainActor
final class PuckHealthTests: XCTestCase {
    private var folder: URL!
    private var health: PuckHealth!
    private var told: [PuckPhoneEvent] = []
    private let day = Date(timeIntervalSince1970: 1_800_000_000)

    override func setUp() async throws {
        folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        told = []
        health = again()
    }

    override func tearDown() async throws { try? FileManager.default.removeItem(at: folder) }

    private func again() -> PuckHealth {
        PuckHealth(url: folder.appendingPathComponent("health.json")) { [weak self] in self?.told.append($0) }
    }

    private func part(_ from: Double, _ to: Double) -> (start: Date, end: Date) { (day.addingTimeInterval(from * 3600), day.addingTimeInterval(to * 3600)) }

    func testANightIsCountedOnce() throws {
        // the watch and the phone saw the same hours, and there was a short break
        let night = try XCTUnwrap(PuckHealth.night([part(3, 6), part(-1, 2.5), part(0, 2), part(13, 14)]))
        XCTAssertEqual(night.minutes, 390)
        XCTAssertEqual(night.start, part(-1, 0).start)
        XCTAssertEqual(night.end, part(0, 6).end)
        XCTAssertNil(PuckHealth.night([part(13, 14)]), "a nap is no night")
        XCTAssertNil(PuckHealth.night([]))
    }

    func testALongerNightIsToldAgainAndTheSameOneNot() async throws {
        let first = try XCTUnwrap(PuckHealth.night([part(-1, 3)])), whole = try XCTUnwrap(PuckHealth.night([part(-1, 6.5)]))
        await health.slept(first, day, steps: nil, resting: nil)
        await health.slept(whole, day, steps: 8200, resting: 54.26)
        await again().slept(whole, day, steps: 8200, resting: 54)
        XCTAssertEqual(told.count, 2)
        let body = told[1].body
        XCTAssertEqual(body["source"] as? String, "phone.health")
        XCTAssertEqual(body["minutes"] as? Double, 450)
        XCTAssertEqual(body["resting"] as? Double, 54.3)
        XCTAssertNil(told[0].body["steps"])
        await again().slept(whole, day.addingTimeInterval(86_400), steps: nil, resting: nil)
        XCTAssertEqual(told.count, 3)
    }

    func testAWorkoutIsToldOnceAndOldOnesNever() async {
        for _ in 0..<2 { await health.worked("a", nm_workout_name(37), day, day.addingTimeInterval(1900), minutes: 31.66, km: 5.12) }
        XCTAssertEqual(told.count, 1)
        XCTAssertEqual(told[0].body["name"] as? String, "Running")
        XCTAssertEqual(told[0].body["minutes"] as? Double, 31.7)
        XCTAssertEqual(told[0].body["end"] as? Double, 1_800_001_900)
        health.begins(day)
        XCTAssertEqual(again().kept.since, day.timeIntervalSince1970)
        XCTAssertEqual(again().kept.workouts, ["a"])
    }

    func testOldWorkoutsAreNotReadAgainAfterAYear() {
        let now = Date()
        var kept = PuckHealth.Kept()
        kept.since = now.addingTimeInterval(-365 * 86_400).timeIntervalSince1970
        XCTAssertEqual(kept.from(now), now.addingTimeInterval(-14 * 86_400))
        kept.since = now.addingTimeInterval(-3600).timeIntervalSince1970
        XCTAssertEqual(kept.from(now).timeIntervalSince(now), -3600, accuracy: 1)
    }

    func testWithoutAYesNothingRuns() {
        XCTAssertEqual(health.way, .notAllowed)
        health.start()
        XCTAssertFalse(health.kept.background)
    }
}
