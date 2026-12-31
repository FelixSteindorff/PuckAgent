import UserNotifications
import XCTest
@testable import Minis

/// A question answered on its notification: the buttons, the mark, and what the person hears.
@MainActor
final class PuckAnswerTests: XCTestCase {
    private let question = PuckAnswer.Question(id: "ap_1", title: "Send mail to Zoë?", body: "To zoe@example.com.\n\nHi 🎉", url: "/?thread=c1", category: "puck.ask")

    // MARK: The buttons

    func testNoComesFirstAndYesNeedsTheUnlock() throws {
        let all = Dictionary(uniqueKeysWithValues: PuckNotificationCategories.questions().map { ($0.identifier, $0.actions) })
        XCTAssertEqual(all["puck.ask"]?.map(\.identifier), ["puck.no", "puck.yes"], "a gesture on the watch picks the first")
        XCTAssertEqual(all["puck.open"]?.map(\.identifier), ["puck.no"])
        let ask = try XCTUnwrap(all["puck.ask"])
        XCTAssertEqual(ask[0].options, [])
        XCTAssertEqual(ask[1].options, [.authenticationRequired], "neither opens the app")
        XCTAssertEqual(ask.map(\.title), [AppLocalized("No"), AppLocalized("Yes")])
    }

    func testTheButtonsStayWhateverElseIsRegistered() async {
        let other = UNNotificationCategory(identifier: "minis.cli.a", actions: [], intentIdentifiers: [])
        let mine = Dictionary(uniqueKeysWithValues: PuckNotificationCategories.questions().map { ($0.identifier, $0) })
        XCTAssertEqual(Set(PuckNotificationCategories.merged([other], mine).map(\.identifier)), ["minis.cli.a", "puck.ask", "puck.open"])

        PuckNotificationCategories.register()
        for id in ["SHORTCUT_SESSION", "BACKGROUND_TASK", "SHORTCUT_KEEPALIVE_GUIDANCE", "CONFIG_CONFIRM_PENDING"] {
            PuckNotificationCategories.add(UNNotificationCategory(identifier: id, actions: [], intentIdentifiers: []))
        }
        var there: Set<String> = []
        for _ in 0..<50 where !there.isSuperset(of: ["puck.ask", "puck.open", "CONFIG_CONFIRM_PENDING"]) {
            try? await Task.sleep(nanoseconds: 100_000_000)
            there = Set(await UNUserNotificationCenter.current().notificationCategories().map(\.identifier))
        }
        XCTAssertTrue(there.isSuperset(of: ["puck.ask", "puck.open", "BACKGROUND_TASK", "CONFIG_CONFIRM_PENDING"]), "\(there)")
    }

    func testAButtonIsNeverATap() {
        XCTAssertEqual(PuckAnswer.press(UNNotificationDefaultActionIdentifier), .open)
        XCTAssertEqual(PuckAnswer.press("puck.no"), .no)
        XCTAssertEqual(PuckAnswer.press("puck.yes"), .yes)
        for other in [UNNotificationDismissActionIdentifier, "puck.later", ""] { XCTAssertEqual(PuckAnswer.press(other), .nothing) }
    }

    func testWhereAYesMayStand() {
        XCTAssertEqual(PuckPush.forms(answers: true, appLock: false, previews: .always), ["ask", "open"])
        XCTAssertEqual(PuckPush.forms(answers: true, appLock: false, previews: .whenAuthenticated), ["ask", "open"])
        XCTAssertEqual(PuckPush.forms(answers: true, appLock: true, previews: .always), ["open"], "Puck's own lock")
        XCTAssertEqual(PuckPush.forms(answers: true, appLock: false, previews: .never), ["open"], "no words to say yes to")
        XCTAssertEqual(PuckPush.forms(answers: false, appLock: false, previews: .always), [])
    }

    // MARK: The mark

