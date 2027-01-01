import SwiftUI
import XCTest
@testable import Minis

/// The page *Models* of the server on the phone: what is offered, what is said, what is sent.
@MainActor
final class NanoMuseServerModelsTests: XCTestCase {
    private typealias Page = NanoMuseModelsPage

    private func provider(_ id: String = "ep-1", label: String = "Gate", tasks: [String] = ["chat"], check: String? = nil) -> [String: Any] {
        var row: [String: Any] = [
            "id": id, "kind": "address", "label": label, "address": "https://gateway.example/v1", "place": "internet",
            "key": "vault", "tasks": tasks, "keep": "",
            "models": [["id": "odd", "for": ["talk": "unknown", "recall": "unknown"]], ["id": "big", "for": ["talk": "yes"]], ["id": "embed", "for": ["recall": "yes"]]],
        ]
        row["check"] = check.map { ["state": $0, "code": "", "detail": ""] } ?? NSNull()
        return row
    }

    private func task(_ id: String = "chat", needs: String = "talk", source: String = "ep-1", model: String = "big",
                      state: String = "ok", code: String = "", automatic: String = "qwen3") -> [String: Any] {
        ["id": id, "needs": needs, "source": source, "provider": source.isEmpty ? "Home" : "Gate", "model": model,
         "automatic": ["provider": "Home", "model": automatic], "state": state, "code": code, "detail": "", "fit": "yes",
         "standin": NSNull(), "standin_answers": false]
    }

    private func page(tasks: [[String: Any]]? = nil, providers: [[String: Any]]? = nil, recall: String = "idle", done: Int = 0,
                      scan: [String: Any] = [:], signing: Bool = false, error: [String: Any]? = nil) -> [String: Any] {
        let look: [String: Any] = ["state": "idle", "range": "", "own": ["192.168.7.0/24"], "container": false, "done": 0, "total": 0, "alive": 0, "found": []]
        return [
            "on": true, "providers": providers ?? [provider()], "tasks": tasks ?? [task()],
            "vendors": [["id": "v", "name": "Vendor", "key_url": "", "regions": false]],
            "signin": ["pending": signing, "url": signing ? "https://example.com" : "", "paste": signing, "error": ""],
            "recall": ["state": recall, "done": done, "total": 100, "indexed": 3, "memories": 9],
            "scan": look.merging(scan) { $1 },
            "chat": NSNull(), "error": error ?? NSNull(), "something": "from a newer server",
        ]
    }

    func testOnlyWhatFitsIsOffered() throws {
        let page = try Page.parse(page())
        XCTAssertEqual(page.offers(page.tasks[0]).first?.models.map(\.id), ["ep-1\nbig", "ep-1\nodd"], "what nobody knows about comes last")
        XCTAssertNotEqual(page.offers(page.tasks[0])[0].models[1].text, "odd (Gate)", "and is marked")
        let recall = try Page.parse(self.page(tasks: [task("recall", needs: "recall", source: "off", model: "")]))
        XCTAssertEqual(recall.offers(recall.tasks[0]).first?.models.map(\.id), ["ep-1\nembed", "ep-1\nodd"])
        XCTAssertEqual(recall.fixedOffers(recall.tasks[0]).map(\.id), ["", "off\n"])
        let video = try Page.parse(self.page(tasks: [task("video", needs: "video", source: "", model: "")]))
        XCTAssertTrue(video.offers(video.tasks[0]).isEmpty)
    }

