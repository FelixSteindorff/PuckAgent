import CoreLocation
import XCTest
@testable import Minis

/// The places with a name, and what the server hears of them.
@MainActor
final class PuckPlacesTests: XCTestCase {
    private var folder: URL!
    private var places: PuckPlaces!
    private var told: [PuckPhoneEvent] = []
    private var spot = CLLocation(latitude: 52.5, longitude: 13.4)

    override func setUp() async throws {
        folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        told = []
        places = again()
    }

    override func tearDown() async throws { try? FileManager.default.removeItem(at: folder) }

    private func again() -> PuckPlaces {
        let places = PuckPlaces(url: folder.appendingPathComponent("places.json")) { [weak self] in self?.told.append($0) }
        places.where_ = { [weak self] in self?.spot ?? CLLocation() }
        return places
    }

    private func at(_ lat: Double) -> CLLocation {
        CLLocation(coordinate: .init(latitude: lat, longitude: 13.4), altitude: 0, horizontalAccuracy: 50, verticalAccuracy: 0, timestamp: Date())
    }

    private var words: [String] { told.map { [$0.kind, $0.place].compactMap { $0 }.joined(separator: " ") } }

    func testAPlaceKeepsItsNameAndMoves() async throws {
        _ = try await places.remember("  Home ")
        _ = try await places.remember("Gym")
        spot = CLLocation(latitude: 48, longitude: 11)
        _ = try await places.remember("home")
        XCTAssertEqual(again().kept.places.map(\.name), ["Gym", "home"])
        XCTAssertEqual(places.kept.places.last?.lat, 48)
        try places.forget("GYM")
        XCTAssertEqual(places.kept.places.map(\.name), ["home"])
        XCTAssertThrowsError(try places.forget("nowhere"))
        do { _ = try await places.remember(" "); XCTFail("a name is needed") } catch { XCTAssertEqual(error as? PuckPlaceProblem, .name) }
    }

    func testIOSWatchesTwentyPlacesAtMost() async throws {
        for n in 1...20 { _ = try await places.remember("Place \(n)") }
        do { _ = try await places.remember("one more"); XCTFail("there is no room") } catch { XCTAssertEqual(error as? PuckPlaceProblem, .full) }
        _ = try await places.remember("Place 3") // one that is there may move
        XCTAssertEqual(places.kept.places.count, 20)
    }

    func testEachChangeIsToldOnce() async throws {
        let home = try await places.remember("Home")
        await places.changed(home.id, inside: true) // iOS says how it is, and it is known
        XCTAssertTrue(told.isEmpty)
        await places.changed(home.id, inside: false)
        await places.changed(home.id, inside: false)
        await again().changed(home.id, inside: true) // the app was started for it
        await places.changed("puck.gone", inside: true)
        XCTAssertEqual(words, ["leave Home", "arrive Home"])
    }

    func testAfterAPauseTheFirstWordOnlySaysHowItIs() async throws {
        let home = try await places.remember("Home"), gym = try await places.remember("Gym")
        await places.changed(home.id, inside: true)
        await places.changed(gym.id, inside: false)
        // switched off at home, and on again days later at the gym
        places.begins(at: places.kept.places, afterAPause: true)
        XCTAssertEqual(again().kept.places.map(\.inside), [nil, nil])
        await places.moved(at(52.6))
        await places.changed(home.id, inside: false)
        await places.changed(gym.id, inside: true)
        XCTAssertTrue(told.isEmpty)
        await places.moved(at(52.7))
        await places.changed(gym.id, inside: false)
        XCTAssertEqual(words, ["move", "leave Gym"])
    }

    func testANewPlaceForgetsNothingOfTheOthers() async throws {
        let home = try await places.remember("Home")
        await places.changed(home.id, inside: true)
        let gym = try await places.remember("Gym")
        await places.changed(home.id, inside: true)
        told = []
        places.begins(at: [gym], afterAPause: false) // the same when iOS starts the app again: nothing is new then
        let back = again()
        back.begins(at: [], afterAPause: false)
        await back.changed(gym.id, inside: false)
        await back.changed(home.id, inside: false)
        XCTAssertEqual(words, ["leave Home"])
    }

