import XCTest
@testable import Minis

final class NanoMuseVersionsTests: XCTestCase {
    private let builds = ["server": 20, "linux": 18, "ios": 19]

    private func device(_ kind: String, _ os: String, _ version: String, _ actions: [String] = [], online: Bool = true) -> HubDevice {
        HubDevice(["id": "a", "name": "Desk", "kind": kind, "os": os, "version": version, "actions": actions, "online": online])!
    }

    func testTheBundleCarriesTheOneSource() throws {
        let release = try XCTUnwrap(NanoMuseVersions.release)
        XCTAssertEqual(NanoMuseVersions.running(NanoMuseVersions.id), .init(version: release.version, build: release.build))
        XCTAssertEqual(NanoMuseVersions.own, .init(version: release.version, build: release.build))
    }

    func testEveryFormADeviceSends() {
        XCTAssertEqual(NanoMuseVersions.running("dsh-nanomuse 1.1.0+18"), .init(version: "1.1.0", build: 18))
        XCTAssertEqual(NanoMuseVersions.running("1.0.12"), .init(version: "1.0.12", build: nil))
        for none in ["", "nightly", "1.1", "1.1.0.4", "1.1.0-rc1", "1.1.0+x"] { XCTAssertNil(NanoMuseVersions.running(none), none) }
    }

    func testANewerBuildIsNamedOnlyWhereThereIsOne() {
        XCTAssertEqual(NanoMuseVersions.newer(device("computer", "Linux 7.3", "dsh-nanomuse 1.1.0+17"), builds: builds), 18)
        XCTAssertNil(NanoMuseVersions.newer(device("computer", "Linux 7.3", "dsh-nanomuse 1.1.0+18"), builds: builds), "Linux was left out of the later ones")
        XCTAssertEqual(NanoMuseVersions.newer(device("computer", "Linux 6.12", "1.1.0+18", ["chat.send"]), builds: builds), 20)
        XCTAssertEqual(NanoMuseVersions.newer(device("phone", "iOS 27.1", "1.0.12"), builds: builds), 19, "from before builds were counted")
        XCTAssertNil(NanoMuseVersions.newer(device("phone", "Android 16", "1.0.12"), builds: builds))
        XCTAssertNil(NanoMuseVersions.newer(device("computer", "Darwin 27", "dsh-nanomuse 1.0.12"), builds: builds))
        XCTAssertEqual(NanoMuseVersions.newest(builds, ["ios": 21, "linux": 3]), ["server": 20, "linux": 18, "ios": 21])
    }

    func testTheSentenceSaysWhatToDo() throws {
        let old = try XCTUnwrap(NanoMuseVersions.outdated(device("computer", "Linux 7.3", "dsh-nanomuse 1.1.0+17"), builds: builds))
        for part in ["Desk", "1.1.0", "17", "18"] { XCTAssertTrue(old.contains(part), old) }
        XCTAssertFalse(old.contains("%@"))
        XCTAssertNil(NanoMuseVersions.outdated(device("computer", "Linux 7.3", "dsh-nanomuse 1.1.0+18"), builds: builds))
    }
}
