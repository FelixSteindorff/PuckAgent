//
//  NanoMuseServerModels.swift
//  nanoMuse
//
//  *Models for all devices*: the server's page *Models* on the phone, reached from the top of
//  Settings › Models. The same sections as in the web app and on Linux: providers, tasks, local
//  models. The server keeps the choice; the phone shows it and sends one change at a time. A
//  server without the page keeps the two rows of `NanoMuseModelRolesSection`.
//

import SwiftUI

@MainActor
final class NanoMuseServerModels: ObservableObject {
    typealias Ask = @MainActor ([String: Any]?) async throws -> [String: Any]

    /// A change the server wants a yes for: the memories' texts, recordings or answers would leave
    /// for the internet.
    struct Question: Identifiable {
        enum Answer { case yes, off }
        let id = UUID()
        /// the screen it belongs to
        let place: String
        let title: String
        let text: String
        /// whether the change can also be made with the memory search turned off
        let moves: Bool
        /// Recordings or answers go there, whatever becomes of the memory search.
        var speech = false
        /// What the *yes* says.
        var yes: String { NanoMuseModelsPage.say(speech && !moves ? "consentSend" : "consentYes") }
        fileprivate let change: [String: Any]
        fileprivate let note: String
    }

    @Published private(set) var page: NanoMuseModelsPage?
    /// The last thing that happened, in words: shown and spoken.
    @Published private(set) var said = ""
    @Published var question: Question?
    /// task → what was picked and is not answered yet
    @Published private(set) var picked: [String: String] = [:]

    private let ask: Ask
    private let speak: @MainActor (String) -> Void
    private let pause: UInt64
    /// Changes under way: an answer asked for before one ends says something old.
    private var turn = 0
    private var following: Task<Void, Never>?

    init(ask: @escaping Ask = { try await NanoMuseCloud.modelsPage($0) },
         speak: (@MainActor (String) -> Void)? = nil,
         pause: UInt64 = 1_200_000_000) {
        self.ask = ask
        self.speak = speak ?? { Self.announce($0) }
        self.pause = pause
    }

    deinit { following?.cancel() }

    /// False when the server has no such page, or is not there.
    @discardableResult
    func load() async -> Bool {
        let mine = turn
        do {
            let next = try NanoMuseModelsPage.parse(await ask(nil))
            guard next.on else { return false }
            if mine == turn { take(next, note: "") }
            return true
        } catch {
            return false
        }
    }

    func forget() { page = nil }

    /// Sends one change. The page afterwards, or nil when it was not made.
    @discardableResult
    func run(_ change: [String: Any], note: String = "", place: String = "", title: String = "") async -> NanoMuseModelsPage? {
        turn += 1
        let mine = turn
        do {
            let next = try NanoMuseModelsPage.parse(await ask(change))
            let refusal = next.error
            if refusal?.code == "consent" {
                question = Self.question(change, page: next, to: refusal?.detail ?? "", place: place, title: title, note: note)
            }
            let line = refusal.map { $0.code == "consent" ? "" : NanoMuseModelsPage.reason($0.code, $0.detail) } ?? note
            if mine == turn { take(next, note: line) } else { tell(line) }
            return refusal == nil ? next : nil
        } catch {
            tell(NanoMuseModelsPage.say("failed", ["why": error.localizedDescription]))
            return nil
        }
    }

    private static func question(_ change: [String: Any], page: NanoMuseModelsPage, to provider: String, place: String, title: String, note: String) -> Question {
        let task = change["task"] as? String ?? ""
        if NanoMuseModelsPage.speech.contains(task) {
            return Question(place: place, title: title, text: NanoMuseModelsPage.moving([task], memories: false, to: provider),
                            moves: false, speech: true, change: change, note: note)
        }
        // A provider with a new address: everything it does goes there.
        if change["op"] as? String == "change", let row = page.providers.first(where: { $0.id == change["provider"] as? String }),
           row.tasks.contains(where: NanoMuseModelsPage.speech.contains) {
            let memories = page.searches(row)
            return Question(place: place, title: title, text: NanoMuseModelsPage.moving(row.tasks, memories: memories, to: provider),
                            moves: memories, speech: true, change: change, note: note)
        }
        let moves = task != "recall"
        return Question(place: place, title: title, text: NanoMuseModelsPage.say(moves ? "consentMove" : "consent", ["provider": provider]),
                        moves: moves, change: change, note: note)
    }