    func testWithoutBackgroundRefreshTheCirclesStayAndTheStateIsAskedAnew() async throws {
        let ios = Stand()
        places.manager = ios
        let key = "puck.places.watched-for", before = UserDefaults.standard.string(forKey: key)
        defer { UserDefaults.standard.set(before, forKey: key) }
        UserDefaults.standard.removeObject(forKey: key)
        let home = try await places.remember("Home")
        places.watch(true, for: "a", refresh: true)
        await places.changed(home.id, inside: true)
        XCTAssertEqual(ios.circles.map(\.identifier), [home.id])

        places.watch(true, for: "a", refresh: false) // Low Power Mode
        XCTAssertEqual(ios.circles.count, 1)
        XCTAssertTrue(ios.moves)
        XCTAssertNil(places.kept.places[0].inside)
        XCTAssertTrue(ios.asked.isEmpty)

        places.watch(true, for: "a", refresh: true)
        XCTAssertEqual(ios.asked, [home.id])
        await places.changed(home.id, inside: false) // left in between
        XCTAssertTrue(told.isEmpty)
        places.watch(true, for: "a", refresh: true) // iOS starts the app again: nothing is asked or forgotten
        XCTAssertEqual(ios.asked, [home.id])
        await places.changed(home.id, inside: true)
        XCTAssertEqual(words, ["arrive Home"])

        places.watch(false, for: "a", refresh: true) // switched off
        XCTAssertTrue(ios.circles.isEmpty)
        XCTAssertFalse(ios.moves)
    }

    /// Stands in for iOS.
    private final class Stand: CLLocationManager {
        var circles: Set<CLRegion> = [], asked: [String] = [], moves = false
        override var monitoredRegions: Set<CLRegion> { circles }
        override func startMonitoring(for region: CLRegion) { circles.insert(region) }
        override func stopMonitoring(for region: CLRegion) { circles.remove(region) }
        override func requestState(for region: CLRegion) { asked.append(region.identifier) }
        override func startMonitoringSignificantLocationChanges() { moves = true }
        override func stopMonitoringSignificantLocationChanges() { moves = false }
    }

    func testOnlyALargeMoveIsOne() async throws {
        let home = try await places.remember("Home")
        await places.changed(home.id, inside: true)
        await places.changed(home.id, inside: false)
        told = []
        await places.moved(at(52.5003)) // at home
        await places.moved(at(52.503)) // 330 metres
        XCTAssertTrue(told.isEmpty)
        await places.moved(at(52.51))
        await places.moved(at(52.511))
        await places.moved(at(52.52))
        XCTAssertEqual(words, ["move", "move"])
        XCTAssertEqual(told.last?.body["lat"] as? Double, 52.52)
        XCTAssertNil(told.last?.body["place"])
    }

    func testThePageNamesTheOneThingThatIsMissing() {
        func way(_ background: Bool, _ status: CLAuthorizationStatus, _ precise: Bool = true, _ refresh: Bool = true) -> PuckPlaces.Way {
            PuckPlaces.way(background: background, status: status, precise: precise, refresh: refresh)
        }
        XCTAssertEqual(way(false, .authorizedAlways), .notAllowed)
        XCTAssertEqual(way(true, .authorizedWhenInUse), .notAlways)
        XCTAssertEqual(way(true, .denied), .notAlways)
        XCTAssertEqual(way(true, .authorizedAlways, false), .notPrecise)
        XCTAssertEqual(way(true, .authorizedAlways, true, false), .noRefresh)
        XCTAssertEqual(way(true, .authorizedAlways), .on)
    }

    func testTheChatCanNameAPlace() async throws {
        let made = await places.answer(area: "location", words: ["remember", "--name", "Our", "garden"])
        XCTAssertEqual(made?["ok"] as? Bool, true)
        XCTAssertEqual(places.kept.places.map(\.name), ["Our garden"])
        let listed = await places.answer(area: "location", words: ["places"])
        let output = try XCTUnwrap(listed?["output"] as? String)
        XCTAssertTrue(output.contains("Our garden") && output.contains(#""arriving_and_leaving_is_told":false"#), output)
        let gone = await places.answer(area: "location", words: ["forget-place", "--name", "nowhere"])
        XCTAssertEqual(gone?["ok"] as? Bool, false)
        let other = await places.answer(area: "location", words: ["current"])
        XCTAssertNil(other)
    }
}
