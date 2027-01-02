import XCTest
@testable import Minis

/// The chat on the account's server: what is owed, what is asked first, and what the phone lends.
final class NanoMuseServerChatTests: XCTestCase {
    private func message(_ mid: String, session: String = "s", account: String = "a", server: String? = nil) -> NanoMuseServerOutbox.Message {
        NanoMuseServerOutbox.Message(mid: mid, account: account, session: session, text: "hello", language: "en", createdAt: Date(timeIntervalSince1970: 1), server: server)
    }

    // MARK: Once and only once

    func testNextStep() {
        var m = message("m")
        XCTAssertEqual(NanoMuseServerOutbox.next(for: m, state: "unknown", attempt: 0), .send)
        XCTAssertEqual(NanoMuseServerOutbox.next(for: m, state: "accepted", attempt: 0), .watch)
        for state in ["completed", "failed", "cancelled", "interrupted"] {
            XCTAssertEqual(NanoMuseServerOutbox.next(for: m, state: state, attempt: 0), .finish, state)
        }
        // Asked again on purpose: only an older attempt's outcome is passed over.
        m.attempt = 1
        XCTAssertEqual(NanoMuseServerOutbox.next(for: m, state: "failed", attempt: 0), .send)
        XCTAssertEqual(NanoMuseServerOutbox.next(for: m, state: "completed", attempt: 1), .finish)
        XCTAssertEqual(NanoMuseServerOutbox.next(for: m, state: "accepted", attempt: 0), .watch)
        // Stopped before the server could be told: it is never sent, and stopped where it runs.
        m.stop = true
        XCTAssertEqual(NanoMuseServerOutbox.next(for: m, state: "unknown", attempt: 0), .tellStop, "it may still be on its way")
        XCTAssertEqual(NanoMuseServerOutbox.next(for: m, state: "completed", attempt: 0), .tellStop, "the attempt before")
        XCTAssertEqual(NanoMuseServerOutbox.next(for: m, state: "accepted", attempt: 1), .tellStop)
        XCTAssertEqual(NanoMuseServerOutbox.next(for: m, state: "completed", attempt: 1), .drop)
    }

    func testOutboxKeepsOrderAccountsAndAttempts() throws {
        var box = NanoMuseServerOutbox()
        box.put(message("one"))
        box.put(message("two"))
        box.put(message("other", session: "t"))
        box.put(message("theirs", account: "b"))
        XCTAssertEqual(box.open(in: "s", account: "a").map(\.mid), ["one", "two"])
        XCTAssertEqual(box.sessions(account: "a"), ["s", "t"])
        // The same message again keeps its place and is one message.
        var again = message("one")
        again.attempt = 1
        box.put(again)
        XCTAssertEqual(box.open(in: "s", account: "a").map(\.mid), ["one", "two"])
        box.change("one") { $0.stage = .failed }
        XCTAssertEqual(box.open(in: "s", account: "a").map(\.mid), ["two"])
        box.remove("one")
        XCTAssertEqual(box.attempts["one"], 1)
        // It is all still there after the app was closed.
        XCTAssertEqual(try JSONDecoder().decode(NanoMuseServerOutbox.self, from: JSONEncoder().encode(box)), box)
        box.forget(session: "s")
        XCTAssertEqual(box.messages.map(\.mid), ["other"])
    }

    func testStopDropsWhatNeverLeft() {
        var box = NanoMuseServerOutbox()
        box.put(message("sent", server: "srv"))
        box.put(message("waiting"))
        box.put(message("elsewhere", session: "t"))
        XCTAssertEqual(box.stop(session: "s", account: "a").map(\.mid), ["sent"])
        XCTAssertEqual(box.messages.map(\.mid), ["sent", "elsewhere"])
        XCTAssertEqual(box.message("sent")?.stop, true)
        XCTAssertEqual(box.message("elsewhere")?.stop, false)
    }

    // MARK: Which device is the server