    /// A picker whose choice is in no row shows nothing at all.
    func testEveryChoiceHasExactlyOneRow() throws {
        let tasks = [task(), task(model: "gone"), task(source: "", model: "qwen3"), task(source: "", model: "", automatic: ""),
                     task("recall", needs: "recall", source: "off", model: ""), task("recall", needs: "recall", source: "ep-1", model: "embed"),
                     task("image", needs: "image", source: "slot:image", model: "paint")]
        for row in tasks {
            let page = try Page.parse(page(tasks: [row]))
            let job = page.tasks[0]
            let rows = page.fixedOffers(job).map(\.id) + page.offers(job).flatMap { $0.models.map(\.id) }
            XCTAssertEqual(rows.filter { $0 == page.current(job) }.count, 1, "\(row)")
            XCTAssertEqual(Set(rows).count, rows.count)
        }
        XCTAssertTrue(Page.choice("ep-1\na\nb") == (source: "ep-1", model: "a\nb"))
        XCTAssertTrue(Page.choice("") == (source: "", model: ""))
    }

    func testWhatIsSaid() throws {
        XCTAssertEqual(Page.fill("{model} ({provider}) {other}", ["model": "a{provider}", "provider": "P"]), "a{provider} (P) {other}")
        XCTAssertEqual(Page.reason("key", "HTTP 401"), Page.say("e_key"), "plain words, not the server's own")
        XCTAssertTrue(Page.reason("from_later", "why").contains("why"))
        XCTAssertEqual(Page.taskName("later"), "later", "a task this app does not know")
        let gone = try Page.parse(page(providers: [provider(tasks: ["chat", "recall"])]))
        XCTAssertTrue(Page.removal(gone.providers[0]).contains(Page.taskName("recall")))
        XCTAssertTrue(Page.removal(gone.providers[0]).contains(Page.say("removeRecall")))
    }

    /// One switch, only where the server has it, and the task says when nobody may step in.
    func testAModelAtHomeKeepsItsWordsAtHome() async throws {
        XCTAssertNil(try Page.parse(page()).standin_internet, "a server from before")
        var held = task()
        held["standin_held"] = ["provider": "Gate", "model": "far"]
        var answer = page(tasks: [held])
        answer["standin_internet"] = false
        let next = try Page.parse(answer)
        XCTAssertEqual(next.standin_internet, false)
        XCTAssertTrue(Page.about(next.tasks[0]).contains(Page.say("standinHeld", ["model": "far", "provider": "Gate"])))
        XCTAssertFalse(Page.about(next.tasks[0]).contains(Page.say("standinNone")))
    }

    func testAReasonIsNeverABareCode() {
        for code in ["other", "from_later", ""] {
            XCTAssertEqual(Page.reason(code, nil), Page.say("e_unknown"))
            XCTAssertEqual(Page.reason(code, code), Page.say("e_unknown"))
        }
        XCTAssertNotEqual(Page.say("e_unknown"), "modelspage.e_unknown")
        let refused = NanoMuseVoiceFailure(HubError(code: "voice_other", message: "only speed 1 is supported"))
        XCTAssertEqual(Page.reason(refused.code, refused.detail), Page.say("e_other", ["detail": "only speed 1 is supported"]))
        let away = NanoMuseVoiceFailure(HubError(code: "device_offline", message: "offline"))
        XCTAssertEqual([away.code, away.detail], ["unreachable", ""])
    }

    func testAVoiceWithOneSpeedIsSentNone() throws {
        var speak = task("speak", needs: "voice", model: "tts")
        speak["speed"] = 1.25
        let any = try XCTUnwrap(Page.parse(page(tasks: [speak])).tasks.first)
        XCTAssertEqual(Page.voiceChange("anna", 1.5, for: any)["speed"] as? Double, 1.5)
        speak["has_speed"] = false
        let one = try XCTUnwrap(Page.parse(page(tasks: [speak])).tasks.first)
        XCTAssertNil(Page.speed(1.25, for: one))
        XCTAssertEqual(Page.voiceChange("anna", 1.25, for: one).keys.sorted(), ["op", "voice"])
    }

