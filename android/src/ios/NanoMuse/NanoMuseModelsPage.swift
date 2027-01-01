//
//  NanoMuseModelsPage.swift
//  nanoMuse
//
//  What the account's server knows about its models (`/v1/me/models/page` on the relay): the
//  providers, the tasks, the search for local models. Here is what the server sends and how it is
//  said; `NanoMuseServerModels.swift` shows it. The words are the ones of the web app
//  (`web/src/models-page/words.ts`), a test there compares them.
//

import Foundation

struct NanoMuseModelsPage: Decodable, Equatable {
    struct Model: Decodable, Equatable {
        let id: String
        /// what it can do → "yes" or "unknown"
        let fits: [String: String]
        enum CodingKeys: String, CodingKey { case id, fits = "for" }
    }

    struct Check: Decodable, Equatable {
        let state: String
        let code: String?
        let detail: String?
    }

    struct Reading: Decodable, Equatable {
        let code: String
        let detail: String
    }

    struct Provider: Decodable, Equatable, Identifiable {
        let id: String
        let kind: String
        let label: String
        let address: String
        let place: String
        let key: String
        let models: [Model]
        let tasks: [String]
        /// Why it cannot be removed: "config", "chat" or nothing.
        let keep: String
        let check: Check?
        /// How the last reading of its model list went.
        var list: Reading?
        /// Its name in the account's list of providers, from server 1.1.0 build 29 on.
        var record: String?
    }

    struct Named: Decodable, Equatable {
        let provider: String
        let model: String
    }

    /// The levels a model has, the one chosen ("" for automatic) and what automatic is, where that is known.
    struct Effort: Decodable, Equatable {
        let levels: [String]
        let chosen: String
        let automatic: String
    }

    struct Job: Decodable, Equatable, Identifiable {
        let id: String
        let needs: String
        let source: String
        let provider: String
        let model: String
        let automatic: Named
        let state: String
        let code: String
        let detail: String
        let fit: String
        let standin: Named?
        let standin_answers: Bool
        /// It is on the internet and may not step in for this model at home.
        var standin_held: Named?
        /// The chat: how long its model can think.
        var effort: Effort?
        /// Reading aloud: the voice, its speed, and the voices the service named when it was checked.
        var voice: String?
        var speed: Double?
        var voices: [String]?
        /// False: this service speaks at one speed only.
        var has_speed: Bool?
        /// The account's voices are read when somebody looks at them (`op: voices`).
        var voices_wait: Bool?
        /// What a person reads for a voice, where that is not its name for the service.
        var voice_names: [String: String]?
        /// The speeds this service has; empty for the usual ones.
        var speeds: [Double]?
        /// Reading aloud sends the text to this provider on the internet.
        var goes_to: String?
        /// The provider's list does not name the model, and it has not answered since.
        var unlisted: Bool?

        /// Whether something is wrong that the person should hear of.
        var troubled: Bool { state == "failed" || (unlisted == true && state != "checking") }

        /// Off until something is chosen, and what it sends is a voice or an answer, not the memories.
        var isSpeech: Bool { NanoMuseModelsPage.speech.contains(id) }
    }

    struct Vendor: Decodable, Equatable, Identifiable {
        let id: String
        let name: String
        let key_url: String?
        let regions: Bool?
    }

    struct SignIn: Decodable, Equatable {
        let pending: Bool
        let url: String
        let error: String
    }

    struct Recall: Decodable, Equatable {
        let state: String
        let done: Int
        let total: Int
        let indexed: Int
        let memories: Int
        let code: String?
        let detail: String?
    }

    struct Found: Decodable, Equatable, Identifiable {
        let address: String
        let host: String
        let port: Int
        let kind: String
        let models: [String]
        let needs_key: Bool
        var id: String { address }
    }

    struct Scan: Decodable, Equatable {
        let state: String
        let range: String
        let own: [String]
        var near: [String]?
        let container: Bool
        let done: Int
        let total: Int
        let alive: Int
        let found: [Found]
    }