    private func device(_ id: String, kind: String = "computer", online: Bool = true, actions: [String]) -> HubDevice {
        HubDevice(["id": id, "name": id, "kind": kind, "online": online, "actions": actions])!
    }

    func testOnlyADeviceThatTakesChatsIsTheServer() {
        let linux = device("linux", actions: ["info", "shell", "task", "files"])
        let server = device("server", actions: ["info", "task", "chat.send", "chat.watch"])
        let second = device("second", actions: ["chat.send"])
        XCTAssertNil(NanoMuseServerChat.server(among: [linux], remembered: nil))
        XCTAssertNil(NanoMuseServerChat.server(among: [linux], remembered: "linux"))
        XCTAssertEqual(NanoMuseServerChat.server(among: [linux, server, second], remembered: nil)?.id, "server")
        XCTAssertEqual(NanoMuseServerChat.server(among: [linux, server, second], remembered: "second")?.id, "second")
        // What one server may have, another is not given.
        let gone = device("server", online: false, actions: ["chat.send"])
        XCTAssertNil(NanoMuseServerChat.server(among: [gone, second], remembered: "second", bound: "server"))
        XCTAssertEqual(NanoMuseServerChat.server(among: [second], remembered: nil, bound: "server")?.id, "second")
    }

    func testAConnectionFailureIsTriedAgainAndAnyOtherIsSaid() {
        XCTAssertTrue(NanoMuseServerChat.passing(HubError(code: "disconnected", message: "")))
        XCTAssertTrue(NanoMuseServerChat.passing(HubError(code: "device_offline", message: "")))
        XCTAssertFalse(NanoMuseServerChat.passing(HubError(code: "no_model", message: "")))
        XCTAssertFalse(NanoMuseServerChat.passing(HubError(code: "conflict", message: "")))
        XCTAssertFalse(NanoMuseServerChat.passing(NanoMuseUserRow.Failure.missing("a.jpg")))
        XCTAssertFalse(NanoMuseServerChat.explain(state: "interrupted", code: "", text: "").isEmpty)
        XCTAssertEqual(NanoMuseServerChat.explain(state: "failed", code: "model", text: "The model said no"), "The model said no")
    }

    // MARK: The person's words

    func testARowIsReadAsWordsAndFiles() {
        let list = """
        <user-attached-files>
          <file path="/var/minis/attachments/uploads/a &quot;b&quot;.jpg" url="minis://attachments/uploads/a.jpg" size="12" modified="x" />
          <file path="/var/minis/attachments/uploads/plan.pdf" url="minis://attachments/uploads/plan.pdf" size="3" modified="x" />
        </user-attached-files>
        """
        let read = NanoMuseUserRow.read([
            .text("[attached image: /var/minis/attachments/uploads/a.jpg]"), .text(list),
            .text("<system-reminder>only one of two</system-reminder>"), .text("What is this?"),
        ])
        XCTAssertEqual(read.text, "What is this?")
        XCTAssertEqual(read.paths, ["/var/minis/attachments/uploads/a \"b\".jpg", "/var/minis/attachments/uploads/plan.pdf"])
        XCTAssertEqual(NanoMuseUserRow.words("plain\n\ntext"), "plain\n\ntext")
        XCTAssertEqual(NanoMuseUserRow.paths("see path=\"/var/x\""), [])
    }

    // MARK: What the phone lends

    func testToolCallsAreChecked() throws {
        let call = try NanoMuseDeviceTools.parse(["area": "health", "args": ["steps", "--days", "7"]])
        XCTAssertEqual(call.command, "apple-healthkit")
        XCTAssertEqual(call.words, ["steps", "--days", "7"])
        for bad: [String: Any] in [
            ["area": "shell", "args": ["ls"]], ["args": ["list"]], ["area": "browser"],
            ["area": "photos", "args": ["import", "--path", "/private/var/x.jpg"]],
            ["area": "calendar", "args": ["list"], "file": ["name": "x", "data": "aGk="]],
            ["area": "photos", "args": ["import"], "file": ["name": "x", "data": "not base64!"]],
            ["area": "device", "args": Array(repeating: "x", count: 100)],
        ] {
            XCTAssertThrowsError(try NanoMuseDeviceTools.parse(bad), "\(bad)")
        }
        let file = try NanoMuseDeviceTools.parse(["area": "photos", "args": ["import"], "file": ["name": "../../a.jpg", "data": "aGk="]])
        XCTAssertEqual(file.file?.name, "a.jpg")
    }