    func testNewsIsSpokenOnceAndEveryQuarter() throws {
        let idle = try Page.parse(page())
        let one = try Page.parse(page(tasks: [task(state: "checking")], recall: "running", done: 1))
        let two = try Page.parse(page(tasks: [task(state: "checking")], recall: "running", done: 2))
        let quarter = try Page.parse(page(recall: "running", done: 25))
        XCTAssertEqual(Page.news(idle, one), Page.recallText(one.recall))
        XCTAssertEqual(Page.news(one, two), "")
        XCTAssertTrue(Page.news(two, quarter).contains(Page.state(quarter.tasks[0])))
        XCTAssertTrue(Page.news(two, quarter).contains(Page.recallText(quarter.recall)))
        XCTAssertEqual(Page.news(try Page.parse(page(signing: true)), idle), Page.say("signInStopped"))
    }

    func testChatAndBackgroundStandFirstAndTheRestIsFolded() throws {
        var speak = task("speak", needs: "voice", model: "tts", state: "failed", code: "unreachable")
        speak["has_speed"] = false
        var recall = task("recall", needs: "recall", model: "embed", state: "untried")
        recall["unlisted"] = true
        let page = try Page.parse(page(tasks: [task(), task("background"), task("standin", needs: "stand"), recall, speak,
                                               task("listen", needs: "hear", source: "", model: "", state: "none"), task("newer")]))
        XCTAssertEqual(page.mainJobs.map(\.id), ["chat", "background", "newer"], "a task this app does not know is not hidden")
        XCTAssertEqual(page.jobs(in: "advanced").map(\.id), ["standin", "recall"])
        XCTAssertTrue(page.jobs(in: "more").isEmpty)
        XCTAssertEqual(page.trouble.map(\.task.id), ["speak", "recall"])
        XCTAssertEqual(page.trouble.first?.group, "speech")
        XCTAssertTrue(Page.trouble(page.trouble[1].task).contains(Page.say("unlisted")))
        XCTAssertTrue(Page.summary(page.jobs(in: "speech")).contains(Page.say("offSpeech")))
        XCTAssertFalse(Page.about(page.jobs(in: "advanced")[0]).contains(Page.say("standinNone")))
        XCTAssertEqual(page.fixedOffers(page.jobs(in: "advanced")[0]).first?.text, Page.say("standinOption", ["model": "qwen3"]))
    }

    func testTheModelForCallsStandsWithSpeech() throws {
        let page = try Page.parse(page(tasks: [task(), task("call", source: "")]))
        let call = try XCTUnwrap(page.jobs(in: "speech").first)
        XCTAssertEqual(call.id, "call")
        XCTAssertFalse(call.isSpeech, "it is never off")
        XCTAssertEqual(Page.taskName("call"), Page.say("t_call"))
        XCTAssertEqual(page.fixedOffers(call).first?.text, Page.say("asInChat", ["model": call.automatic.model, "provider": call.automatic.provider]))
    }

    func testNewModelsAreSaidOnceTheListsAreRead() throws {
        var reading = page()
        reading["reading"] = true
        var more = provider()
        more["models"] = (more["models"] as! [[String: Any]]) + [["id": "new", "for": ["talk": "yes"]]]
        more["list"] = ["at": 1, "code": "", "detail": ""]
        let before = try Page.parse(reading), after = try Page.parse(page(providers: [more]))
        XCTAssertTrue(before.busy)
        XCTAssertFalse(after.busy)
        XCTAssertEqual(Page.news(before, after), Page.say("listsNew", ["n": "1"]))
        XCTAssertEqual(Page.news(before, try Page.parse(page())), "", "nothing new is no news")
        more["list"] = ["at": 1, "code": "unreachable", "detail": ""]
        let old = try Page.parse(page(providers: [more]))
        XCTAssertEqual(Page.check(old.providers[0]), Page.say("listOld", ["why": Page.reason("unreachable", nil)]))
    }