    /// The same words and the same value stand in tests/test_ask_note.py.
    func testTheMarkIsTheOneTheServerMakes() {
        XCTAssertEqual(PuckAnswer.seen(question), "80b685350b20f37ed0fcf064e6a0546c483eaf5b33ffa0712a0348f8c445c2e3")
        var marked = question
        marked.mark = String(repeating: "ab", count: 32)
        XCTAssertEqual(PuckAnswer.seen(marked), "a73c14f98727525917d76d3b881b5200d2c1f45c27d2c0d661d90513edda9fa7", "the server's sign counts too")
        // a question that comes back after a lost answer still has it
        XCTAssertEqual(PuckAnswer.Question(PuckAnswer.note(.notSent, to: marked)), marked)
        let change = PuckAnswer.change(question, approved: true, device: "Phone")
        XCTAssertEqual(change["op"] as? String, "approval_decide")
        XCTAssertEqual(change["id"] as? String, "ap_1")
        XCTAssertEqual(change["approved"] as? Bool, true)
        XCTAssertEqual(change["via"] as? String, "notification")
        XCTAssertEqual(change["seen"] as? String, PuckAnswer.seen(question))
    }

    // MARK: How it went

    private func error(_ reason: String?, approved: Bool = false, on: String = "") -> NanoMuseCloudError {
        .init(code: "gone", message: "", status: 410, refusal: reason.map { .init(reason: $0, approved: approved, on: on) })
    }

    func testEveryReplyOfTheServer() {
        XCTAssertEqual(PuckAnswer.outcome(error("answered", approved: true, on: "web")), .answered(true, on: "web"))
        XCTAssertEqual(PuckAnswer.outcome(error("expired")), .expired)
        XCTAssertEqual(PuckAnswer.outcome(error("changed")), .changed)
        XCTAssertEqual(PuckAnswer.outcome(error("app")), .onlyInApp)
        XCTAssertEqual(PuckAnswer.outcome(NanoMuseCloudError(code: "bad_key", message: "", status: 401)), .signedOut)
        XCTAssertEqual(PuckAnswer.outcome(NanoMuseCloudError(code: "upstream", message: "", status: 502)), .unknown, "it may have arrived")
        XCTAssertEqual(PuckAnswer.outcome(NanoMuseCloudError(code: "unreachable", message: "", status: 0, neverLeft: true)), .notSent)
        XCTAssertTrue(NanoMuseCloud.neverLeft(URLError(.notConnectedToInternet)))
        XCTAssertFalse(NanoMuseCloud.neverLeft(URLError(.timedOut)))
        XCTAssertFalse(NanoMuseCloud.neverLeft(URLError(.networkConnectionLost)))
    }

    func testAnAnswerIsTriedTwiceAndNeverKept() async {
        let offline = NanoMuseCloudError(code: "unreachable", message: "", status: 0, neverLeft: true)
        let lost = NanoMuseCloudError(code: "unreachable", message: "", status: 0)
        func give(_ replies: [Error?]) async -> (PuckAnswer.Outcome, Int) {
            var left = replies, tries = 0
            let outcome = await PuckAnswer.give(question, approved: true, device: "Phone") { _ in
                tries += 1
                if let error = left.removeFirst() { throw error }
            }
            return (outcome, tries)
        }
        var (outcome, tries) = await give([nil])
        XCTAssertEqual(outcome, .done(true)); XCTAssertEqual(tries, 1)
        (outcome, tries) = await give([lost, nil])
        XCTAssertEqual(outcome, .done(true)); XCTAssertEqual(tries, 2)
        (outcome, _) = await give([offline, offline])
        XCTAssertEqual(outcome, .notSent)
        (outcome, _) = await give([lost, offline])
        XCTAssertEqual(outcome, .unknown, "the first may have arrived")
        (outcome, tries) = await give([error("changed")])
        XCTAssertEqual(outcome, .changed); XCTAssertEqual(tries, 1)
    }