    struct Chat: Decodable, Equatable {
        let proxy: String
        let tool_mode: String
    }

    struct Refusal: Decodable, Equatable {
        let code: String
        let detail: String
    }

    /// The model of one chat; empty for the choice made on this page.
    struct Own: Decodable, Equatable {
        let source: String
        let model: String
        let provider: String
    }

    /// What the models were asked and what it took: of all, or of one model for one purpose.
    struct Usage: Decodable, Equatable {
        let calls: Int
        let read: Int
        let out: Int
        let cached_percent: Int?
        let first_word_s: Double?
        let total_s: Double?
        /// Asked once more after a failed try.
        let retries: Int
        /// Why nobody answered → how often.
        let errors: [String: Int]
        /// The model it answered for → how often.
        let instead: [String: Int]
        /// Of one model for one purpose only.
        var model: String?
        var kind: String?
        enum CodingKeys: String, CodingKey {
            case calls, read = "in", out, cached_percent, first_word_s, total_s, retries, errors, instead, model, kind
        }
    }

    struct UsageSpan: Decodable, Equatable {
        let all: Usage
        let each: [Usage]
    }

    /// Empty while nothing was asked.
    struct UsageSpans: Decodable, Equatable {
        var today: UsageSpan?
        var week: UsageSpan?
    }

    let on: Bool
    /// nil on a server from before.
    var usage: UsageSpans?
    let providers: [Provider]
    let tasks: [Job]
    let vendors: [Vendor]
    let signin: SignIn
    let recall: Recall
    let scan: Scan
    /// The providers' model lists are being read again.
    var reading: Bool?
    let chat: Chat?
    let error: Refusal?
    /// The answer to `op: thread`.
    var thread: Own?
    /// A model on the internet may step in for one at home; nil on a server from before.
    var standin_internet: Bool?

    static let chatGPT = "chatgpt"
    static let off = "off"
    /// The tasks for speech.
    static let speech = ["listen", "speak"]
    static let speeds: [Double] = [0.75, 1, 1.25, 1.5, 1.75, 2]

    /// The folded groups, by the word that names them; every other task stands first.
    static let folded: [(id: String, tasks: [String])] = [
        ("speech", speech + ["call"]), ("more", ["image", "video", "hands"]), ("advanced", ["recall", "review", "standin"]),
    ]

    func jobs(in group: String) -> [Job] {
        let ids = Self.folded.first { $0.id == group }?.tasks ?? []
        return tasks.filter { ids.contains($0.id) }
    }

    /// Chat and background, and what a newer server may add.
    var mainJobs: [Job] { tasks.filter { task in !Self.folded.contains { $0.tasks.contains(task.id) } } }

    /// What is wrong in a folded group is said above all of them.
    var trouble: [(group: String, task: Job)] {
        Self.folded.flatMap { group in jobs(in: group.id).filter(\.troubled).map { (group.id, $0) } }
    }

    /// A folded group in one line.
    static func summary(_ tasks: [Job]) -> String {
        tasks.map { task in
            let off = task.state == "off" || (task.state == "none" && task.isSpeech)
            return taskName(task.id) + ": " + (off ? say("offSpeech") : task.model.isEmpty ? say("sumNone") : task.model)
        }.joined(separator: ", ")
    }

    static func trouble(_ task: Job) -> String {
        [taskName(task.id) + ": " + state(task), task.unlisted == true ? say("unlisted") : ""].filter { !$0.isEmpty }.joined(separator: " ")
    }

    /// The speeds offered, with the one in use among them.
    static func speeds(with now: Double?, of service: [Double]? = nil) -> [Double] {
        Set((service.flatMap { $0.isEmpty ? nil : $0 } ?? speeds) + [now ?? 1]).sorted()
    }

    /// "1.25", as the server and every language's picker write it.
    static func number(_ speed: Double) -> String { String(format: "%g", locale: Locale(identifier: "en_US_POSIX"), speed) }