    @discardableResult
    func answer(_ question: Question, _ answer: Question.Answer) async -> NanoMuseModelsPage? {
        var change = question.change
        if answer == .off { change["recall"] = NanoMuseModelsPage.off }
        // With the memory search off, what is spoken and read still goes there.
        if answer == .yes || question.speech { change["consent"] = true }
        return await run(change, note: question.note, place: question.place, title: question.title)
    }

    func pick(_ task: NanoMuseModelsPage.Job, _ value: String) async {
        picked[task.id] = value
        let choice = NanoMuseModelsPage.choice(value)
        await run(["op": "choose", "task": task.id, "source": choice.source, "model": choice.model],
                  note: NanoMuseModelsPage.say("saved"), place: "", title: NanoMuseModelsPage.taskName(task.id))
        // a newer pick made meanwhile stays on screen
        if picked[task.id] == value { picked[task.id] = nil }
    }

    func value(_ task: NanoMuseModelsPage.Job) -> String { picked[task.id] ?? page?.current(task) ?? "" }

    func tell(_ text: String) {
        said = text
        if !text.isEmpty { speak(text) }
    }

    private func take(_ next: NanoMuseModelsPage, note: String) {
        let news = page.map { NanoMuseModelsPage.news($0, next) } ?? ""
        page = next
        let line = [note, news].filter { !$0.isEmpty }.joined(separator: " ")
        if !line.isEmpty { tell(line) }
        follow()
    }

    /// Asks again while something runs on the server, and ends with it or with the page.
    private func follow() {
        guard following == nil, page?.busy == true else { return }
        let pause = pause
        following = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: pause)
                guard !Task.isCancelled, let self, self.page?.busy == true else { break }
                await self.load()
            }
            self?.following = nil
        }
    }

    /// Waits for what VoiceOver says when a menu or a question closes, instead of being cut off by it.
    private static func announce(_ text: String) {
        UIAccessibility.post(notification: .announcement,
                             argument: NSAttributedString(string: text, attributes: [.accessibilitySpeechQueueAnnouncement: true]))
    }
}

// MARK: - The page

struct NanoMuseServerModelsView: View {
    @ObservedObject var models: NanoMuseServerModels
    @State private var range = ""
    /// The folded groups that are open.
    @State private var open: Set<String> = []
    @ObservedObject private var sync = NanoMuseProviderSync.shared
    @State private var old: [NanoMuseOldProvider] = []
    @AccessibilityFocusState private var focus: String?

    private func say(_ word: String, _ values: [String: String] = [:]) -> String { NanoMuseModelsPage.say(word, values) }

    var body: some View {
        Form {
            if let page = models.page {
                Section { Text(say("intro")) }
                if !page.trouble.isEmpty { trouble(page) }
                Section { Text(say("tasksWhy")) } header: { NanoMuseModelsHeader(say("g_main")) }
                ForEach(page.mainJobs) { task in job(task, page) }
                if let allowed = page.standin_internet { fromHome(allowed) }
                ForEach(NanoMuseModelsPage.folded, id: \.id) { group in
                    let jobs = page.jobs(in: group.id)
                    if !jobs.isEmpty {
                        fold(group.id, NanoMuseModelsPage.summary(jobs))
                        if open.contains(group.id) { ForEach(jobs) { task in job(task, page) } }
                    }
                }
                providers(page)
                search(page)
                if let usage = page.usage {
                    fold("usage", say("usageToday") + ": " + NanoMuseModelsPage.usageRows(usage.today)[0])
                    if open.contains("usage") {
                        spent("usageToday", usage.today)
                        spent("usageWeek", usage.week)
                    }
                }
                if !old.isEmpty { NanoMuseOldProvidersSection(models: models, rows: $old) }
            } else {
                ProgressView(say("loading"))
            }
        }
        .navigationTitle(AppLocalized("Models"))
        .navigationBarTitleDisplayMode(.inline)
        .modifier(NanoMuseModelsStatus(models: models, place: ""))
        .task(id: "\(sync.retired) \(models.page?.providers.count ?? 0)") {
            if let now = await sync.leftovers() { old = now }
        }
        .refreshable { await models.load() }
    }