    func testOnlySuccessIsQuiet() {
        for outcome: PuckAnswer.Outcome in [.answered(false, on: "web"), .expired, .changed, .onlyInApp, .notSent, .unknown, .locked, .signedOut] {
            let note = PuckAnswer.note(outcome, to: question)
            XCTAssertNotNil(note.sound, "\(outcome)")
            XCTAssertEqual(note.title, question.title, "\(outcome): which question it was")
            XCTAssertFalse(note.body.isEmpty)
        }
        let done = PuckAnswer.note(.done(false), to: question)
        XCTAssertNil(done.sound)
        XCTAssertEqual(done.title, AppLocalized("You said no"))
        XCTAssertEqual(done.body, question.title)
        XCTAssertTrue(PuckAnswer.note(.answered(false, on: "web"), to: question).body.contains(AppLocalized("Answered in the web app.")))
        XCTAssertTrue(PuckAnswer.note(.answered(true, on: "Desk"), to: question).body.contains("Desk"))
    }

    func testAQuestionThatStillWaitsComesBackWordForWord() {
        for outcome: PuckAnswer.Outcome in [.notSent, .unknown, .locked, .signedOut] {
            let note = PuckAnswer.note(outcome, to: question)
            XCTAssertEqual(PuckAnswer.Question(note), question, "the same mark, the same buttons")
            XCTAssertFalse(note.subtitle.isEmpty, "why it is back")
        }
        for outcome: PuckAnswer.Outcome in [.expired, .changed, .onlyInApp, .done(true)] {
            let note = PuckAnswer.note(outcome, to: question)
            XCTAssertEqual(note.categoryIdentifier, "", "nothing left to answer")
            XCTAssertNil(PuckAnswer.Question(note))
        }
    }

    func testANotificationWithoutAnIdIsNoQuestion() {
        let content = UNMutableNotificationContent()
        content.userInfo = ["puck": ["kind": "approval", "url": "/"]]
        XCTAssertNil(PuckAnswer.Question(content), "one from an older server")
    }

    // MARK: Taking away

    /// Needs the permission for notifications, which a fresh simulator has not given.
    func testAnAnsweredQuestionGoesAndTheOthersStay() async throws {
        let center = UNUserNotificationCenter.current()
        let settings = await center.notificationSettings()
        try XCTSkipUnless(settings.authorizationStatus == .authorized)
        func delivered() async -> Set<String> { Set(await center.deliveredNotifications().map(\.request.identifier)) }
        func post(_ content: UNNotificationContent, _ id: String) async throws {
            try await center.add(UNNotificationRequest(identifier: id, content: content, trigger: nil))
            for _ in 0..<50 where !(await delivered()).contains(id) { try await Task.sleep(nanoseconds: 100_000_000) }
        }
        func gone(_ id: String) async throws -> Bool {
            for _ in 0..<50 where (await delivered()).contains(id) { try await Task.sleep(nanoseconds: 100_000_000) }
            return !(await delivered()).contains(id)
        }
        center.removeAllDeliveredNotifications()
        for id in ["t1", "t2", "t3"] {
            try await post(PuckAnswer.note(.notSent, to: .init(id: id, title: "Q", body: "B")), id)
        }
        try await post(PuckAnswer.note(.done(true), to: question), "result")
        let all = await delivered()
        XCTAssertEqual(all, ["t1", "t2", "t3", "result"], "they stay in the list with the app open")

        // the way iOS brings the silent push
        let result = await withCheckedContinuation { done in
            AppDelegate().application(.shared, didReceiveRemoteNotification: ["puck": ["kind": "settled", "ids": ["t1"]]]) { done.resume(returning: $0) }
        }
        XCTAssertEqual(result, .newData)
        var left = try await gone("t1")
        XCTAssertTrue(left)
        await PuckAnswer.settle(waiting: ["t3"], since: .distantPast)
        var now = await delivered()
        XCTAssertTrue(now.contains("t2"), "it came after the list was asked for")
        await PuckAnswer.settle(waiting: ["t3"], since: Date().addingTimeInterval(1))
        left = try await gone("t2")
        XCTAssertTrue(left)
        await PuckAnswer.clearResults()
        left = try await gone("result")
        XCTAssertTrue(left)
        now = await delivered()
        XCTAssertEqual(now, ["t3"], "the one that still waits")
        center.removeAllDeliveredNotifications()
    }
}
