import XCTest
@testable import Minis

/// The pure parts of the nanoMuse iPhone layer, pinned so they cannot drift from Android:
/// the fences the model writes, the words that change the avatar, the goal and feed blocks,
/// the scheduler's arithmetic, the region rule, the model menu and the first-run gating.
/// Android: AvatarFlowTest, GoalFlowTest, FencesTest, FirstRunSetupTest, SharedConnectorsTest.
@MainActor
final class NanoMuseLogicTests: XCTestCase {

    // MARK: - Step visibility

    func testHiddenStepsStayOffWhenMainChatIsReset() {
        let suite = "NanoMuseLogicTests.steps.reset.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(false, forKey: NanoMuseSteps.key)
        defaults.set("old-main-session", forKey: NanoMuseMainChat.key)

        // NanoMuseMainChat.startFresh removes only its session pointer.
        defaults.removeObject(forKey: NanoMuseMainChat.key)

        let blocks = [
            AssistantBlock(kind: .shellTool(command: "true"), content: "done"),
            AssistantBlock(kind: .text, content: "Finished"),
        ]
        let visible = NanoMuseSteps.visibleBlocks(
            blocks,
            active: false,
            showSteps: NanoMuseSteps.storedValue(in: defaults)
        )
        XCTAssertEqual(visible.map(\.kind), [.text])
    }

    func testHiddenStepsStayOffWhenFinishedChatIsRestoredAfterRelaunch() {
        let suite = "NanoMuseLogicTests.steps.relaunch.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(false, forKey: NanoMuseSteps.key)

        // A new defaults reader models a new process restoring persisted chat blocks.
        let relaunchedDefaults = UserDefaults(suiteName: suite)!
        let blocks = [
            AssistantBlock(kind: .browserTool(action: "navigate"), content: "done"),
            AssistantBlock(kind: .text, content: "Finished"),
        ]
        XCTAssertEqual(
            NanoMuseSteps.visibleBlocks(
                blocks,
                active: false,
                showSteps: NanoMuseSteps.storedValue(in: relaunchedDefaults)
            ).map(\.kind),
            [.text]
        )
        XCTAssertEqual(
            NanoMuseSteps.visibleBlocks(
                blocks,
                active: true,
                showSteps: NanoMuseSteps.storedValue(in: relaunchedDefaults)
            ).map(\.kind),
            blocks.map(\.kind),
            "the currently running turn still shows its steps"
        )
    }

    func testBlankTextSeparatorsBetweenToolStepsAreSkipped() {
        XCTAssertFalse(NanoMuseSteps.hasVisibleText(""))
        XCTAssertFalse(NanoMuseSteps.hasVisibleText(" \n\t\r\n "))
        XCTAssertTrue(NanoMuseSteps.hasVisibleText(" \nHello"))

        let finishedBlocks = [
            AssistantBlock(kind: .text, content: "\n"),
            AssistantBlock(kind: .shellTool(command: "ls"), content: "ok"),
            AssistantBlock(kind: .text, content: "  \n\n  "),
            AssistantBlock(kind: .shellTool(command: "pwd"), content: "/"),
            AssistantBlock(kind: .text, content: "All done."),
            AssistantBlock(kind: .text, content: "\n"),
        ]
        XCTAssertEqual(
            NanoMuseSteps.visibleBlocks(finishedBlocks, active: false, showSteps: true).map(\.content),
            ["ok", "/", "All done."],
            "finished chats with steps visible drop blank whitespace-only text separators"
        )
        XCTAssertEqual(
            NanoMuseSteps.visibleBlocks(finishedBlocks, active: false, showSteps: false).map(\.content),
            ["All done."],
            "finished chats with steps hidden keep only visible text replies"
        )

        let activeWithStreamingTail = [
            AssistantBlock(kind: .text, content: "\n"),
            AssistantBlock(kind: .shellTool(command: "ls"), content: "ok"),
            AssistantBlock(kind: .text, content: ""),
        ]
        XCTAssertEqual(
            NanoMuseSteps.visibleBlocks(activeWithStreamingTail, active: true, showSteps: true).map(\.kind),
            [.shellTool(command: "ls"), .text],
            "an active turn drops finalized blank separators while keeping its trailing streaming text slot"
        )
    }