    func testAContainerThatFindsNothing() throws {
        func hint(_ scan: [String: Any]) throws -> String { Page.scanHint(try Page.parse(page(scan: ["state": "done"].merging(scan) { $1 })).scan) }
        XCTAssertEqual(try hint([:]), Page.say("scanNothing"))
        XCTAssertEqual(try hint(["container": true, "alive": 1]), Page.say("scanContainer"))
        XCTAssertEqual(try hint(["container": true, "alive": 5, "range": "192.168.7.0/24"]), Page.say("scanContainer"))
        XCTAssertEqual(try hint(["container": true, "alive": 5, "range": "192.168.9.0/24"]), Page.say("scanNothing"))
    }

    // MARK: What is sent

    private final class Server {
        var sent: [[String: Any]] = []
        var answers: [[String: Any]] = []
        var spoken: [String] = []
        var asked = 0
    }

    private func models(_ server: Server, _ first: [String: Any]) -> NanoMuseServerModels {
        NanoMuseServerModels(ask: { change in
            if let change { server.sent.append(change) } else { server.asked += 1 }
            return server.answers.isEmpty ? first : server.answers.removeFirst()
        }, speak: { server.spoken.append($0) }, pause: 1_000_000)
    }

    func testMemoriesLeaveOnlyAfterAYes() async throws {
        let server = Server()
        let models = models(server, page())
        await models.load()
        let chat = try XCTUnwrap(models.page?.tasks.first)
        server.answers = [page(error: ["code": "consent", "detail": "Gate"]), page()]
        await models.pick(chat, "ep-1\nodd")
        let question = try XCTUnwrap(models.question)
        XCTAssertTrue(question.moves && question.text.contains("Gate"))
        XCTAssertNil(server.sent[0]["consent"])
        XCTAssertEqual(models.value(chat), "ep-1\nbig", "nothing changed yet")
        XCTAssertTrue(server.spoken.isEmpty, "the question speaks for itself")

        await models.answer(question, .off)
        XCTAssertEqual(server.sent[1]["recall"] as? String, "off")
        XCTAssertNil(server.sent[1]["consent"])
        XCTAssertEqual(server.sent[1]["model"] as? String, "odd")
        XCTAssertEqual(server.spoken, [Page.say("saved")])
        await models.answer(question, .yes)
        XCTAssertEqual(server.sent[2]["consent"] as? Bool, true)
    }

    func testTheMemorySearchItselfHasNoThirdAnswer() async throws {
        let server = Server()
        let recall = task("recall", needs: "recall", source: "off", model: "")
        let models = models(server, page(tasks: [recall]))
        await models.load()
        server.answers = [page(tasks: [recall], error: ["code": "consent", "detail": "Gate"])]
        await models.pick(try XCTUnwrap(models.page?.tasks.first), "ep-1\nembed")
        XCTAssertEqual(models.question?.moves, false)
    }

    // MARK: Speech

    private func speech(_ id: String, source: String = "", more: [String: Any] = [:]) -> [String: Any] {
        task(id, needs: id, source: source, model: source.isEmpty ? "" : "big", state: source.isEmpty ? "off" : "ok", automatic: "").merging(more) { $1 }
    }

    func testRecordingsLeaveOnlyAfterAYesAndHaveNoThirdAnswer() async throws {
        let server = Server()
        let first = page(tasks: [task(), speech("listen")])
        let models = models(server, first)
        await models.load()
        let listen = try XCTUnwrap(models.page?.tasks.last)
        XCTAssertTrue(listen.isSpeech)
        server.answers = [page(tasks: [task(), speech("listen")], error: ["code": "consent", "detail": "Gate"]), first]
        await models.pick(listen, "ep-1\nodd")
        let question = try XCTUnwrap(models.question)
        XCTAssertEqual(question.text, Page.say("consentListen", ["provider": "Gate"]))
        XCTAssertEqual(question.yes, Page.say("consentSend"))
        XCTAssertFalse(question.moves)
        await models.answer(question, .yes)
        XCTAssertEqual(server.sent[1]["consent"] as? Bool, true)
    }