    /// The one switch for a model at home that does not answer.
    private func fromHome(_ allowed: Bool) -> some View {
        Section {
            Toggle(say("fromHome"), isOn: Binding(
                get: { allowed },
                set: { on in Task { await models.run(["op": "standin_internet", "allow": on], note: say("saved")) } }
            ))
        } footer: {
            Text(say("fromHomeHint"))
        }
    }

    /// What is wrong inside a folded group, with the way there.
    private func trouble(_ page: NanoMuseModelsPage) -> some View {
        Section {
            ForEach(page.trouble, id: \.task.id) { group, task in
                Text(NanoMuseModelsPage.trouble(task))
                Button(say("show", ["task": NanoMuseModelsPage.taskName(task.id)])) {
                    open.insert(group)
                    // The rows have to be there before the focus can go to one.
                    Task {
                        try? await Task.sleep(nanoseconds: 400_000_000)
                        focus = task.id
                    }
                }
            }
        } header: {
            NanoMuseModelsHeader(say("trouble"))
        }
    }

    /// The heading of a group: a button that says whether it is open, and what is in it.
    private func fold(_ id: String, _ inside: String) -> some View {
        let isOpen = open.contains(id)
        return Section {
            Button {
                if isOpen { open.remove(id) } else { open.insert(id) }
            } label: {
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(say("g_" + id)).font(.headline).foregroundStyle(.primary)
                        if !isOpen { Text(inside).font(.footnote).foregroundStyle(.secondary) }
                    }
                    .multilineTextAlignment(.leading)
                    Spacer(minLength: 8)
                    Image(systemName: isOpen ? "chevron.up" : "chevron.down").foregroundStyle(.tertiary)
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .ignore)
            .accessibilityLabel(say("g_" + id))
            .accessibilityValue([AppLocalized(isOpen ? "Expanded" : "Collapsed"), isOpen ? "" : inside]
                .filter { !$0.isEmpty }.joined(separator: ". "))
            .accessibilityAddTraits([.isHeader, .isButton])
            .accessibilityAction { if isOpen { open.remove(id) } else { open.insert(id) } }
        }
    }

    /// What the models were asked in one span of time, a row for each model and purpose.
    private func spent(_ word: String, _ span: NanoMuseModelsPage.UsageSpan?) -> some View {
        Section {
            ForEach(Array(NanoMuseModelsPage.usageRows(span).enumerated()), id: \.offset) { Text($1) }
        } header: {
            NanoMuseModelsHeader(say(word))
        } footer: {
            if word == "usageWeek" { Text(say("usageWhy")) }
        }
    }

    private func providers(_ page: NanoMuseModelsPage) -> some View {
        Section {
            if page.providers.isEmpty { Text(say("noProviders")) }
            ForEach(page.providers) { provider in
                NavigationLink {
                    NanoMuseModelsProviderView(models: models, id: provider.id)
                } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(provider.label)
                        Text(NanoMuseModelsPage.facts(provider)).font(.footnote).foregroundStyle(.secondary)
                        Text(NanoMuseModelsPage.usedFor(provider)).font(.footnote).foregroundStyle(.secondary)
                        if !NanoMuseModelsPage.check(provider).isEmpty {
                            Text(NanoMuseModelsPage.check(provider)).font(.footnote).foregroundStyle(.secondary)
                        }
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            NavigationLink(say("connectTitle")) { NanoMuseModelsConnectView(models: models) }
        } header: {
            NanoMuseModelsHeader(say("providers"))
        } footer: {
            Text(say("providersWhy"))
        }
    }

    private func job(_ task: NanoMuseModelsPage.Job, _ page: NanoMuseModelsPage) -> some View {
        let name = NanoMuseModelsPage.taskName(task.id)
        let groups = page.offers(task)
        let works = task.state != "off" && task.state != "none"
        return Section {
            Picker(say("modelFor", ["task": name]), selection: Binding(
                get: { models.value(task) },
                set: { value in Task { await models.pick(task, value) } }
            )) {
                ForEach(page.fixedOffers(task)) { Text($0.text).tag($0.id) }
                ForEach(groups) { group in
                    Section(group.label) {
                        ForEach(group.models) { Text($0.text).tag($0.id) }
                    }
                }
            }
            .pickerStyle(.menu)
            .accessibilityFocused($focus, equals: task.id)
            Text(NanoMuseModelsPage.about(task)).font(.footnote)
            if groups.isEmpty { Text(say("noneFits")).font(.footnote) }
            if let effort = task.effort, !effort.levels.isEmpty {
                Picker(say("effort"), selection: Binding(
                    get: { effort.chosen },
                    set: { level in Task { await models.run(["op": "effort", "level": level], note: say("saved")) } }
                )) {
                    Text(NanoMuseModelsPage.automatic(effort)).tag("")
                    ForEach(effort.levels, id: \.self) { Text(NanoMuseModelsPage.level($0)).tag($0) }
                }
                .pickerStyle(.menu)
                .accessibilityHint(say("effortHint"))
                Text(say("effortHint")).font(.footnote).foregroundStyle(.secondary).accessibilityHidden(true)
            }
            if task.id == "speak", !task.source.isEmpty {
                NanoMuseModelsVoice(models: models, task: task).id("\(task.source) \(task.model)")
            }
            if works {
                Button(say("check")) { Task { await models.run(["op": "check", "task": task.id], note: say("checking")) } }
                    .accessibilityLabel(say("checkOne", ["name": name]))
            }
            if task.id == "recall", works {
                let runs = page.recall.state == "running"
                Button(say(runs ? "rereadStop" : "reread")) {
                    Task { await models.run(runs ? ["op": "recall", "stop": true] : ["op": "recall"]) }
                }
                Text(NanoMuseModelsPage.recallText(page.recall)).font(.footnote)
            }
            if task.id == "chat", let chat = page.chat {
                NavigationLink(say("more")) { NanoMuseModelsChatView(models: models, chat: chat) }
            }
        } header: {
            NanoMuseModelsHeader(name)
        } footer: {
            Text(NanoMuseModelsPage.taskWhy(task.id))
        }
    }

    private func search(_ page: NanoMuseModelsPage) -> some View {
        let scan = page.scan
        let runs = scan.state == "running"
        let hint = NanoMuseModelsPage.scanHint(scan)
        return Section {
            NanoMuseModelsField(label: scan.own.first.map { say("scanRange", ["own": $0]) } ?? say("scanRangeNone"), text: $range)
                .keyboardType(.numbersAndPunctuation)
            // one button for both, so the focus stays on it
            Button(say(runs ? "scanStop" : "scanStart")) {
                let change: [String: Any] = runs ? ["op": "scan", "stop": true]
                    : ["op": "scan", "range": range.trimmingCharacters(in: .whitespacesAndNewlines)]
                Task { await models.run(change, note: runs ? "" : say("scanStarted")) }
            }
            if scan.state != "idle" { Text(NanoMuseModelsPage.scanText(scan)).font(.footnote) }
            ForEach(scan.found) { NanoMuseModelsFoundRow(models: models, found: $0) }
            if !hint.isEmpty {
                Text(hint).font(.footnote)
                NavigationLink(say("connectTitle")) { NanoMuseModelsConnectView(models: models) }
            }
        } header: {
            NanoMuseModelsHeader(say("scanTitle"))
        } footer: {
            Text(say("scanWhy"))
        }
    }
}