    /// Whether the memory search uses this provider, by itself or along with the chat.
    func searches(_ provider: Provider) -> Bool {
        guard let recall = tasks.first(where: { $0.id == "recall" }), recall.state != "off", recall.state != "none" else { return false }
        return provider.tasks.contains(recall.source.isEmpty ? "chat" : "recall")
    }

    /// What moves to `provider`, in one sentence for each kind of thing.
    static func moving(_ tasks: [String], memories: Bool, to provider: String) -> String {
        [(tasks.contains("listen"), "consentListen"), (tasks.contains("speak"), "consentSpeak"), (memories, "consentMove")]
            .filter(\.0).map { say($0.1, ["provider": provider]) }.joined(separator: " ")
    }

    static func parse(_ json: [String: Any]) throws -> NanoMuseModelsPage {
        try JSONDecoder().decode(NanoMuseModelsPage.self, from: JSONSerialization.data(withJSONObject: json))
    }

    /// Whether something runs on the server that the page should follow.
    var busy: Bool {
        reading == true || scan.state == "running" || recall.state == "running" || signin.pending
            || tasks.contains { $0.state == "checking" } || providers.contains { $0.check?.state == "checking" }
    }

    /// A model of a provider as one value of a picker; the parts come back with `choice(_:)`.
    static func value(_ source: String, _ model: String) -> String { source.isEmpty ? "" : source + "\n" + model }

    static func choice(_ value: String) -> (source: String, model: String) {
        let parts = value.split(separator: "\n", maxSplits: 1, omittingEmptySubsequences: false).map(String.init)
        return (parts.first ?? "", parts.count > 1 ? parts[1] : "")
    }
}

// MARK: - The words

extension NanoMuseModelsPage {
    static func say(_ word: String, _ values: [String: String] = [:]) -> String {
        fill(AppLocalized(String.LocalizationValue("modelspage." + word)), values)
    }

    /// In one go, so that a name with braces in it is not taken for a place to fill.
    static func fill(_ text: String, _ values: [String: String]) -> String {
        var out = ""
        var rest = Substring(text)
        while let open = rest.firstIndex(of: "{"), let close = rest[open...].firstIndex(of: "}") {
            let name = String(rest[rest.index(after: open)..<close])
            out += rest[..<open] + (values[name] ?? "{\(name)}")
            rest = rest[rest.index(after: close)...]
        }
        return out + rest
    }

    /// "" when there is no such word: a newer server may know tasks and reasons this app does not.
    private static func known(_ word: String) -> String {
        let text = say(word)
        return text == "modelspage." + word ? "" : text
    }

    static func reason(_ code: String?, _ detail: String?) -> String {
        let code = code ?? "", detail = detail ?? ""
        let text = code.isEmpty || code == "other" ? "" : known("e_" + code)
        if !text.isEmpty { return text }
        return detail.isEmpty || detail == code ? say("e_unknown") : say("e_other", ["detail": detail])
    }

    /// The speed to send: none for a voice that has only one. The server keeps the saved one for other voices.
    static func speed(_ chosen: Double, for task: Job) -> Double? { task.has_speed == false ? nil : chosen }

    /// What the page changes for the voice and its speed.
    static func voiceChange(_ voice: String, _ chosen: Double, for task: Job) -> [String: Any] {
        var change: [String: Any] = ["op": "voice", "voice": voice]
        change["speed"] = speed(chosen, for: task)
        return change
    }

    static func taskName(_ id: String) -> String {
        let name = known("t_" + id)
        return name.isEmpty ? id : name
    }

    /// A level's name; a newer server's own word where this app has none.
    static func level(_ id: String) -> String {
        let name = known("lv_" + id)
        return name.isEmpty ? id : name
    }

    static func automatic(_ effort: Effort) -> String {
        effort.automatic.isEmpty ? say("effortAuto") : say("effortAutoIs", ["level": level(effort.automatic)])
    }