    func testANewAddressMovesEverythingTheProviderDoes() async throws {
        let server = Server()
        let rows = [task(), task("recall", needs: "recall", source: "ep-1", model: "embed"), speech("listen", source: "ep-1"), speech("speak", source: "ep-1")]
        let gate = provider(tasks: ["chat", "recall", "listen", "speak"])
        let models = models(server, page(tasks: rows, providers: [gate]))
        await models.load()
        server.answers = [page(tasks: rows, providers: [gate], error: ["code": "consent", "detail": "Gate"]), page(tasks: rows, providers: [gate])]
        await models.run(["op": "change", "provider": "ep-1", "address": "https://other.example/v1"])
        let question = try XCTUnwrap(models.question)
        XCTAssertTrue(question.moves)
        for word in ["consentListen", "consentSpeak", "consentMove"] {
            XCTAssertTrue(question.text.contains(Page.say(word, ["provider": "Gate"])), word)
        }
        await models.answer(question, .off)
        XCTAssertEqual(server.sent[1]["recall"] as? String, "off")
        XCTAssertEqual(server.sent[1]["consent"] as? Bool, true, "what is spoken still goes there")
    }

    func testTheVoiceAndItsSpeed() throws {
        let page = try Page.parse(page(tasks: [speech("speak", source: "ep-1", more: ["voice": "anna", "speed": 1.1, "voices": ["anna", "ben"]]), speech("listen")]))
        XCTAssertEqual(page.tasks[0].voices, ["anna", "ben"])
        XCTAssertEqual(Page.speeds(with: page.tasks[0].speed), [0.75, 1, 1.1, 1.25, 1.5, 1.75, 2])
        XCTAssertEqual(Page.speeds(with: nil), Page.speeds)
        XCTAssertEqual(Page.speeds(with: 1, of: [0.7, 1.2]), [0.7, 1, 1.2])
        XCTAssertEqual(Page.speeds(with: nil, of: []), Page.speeds)
        XCTAssertEqual(Page.speeds.map(Page.number), ["0.75", "1", "1.25", "1.5", "1.75", "2"])
        XCTAssertNil(page.tasks[1].voices)
        XCTAssertTrue(page.fixedOffers(page.tasks[1]).contains { $0.text.contains(Page.say("offSpeech")) })
    }

    func testTheChatOffersTheLevelsItsModelHas() throws {
        var chat = task()
        chat["effort"] = ["levels": ["low", "xhigh", "beyond"], "chosen": "low", "automatic": "xhigh"]
        let page = try Page.parse(page(tasks: [chat, task("background")]))
        let effort = try XCTUnwrap(page.tasks[0].effort)
        XCTAssertEqual(effort.chosen, "low")
        XCTAssertEqual(effort.levels.map(Page.level), [Page.say("lv_low"), Page.say("lv_xhigh"), "beyond"], "a level this app has no word for keeps its own")
        XCTAssertNotEqual(Page.say("lv_low"), "modelspage.lv_low")
        XCTAssertEqual(Page.automatic(effort), Page.say("effortAutoIs", ["level": Page.say("lv_xhigh")]))
        XCTAssertNil(page.tasks[1].effort)
    }

    func testAChatsOwnModelStandsBesideTheChoiceOfThePage() throws {
        var raw = page(providers: [provider()])
        raw["thread"] = ["source": "ep-1", "model": "gone", "provider": "Gate"]
        let page = try Page.parse(raw)
        let own = try XCTUnwrap(page.thread)
        XCTAssertEqual(page.fixedOffers(own).map(\.id), ["", "ep-1\ngone"], "what is chosen stays to be seen")
        XCTAssertEqual(page.fixedOffers(own).first?.text, Page.say("chatModelAuto"))
        XCTAssertEqual(page.fixedOffers(Page.Own(source: "", model: "", provider: "")).count, 1)
        XCTAssertFalse(page.offers(needs: "talk").isEmpty)
        XCTAssertNil(try Page.parse(self.page()).thread)
    }