// MARK: - Its parts

private struct NanoMuseModelsHeader: View {
    let text: String
    init(_ text: String) { self.text = text }
    var body: some View { Text(text).textCase(nil).accessibilityAddTraits(.isHeader) }
}

/// A field that keeps its label in sight while something is written in it.
private struct NanoMuseModelsField: View {
    let label: String
    @Binding var text: String
    var hint = ""
    var secret = false

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(label).font(.footnote).foregroundStyle(.secondary).accessibilityHidden(true)
            Group {
                if secret { SecureField(label, text: $text, prompt: Text(verbatim: "")) } else { TextField(label, text: $text, prompt: Text(verbatim: "")) }
            }
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .accessibilityLabel(label)
            .accessibilityHint(hint)
            if !hint.isEmpty { Text(hint).font(.footnote).foregroundStyle(.secondary).accessibilityHidden(true) }
        }
    }
}

/// The line that says what happened, always in sight, and the question about the memories.
struct NanoMuseModelsStatus: ViewModifier {
    @ObservedObject var models: NanoMuseServerModels
    let place: String
    /// after a change the person agreed to
    var done: () -> Void = {}

    func body(content: Content) -> some View {
        content
            .safeAreaInset(edge: .bottom, spacing: 0) {
                if !models.said.isEmpty {
                    Text(models.said)
                        .font(.footnote)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 20)
                        .padding(.vertical, 10)
                        .background(.bar)
                }
            }
            .alert(
                models.question?.title ?? "",
                isPresented: Binding(
                    get: { models.question?.place == place },
                    set: { if !$0, models.question?.place == place { models.question = nil } }),
                presenting: models.question
            ) { question in
                Button(question.yes) { answer(question, .yes) }
                if question.moves { Button(NanoMuseModelsPage.say("consentOff")) { answer(question, .off) } }
                Button(NanoMuseModelsPage.say("consentNo"), role: .cancel) {}
            } message: { question in
                Text(question.text)
            }
    }

    private func answer(_ question: NanoMuseServerModels.Question, _ answer: NanoMuseServerModels.Question.Answer) {
        Task { if await models.answer(question, answer) != nil { done() } }
    }
}

