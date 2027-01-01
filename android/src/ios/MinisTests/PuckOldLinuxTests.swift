import SQLite3
import XCTest
@testable import Minis

/// The Linux system of earlier versions: what of it is the person's, the copy and the deletion.
final class PuckOldLinuxTests: XCTestCase {
    private let fm = FileManager.default
    private var place: URL!
    private var shared: URL { place.appendingPathComponent("shared") }
    private var linux: PuckOldLinux { PuckOldLinux(documents: place.appendingPathComponent("Documents"), room: { _ in .max }) }

    override func setUpWithError() throws {
        place = fm.temporaryDirectory.appendingPathComponent("linux-" + UUID().uuidString)
        try fm.createDirectory(at: place.appendingPathComponent("Documents"), withIntermediateDirectories: true)
    }

    override func tearDown() { try? fm.removeItem(at: place) }

    private func at(_ path: String) -> URL { place.appendingPathComponent("Documents/alpine-rootfs/data/" + path) }

    private func write(_ path: String, _ text: String = "x") throws {
        try fm.createDirectory(at: at(path).deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data(text.utf8).write(to: at(path))
    }

    /// Notes in `meta.db` what a file stands for inside, as iSH does.
    private func note(_ kinds: [(String, mode_t)]) throws {
        var db: OpaquePointer?
        defer { sqlite3_close(db) }
        XCTAssertEqual(sqlite3_open(place.appendingPathComponent("Documents/alpine-rootfs/meta.db").path, &db), SQLITE_OK)
        var sql = "create table paths (path blob primary key, inode integer); create table stats (inode integer primary key, stat blob);"
        for (number, (path, kind)) in kinds.enumerated() {
            let hex = Data(path.utf8).map { String(format: "%02x", $0) }.joined()
            let mode = withUnsafeBytes(of: UInt32(kind | 0o777).littleEndian) { $0.map { String(format: "%02x", $0) }.joined() }
            sql += "insert into paths values (x'\(hex)', \(number)); insert into stats values (\(number), x'\(mode)000000000000000000000000');"
        }
        XCTAssertEqual(sqlite3_exec(db, sql, nil, nil, nil), SQLITE_OK)
    }

    private func names(_ folder: URL) -> [String] { ((try? fm.subpathsOfDirectory(atPath: folder.path)) ?? []).sorted() }

    /// A system with own files in all places, and links of both kinds that lead out of it.
    private func fill() throws {
        try write("bin/busybox", "came with it")
        try write("root/.ashrc")
        try write("root/.ssh/id_ed25519", "key")
        try write("root/notes.txt", "note")
        try write("home/me/a.py", "print()")
        try write("root/out", "/etc/passwd")
        try write("var/minis/skills/own/SKILL.md", "skill")
        try write("etc/passwd", "root")
        try write("../../private/secret.txt", "not from here")
        try fm.createSymbolicLink(at: at("root/away"), withDestinationURL: place.appendingPathComponent("Documents/private"))
        try fm.createSymbolicLink(at: at("var/minis/shared"), withDestinationURL: place.appendingPathComponent("Documents/private"))
        try note([("/root/out", S_IFLNK), ("/root/notes.txt", S_IFREG), ("/root", S_IFDIR)])
    }

    private let own = ["home/me/a.py", "root/.ssh/id_ed25519", "root/notes.txt", "var/minis/skills/own/SKILL.md"]

    func testOnlyThePersonsFilesCount() throws {
        XCTAssertEqual(linux.size, 0)
        XCTAssertEqual(linux.own().files, [])
        try write("bin/busybox")
        try write("root/.ashrc")
        XCTAssertEqual(linux.own().files, [])
        XCTAssertGreaterThan(linux.size, 0)
        try fm.removeItem(at: place.appendingPathComponent("Documents/alpine-rootfs"))
        try fill()
        let found = linux.own()
        XCTAssertEqual(found.files, own)
        XCTAssertEqual(found.size, Int64("key".count + "note".count + "print()".count + "skill".count))
        XCTAssertEqual(found.left, 2)
    }

    func testTheCopyHasNoLinksAndTheOriginalStays() throws {
        try fill()
        let before = names(at(""))
        let done = try linux.copy(to: shared)
        XCTAssertEqual(done, .init(folder: shared.appendingPathComponent("Linux", isDirectory: true), files: 4, left: 2))
        XCTAssertEqual(names(shared).filter { !$0.hasSuffix("me") && $0.contains(".") && !$0.hasSuffix(".ssh") }, own.map { "Linux/" + $0 })
        XCTAssertEqual(try String(contentsOf: done.folder.appendingPathComponent("root/.ssh/id_ed25519"), encoding: .utf8), "key")
        XCTAssertFalse(names(shared).contains { $0.contains("secret") || $0.hasSuffix("/out") || $0.hasSuffix("/away") })
        XCTAssertEqual(names(at("")), before)
    }

    func testAFolderThatIsThereIsLeftAlone() throws {
        try fill()
        try fm.createDirectory(at: shared.appendingPathComponent("Linux"), withIntermediateDirectories: true)
        try Data("mine".utf8).write(to: shared.appendingPathComponent("Linux/keep.txt"))
        // a link that leads nowhere holds the name too
        try fm.createSymbolicLink(atPath: shared.appendingPathComponent("Linux 2").path, withDestinationPath: "/nowhere")
        XCTAssertEqual(try linux.copy(to: shared).folder.lastPathComponent, "Linux 3")
        XCTAssertEqual(names(shared.appendingPathComponent("Linux")), ["keep.txt"])
    }

    func testTooLittleRoomLeavesNothingBehind() throws {
        try fill()
        var full = linux
        full.room = { _ in 1000 }
        XCTAssertThrowsError(try full.copy(to: shared)) { XCTAssertEqual($0 as? PuckOldLinux.Trouble, .noRoom) }
        XCTAssertEqual(names(shared), [])
        // the room runs out on the way
        var copied = 0
        XCTAssertThrowsError(try linux.copy(to: shared) { from, to in
            if copied == 2 { throw CocoaError(.fileWriteOutOfSpace) }
            copied += 1
            try FileManager.default.copyItem(at: from, to: to)
        }) { XCTAssertEqual($0 as? PuckOldLinux.Trouble, .noRoom) }
        XCTAssertEqual(copied, 2)
        XCTAssertEqual(names(shared), [])
        XCTAssertEqual(linux.own().files, own)
    }

    func testCancellingOnTheWayLeavesNothingBehind() async throws {
        try fill()
        let linux = linux, shared = shared
        let work = Task.detached {
            try linux.copy(to: shared) { from, to in
                try FileManager.default.copyItem(at: from, to: to)
                withUnsafeCurrentTask { $0?.cancel() }
            }
        }
        do {
            _ = try await work.value
            XCTFail("was not cancelled")
        } catch { XCTAssertTrue(error is CancellationError) }
        XCTAssertEqual(names(shared), [])
        XCTAssertEqual(linux.own().files, own)
    }

    func testAFileThatCannotBeReadIsCountedAndTheRestArrives() throws {
        try fill()
        let done = try linux.copy(to: shared) { from, to in
            if from.lastPathComponent == "notes.txt" { throw CocoaError(.fileReadNoPermission) }
            try FileManager.default.copyItem(at: from, to: to)
        }
        XCTAssertEqual(done.files, 3)
        XCTAssertEqual(done.left, 3)
    }

    func testDeletingTakesTheWholeSystemAndNothingBesideIt() throws {
        try fill()
        for name in ["alpine-rootfs-old", ".alpine-rootfs-broken-1", "alpine-notes"] {
            try fm.createDirectory(at: place.appendingPathComponent("Documents/\(name)/data"), withIntermediateDirectories: true)
        }
        // nested so deeply that its path is too long for any call
        let here = fm.currentDirectoryPath
        XCTAssertTrue(fm.changeCurrentDirectoryPath(at("root").path))
        for _ in 0..<12 {
            let name = String(repeating: "d", count: 200)
            XCTAssertEqual(mkdir(name, 0o755), 0)
            XCTAssertEqual(chdir(name), 0)
        }
        XCTAssertTrue(fm.changeCurrentDirectoryPath(here))
        // as where the deep one keeps the whole from being deleted at once
        XCTAssertTrue(linux.delete { _ in throw CocoaError(.fileWriteUnknown) })
        XCTAssertEqual(try fm.contentsOfDirectory(atPath: place.appendingPathComponent("Documents").path).sorted(), ["alpine-notes", "private"])
        XCTAssertEqual(try String(contentsOf: place.appendingPathComponent("Documents/private/secret.txt"), encoding: .utf8), "not from here")
    }

    func testDeletingAtOnce() throws {
        try fill()
        XCTAssertTrue(linux.delete())
        XCTAssertEqual(linux.size, 0)
        XCTAssertTrue(fm.fileExists(atPath: place.appendingPathComponent("Documents/private/secret.txt").path))
    }
}