    func testEveryAreaIsACommandOfTheApp() {
        for command in NanoMuseDeviceTools.areas.values { XCTAssertTrue(nanomuse_device_tool_known(command), command) }
        XCTAssertFalse(nanomuse_device_tool_known("apple-nothing"))
    }

    func testACommandRunsWithoutTheLinuxSystem() {
        let info = nanomuse_device_tool_run("apple-device", ["info"])
        XCTAssertEqual(info?["code"] as? Int, 0)
        let answer = NanoMuseDeviceTools.answer(info as [String: Any]?, exports: false)
        XCTAssertEqual(answer["ok"] as? Bool, true)
        XCTAssertTrue((answer["output"] as? String ?? "").contains("apple-device"))
        // How a command is used comes back as its answer.
        let help = NanoMuseDeviceTools.answer(nanomuse_device_tool_run("apple-photos", ["--help"]) as [String: Any]?, exports: false)
        XCTAssertTrue((help["output"] as? String ?? "").contains("export"))
    }

    func testAnAnswerSaysWhetherItWorked() {
        let failed = NanoMuseDeviceTools.answer(["code": 3, "output": #"{"ok":false,"error":{"code":"authorization_denied","message":"no access"}}"#, "errors": ""], exports: false)
        XCTAssertEqual(failed["ok"] as? Bool, false)
        XCTAssertEqual(failed["error"] as? String, "no access")
        XCTAssertEqual(NanoMuseDeviceTools.answer(nil, exports: false)["ok"] as? Bool, false)
        let found = NanoMuseDeviceTools.paths(in: ["data": ["path": "/var/minis/offloads/a.jpg", "other": "/etc/passwd", "up": "/var/minis/offloads/../x"]])
        XCTAssertEqual(found, ["/var/minis/offloads/a.jpg"])
    }

    @MainActor
    func testThePhoneOffersItsDataAndNoWorkOfItsOwn() {
        XCTAssertTrue(NanoMuseHub.actions.contains("phone.tool") && NanoMuseHub.actions.contains("phone.look"))
        XCTAssertFalse(NanoMuseHub.actions.contains("task"))
        XCTAssertFalse(NanoMuseHub.actions.contains("chat.send"))
    }

    @MainActor
    func testAStopDuringADeliveryGetsAPassOfItsOwn() async {
        let passes = NanoMuseServerPasses()
        var box = NanoMuseServerOutbox()
        box.put(message("m1", server: "srv"))
        var seen: [NanoMuseServerOutbox.Step] = []
        var underWay = 0
        await passes.run("s") {
            underWay += 1
            XCTAssertEqual(underWay, 1, "never two at once")
            guard let m = box.message("m1") else { return }
            seen.append(NanoMuseServerOutbox.next(for: m, state: "unknown", attempt: 0))
            if seen.count == 1 {
                // The message is being sent; the person presses stop, twice.
                _ = box.stop(session: "s", account: "a")
                await passes.run("s") { XCTFail("the pass under way does it") }
                await passes.run("s") { XCTFail("the pass under way does it") }
                var other = false
                await passes.run("t") { other = true }
                XCTAssertTrue(other, "another chat does not wait")
            }
            underWay -= 1
        }
        XCTAssertEqual(seen, [.send, .tellStop])
        await passes.run("s") { seen.append(.drop) }
        XCTAssertEqual(seen.count, 3, "and afterwards the chat is free again")
    }
}