/// The voice and its speed. The names come from the service where it lists them.
private struct NanoMuseModelsVoice: View {
    @ObservedObject var models: NanoMuseServerModels
    let task: NanoMuseModelsPage.Job
    @State private var voice: String
    /// The voice the server had, to tell what was written here from what was there.
    @State private var kept: String
    @State private var speed: Double
    /// The speed the server had, for the same reason: it may be changed on another device.
    @State private var keptSpeed: Double

    init(models: NanoMuseServerModels, task: NanoMuseModelsPage.Job) {
        self.models = models
        self.task = task
        _voice = State(initialValue: task.voice ?? "")
        _kept = State(initialValue: task.voice ?? "")
        _speed = State(initialValue: task.speed ?? 1)
        _keptSpeed = State(initialValue: task.speed ?? 1)
    }

    private func say(_ word: String, _ values: [String: String] = [:]) -> String { NanoMuseModelsPage.say(word, values) }

    private var names: [String] {
        guard let listed = task.voices, !listed.isEmpty else { return [] }
        let now = task.voice ?? ""
        return now.isEmpty || listed.contains(now) ? listed : listed + [now]
    }

    var body: some View {
        Group {
            if names.isEmpty {
                NanoMuseModelsField(label: say("voice"), text: $voice, hint: say("voiceHint"))
            } else {
                Picker(say("voice"), selection: $voice) {
                    Text(say("voiceAny")).tag("")
                    ForEach(names, id: \.self) { Text(verbatim: task.voice_names?[$0] ?? $0).tag($0) }
                }
                .pickerStyle(.menu)
            }
        }
        // A task of its own: the row it hangs on changes when the list arrives.
        .task(id: task.voices_wait == true) {
            guard task.voices_wait == true else { return }
            Task { await models.run(["op": "voices"]) }
        }
        .nmOnChange(of: task.voice ?? "") { now in
            if voice == kept { voice = now }
            kept = now
        }
        .nmOnChange(of: task.speed ?? 1) { now in
            if speed == keptSpeed { speed = now }
            keptSpeed = now
        }
        if task.has_speed != false {
            Picker(say("speed"), selection: $speed) {
                ForEach(NanoMuseModelsPage.speeds(with: task.speed, of: task.speeds), id: \.self) { Text(say("speedTimes", ["n": NanoMuseModelsPage.number($0)])).tag($0) }
            }
            .pickerStyle(.menu)
            .accessibilityHint(say("speedHint"))
            Text(say("speedHint")).font(.footnote).foregroundStyle(.secondary).accessibilityHidden(true)
        }
        if let provider = task.goes_to, !provider.isEmpty {
            Text(say("speakGoes", ["provider": provider])).font(.footnote)
        }
        Button(say("try")) { listen() }
        Button(AppLocalized("Save")) {
            Task { await models.run(NanoMuseModelsPage.voiceChange(voice.trimmingCharacters(in: .whitespacesAndNewlines), speed, for: task), note: say("saved")) }
        }
    }
}