    /// Three figures are enough to hear.
    private static func figure(_ n: Int) -> String {
        n.formatted(.number.precision(.significantDigits(1...3)).locale(PuckSteps.locale))
    }

    private static func seconds(_ s: Double) -> String {
        s.formatted(.number.precision(.fractionLength(0...1)).locale(PuckSteps.locale))
    }

    /// The most frequent first, and always in the same order.
    private static func sorted(_ row: [String: Int]) -> [(String, Int)] {
        row.sorted { $0.value == $1.value ? $0.key < $1.key : $0.value > $1.value }.map { ($0.key, $0.value) }
    }

    /// One row of the usage, in whole sentences.
    static func usageText(_ what: String, _ usage: Usage) -> String {
        var out = [usage.calls == 1 ? say("usageOne", ["what": what]) : say("usageMany", ["what": what, "n": figure(usage.calls)])]
        if usage.calls > 0 { out.append(say("usageTokens", ["in": figure(usage.read), "out": figure(usage.out)])) }
        if let percent = usage.cached_percent { out.append(say("usageCached", ["percent": String(percent)])) }
        if let first = usage.first_word_s { out.append(say("usageFirst", ["s": seconds(first)])) }
        if let whole = usage.total_s { out.append(say("usageWhole", ["s": seconds(whole)])) }
        out += sorted(usage.instead).map { say("usageInstead", ["model": $0.0, "n": String($0.1)]) }
        if usage.retries > 0 { out.append(say("usageRetries", ["n": String(usage.retries)])) }
        if !usage.errors.isEmpty {
            let why = sorted(usage.errors).map { code, n in
                let reason = known("u_" + code)
                return "\(reason.isEmpty ? say("u_unknown") : reason) \(n)"
            }
            out.append(say("usageErrors", ["n": String(usage.errors.values.reduce(0, +)), "why": why.joined(separator: ", ")]))
        }
        return out.joined(separator: " ")
    }

    /// The rows of a span: all together first, where there is more than one.
    static func usageRows(_ span: UsageSpan?) -> [String] {
        guard let span, !span.each.isEmpty else { return [say("usageNone")] }
        let all = span.each.count > 1 ? [usageText(say("usageAll"), span.all)] : []
        return all + span.each.map { row in
            let id = row.kind ?? "", kind = known("k_" + id), model = row.model ?? "unknown"
            return usageText(say("usageOf", ["model": model == "unknown" ? say("unknownModel") : model, "kind": kind.isEmpty ? id : kind]), row)
        }
    }

    static func taskWhy(_ id: String) -> String { known("w_" + id) }

    static func count(_ n: Int) -> String { n == 1 ? say("modelsOne") : say("modelsMany", ["n": String(n)]) }

    static func state(_ task: Job) -> String {
        let names = ["model": task.model, "provider": task.provider]
        switch task.state {
        case "off": return say("s_off")
        case "none": return say("s_none")
        case "checking": return say("s_checking", names)
        case "failed": return say("s_failed", names.merging(["why": reason(task.code, task.detail)]) { $1 })
        case "untried": return say("s_untried", names)
        default: return say(task.code == "listed_only" ? "s_listed" : task.code == "not_listed" ? "s_unlisted" : "s_ok", names)
        }
    }

    /// What stands under a task's choice: the state, a doubt about the fit, who steps in.
    static func about(_ task: Job) -> String {
        var out = [state(task)]
        let works = task.state != "off" && task.state != "none"
        if !task.source.isEmpty, task.fit != "yes", task.state != "off" {
            out.append(say(task.fit == "no" ? "fitNo" : "fitUnknown"))
        }
        if task.unlisted == true { out.append(say("unlisted")) }
        if task.id == "standin" {
            // nobody steps in for the one that steps in
        } else if works, task.id == "recall" {
            out.append(say("standinWords"))
        } else if works, let other = task.standin {
            out.append(say(task.standin_answers ? "standinNow" : "standin", ["model": other.model, "provider": other.provider]))
        } else if works, !task.isSpeech { // that nothing steps in is no news there
            out.append(task.standin_held.map { say("standinHeld", ["model": $0.model, "provider": $0.provider]) } ?? say("standinNone"))
        }
        return out.joined(separator: " ")
    }