    func testAMenuOrderFromBeforeGetsTheNewEntry() {
        XCTAssertEqual(NanoMuseChatMenuOrderStore.parse("settings,rename").prefix(2), [.settings, .rename])
        XCTAssertTrue(NanoMuseChatMenuOrderStore.parse("settings,rename").contains(.model))
        XCTAssertTrue(NanoMuseChatMenuOrderStore.parse("settings,rename").contains(.export))
    }

    func testARefusalIsSpokenAndAnOldServerSaysNo() async throws {
        let server = Server()
        let models = models(server, page())
        server.answers = [page(error: ["code": "unreachable", "detail": ""])]
        let made = await models.run(["op": "connect"])
        XCTAssertNil(made)
        XCTAssertEqual(server.spoken, [Page.say("e_unreachable")])

        let old = NanoMuseServerModels(ask: { _ in throw NanoMuseCloudError(code: "not_found", message: "", status: 404) }, speak: { _ in })
        let there = await old.load()
        XCTAssertFalse(there)
        XCTAssertNil(old.page)
    }

    func testItAsksAgainOnlyWhileSomethingRuns() async throws {
        let server = Server()
        let models = models(server, page())
        server.answers = [page(tasks: [task(state: "checking")]), page(tasks: [task(state: "checking")]), page()]
        await models.run(["op": "check", "task": "chat"], note: "Checking")
        for _ in 0..<200 where models.page?.busy == true { try await Task.sleep(nanoseconds: 5_000_000) }
        XCTAssertEqual(models.page?.busy, false)
        let asked = server.asked
        XCTAssertEqual(asked, 2)
        try await Task.sleep(nanoseconds: 50_000_000)
        XCTAssertEqual(server.asked, asked)
        XCTAssertEqual(server.spoken.count, 2, "\(server.spoken)")
    }

    /// What the models were asked, in sentences; a server from before says nothing of it.
    func testTheUsageIsSaidInSentences() throws {
        XCTAssertNil(try Page.parse(page()).usage)
        let row: [String: Any] = [
            "calls": 2, "in": 1_234_567, "out": 80, "cached_percent": 91, "first_word_s": 1.4, "total_s": NSNull(),
            "retries": 3, "errors": ["busy": 2, "later": 1], "instead": ["small": 4],
        ]
        func usage(_ value: [String: Any]) throws -> Page.UsageSpans? {
            try Page.parse(page().merging(["usage": value]) { $1 }).usage
        }
        let nothing = try usage([:])
        XCTAssertEqual(Page.usageRows(nothing?.today), [Page.say("usageNone")])
        let each = [row.merging(["model": "big", "kind": "chat"]) { $1 }, row.merging(["model": "unknown", "kind": "newer"]) { $1 }]
        let rows = Page.usageRows(try usage(["today": ["all": row, "each": each], "week": ["all": row, "each": [each[0]]]])?.today)
        XCTAssertEqual(rows.count, 3)
        XCTAssertTrue(rows[0].contains(Page.say("usageAll")))
        XCTAssertTrue(rows[1].hasPrefix(Page.say("usageMany", ["what": Page.say("usageOf", ["model": "big", "kind": Page.say("k_chat")]), "n": "2"])))
        let why = "\(Page.say("u_busy")) 2, \(Page.say("u_unknown")) 1"
        XCTAssertTrue(rows[1].hasSuffix(Page.say("usageErrors", ["n": "3", "why": why])), rows[1])
        XCTAssertTrue(rows[1].contains(Page.say("usageCached", ["percent": "91"])))
        XCTAssertTrue(rows[1].contains(Page.say("usageInstead", ["model": "small", "n": "4"])))
        XCTAssertFalse(rows[1].contains("1234567") || rows[1].contains("{"), "rounded, and nothing is left open")
        XCTAssertTrue(rows[2].contains(Page.say("unknownModel")) && rows[2].contains("newer"))
    }
}