private extension NanoMuseModelsVoice {
    /// The voice as it is chosen here, saved or not.
    func listen() {
        let name = voice.trimmingCharacters(in: .whitespacesAndNewlines)
        let speed = NanoMuseModelsPage.speed(speed, for: task)
        Task {
            do {
                try await NanoMuseVoicePlayer.shared.read("try:\(name):\(speed ?? 0)", say("sample"), voice: name, speed: speed)
            } catch {
                let why = (error as? NanoMuseVoiceFailure).map { NanoMuseModelsPage.reason($0.code, $0.detail) } ?? error.localizedDescription
                models.tell(say("failed", ["why": why]))
            }
        }
    }
}

private struct NanoMuseModelsFoundRow: View {
    @ObservedObject var models: NanoMuseServerModels
    let found: NanoMuseModelsPage.Found
    @State private var key = ""
    @State private var waits = false

    var body: some View {
        let name = NanoMuseModelsPage.foundName(found)
        let have = models.page?.providers.contains { $0.address == found.address || $0.address == found.address + "/" } ?? false
        VStack(alignment: .leading, spacing: 2) {
            Text(name)
            Text(what).font(.footnote).foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .combine)
        if have {
            Text(NanoMuseModelsPage.say("scanHave", ["name": name])).font(.footnote)
        } else {
            if found.needs_key {
                NanoMuseModelsField(label: NanoMuseModelsPage.say("scanKey", ["name": name]), text: $key, secret: true)
            }
            if found.needs_key || !found.models.isEmpty {
                Button(NanoMuseModelsPage.say("scanConnect", ["name": name])) {
                    guard !waits else { return }
                    waits = true
                    Task {
                        let made = await models.run(["op": "connect", "address": found.address, "label": name, "key": key],
                                                    note: NanoMuseModelsPage.say("connected", ["name": name]))
                        if made != nil { key = "" }
                        waits = false
                    }
                }
            }
        }
    }

    private var what: String {
        if found.needs_key { return NanoMuseModelsPage.say("scanNeedsKey") }
        if found.models.isEmpty { return NanoMuseModelsPage.say("scanEmpty") }
        return NanoMuseModelsPage.count(found.models.count) + ": " + found.models.joined(separator: ", ")
    }
}

// MARK: - One provider

private struct NanoMuseModelsProviderView: View {
    @ObservedObject var models: NanoMuseServerModels
    let id: String
    @Environment(\.dismiss) private var dismiss
    @State private var label = ""
    @State private var address = ""
    @State private var key = ""
    @State private var filled = false
    @State private var sure = false

    private var provider: NanoMuseModelsPage.Provider? { models.page?.providers.first { $0.id == id } }
    private func say(_ word: String, _ values: [String: String] = [:]) -> String { NanoMuseModelsPage.say(word, values) }