    static func check(_ provider: Provider) -> String {
        guard let check = provider.check else {
            guard let list = provider.list, !list.code.isEmpty else { return "" }
            return say("listOld", ["why": reason(list.code, list.detail)])
        }
        switch check.state {
        case "checking": return say("checking")
        case "ok": return say("reached", ["models": count(provider.models.count)])
        default: return reason(check.code, check.detail)
        }
    }

    static func facts(_ provider: Provider) -> String {
        let keys = ["signin": "signedIn", "none": "keyNone", "config": "keyConfig", "missing": "keyMissing"]
        return [
            provider.address, say(provider.place), say(keys[provider.key] ?? "keyVault"),
            provider.kind == "file" ? say("fromConfig") : "", count(provider.models.count),
        ].filter { !$0.isEmpty }.joined(separator: ", ")
    }

    static func usedFor(_ provider: Provider) -> String {
        provider.tasks.isEmpty ? say("notUsed") : say("usedFor", ["tasks": names(provider.tasks)])
    }

    static func names(_ tasks: [String]) -> String { tasks.map(taskName).joined(separator: ", ") }

    /// What is asked before a provider goes.
    static func removal(_ provider: Provider) -> String {
        let text = provider.tasks.isEmpty
            ? say("removeUnused", ["name": provider.label])
            : say("removeUsed", ["name": provider.label, "tasks": names(provider.tasks)])
        return provider.tasks.contains("recall") ? text + " " + say("removeRecall") : text
    }

    static func recallText(_ recall: Recall) -> String {
        let n = ["done": String(recall.done), "total": String(recall.total)]
        switch recall.state {
        case "running": return say("rereadRuns", n)
        case "done": return say("rereadDone", n)
        case "stopped": return say("rereadStopped", n)
        case "failed": return say("rereadFailed", n.merging(["why": reason(recall.code ?? "other", recall.detail)]) { $1 })
        default: return say("rereadHave", ["done": String(recall.indexed), "total": String(recall.memories)])
        }
    }

    static func scanText(_ scan: Scan) -> String {
        switch scan.state {
        case "running":
            return say("scanRuns", ["range": scan.range, "percent": String(scan.total > 0 ? scan.done * 100 / scan.total : 0)])
        case "done": return say("scanDone", ["n": String(scan.found.count)])
        case "stopped": return say("scanStopped", ["n": String(scan.found.count)])
        default: return ""
        }
    }

    static func scanHint(_ scan: Scan) -> String {
        guard scan.state == "done", scan.found.isEmpty else { return "" }
        // in a container the host's end of its network always answers, and the range of its own
        // is most often that network
        let inside = scan.container && (scan.alive <= 1 || (scan.own.contains(scan.range) && scan.near?.contains(scan.range) != true))
        return say(inside ? "scanContainer" : "scanNothing")
    }

    static func foundName(_ found: Found) -> String {
        say("scanFound", ["kind": found.kind, "host": "\(found.host):\(found.port)"])
    }