    // MARK: - Fences

    func testFencesFindTheLastBlockAndStripIt() {
        let text = """
        Here you go.
        ```nanomuse-goal
        {"title": "Run twice a week", "check_every_hours": 72}
        ```
        And an update later:
        ```nanomuse-goal
        {"title": "Run three times a week"}
        ```
        Done.
        """
        XCTAssertTrue(NanoMuseFences.contains(text))
        XCTAssertTrue(NanoMuseFences.contains(text, kind: "goal"))
        XCTAssertFalse(NanoMuseFences.contains(text, kind: "feed"))
        let stripped = NanoMuseFences.strip(text)
        XCTAssertFalse(stripped.contains("nanomuse-goal"))
        XCTAssertTrue(stripped.contains("Here you go."))
        XCTAssertTrue(stripped.contains("Done."))
    }

    func testFencesSplitIntoPieces() {
        let text = "Before\n```nanomuse-feed\n{\"title\":\"A\",\"body\":\"B\"}\n```\nAfter"
        let pieces = NanoMuseFences.pieces(text)
        XCTAssertEqual(pieces.count, 3)
        XCTAssertEqual(pieces.first, .prose("Before"))
        if case .block(let kind, let json) = pieces[1] {
            XCTAssertEqual(kind, "feed")
            XCTAssertTrue(json.contains("\"title\""))
        } else {
            XCTFail("second piece should be the block")
        }
        XCTAssertEqual(pieces.last, .prose("After"))
    }

    func testFenceRoundTrip() {
        let fence = NanoMuseFences.fence("goal-update", ["goal_id": "g1", "progress": 40])
        XCTAssertTrue(fence.hasPrefix("```nanomuse-goal-update\n"))
        XCTAssertEqual(NanoMuseFences.pieces(fence).count, 1)
    }

    // MARK: - Day

    func testParseClock() {
        XCTAssertEqual(NanoMuseDay.parseClock("09:30")?.hour, 9)
        XCTAssertEqual(NanoMuseDay.parseClock("09:30")?.minute, 30)
        XCTAssertEqual(NanoMuseDay.parseClock("7:05")?.hour, 7)
        XCTAssertNil(NanoMuseDay.parseClock("25:00"))
        XCTAssertNil(NanoMuseDay.parseClock("noon"))
        XCTAssertNil(NanoMuseDay.parseClock(nil))
    }

    // MARK: - Avatar words

    func testAvatarRequestsEnglish() {
        XCTAssertEqual(NanoMuseAvatarIntent.parseRequest("Change your avatar to a red panda"), "red panda")
        XCTAssertEqual(NanoMuseAvatarIntent.parseRequest("please switch your look into a small robot."), "small robot")
        XCTAssertEqual(NanoMuseAvatarIntent.parseRequest("new avatar: cyberpunk fox"), "cyberpunk fox")
        XCTAssertEqual(NanoMuseAvatarIntent.parseRequest("become a dragon"), "dragon")
        // "become better" is not a face.
        XCTAssertNil(NanoMuseAvatarIntent.parseRequest("become better at math"))
        XCTAssertNil(NanoMuseAvatarIntent.parseRequest("be quiet"))
        XCTAssertNil(NanoMuseAvatarIntent.parseRequest("What is the weather like?"))
    }

    func testAvatarRequestsChinese() {
        XCTAssertEqual(NanoMuseAvatarIntent.parseRequest("把你的形象换成一只橘猫"), "一只橘猫")
        XCTAssertEqual(NanoMuseAvatarIntent.parseRequest("换个头像：赛博朋克狐狸"), "赛博朋克狐狸")
        XCTAssertEqual(NanoMuseAvatarIntent.parseRequest("变成一条小龙吧"), "一条小龙")
        XCTAssertNil(NanoMuseAvatarIntent.parseRequest("今天天气怎么样"))
    }