    var body: some View {
        Form {
            if let provider {
                let name = provider.label
                Section {
                    Text(NanoMuseModelsPage.facts(provider))
                    Text(NanoMuseModelsPage.usedFor(provider))
                    if !NanoMuseModelsPage.check(provider).isEmpty { Text(NanoMuseModelsPage.check(provider)) }
                    Button(say("check")) { Task { await models.run(["op": "check", "provider": id], note: say("checking")) } }
                        .accessibilityLabel(say("checkOne", ["name": name]))
                }
                if provider.kind == "address" {
                    Section {
                        NanoMuseModelsField(label: say("name"), text: $label)
                        NanoMuseModelsField(label: say("address"), text: $address, hint: say("keyMoves")).keyboardType(.URL)
                        NanoMuseModelsField(label: say("keyNew"), text: $key, secret: true)
                        Button(AppLocalized("Save")) { save(provider) }
                    } header: {
                        NanoMuseModelsHeader(say("change"))
                    }
                }
                Section {
                    if provider.keep.isEmpty {
                        Button(removeTitle(provider), role: .destructive) { sure = true }
                    } else {
                        Text(say(provider.keep == "chat" ? "e_needed" : "e_config")).font(.footnote)
                    }
                }
            }
        }
        .navigationTitle(provider?.label ?? "")
        .navigationBarTitleDisplayMode(.inline)
        .modifier(NanoMuseModelsStatus(models: models, place: id) { changed() })
        .alert(provider.map(removeTitle) ?? "", isPresented: $sure, presenting: provider) { provider in
            Button(removeTitle(provider), role: .destructive) { remove(provider) }
            Button(AppLocalized("Cancel"), role: .cancel) {}
        } message: { provider in
            Text(NanoMuseModelsPage.removal(provider))
        }
        .onAppear { if !filled { fill() } }
    }

    private func removeTitle(_ provider: NanoMuseModelsPage.Provider) -> String {
        say(provider.kind == "signin" ? "signOutOne" : "removeOne", ["name": provider.label])
    }

    private func fill() {
        label = provider?.label ?? ""
        address = provider?.address ?? ""
        key = ""
        filled = true
    }

    /// After a change: the fields as the server has them, or back when the provider is gone.
    private func changed() {
        if provider == nil { dismiss() } else { fill() }
    }

    private func save(_ provider: NanoMuseModelsPage.Provider) {
        var change: [String: Any] = ["op": "change", "provider": id]
        let name = label.trimmingCharacters(in: .whitespacesAndNewlines), to = address.trimmingCharacters(in: .whitespacesAndNewlines)
        if name != provider.label { change["label"] = name }
        if to != provider.address { change["address"] = to }
        if !key.isEmpty { change["key"] = key }
        Task { if await models.run(change, note: say("saved"), place: id, title: provider.label) != nil { changed() } }
    }

    private func remove(_ provider: NanoMuseModelsPage.Provider) {
        Task {
            let gone = await models.run(["op": "remove", "provider": id, "tasks": provider.tasks],
                                        note: say("removed", ["name": provider.label]), place: id, title: provider.label)
            if gone != nil { dismiss() }
        }
    }
}

// MARK: - Connecting one

private struct NanoMuseModelsConnectView: View {
    private static let own = "own"

    @ObservedObject var models: NanoMuseServerModels
    @Environment(\.dismiss) private var dismiss
    @State private var vendor = NanoMuseModelsConnectView.own
    @State private var region = "global"
    @State private var address = ""
    @State private var label = ""
    @State private var key = ""
    @State private var names = ""
    @State private var ended = ""
    @State private var waits = false

    private func say(_ word: String, _ values: [String: String] = [:]) -> String { NanoMuseModelsPage.say(word, values) }
    private var signedIn: Bool { models.page?.providers.contains { $0.id == NanoMuseModelsPage.chatGPT } ?? false }

    var body: some View {
        Form {
            if let page = models.page {
                Section {
                    Picker(say("provider"), selection: $vendor) {
                        Text(say("ownAddress")).tag(Self.own)
                        if !signedIn { Text(say("chatgpt")).tag(NanoMuseModelsPage.chatGPT) }
                        ForEach(page.vendors) { Text($0.name).tag($0.id) }
                    }
                    .pickerStyle(.menu)
                }
                if vendor == NanoMuseModelsPage.chatGPT {
                    signIn(page.signin)
                } else {
                    fields(page.vendors.first { $0.id == vendor })
                }
            }
        }
        .navigationTitle(say("connectTitle"))
        .navigationBarTitleDisplayMode(.inline)
        .modifier(NanoMuseModelsStatus(models: models, place: "connect"))
        .nmOnChange(of: signedIn) { if $0, vendor == NanoMuseModelsPage.chatGPT { dismiss() } }
    }