    /// What became known between two answers, to be spoken: results, and every quarter of a long run.
    static func news(_ before: NanoMuseModelsPage, _ now: NanoMuseModelsPage) -> String {
        var out: [String] = []
        for task in now.tasks where task.state != "checking" {
            if before.tasks.first(where: { $0.id == task.id })?.state == "checking" {
                out.append("\(taskName(task.id)): \(state(task))")
            }
        }
        for provider in now.providers {
            guard let check = provider.check, check.state != "checking" else { continue }
            if before.providers.first(where: { $0.id == provider.id })?.check?.state == "checking" {
                out.append("\(provider.label): \(self.check(provider))")
            }
        }
        if before.reading == true, now.reading != true {
            let fresh = now.providers.reduce(0) { sum, provider in
                guard let had = before.providers.first(where: { $0.id == provider.id }) else { return sum }
                return sum + Set(provider.models.map(\.id)).subtracting(had.models.map(\.id)).count
            }
            if fresh > 0 { out.append(say("listsNew", ["n": String(fresh)])) }
            for task in now.tasks where task.unlisted == true && before.tasks.first(where: { $0.id == task.id })?.unlisted != true {
                out.append("\(taskName(task.id)): \(say("unlisted"))")
            }
        }
        func quarter(_ r: Recall) -> Int { r.total > 0 ? r.done * 4 / r.total : 0 }
        let ran = before.recall.state == "running", runs = now.recall.state == "running"
        if ran != runs || (runs && quarter(now.recall) > quarter(before.recall)) {
            out.append(recallText(now.recall))
        }
        if before.scan.state == "running", now.scan.state != "running" {
            out += [scanText(now.scan), scanHint(now.scan)].filter { !$0.isEmpty }
        }
        if before.signin.pending, !now.signin.pending {
            if now.providers.contains(where: { $0.id == chatGPT }) {
                out.append(say("signInDone"))
            } else {
                out.append(now.signin.error.isEmpty ? say("signInStopped") : say("failed", ["why": now.signin.error]))
            }
        }
        return out.joined(separator: " ")
    }

    struct Offer: Equatable, Identifiable {
        let id: String
        let text: String
    }

    struct Group: Equatable, Identifiable {
        let id: String
        let label: String
        let models: [Offer]
    }

    /// The models a task is offered: the ones made for it, then those nobody knows about, marked.
    func offers(_ task: Job) -> [Group] { offers(needs: task.needs) }

    func offers(needs: String) -> [Group] {
        providers.compactMap { provider in
            let fit = provider.models.filter { $0.fits[needs] == "yes" }
            let unsure = provider.models.filter { $0.fits[needs] != nil && $0.fits[needs] != "yes" }
            let models = (fit + unsure).map { model in
                Offer(id: Self.value(provider.id, model.id),
                      text: Self.say(model.fits[needs] == "yes" ? "option" : "unsure", ["model": model.id, "provider": provider.label]))
            }
            return models.isEmpty ? nil : Group(id: provider.id, label: provider.label, models: models)
        }
    }

    /// The first rows of a task's picker, above the offered models: automatic, off, and what
    /// the task uses now when no provider offers it.
    func fixedOffers(_ task: Job) -> [Offer] {
        var out: [Offer] = []
        let auto = task.automatic
        if task.id != "chat" || !auto.model.isEmpty || task.source.isEmpty {
            let names = ["model": auto.model, "provider": auto.provider]
            let word: String
            if auto.model.isEmpty {
                word = task.id == "chat" ? "nothingChosen" : task.isSpeech ? "offSpeech" : "autoNone"
            } else {
                word = task.id == "call" ? "asInChat" : fromFile(task) ? "standinOption" : "auto"
            }
            out.append(Offer(id: "", text: Self.say(word, names)))
        }
        if task.id == "recall" { out.append(Offer(id: Self.value(Self.off, ""), text: Self.say("offOption"))) }
        let now = current(task)
        if !now.isEmpty, task.source != Self.off, !offers(task).contains(where: { $0.models.contains { $0.id == now } }) {
            out.append(Offer(id: now, text: Self.say("option", ["model": task.model, "provider": task.provider])))
        }
        return out
    }

    /// Whether a task without a choice is done by the config file's model.
    private func fromFile(_ task: Job) -> Bool {
        if task.id == "chat" || task.id == "standin" { return true }
        return task.id == "background" && tasks.first { $0.id == "chat" }?.automatic.model == task.automatic.model
    }

    func current(_ task: Job) -> String { Self.value(task.source, task.source == Self.off ? "" : task.model) }
}