    func testAvatarChoices() {
        XCTAssertEqual(NanoMuseAvatarIntent.parseChoice("2"), .index(1))
        XCTAssertEqual(NanoMuseAvatarIntent.parseChoice("the third one"), .index(2))
        XCTAssertEqual(NanoMuseAvatarIntent.parseChoice("I'll take the first"), .index(0))
        XCTAssertEqual(NanoMuseAvatarIntent.parseChoice("第二个"), .index(1))
        XCTAssertEqual(NanoMuseAvatarIntent.parseChoice("就第四个吧"), .index(3))
        XCTAssertEqual(NanoMuseAvatarIntent.parseChoice("右下"), .index(3))
        XCTAssertEqual(NanoMuseAvatarIntent.parseChoice("regenerate"), .regenerate)
        XCTAssertEqual(NanoMuseAvatarIntent.parseChoice("都不喜欢"), .regenerate)
        XCTAssertNil(NanoMuseAvatarIntent.parseChoice("tell me more about option two"))
    }

    // MARK: - Goals

    func testGoalCategoryFallsBackToOther() {
        XCTAssertEqual(NanoMuseGoalCategory.from("HEALTH"), .health)
        XCTAssertEqual(NanoMuseGoalCategory.from("whatever"), .other)
        XCTAssertEqual(NanoMuseGoalCategory.from(nil), .other)
    }

    // MARK: - Feed

    func testFrontMatterSplit() {
        let (meta, body) = NanoMusePost.splitFrontMatter("---\ntitle: Hello\ntype: brief\n---\nThe body\nmore")
        XCTAssertEqual(meta["title"], "Hello")
        XCTAssertEqual(meta["type"], "brief")
        XCTAssertEqual(body, "The body\nmore")
        let (none, plain) = NanoMusePost.splitFrontMatter("just text")
        XCTAssertTrue(none.isEmpty)
        XCTAssertEqual(plain, "just text")
    }

    // MARK: - Scheduler arithmetic

    private func date(_ y: Int, _ mo: Int, _ d: Int, _ h: Int, _ mi: Int, _ cal: Calendar) -> Date {
        cal.date(from: DateComponents(year: y, month: mo, day: d, hour: h, minute: mi))!
    }