    @ViewBuilder
    private func fields(_ entry: NanoMuseModelsPage.Vendor?) -> some View {
        Section {
            if entry == nil {
                NanoMuseModelsField(label: say("address"), text: $address, hint: say("addressHint")).keyboardType(.URL)
            }
            if entry?.regions == true {
                Picker(say("region"), selection: $region) {
                    Text(say("regionGlobal")).tag("global")
                    Text(say("regionCn")).tag("cn")
                }
                .pickerStyle(.menu)
            }
            NanoMuseModelsField(label: say(entry == nil ? "keyOptional" : "key"), text: $key, secret: true)
            if let entry, let link = entry.key_url.flatMap(URL.init(string:)) {
                Link(say("keyPage", ["name": entry.name]), destination: link)
            }
            if entry == nil {
                NanoMuseModelsField(label: say("name"), text: $label)
                NanoMuseModelsField(label: say("modelNames"), text: $names)
            }
            Button(say("connect")) { connect(entry) }
        }
    }

    private func signIn(_ state: NanoMuseModelsPage.SignIn) -> some View {
        Section {
            if state.pending {
                if let link = URL(string: state.url) { Link(say("signInOpen"), destination: link) }
                NanoMuseModelsField(label: say("signInPaste"), text: $ended, hint: say("signInThen")).keyboardType(.URL)
                Button(say("signInUse")) {
                    let url = ended.trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !url.isEmpty else { return }
                    Task { await models.run(["op": "signin", "url": url], note: say("signInWaits")) }
                }
                Button(AppLocalized("Cancel"), role: .cancel) { Task { await models.run(["op": "signin", "stop": true]) } }
            } else {
                Button(say("signIn")) { Task { await models.run(["op": "signin"], note: say("signInWaits")) } }
            }
        } footer: {
            Text(say("signInWhy"))
        }
    }

    private func connect(_ entry: NanoMuseModelsPage.Vendor?) {
        guard !waits else { return }
        waits = true
        var change: [String: Any] = ["op": "connect", "key": key]
        if let entry {
            change["vendor"] = entry.id
            change["region"] = region
        } else {
            change["address"] = address
            change["label"] = label
            change["models"] = names
        }
        let known = Set((models.page?.providers ?? []).map(\.id))
        Task {
            defer { waits = false }
            guard let next = await models.run(change) else { return }
            key = ""
            if let made = next.providers.first(where: { !known.contains($0.id) }) {
                await models.run(["op": "check", "provider": made.id], note: say("connected", ["name": made.label]))
            }
            dismiss()
        }
    }
}

// MARK: - More about the chat model

private struct NanoMuseModelsChatView: View {
    @ObservedObject var models: NanoMuseServerModels
    let chat: NanoMuseModelsPage.Chat
    @State private var proxy: String?
    @State private var mode: String?

    private func say(_ word: String) -> String { NanoMuseModelsPage.say(word) }

    var body: some View {
        Form {
            Picker(say("toolMode"), selection: Binding(get: { mode ?? chat.tool_mode }, set: { mode = $0 })) {
                Text(say("toolAuto")).tag("auto")
                Text(say("toolNative")).tag("native")
                Text(say("toolPrompt")).tag("prompt")
            }
            .pickerStyle(.menu)
            NanoMuseModelsField(label: say("proxy"), text: Binding(get: { proxy ?? chat.proxy }, set: { proxy = $0 })).keyboardType(.URL)
            Button(AppLocalized("Save")) {
                // the server shows a password in it as dots: sent only once edited
                var change: [String: Any] = ["op": "chat"]
                if let proxy { change["proxy"] = proxy }
                if let mode { change["tool_mode"] = mode }
                Task {
                    if await models.run(change, note: say("saved")) != nil {
                        proxy = nil
                        mode = nil
                    }
                }
            }
        }
        .navigationTitle(say("more"))
        .navigationBarTitleDisplayMode(.inline)
        .modifier(NanoMuseModelsStatus(models: models, place: "chat"))
    }
}
