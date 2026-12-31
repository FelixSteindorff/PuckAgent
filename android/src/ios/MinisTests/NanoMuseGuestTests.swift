import SQLite3
import XCTest
@testable import Minis

/// The Linux system in the app: a broken one is laid out again without losing the person's files.
/// Runs on the simulator's own system, which these tests leave whole.
final class NanoMuseGuestTests: XCTestCase {
    private var manager: RootfsManager { .shared }

    private func sql(_ text: String) -> Int {
        var db: OpaquePointer?
        defer { sqlite3_close(db) }
        guard sqlite3_open(manager.rootfsPath.appendingPathComponent("meta.db").path, &db) == SQLITE_OK else { return -1 }
        sqlite3_busy_timeout(db, 5000)
        var row: OpaquePointer?
        defer { sqlite3_finalize(row) }
        guard sqlite3_prepare_v2(db, text, -1, &row, nil) == SQLITE_OK else { return -1 }
        return sqlite3_step(row) == SQLITE_ROW ? Int(sqlite3_column_int64(row, 0)) : 0
    }

    func testBrokenSystemIsLaidOutAgain() throws {
        try manager.installIfNeeded()
        let mine = manager.dataPath.appendingPathComponent("root/mine.txt")
        try Data("mine".utf8).write(to: mine)
        let busybox = manager.dataPath.appendingPathComponent("bin/busybox")
        let size = try Data(contentsOf: busybox).count
        try FileManager.default.removeItem(at: busybox)
        try Data().write(to: manager.dataPath.appendingPathComponent("bin/sh"))
        XCTAssertEqual(sql("DELETE FROM paths WHERE path = CAST('/bin/sh' AS BLOB)"), 0)
        XCTAssertGreaterThanOrEqual(try manager.repairBase(), 3)
        XCTAssertEqual(try Data(contentsOf: busybox).count, size)
        XCTAssertEqual(sql("SELECT count(*) FROM paths JOIN stats USING (inode) WHERE path = CAST('/bin/sh' AS BLOB)"), 1)
        XCTAssertEqual(try manager.repairBase(), 0, "nothing left to do")
        XCTAssertEqual(try String(contentsOf: mine, encoding: .utf8), "mine")
    }

    func testNewSystemKeepsWhatThePersonHas() throws {
        try manager.installIfNeeded()
        let mine = manager.dataPath.appendingPathComponent("root/notes/mine.txt")
        try FileManager.default.createDirectory(at: mine.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("mine".utf8).write(to: mine)
        try FileManager.default.removeItem(at: manager.dataPath.appendingPathComponent("bin/busybox"))
        NanoMuseGuest.wantsNewSystem = true
        try manager.installIfNeeded()
        XCTAssertFalse(NanoMuseGuest.wantsNewSystem)
        XCTAssertTrue(manager.isInstalled)
        XCTAssertTrue(FileManager.default.fileExists(atPath: manager.dataPath.appendingPathComponent("bin/busybox").path))
        XCTAssertEqual(try String(contentsOf: mine, encoding: .utf8), "mine")
        XCTAssertEqual(sql("SELECT count(*) FROM paths WHERE path = CAST('/root/notes/mine.txt' AS BLOB)"), 1)
    }

    func testTwoInstallationsAtOnce() throws {
        try FileManager.default.removeItem(at: manager.rootfsPath)
        // as the connections do before the system is there
        let early = manager.dataPath.appendingPathComponent("var/minis/mcp-servers/servers.json")
        try FileManager.default.createDirectory(at: early.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("{}".utf8).write(to: early)
        // Off the main thread, as in the app: views that follow the setting need it meanwhile.
        let done = expectation(description: "installed")
        DispatchQueue.global().async {
            DispatchQueue.concurrentPerform(iterations: 4) { _ in
                do { try RootfsManager.shared.installIfNeeded() } catch { XCTFail(error.localizedDescription) }
            }
            done.fulfill()
        }
        wait(for: [done], timeout: 120)
        XCTAssertTrue(manager.isInstalled)
        XCTAssertTrue(FileManager.default.fileExists(atPath: early.path))
        XCTAssertGreaterThan(sql("SELECT count(*) FROM paths"), 500)
    }
}