    func testDailyRoutineNextDue() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC")!
        var routine = NanoMuseRoutine(label: "Brief", prompt: "x", hour: 8, minute: 0)
        routine.createdAt = date(2026, 10, 1, 7, 0, cal)
        // created before 08:00 → due the same day
        XCTAssertEqual(routine.nextDue(after: date(2026, 10, 1, 7, 30, cal), calendar: cal), date(2026, 10, 1, 8, 0, cal))
        // already fired this slot → tomorrow
        routine.lastFiredAt = date(2026, 10, 1, 8, 1, cal)
        XCTAssertEqual(routine.nextDue(after: date(2026, 10, 1, 9, 0, cal), calendar: cal), date(2026, 10, 2, 8, 0, cal))
    }

    func testRoutineCreatedAfterSlotWaitsForTomorrow() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC")!
        var routine = NanoMuseRoutine(label: "Brief", prompt: "x", hour: 8, minute: 0)
        routine.createdAt = date(2026, 10, 1, 9, 0, cal)
        XCTAssertEqual(routine.nextDue(after: date(2026, 10, 1, 9, 5, cal), calendar: cal), date(2026, 10, 2, 8, 0, cal))
    }

    func testWeekdaysRoutineSkipsTheWeekend() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC")!
        var routine = NanoMuseRoutine(label: "Standup", prompt: "x", hour: 9, minute: 0, repeatMode: .weekdays)
        routine.createdAt = date(2026, 10, 1, 0, 0, cal)
        // 2026-10-03 is a Saturday
        XCTAssertEqual(routine.nextDue(after: date(2026, 10, 3, 10, 0, cal), calendar: cal), date(2026, 10, 5, 9, 0, cal))
    }

    func testOnceRoutineCreatedAfterItsTimeRunsTomorrow() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC")!
        var routine = NanoMuseRoutine(label: "Call", prompt: "x", hour: 18, minute: 0, repeatMode: .once)
        routine.createdAt = date(2026, 10, 1, 19, 0, cal)
        // made at 19:00 for 18:00 → tomorrow at 18:00, not never
        XCTAssertEqual(routine.nextDue(after: date(2026, 10, 1, 19, 5, cal), calendar: cal), date(2026, 10, 2, 18, 0, cal))
        // made before its time → today; once run → spent
        routine.createdAt = date(2026, 10, 1, 15, 0, cal)
        XCTAssertEqual(routine.nextDue(after: date(2026, 10, 1, 15, 5, cal), calendar: cal), date(2026, 10, 1, 18, 0, cal))
        routine.lastFiredAt = date(2026, 10, 1, 18, 0, cal)
        XCTAssertNil(routine.nextDue(after: date(2026, 10, 1, 18, 5, cal), calendar: cal))
    }

    func testIntervalRoutineCountsFromTheLastRun() {
        let cal = Calendar(identifier: .gregorian)
        var routine = NanoMuseRoutine(label: "Check-in", prompt: "x", hour: 9, minute: 0)
        routine.intervalHours = 6
        let fired = Date(timeIntervalSince1970: 1_800_000_000)
        routine.lastFiredAt = fired
        XCTAssertEqual(routine.nextDue(after: fired.addingTimeInterval(60), calendar: cal), fired.addingTimeInterval(6 * 3600))
    }

    // MARK: - Region (contract C5)

    func testMainlandRule() {
        XCTAssertTrue(NanoMuseRegion.isMainland(languageCode: "zh", scriptCode: "Hans", regionCode: nil, signedInWithPhone: false, relayRegion: nil))
        XCTAssertTrue(NanoMuseRegion.isMainland(languageCode: "zh", scriptCode: nil, regionCode: "CN", signedInWithPhone: false, relayRegion: nil))
        XCTAssertTrue(NanoMuseRegion.isMainland(languageCode: "zh", scriptCode: nil, regionCode: nil, signedInWithPhone: false, relayRegion: nil))
        XCTAssertFalse(NanoMuseRegion.isMainland(languageCode: "zh", scriptCode: "Hant", regionCode: "TW", signedInWithPhone: false, relayRegion: nil))
        XCTAssertFalse(NanoMuseRegion.isMainland(languageCode: "en", scriptCode: nil, regionCode: "US", signedInWithPhone: false, relayRegion: nil))
        XCTAssertTrue(NanoMuseRegion.isMainland(languageCode: "en", scriptCode: nil, regionCode: "US", signedInWithPhone: true, relayRegion: nil))
        XCTAssertTrue(NanoMuseRegion.isMainland(languageCode: "en", scriptCode: nil, regionCode: "US", signedInWithPhone: false, relayRegion: "CN"))
    }

    // MARK: - First run

    func testFirstRunLeadsToTheServer() {
        // Without the account's server nothing answers: the setup is there, whatever else the phone has.
        XCTAssertTrue(NanoMuseFirstRun.needed(signedIn: false, hasSessions: true, done: true))
        XCTAssertFalse(NanoMuseFirstRun.needed(signedIn: true, hasSessions: true, done: true))
        XCTAssertTrue(NanoMuseFirstRun.needed(signedIn: true, hasSessions: false, done: false))
        XCTAssertFalse(NanoMuseFirstRun.needed(signedIn: true, hasSessions: false, done: true))
        XCTAssertFalse(NanoMuseFirstRun.needed(signedIn: true, hasSessions: true, done: false))
    }

    func testFirstRunStages() {
        func stage(signedIn: Bool, fresh: Bool = false, answered: Bool = false, notifications: Bool = false) -> NanoMuseFirstRun.Stage {
            NanoMuseFirstRun.stage(signedIn: signedIn, fresh: fresh, passwordAnswered: answered, notificationsSeen: notifications)
        }
        XCTAssertEqual(stage(signedIn: false), .welcome)
        XCTAssertEqual(stage(signedIn: true, fresh: true), .password)
        // No page asks for a model or a key.
        XCTAssertEqual(stage(signedIn: true, fresh: true, answered: true), .notifications)
        XCTAssertEqual(stage(signedIn: true, notifications: true), .meet)
        // Three dots: account · phone · meet.
        XCTAssertEqual([NanoMuseFirstRun.Stage.welcome, .password, .notifications, .meet].map(NanoMuseFirstRun.dot), [0, 0, 1, 2])
    }

    // MARK: - Header status line (Android §2.2 order)

    func testStatusLinePriority() {
        XCTAssertEqual(NanoMuseStatus.line(waiting: true, needsApproval: true, processing: true, toolName: "shell", toolTitle: "Running ls", request: "hi", studio: "Drawing", motion: "Animating 1/4…"), AppLocalized("Needs approval"))
        XCTAssertEqual(NanoMuseStatus.line(waiting: true, processing: true, toolName: "shell", toolTitle: "Running ls", request: "hi", studio: "Drawing"), AppLocalized("Waiting for you"))
        XCTAssertEqual(NanoMuseStatus.line(waiting: false, processing: true, toolName: "shell", toolTitle: "Running ls", request: "hi", studio: "Drawing"), "Drawing")
        XCTAssertEqual(NanoMuseStatus.line(waiting: false, processing: true, toolName: "shell", toolTitle: "Running ls", request: "hi", studio: nil), "Running ls")
        XCTAssertEqual(NanoMuseStatus.line(waiting: false, processing: true, toolName: "text", toolTitle: "", request: "hi", studio: nil), AppLocalized("Writing the reply"))
        XCTAssertEqual(NanoMuseStatus.line(waiting: false, processing: true, toolName: "", toolTitle: "", request: "Plan my week", studio: nil), String(format: AppLocalized("On it: %@"), "Plan my week"))
        XCTAssertEqual(NanoMuseStatus.line(waiting: false, processing: true, toolName: "", toolTitle: "", request: nil, studio: nil), AppLocalized("On it"))
        XCTAssertEqual(NanoMuseStatus.line(waiting: false, processing: false, toolName: "", toolTitle: "", request: "hi", studio: nil, motion: "Animating 2/4…"), "Animating 2/4…")
        XCTAssertNil(NanoMuseStatus.line(waiting: false, processing: false, toolName: "", toolTitle: "", request: "hi", studio: nil))
    }

    // MARK: - Appearance

    func testAvatarSizes() {
        XCTAssertEqual(NanoMuseAvatarSize.small.points, 44)
        XCTAssertEqual(NanoMuseAvatarSize.medium.points, 56)
        XCTAssertEqual(NanoMuseAvatarSize.large.points, 66)
        XCTAssertEqual(NanoMuseAvatarSize.extraLarge.points, 76)
        XCTAssertNil(NanoMuseAvatarSize.hidden.points)
        XCTAssertEqual(NanoMuseAvatarSize.stored(nil), .extraLarge)
        XCTAssertEqual(NanoMuseAvatarSize.stored("junk"), .extraLarge)
        XCTAssertEqual(NanoMuseAvatarSize.stored("small"), .small)
    }

    // MARK: - Transcript

    func testAssistantBubbleStaysBareForCodeAndTables() {
        XCTAssertFalse(NanoMuseAssistantBubble.isBare("Here is the plan."))
        XCTAssertTrue(NanoMuseAssistantBubble.isBare("```swift\nlet a = 1\n```"))
        XCTAssertTrue(NanoMuseAssistantBubble.isBare("| a | b |\n|---|---|\n| 1 | 2 |"))
        XCTAssertTrue(NanoMuseAssistantBubble.isBare("<table><tr><td>1</td></tr></table>"))
    }

    // MARK: - Coding bridge

    func testCodingRunFoldsEvents() {
        var run = NanoMuseCodingBridge.LiveRun(text: "fix the test")
        run = NanoMuseCodingBridge.step(run, event: ["kind": "started", "run": "r1", "session_id": "s1"])
        XCTAssertEqual(run.id, "r1")
        XCTAssertEqual(run.sessionId, "s1")
        run = NanoMuseCodingBridge.step(run, event: ["kind": "text", "text": "Looking", "partial": true])
        run = NanoMuseCodingBridge.step(run, event: ["kind": "text", "text": " at it", "partial": true])
        XCTAssertEqual(run.current, "Looking at it")
        run = NanoMuseCodingBridge.step(run, event: ["kind": "text", "text": "Looking at it."])
        XCTAssertEqual(run.output, "Looking at it.")
        XCTAssertEqual(run.current, "")
        run = NanoMuseCodingBridge.step(run, event: ["kind": "tool", "text": "read_file"])
        XCTAssertEqual(run.tools, 1)
        XCTAssertEqual(run.lastTool, "read_file")
        let done = NanoMuseCodingBridge.finish(run, reply: ["id": "r1", "status": "done", "output": "", "tools": 3])
        XCTAssertEqual(done.output, "Looking at it.")
        XCTAssertEqual(done.status, "done")
        XCTAssertEqual(done.tools, 3)
        let withOutput = NanoMuseCodingBridge.finish(run, reply: ["output": "Final answer", "error": "boom"])
        XCTAssertEqual(withOutput.output, "Final answer")
        XCTAssertEqual(withOutput.error, "boom")
    }

    // MARK: - Video generation (pure parts)

    func testVersionCompare() {
        XCTAssertEqual(NanoMuseUpdateCheck.compareVersions("1.4.0", "1.4.0"), 0)
        XCTAssertEqual(NanoMuseUpdateCheck.compareVersions("v1.4.0", "1.4"), 0, "a missing part is 0; a leading v is ignored")
        XCTAssertEqual(NanoMuseUpdateCheck.compareVersions("1.10.0", "1.9.9"), 1, "numbers, not strings")
        XCTAssertEqual(NanoMuseUpdateCheck.compareVersions("1.4.0", "1.4.1"), -1)
        XCTAssertEqual(NanoMuseUpdateCheck.compareVersions("1.4.0", "1.4.0-beta.1"), 1, "a release beats its pre-release")
        XCTAssertEqual(NanoMuseUpdateCheck.compareVersions("1.4.0-beta.1", "1.4.0-beta.2"), -1)
        XCTAssertEqual(NanoMuseUpdateCheck.compareVersions("1.4.0+7", "1.4.0+9"), 0, "build metadata does not count")
        XCTAssertEqual(NanoMuseUpdateCheck.normalize(" v2.0.1\n"), "2.0.1")
    }

    func testUpdateIndexReadsTheReleasesList() {
        // The index as nanomuse.cn/dl/index.json is written: releases newest first, each with a tag.
        let index: [String: Any] = [
            "repo": "FelixSteindorff/PuckAgent",
            "releases": [["tag": "v1.0.0", "name": "Puck 1.0.0", "assets": [String]()], ["tag": "v0.1.41"]],
        ]
        XCTAssertEqual(NanoMuseUpdateCheck.parseIndex(index), "v1.0.0", "the newest release's tag, as Android reads it")
        XCTAssertEqual(NanoMuseUpdateCheck.parseIndex(["releases": [["tag": ""], ["tag": "v0.9.0"]]]), "v0.9.0", "an empty tag is skipped")
        XCTAssertNil(NanoMuseUpdateCheck.parseIndex(["repo": "FelixSteindorff/PuckAgent"]), "no releases, no answer")
        XCTAssertNil(NanoMuseUpdateCheck.parseIndex(["releases": [[String: Any]]()]))
        // The older shapes still read.
        XCTAssertEqual(NanoMuseUpdateCheck.parseIndex(["ios": ["version": "1.2.0", "page": "https://example.invalid/r"]]), "1.2.0")
        XCTAssertEqual(NanoMuseUpdateCheck.parseIndex(["latest": "1.1.0"]), "1.1.0")
        // GitHub's release object.
        XCTAssertEqual(NanoMuseUpdateCheck.parseGitHubLatest(["tag_name": "v1.0.0", "html_url": "https://example.invalid/tag"]), "v1.0.0")
        XCTAssertNil(NanoMuseUpdateCheck.parseGitHubLatest(["message": "Not Found"]))
    }

    @MainActor func testALinkToADocumentHasItsTitle() {
        let files = NanoMuseSync.attachments(from: [
            ["name": "rent.html", "mime": "text/html", "size": 9, "title": "Rent and power"],
            ["name": "a[1].html", "mime": "text/html", "size": 9],
            ["name": "b.html", "mime": "text/html", "size": 9, "title": "*Bold* [x](https://example.invalid) <b>"],
            ["name": "c.html", "mime": "text/html", "size": 9, "title": " [] "],
        ])
        XCTAssertEqual(files?.map(\.linkLabel), ["Rent and power", "a1.html", "Bold x(https://example.invalid) b", "c.html"])
    }

    @MainActor func testTheLatestReleaseIsForgottenWithAnotherVersionOrBuild() throws {
        let suite = "update-check-\(UUID().uuidString)"
        let kept = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { kept.removePersistentDomain(forName: suite) }
        func check(_ version: String, _ build: String) -> NanoMuseUpdateCheck { NanoMuseUpdateCheck(defaults: kept, version: version, build: build) }
        // what a version before this one kept, which did not say who had looked
        kept.set("v1.1.0", forKey: "nm.update.latest")
        kept.set(Date().timeIntervalSince1970, forKey: "nm.update.checked_at")
        XCTAssertNil(check("1.3.0", "37").latest)
        XCTAssertTrue(check("1.3.0", "37").isStale())

        check("1.3.0", "37").keep("v1.3.0")
        XCTAssertEqual(check("1.3.0", "37").latest, "v1.3.0")
        XCTAssertFalse(check("1.3.0", "37").isStale())
        XCTAssertTrue(check("1.3.0", "37").isStale(now: Date().addingTimeInterval(25 * 3600)))
        XCTAssertNil(check("1.3.0", "38").latest, "another build")
        XCTAssertNil(check("1.3.1", "37").latest, "another version")
    }

    @MainActor func testTheVersionRowKnowsATestVersion() throws {
        let suite = "update-row-\(UUID().uuidString)"
        let kept = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { kept.removePersistentDomain(forName: suite) }
        let check = NanoMuseUpdateCheck(defaults: kept, version: "1.3.0", build: "38")
        check.keep("v1.2.0")
        XCTAssertEqual(check.latestLine, String(format: AppLocalized("You have a test version, %@ is published"), "1.2.0"))
        XCTAssertFalse(check.latestIsNewer)
        XCTAssertFalse(check.isStale(now: Date().addingTimeInterval(1800)))
        XCTAssertTrue(check.isStale(now: Date().addingTimeInterval(3700)), "the release of the test version is likely next")
        check.keep("v1.3.0")
        XCTAssertEqual(check.latestLine, String(format: AppLocalized("Latest %@. You have it"), "1.3.0"))
        check.keep("v1.4.0")
        XCTAssertTrue(check.latestIsNewer)
        XCTAssertEqual(check.latestLine, String(format: AppLocalized("%@ is out. It comes through TestFlight"), "1.4.0"))
    }

    // MARK: - Voice preferences

    func testVoiceInputButtonDefaultsOffAndStaysVisibleWhileActive() {
        let suite = "NanoMuseLogicTests.voice.\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }

        XCTAssertFalse(NanoMuseVoicePrefs.defaultShowVoiceInput)
        XCTAssertFalse(NanoMuseVoicePrefs.storedShowVoiceInput(in: defaults))
        XCTAssertFalse(NanoMuseVoicePrefs.shouldShowComposerMic(showButton: false, isVoiceActive: false))
        XCTAssertTrue(NanoMuseVoicePrefs.shouldShowComposerMic(showButton: false, isVoiceActive: true))
        XCTAssertTrue(NanoMuseVoicePrefs.shouldShowComposerMic(showButton: true, isVoiceActive: false))

        defaults.set(true, forKey: NanoMuseVoicePrefs.showVoiceInputKey)
        XCTAssertTrue(NanoMuseVoicePrefs.storedShowVoiceInput(in: defaults))
    }

    // MARK: - Custom API provider sync

    func testProviderSyncLoopbackAndCanonicalIdsMatchAcrossPlatforms() {
        XCTAssertTrue(NanoMuseProviderSync.isLoopbackURL("http://localhost:11434/v1"))
        XCTAssertTrue(NanoMuseProviderSync.isLoopbackURL("http://127.0.0.1:8080/v1"))
        XCTAssertTrue(NanoMuseProviderSync.isLoopbackURL("http://127.0.1.1:8000/v1"))
        XCTAssertTrue(NanoMuseProviderSync.isLoopbackURL("http://[::1]:11434/v1"))
        XCTAssertTrue(NanoMuseProviderSync.isLoopbackURL("http://0.0.0.0:11434/v1"))
        XCTAssertTrue(NanoMuseProviderSync.isLoopbackURL("http://ollama.localhost:11434/v1"))
        XCTAssertTrue(NanoMuseProviderSync.isLoopbackURL(""))
        XCTAssertFalse(NanoMuseProviderSync.isLoopbackURL("https://api.openai.com/v1"))
        XCTAssertFalse(NanoMuseProviderSync.isLoopbackURL("https://relay.example.com/v1"))
        XCTAssertFalse(NanoMuseProviderSync.isLoopbackURL("http://192.168.1.20:11434/v1"))

        XCTAssertEqual(
            NanoMuseProviderSync.canonicalSyncId(
                provider: "bailian",
                protocolName: "openai",
                baseURL: "https://dashscope.aliyuncs.com/compatible-mode/v1",
                officialURLs: ["https://dashscope.aliyuncs.com/compatible-mode/v1"]
            ),
            "bailian"
        )
        XCTAssertEqual(
            NanoMuseProviderSync.canonicalSyncId(
                provider: "gemini",
                protocolName: "gemini",
                baseURL: "https://generativelanguage.googleapis.com/v1beta/openai",
                officialURLs: ["https://generativelanguage.googleapis.com/v1beta"]
            ),
            "gemini"
        )
        let a = NanoMuseProviderSync.canonicalSyncId(provider: "custom", protocolName: "openai", baseURL: "https://relay.example.com/v1")
        let b = NanoMuseProviderSync.canonicalSyncId(provider: "custom", protocolName: "openai", baseURL: "https://RELAY.EXAMPLE.COM")
        XCTAssertEqual(a, b)
        XCTAssertTrue(a.hasPrefix("custom-"))
        XCTAssertEqual(a.count, 19)

        let mapped = NanoMuseProviderSync.resolveTargetMapping(
            providerSlug: "openrouter",
            protocolName: "openai",
            baseURL: "https://openrouter.ai/api/v1",
            appendV1: true
        )
        XCTAssertEqual(mapped.providerType, .openRouter)
        XCTAssertNil(mapped.customBaseURL)

        let responses = NanoMuseProviderSync.resolveTargetMapping(
            providerSlug: "custom",
            protocolName: "openai-responses",
            baseURL: "https://relay.example.com/v1",
            appendV1: true
        )
        XCTAssertEqual(responses.providerType, .openAIResponses)
        XCTAssertEqual(responses.customBaseURL, "https://relay.example.com/v1")
    }
}
