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
        XCTAssertEqual(NanoMuseFences.blocks("goal", in: text).count, 2)
        XCTAssertEqual(NanoMuseFences.lastObject("goal", in: text)?["title"] as? String, "Run three times a week")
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
        XCTAssertEqual(NanoMuseFences.lastObject("goal-update", in: fence)?["goal_id"] as? String, "g1")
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

    func testGoalFromBlock() throws {
        let block: [String: Any] = [
            "title": " Learn 20 Spanish words a week ",
            "why": "trip in June",
            "category": "interests",
            "check_every_hours": 48,
            "check_time": "at 18:30",
            "steps": ["Pick a list", "", "Review on Sunday"],
            "first_check": "How did the first list go?",
        ]
        let parsed = try XCTUnwrap(NanoMuseGoal.from(block: block))
        XCTAssertEqual(parsed.goal.title, "Learn 20 Spanish words a week")
        XCTAssertEqual(parsed.goal.category, .interests)
        XCTAssertEqual(parsed.goal.checkEveryHours, 48)
        XCTAssertEqual(parsed.goal.checkHour, 18)
        XCTAssertEqual(parsed.goal.checkMinute, 30)
        XCTAssertEqual(parsed.goal.steps.map(\.text), ["Pick a list", "Review on Sunday"])
        XCTAssertEqual(parsed.firstCheck, "How did the first list go?")
        XCTAssertNil(NanoMuseGoal.from(block: ["title": "  "]))
    }

    func testGoalUpdateBlock() {
        let update = NanoMuseGoal.Update(block: ["goal_id": "g1", "progress": 140, "status": "attention", "note": "slipping"])
        XCTAssertEqual(update?.goalId, "g1")
        XCTAssertEqual(update?.progress, 100)
        XCTAssertEqual(update?.status, .active)
        XCTAssertEqual(update?.note, "slipping")
        XCTAssertEqual(NanoMuseGoal.Update(block: ["status": "done"])?.status, .done)
        XCTAssertNil(NanoMuseGoal.Update(block: ["note": "   "]))
    }

    func testGoalCategoryFallsBackToOther() {
        XCTAssertEqual(NanoMuseGoalCategory.from("HEALTH"), .health)
        XCTAssertEqual(NanoMuseGoalCategory.from("whatever"), .other)
        XCTAssertEqual(NanoMuseGoalCategory.from(nil), .other)
    }

    // MARK: - Feed

    func testFeedDraftFromBlock() {
        let draft = NanoMusePost.Draft(block: ["title": "Rain later", "body": "Take the umbrella.", "type": "REMINDER", "emoji": "☔️", "source": "weather; calendar"])
        XCTAssertEqual(draft?.type, "reminder")
        XCTAssertEqual(draft?.source, ["weather", "calendar"])
        XCTAssertEqual(NanoMusePost.Draft(block: ["title": "x", "body": "y", "type": "nonsense"])?.type, "note")
        XCTAssertNil(NanoMusePost.Draft(block: ["title": "x"]))
    }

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

    // MARK: - Models (contract C4)

    func testRecommendedChatPrefersTheRelaysLaneThenFallsBackForOldMenus() {
        let current: [[String: Any]] = [
            [
                "id": "Qwen/Qwen3.6-27B-FP8",
                "nanomuse": [
                    "for": ["chat", "gui"],
                    "recommended": true,
                    "recommended_for": ["chat", "gui"],
                ],
            ],
        ]
        XCTAssertEqual(NanoMuseModelMenu.recommendedChat(current)?["id"] as? String, NanoMuseModelMenu.defaultChatModel)
        XCTAssertEqual(NanoMuseModelMenu.guiModel(current), NanoMuseModelMenu.defaultGuiModel)
        let marked: [[String: Any]] = [
            ["id": "qwen3.8-flash", "for": ["chat"]],
            ["id": "qwen3.8-27b", "for": ["chat", "gui"], "nanomuse": ["recommended": true]],
        ]
        XCTAssertEqual(NanoMuseModelMenu.recommendedChat(marked)?["id"] as? String, "qwen3.8-27b")
        let plain: [[String: Any]] = [
            ["id": "qwen3.8-27b", "for": ["gui"]],
            ["id": "deepseek-v4.1-flash", "for": ["chat"]],
        ]
        XCTAssertEqual(NanoMuseModelMenu.recommendedChat(plain)?["id"] as? String, "deepseek-v4.1-flash")
        let drawsOnly: [[String: Any]] = [["id": "qwen3.8-27b", "for": ["gui"]]]
        XCTAssertNil(NanoMuseModelMenu.recommendedChat(drawsOnly))
        XCTAssertEqual(NanoMuseModelMenu.guiModel(plain), "qwen3.8-27b")
        // the relay 0.17 shape: the lanes live under `nanomuse`, next to its other flags
        let relay: [[String: Any]] = [
            ["id": "qwen3.8-27b", "nanomuse": ["for": ["gui", "chat"], "recommended": true, "recommended_for": ["gui"]]],
            ["id": "deepseek-v4.1-flash", "nanomuse": ["for": ["chat"], "recommended": true, "recommended_for": ["chat"]]],
            ["id": "qwen3.8-flash", "nanomuse": ["for": ["chat"], "recommended": false]],
        ]
        XCTAssertEqual(NanoMuseModelMenu.recommendedChat(relay)?["id"] as? String, "deepseek-v4.1-flash")
        XCTAssertEqual(NanoMuseModelMenu.guiModel(relay), "qwen3.8-27b")
        XCTAssertEqual(NanoMuseModelMenu.lanes(relay[0]), ["gui", "chat"])
    }

    func testDeepSeekVisionRule() {
        XCTAssertEqual(NanoMuseVision.deepSeekSees("deepseek-v4.1-flash"), true)
        XCTAssertEqual(NanoMuseVision.deepSeekSees("deepseek/deepseek-v4.1-flash"), true)
        XCTAssertEqual(NanoMuseVision.deepSeekSees("deepseek-v4-pro"), false)
        XCTAssertEqual(NanoMuseVision.deepSeekSees("deepseek-chat"), false)
        XCTAssertEqual(NanoMuseVision.deepSeekSees("deepseek-r1"), false)
        XCTAssertEqual(NanoMuseVision.deepSeekSees("deepseek-ocr"), true)
        XCTAssertEqual(NanoMuseVision.deepSeekSees("deepseek-vl2"), false)
        XCTAssertNil(NanoMuseVision.deepSeekSees("qwen3.8-27b"))
        XCTAssertEqual(NanoMuseVision.guess(id: "deepseek-chat"), .textOnly)
        XCTAssertEqual(NanoMuseVision.guess(id: "deepseek-v4.1-flash"), .vision)
        XCTAssertEqual(NanoMuseVision.guess(id: "qwen3.8-27b"), .vision)
        XCTAssertNil(NanoMuseVision.guess(id: "some-unknown-model"))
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

    // MARK: - First conversation (naming)

    func testNamingBlockParsing() {
        let text = "What should I call you?\n```nanomuse-naming\n{\"user_address\": \"“Li”\", \"suggest\": [\"Pip\", \"Pip\", \"'Wren'\", \"Sol\", \"Fig\"]}\n```"
        let block = NanoMuseFirstConversation.parseBlock(text)
        XCTAssertEqual(block?.userAddress, "Li")
        XCTAssertTrue(block?.addressGiven ?? false)
        XCTAssertEqual(block?.suggestions, ["Pip", "Wren", "Sol"])
        XCTAssertNil(block?.agentName)
        XCTAssertNil(NanoMuseFirstConversation.parseBlock("no block here"))
        XCTAssertNil(NanoMuseFirstConversation.parseBlock(nil))
    }

    func testCleanName() {
        XCTAssertEqual(NanoMuseFirstConversation.cleanName("「小满」。"), "小满")
        XCTAssertEqual(NanoMuseFirstConversation.cleanName("  Juno!  "), "Juno")
        XCTAssertNil(NanoMuseFirstConversation.cleanName("a name that is far too long to use"))
        XCTAssertNil(NanoMuseFirstConversation.cleanName("two\nlines"))
        XCTAssertNil(NanoMuseFirstConversation.cleanName(""))
        XCTAssertNil(NanoMuseFirstConversation.cleanName(nil))
    }

    func testWithAddressWritesAndReplacesTheLine() {
        let fresh = NanoMuseFirstConversation.withAddress("Li", in: "")
        XCTAssertEqual(fresh, "## About the user\n- Call them: Li\n")
        let appended = NanoMuseFirstConversation.withAddress("Li", in: "# GLOBAL\nSome notes.\n\n")
        XCTAssertTrue(appended.hasSuffix("## About the user\n- Call them: Li\n"))
        XCTAssertTrue(appended.hasPrefix("# GLOBAL\nSome notes."))
        let replaced = NanoMuseFirstConversation.withAddress("Wei", in: appended)
        XCTAssertTrue(replaced.contains("- Call them: Wei"))
        XCTAssertFalse(replaced.contains("- Call them: Li"))
        XCTAssertEqual(replaced.components(separatedBy: "- Call them:").count, 2)
    }

    func testPoolPickIsStableAndDistinct() {
        let a = NanoMuseFirstConversation.poolPick(seed: "session-1", chinese: false)
        let b = NanoMuseFirstConversation.poolPick(seed: "session-1", chinese: false)
        XCTAssertEqual(a, b)
        XCTAssertEqual(a.count, 2)
        XCTAssertNotEqual(a[0], a[1])
        let zh = NanoMuseFirstConversation.poolPick(seed: "x", chinese: true)
        XCTAssertTrue(NanoMuseFirstConversation.namePoolZH.contains(zh[0]))
    }

    func testRealSessionKeys() {
        XCTAssertTrue(NanoMuseFirstConversation.isRealSession("3F2504E0-4F89-11D3-9A0C-0305E82C3301"))
        XCTAssertFalse(NanoMuseFirstConversation.isRealSession("__new__3F2504E0-4F89-11D3-9A0C-0305E82C3301"))
        XCTAssertFalse(NanoMuseFirstConversation.isRealSession("draft"))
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

    // MARK: - Shared connectors (contract C3)

    func testSharedConnectorEntriesCarryNoSecrets() {
        let now = Date().timeIntervalSince1970
        let servers = [
            MCPServerConfig(id: "github", note: nil, enabled: true, createdAt: now, updatedAt: now,
                            url: "https://api.githubcopilot.com/mcp/", headers: ["Authorization": "Bearer SECRET"], oauth: nil,
                            command: nil, args: nil, env: nil, startupTimeoutSeconds: nil),
            MCPServerConfig(id: "maps", note: "Maps", enabled: false, createdAt: now - 10, updatedAt: now,
                            url: "https://example.invalid/mcp?key=SECRET", headers: nil, oauth: nil,
                            command: nil, args: nil, env: nil, startupTimeoutSeconds: nil),
            MCPServerConfig(id: "local", note: nil, enabled: true, createdAt: now - 20, updatedAt: now,
                            url: nil, headers: nil, oauth: nil,
                            command: "npx", args: ["thing"], env: nil, startupTimeoutSeconds: nil),
        ]
        let mine = NanoMuseSharedConnectors.mine(servers: servers, catalogue: [], device: "Li's iPhone", deviceId: "phone-abc")
        XCTAssertEqual(mine.count, 2, "a stdio command is not a service anyone else can sign in to")
        XCTAssertEqual(mine[0]["id"] as? String, "github")
        XCTAssertEqual(mine[0]["auth"] as? String, "key")
        XCTAssertEqual(mine[1]["url"] as? String, "https://example.invalid/mcp")
        XCTAssertEqual(mine[1]["auth"] as? String, "key")
        XCTAssertEqual(mine[1]["label"] as? String, "Maps")
        XCTAssertEqual(mine[1]["enabled"] as? Bool, false)
        for entry in mine {
            let keys = Set(entry.keys)
            XCTAssertEqual(keys, ["id", "label", "url", "auth", "device", "device_id", "enabled", "at"])
            for (_, value) in entry {
                XCTAssertFalse("\(value)".contains("SECRET"))
            }
        }
    }

    func testSharedConnectorParseAndStamp() {
        let raw: [[String: Any]] = [
            ["id": "slack", "label": "", "device": "Mac", "device_id": "mac-1", "enabled": true, "at": "2026-10-01T08:00:00Z"],
            ["id": "  ", "device_id": "mac-1"],
            ["id": "notion", "label": "Notion", "auth": "oauth", "device_id": "mac-2"],
        ]
        let parsed = NanoMuseSharedConnectors.parse(raw)
        XCTAssertEqual(parsed.map(\.id), ["slack", "notion"])
        XCTAssertEqual(parsed[0].label, "slack")
        XCTAssertEqual(parsed[0].auth, "open")
        XCTAssertEqual(parsed[1].auth, "oauth")
        XCTAssertTrue(parsed[1].enabled)
        let again = NanoMuseSharedConnectors.parse(NanoMuseSharedConnectors.serialize(parsed))
        XCTAssertEqual(again, parsed)
        let a = NanoMuseSharedConnectors.stamp([["id": "a", "enabled": true, "at": "1"], ["id": "b", "enabled": true, "at": "2"]])
        let b = NanoMuseSharedConnectors.stamp([["id": "b", "enabled": true, "at": "9"], ["id": "a", "enabled": true, "at": "8"]])
        XCTAssertEqual(a, b, "order and timestamps do not count as a change")
        let c = NanoMuseSharedConnectors.stamp([["id": "a", "enabled": false], ["id": "b", "enabled": true]])
        XCTAssertNotEqual(a, c)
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
        let found = NanoMuseUpdateCheck.parseIndex(index)
        XCTAssertEqual(found?.version, "v1.0.0", "the newest release's tag, as Android reads it")
        XCTAssertEqual(found?.page, NanoMuseUpdateCheck.downloadPage, "a tap leads to the download page")
        XCTAssertEqual(NanoMuseUpdateCheck.parseIndex(["releases": [["tag": ""], ["tag": "v0.9.0"]]])?.version, "v0.9.0", "an empty tag is skipped")
        XCTAssertNil(NanoMuseUpdateCheck.parseIndex(["repo": "FelixSteindorff/PuckAgent"]), "no releases, no answer")
        XCTAssertNil(NanoMuseUpdateCheck.parseIndex(["releases": [[String: Any]]()]))
        // The older shapes still read.
        XCTAssertEqual(NanoMuseUpdateCheck.parseIndex(["ios": ["version": "1.2.0", "page": "https://example.invalid/r"]]), NanoMuseUpdateCheck.Found(version: "1.2.0", page: "https://example.invalid/r"))
        XCTAssertEqual(NanoMuseUpdateCheck.parseIndex(["latest": "1.1.0"])?.page, NanoMuseUpdateCheck.downloadPage)
        // GitHub's release object.
        XCTAssertEqual(NanoMuseUpdateCheck.parseGitHubLatest(["tag_name": "v1.0.0", "html_url": "https://example.invalid/tag"]), NanoMuseUpdateCheck.Found(version: "v1.0.0", page: "https://example.invalid/tag"))
        XCTAssertNil(NanoMuseUpdateCheck.parseGitHubLatest(["message": "Not Found"]))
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
