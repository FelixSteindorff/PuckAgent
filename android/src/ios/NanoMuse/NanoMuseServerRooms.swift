//
//  NanoMuseServerRooms.swift
//  nanoMuse
//
//  What the account's always-on runtime keeps for every device beside the chat: the overview of
//  its tasks, its ideas, what it does when something happens, the saved Feed posts
//  (`GET /v1/me/rooms`) and its files (`GET /v1/me/files`). The `plan` document carries a stamp
//  that moves with them; every change is an `op` of `POST /v1/me/plan`, so what is answered on
//  one device is answered on all.
//

import SwiftUI
import UIKit

/// A list whose damaged entries are left out instead of losing all of it.
struct NanoMuseLenientList<Element: Decodable>: Decodable {
    var items: [Element] = []

    private struct Skipped: Decodable {}

    init() {}
    init(from decoder: Decoder) throws {
        guard var list = try? decoder.unkeyedContainer() else { return }
        while !list.isAtEnd {
            if let item = try? list.decode(Element.self) { items.append(item) }
            else if (try? list.decode(Skipped.self)) == nil { return }
        }
    }
}

extension KeyedDecodingContainer {
    /// A list an older server does not send is empty.
    func decode<T>(_ type: NanoMuseLenientList<T>.Type, forKey key: Key) throws -> NanoMuseLenientList<T> {
        try decodeIfPresent(type, forKey: key) ?? .init()
    }
}

extension NanoMuseLenientList: Equatable where Element: Equatable {}

struct NanoMuseServerTask: Decodable, Identifiable, Equatable {
    let id: String
    /// approval, question, hold, proposal, step, routine, reminder, event, chat
    let kind: String
    var title: String?
    var detail: String?
    var purpose: String?
    var goal_id: String?
    var goal: String?
    var at: String?
    /// waiting, running, elsewhere, queued, planned, paused, waiting_for, done, failed, stopped
    var state: String?
    var thread: String?
    var thread_title: String?
    /// The conversation as the devices know it: `main` or its sync id; "" when it is not synced.
    var chat: String?
    var risk: String?
    /// For a mail: recipients, subject and every word of it.
    var whole: String?
    /// What a yes to an approval covers (`task` or `once`), and how long it waits, in seconds.
    var covers: String?
    var timeout: Int?
    /// A yes takes Face ID or a PIN where one is set up (PuckConfirm).
    var by_hand: Bool?
    var routine_id: String?
    /// Its model at home is away, and it runs when that answers again.
    var held: Bool?
    /// It has a question too, and the one that is open comes first.
    var asks: Bool?
    /// A question: its message.
    var mid: String?
    var `repeat`: String?

    /// What a row offers beside opening its chat; the words are the same on every device.
    enum Act: Equatable {
        case allow, decline, usePlan, keepPlan, stop, runNow, pause, resume, delete, workNow, answer, openChat, showGoal
    }

    var acts: [Act] {
        var all: [Act] = []
        if kind == "approval" { all = [.allow, .decline] }
        else if kind == "proposal" { all = [.usePlan, .keepPlan] }
        else if state == "running", !(thread ?? "").isEmpty { all = [.stop] }
        else if !(routine_id ?? "").isEmpty {
            all = state == "paused" ? [.resume] : [.runNow, .pause]
            if (`repeat` ?? "").isEmpty { all.append(.delete) }
        } else if kind == "step", state == "planned" { all = [.workNow] }
        if !(chat ?? "").isEmpty, state != "planned", state != "paused" { all.append(kind == "question" ? .answer : .openChat) }
        if !(goal_id ?? "").isEmpty { all.append(.showGoal) }
        return all
    }

    /// The change on the server, for the acts that are one.
    func change(_ act: Act) -> [String: Any]? {
        switch act {
        case .allow, .decline: return ["op": "approval_decide", "id": id, "approved": act == .allow]
        case .usePlan, .keepPlan: return ["op": "proposal_decide", "id": id, "approved": act == .usePlan]
        case .stop: return ["op": "task_stop", "thread": thread ?? "", "at": at ?? ""]
        case .runNow: return ["op": "routine_run", "id": routine_id ?? ""]
        case .pause, .resume: return ["op": "routine_change", "id": routine_id ?? "", "paused": act == .pause]
        case .delete: return ["op": "routine_delete", "id": routine_id ?? ""]
        case .workNow: return ["op": "goal_run", "id": goal_id ?? ""]
        case .answer, .openChat, .showGoal: return nil
        }
    }
}

struct NanoMuseServerRoomsData: Decodable {
    struct Tasks: Decodable {
        var waiting = NanoMuseLenientList<NanoMuseServerTask>()
        var running = NanoMuseLenientList<NanoMuseServerTask>()
        var planned = NanoMuseLenientList<NanoMuseServerTask>()
        var done = NanoMuseLenientList<NanoMuseServerTask>()
    }

    struct Idea: Decodable, Identifiable, Equatable {
        let id: String
        let title: String
        var detail: String?
        var prompt: String?
        var kind: String?
        var time: String?
        var category: String?
    }

    struct Ideas: Decodable {
        var generated_at: String?
        var busy: Bool?
        var ideas = NanoMuseLenientList<Idea>()
        /// Those of the built-in list the person has answered, as `cat:<id>`.
        var answered = NanoMuseLenientList<String>()
    }

    struct Trigger: Decodable, Identifiable, Equatable {
        let id: String
        let kind: String
        /// Its short name; missing or empty for a watch nobody named.
        var title: String?
        var status: String?
        var match: String?
        var text: String?
        var lead_minutes: Int?
        /// The sources it waits for that are not read automatically: it does not hear of them.
        var rests: [String]?
    }

    struct Triggers: Decodable {
        var items = NanoMuseLenientList<Trigger>()
        var available: [String: Bool]?
    }

    struct Post: Decodable, Identifiable, Equatable {
        let id: String
        let title: String
        let body: String
        var pictures: [String]?
        var area: String?
        var ts: String?
    }

    var stamp = ""
    var tasks = Tasks()
    var ideas = Ideas()
    var triggers = Triggers()
    var posts = NanoMuseLenientList<Post>()
    /// The look around for new finds; nil from a server that does not have one yet.
    var feed: NanoMuseFeedLook?
    /// The first conversation; nil from a server that does not offer it to a phone.
    var firstrun: NanoMuseFirstConversation?
    /// Since when the password vault waits for an answer; 0 when it does not, nil without a vault.
    var vault_waits: Int?
    /// Buying and deleting for good take Face ID, a passkey or a PIN.
    var confirm: Bool?

    static func parse(_ json: [String: Any]) -> NanoMuseServerRoomsData? {
        guard let data = try? JSONSerialization.data(withJSONObject: json) else { return nil }
        return try? JSONDecoder().decode(NanoMuseServerRoomsData.self, from: data)
    }
}

struct NanoMuseServerFile: Decodable, Identifiable, Equatable {
    let path: String
    let name: String
    var size: Int64?
    var modified: String?
    /// artifact, media or space
    var kind: String?
    var starred: Bool?
    var thread_title: String?
    var chat: String?
    var id: String { path }

    /// A search goes through every kind; otherwise the shelf decides.
    static func shown(_ files: [NanoMuseServerFile], shelf: String, query: String) -> [NanoMuseServerFile] {
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard q.isEmpty else {
            return files.filter { "\($0.name)\n\($0.path)\n\($0.thread_title ?? "")".localizedCaseInsensitiveContains(q) }
        }
        return files.filter { shelf == "starred" ? $0.starred == true : $0.kind == shelf }
    }
}

@MainActor
final class NanoMuseServerRooms: ObservableObject {
    static let shared = NanoMuseServerRooms()

    @Published private(set) var data: NanoMuseServerRoomsData?
    @Published private(set) var files: [NanoMuseServerFile]?
    @Published private(set) var failure: String?
    private var pulling = false

    private init() {}

    /// The plan names a new stamp: read the rooms again. One request at a time; a stamp that
    /// moved meanwhile is asked for after it.
    func refresh(force: Bool = false) {
        guard let wanted = NanoMuseServerPlan.shared.plan.rooms?.stamp else { data = nil; files = nil; return }
        guard !pulling, force || data?.stamp != wanted else { return }
        pulling = true
        let account = NanoMuseAccountData.shared.current
        Task { @MainActor in
            var again = false
            let asked = Date()
            do {
                let answer = NanoMuseServerRoomsData.parse(try await NanoMuseCloud.serverRooms("rooms"))
                if account == NanoMuseAccountData.shared.current, NanoMuseServerPlan.shared.plan.rooms != nil {
                    data = answer ?? data
                    failure = nil
                    PuckServerApprovals.shared.settle()
                    PuckTresor.shared.settle()
                    if let answer { await PuckAnswer.settle(waiting: Set(answer.tasks.waiting.items.map(\.id)), since: asked) }
                }
                let now = NanoMuseServerPlan.shared.plan.rooms?.stamp
                again = now != wanted && now != data?.stamp
            } catch {
                if account == NanoMuseAccountData.shared.current { failure = Self.words(error) }
            }
            pulling = false
            if again || account != NanoMuseAccountData.shared.current { refresh() }
        }
    }

    func forget() {
        PuckServerApprovals.shared.forget()
        PuckTresor.shared.forget()
        PuckConfirm.shared.forget()
        data = nil
        files = nil
        failure = nil
    }

    func loadFiles() async {
        let account = NanoMuseAccountData.shared.current
        do {
            let answer = try await NanoMuseCloud.serverRooms("files")
            let raw = try JSONSerialization.data(withJSONObject: answer["files"] ?? [])
            let list = try JSONDecoder().decode(NanoMuseLenientList<NanoMuseServerFile>.self, from: raw).items
            guard account == NanoMuseAccountData.shared.current else { return }
            files = list
            failure = nil
        } catch is CancellationError {
        } catch {
            if account == NanoMuseAccountData.shared.current { failure = Self.words(error) }
        }
    }

    func star(_ file: NanoMuseServerFile) async throws {
        let on = file.starred != true
        try await NanoMuseServerPlan.shared.change(["op": "file_star", "path": file.path, "on": on])
        if let i = files?.firstIndex(where: { $0.path == file.path }) { files?[i].starred = on }
    }

    /// The saved copy of a post, known by its words: its id differs between the devices.
    func saved(title: String, body: String) -> NanoMuseServerRoomsData.Post? {
        let (title, body) = (Self.cut(title, 200), Self.cut(body, 8000))
        return data?.posts.items.first { Self.cut($0.title, 200) == title && Self.cut($0.body, 8000) == body }
    }

    /// Save a post on the server, or let it go again.
    func toggleSaved(title: String, body: String, area: String, date: Date) {
        let saved = saved(title: title, body: body)
        NanoMuseServerRooms.run(saved.map { ["op": "post_save", "id": $0.id, "on": false] }
            ?? ["op": "post_save", "title": title, "body": body, "area": area, "ts": ISO8601DateFormatter().string(from: date), "on": true],
            said: saved == nil ? AppLocalized("Saved") : AppLocalized("Removed from the saved posts"))
    }

    /// Counted in characters as the server counts them, in code points.
    private static func cut(_ text: String, _ length: Int) -> String {
        var view = String.UnicodeScalarView()
        view.append(contentsOf: text.trimmingCharacters(in: .whitespacesAndNewlines).unicodeScalars.prefix(length))
        return String(view).trimmingCharacters(in: .whitespacesAndNewlines)
    }

    /// One change, what came of it said to VoiceOver.
    static func run(_ change: [String: Any], said: String, onFail: @escaping @MainActor (String) -> Void = { UIAccessibility.post(notification: .announcement, argument: $0) },
                    instead: @escaping @MainActor (Error) async -> Bool = { _ in false }) {
        Task { @MainActor in
            do {
                try await NanoMuseServerPlan.shared.change(change)
                if !said.isEmpty { UIAccessibility.post(notification: .announcement, argument: said) }
            } catch {
                shared.refresh(force: true)
                if await instead(error) { return }
                onFail(words(error))
            }
        }
    }

    /// The rooms as the server has them after a change made here. False when it was not taken.
    func change(_ change: [String: Any]) async -> Bool {
        do { try await NanoMuseServerPlan.shared.change(change) } catch {
            refresh(force: true)
            return false
        }
        refresh(force: true)
        return true
    }

    static func words(_ error: Error) -> String {
        if let cloud = error as? NanoMuseCloudError, cloud.code == "gone" {
            if cloud.refusal?.reason == "over" { return AppLocalized("This task is already over.") }
            return AppLocalized("This has been answered already, perhaps on another device.")
        }
        return error.localizedDescription
    }

    static func date(_ iso: String?) -> Date? {
        guard let iso, !iso.isEmpty else { return nil }
        let fraction = ISO8601DateFormatter()
        fraction.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return ISO8601DateFormatter().date(from: iso) ?? fraction.date(from: iso) ?? day(iso)
    }

    /// A day without a time ("2027-01-05") is that day here, whatever the time zone.
    nonisolated static func day(_ iso: String?) -> Date? {
        guard let iso, iso.count == 10 else { return nil }
        let days = DateFormatter()
        days.locale = Locale(identifier: "en_US_POSIX")
        days.dateFormat = "yyyy-MM-dd"
        return days.date(from: iso)
    }
}

// MARK: - One row

struct NanoMuseRowAct {
    let title: String
    let symbol: String
    var primary = false
    var destructive = false
    let run: () -> Void
}

/// One entry of a room: a single VoiceOver stop with its actions; on screen the first ones are
/// buttons and the rest is in the menu.
struct NanoMuseRoomRow: View {
    var symbol: String
    var title: String
    var facts: [String] = []
    var text = ""
    var waiting = false
    /// How many of the actions are buttons.
    var buttons = 0
    var acts: [NanoMuseRowAct]
    /// A double tap; without one the row is text with actions.
    var open: (() -> Void)?

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 12) {
                Image(systemName: symbol).font(.system(size: 19)).foregroundStyle(NanoMuseTones.action).frame(width: 24)
                VStack(alignment: .leading, spacing: 3) {
                    Text(title).font(.body.weight(.semibold)).lineLimit(4)
                    if !facts.isEmpty { Text(facts.joined(separator: " · ")).font(.footnote).foregroundStyle(.secondary) }
                    if !text.isEmpty { Text(text).font(.subheadline).lineLimit(6) }
                }
                Spacer(minLength: 0)
                if acts.count > buttons {
                    Menu {
                        ForEach(Array(acts.enumerated().dropFirst(buttons)), id: \.offset) { _, act in
                            Button(role: act.destructive ? .destructive : nil, action: act.run) { Label(act.title, systemImage: act.symbol) }
                        }
                    } label: {
                        Image(systemName: "ellipsis").font(.body).foregroundStyle(Color(uiColor: .secondaryLabel)).frame(width: 32, height: 32).contentShape(Rectangle())
                    }
                }
            }
            if buttons > 0 {
                HStack(spacing: 10) {
                    ForEach(Array(acts.enumerated().prefix(buttons)), id: \.offset) { _, act in
                        Button(action: act.run) {
                            Text(act.title).font(.subheadline.weight(.semibold))
                                .foregroundStyle(act.primary ? Color.white : Color.primary)
                                .padding(.horizontal, 16).padding(.vertical, 8)
                                .background(act.primary ? NanoMuseTones.button : NanoMuseTones.fill, in: Capsule())
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.leading, 36)
            }
        }
        .multilineTextAlignment(.leading)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(NanoMuseTones.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(waiting ? NanoMuseTones.waiting : NanoMuseTones.hairline, lineWidth: waiting ? 1.5 : 1))
        .contentShape(Rectangle())
        .onTapGesture { open?() }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(title))
        .accessibilityValue(Text((facts + (text.isEmpty ? [] : [NanoMuseSpoken.plain(text)])).joined(separator: ", ")))
        .accessibilityAddTraits(open == nil ? [] : .isButton)
        .accessibilityAction { open?() }
        .nanoMuseRotorActions(acts.map { NanoMuseMessageAction(title: $0.title, run: $0.run) })
    }
}

/// "Not saved" with the reason, for the rooms' changes.
struct NanoMuseFailureAlert: ViewModifier {
    @Binding var failure: String?

    func body(content: Content) -> some View {
        content.alert(AppLocalized("That did not work"), isPresented: Binding(get: { failure != nil }, set: { if !$0 { failure = nil } })) {
            Button(AppLocalized("OK"), role: .cancel) {}
        } message: { Text(failure ?? "") }
    }
}

// MARK: - Tasks: now

/// What waits for the person, what runs, what is planned and what is done, in the same order on
/// every device; an empty section is left out.
struct NanoMuseNowView: View {
    var onOpenChat: (String) -> Void
    var onGoals: () -> Void
    @ObservedObject private var rooms = NanoMuseServerRooms.shared
    @State private var failure: String?

    var body: some View {
        Group {
            if let tasks = rooms.data?.tasks {
                let sections = [
                    (AppLocalized("tasks.waiting"), tasks.waiting.items), (AppLocalized("Running now"), tasks.running.items),
                    (AppLocalized("Planned or waiting"), tasks.planned.items), (AppLocalized("tasks.done"), tasks.done.items),
                ].filter { !$0.1.isEmpty }
                if sections.isEmpty {
                    NanoMuseEmptyState(symbol: "checkmark.square", title: AppLocalized("Nothing to do right now"),
                                       message: AppLocalized("What you ask for and what runs by itself shows up here."))
                }
                ForEach(Array(sections.enumerated()), id: \.element.0) { _, section in
                    VStack(alignment: .leading, spacing: 8) {
                        Text(section.0).font(.headline).accessibilityAddTraits(.isHeader)
                        ForEach(section.1) { row($0) }
                    }
                }
            } else if let failure = rooms.failure {
                VStack(alignment: .leading, spacing: 10) {
                    Text(failure).foregroundStyle(.secondary)
                    Button(AppLocalized("Try again")) { rooms.refresh(force: true) }.buttonStyle(.bordered)
                }
            } else if NanoMuseServerPlan.shared.plan.rooms == nil {
                Text(AppLocalized("Your server does not send its tasks yet. They appear here once it is connected and up to date."))
                    .foregroundStyle(.secondary)
            } else {
                ProgressView().frame(maxWidth: .infinity).padding(.vertical, 40)
            }
        }
        .modifier(NanoMuseFailureAlert(failure: $failure))
        .onAppear { rooms.refresh() }
    }

    private func openChat(_ task: NanoMuseServerTask) {
        onOpenChat(task.chat ?? "")
        if task.kind == "question" { PuckQuestions.shared.find(task.mid) }
    }

    private func row(_ task: NanoMuseServerTask) -> some View {
        let acts = task.acts
        let waiting = task.state == "waiting"
        let open: (() -> Void)? = acts.contains(.openChat) || acts.contains(.answer) ? { openChat(task) }
            : acts.contains(.showGoal) ? onGoals : nil
        return NanoMuseRoomRow(
            symbol: Self.symbol(task.kind),
            title: Self.name(task),
            facts: Self.facts(task),
            text: task.state == "elsewhere" ? "" : [task.kind == "approval" ? PuckReasons.said(task.purpose ?? "") : "", task.kind == "approval" ? PuckReasons.said(task.detail ?? "") : task.detail ?? ""].filter { !$0.isEmpty }.joined(separator: "\n"),
            waiting: waiting,
            buttons: waiting ? min(acts.count, ["approval", "proposal"].contains(task.kind) ? 2 : 1) : 0,
            acts: acts.enumerated().map { index, act in
                NanoMuseRowAct(title: Self.title(act), symbol: Self.symbol(act), primary: waiting && index == 0, destructive: act == .delete) {
                    if act == .allow {
                        PuckServerApprovals.shared.allow(task) { failure = $0 }
                    } else if let change = task.change(act) {
                        NanoMuseServerRooms.run(change, said: Self.said(act)) { failure = $0 }
                    } else if act == .showGoal { onGoals() } else { openChat(task) }
                }
            },
            open: open)
    }

    static func facts(_ task: NanoMuseServerTask, now: Date = Date()) -> [String] {
        let at = NanoMuseServerRooms.date(task.at)
        let past = at.map { $0.formatted(.relative(presentation: .named)) } ?? ""
        let coming = at?.formatted(date: .abbreviated, time: NanoMuseServerRooms.day(task.at) == nil ? .shortened : .omitted) ?? ""
        let state: String
        switch task.state ?? "" {
        case "paused": state = AppLocalized("Paused")
        case "queued": state = task.asks == true ? AppLocalized("Has a question, after the one that is open") : task.held == true ? AppLocalized("Waits for its model") : AppLocalized("Next in line")
        case "waiting_for": state = [AppLocalized("Waiting for this"), coming.isEmpty ? "" : String(format: AppLocalized("asks again %@"), coming)].filter { !$0.isEmpty }.joined(separator: ", ")
        case "failed": state = [AppLocalized("Did not work"), past].filter { !$0.isEmpty }.joined(separator: ", ")
        case "stopped": state = [AppLocalized("Stopped"), past].filter { !$0.isEmpty }.joined(separator: ", ")
        case "planned": state = coming
        case "elsewhere": state = String(format: AppLocalized("On %@"), task.detail ?? "")
        default: state = past
        }
        let kinds = ["approval": "Approval", "question": "Question", "hold": "Your turn", "proposal": "Changed plan", "routine": "Routine", "reminder": "Reminder"]
        let goal = task.goal ?? ""
        let chat = task.thread == "main" ? AppLocalized("Main chat") : task.thread_title ?? ""
        return [
            goal.isEmpty ? "" : String(format: AppLocalized("For the goal: %@"), goal),
            kinds[task.kind].map { AppLocalized(String.LocalizationValue($0)) } ?? "",
            task.risk == "sensitive" ? AppLocalized("sensitive") : "", state,
            NanoMuseCadence(spec: task.repeat ?? "").words,
            task.kind == "step" || task.state == "planned" ? "" : chat,
        ].filter { !$0.isEmpty }
    }

    private static func symbol(_ kind: String) -> String {
        switch kind {
        case "approval": return "hand.raised"
        case "question", "hold": return "questionmark.bubble"
        case "proposal", "step": return "target"
        case "routine": return "clock"
        case "reminder": return "bell"
        case "event": return "bolt"
        default: return "bubble.left"
        }
    }

    /// The server names an event in English ("New mail: ..."); the word in front is this device's.
    static func name(_ task: NanoMuseServerTask) -> String {
        guard let title = task.title, !title.isEmpty else { return AppLocalized("This needs you") }
        guard task.kind == "event" else { return title }
        for (word, own) in [("New mail: ", AppLocalized("New mail")), ("Coming up: ", AppLocalized("Coming up")), ("Device online: ", AppLocalized("Device online"))]
        where title.hasPrefix(word) {
            return own + ": " + title.dropFirst(word.count)
        }
        return title
    }

    static func title(_ act: NanoMuseServerTask.Act) -> String {
        switch act {
        case .allow: return AppLocalized("approval.yes")
        case .decline: return AppLocalized("approval.no")
        case .usePlan: return AppLocalized("Use the new plan")
        case .keepPlan: return AppLocalized("Keep my plan")
        case .stop: return AppLocalized("Stop")
        case .runNow: return AppLocalized("Run now")
        case .pause: return AppLocalized("Pause")
        case .resume: return AppLocalized("Resume")
        case .delete: return AppLocalized("Delete")
        case .workNow: return AppLocalized("Work on it now")
        case .answer: return AppLocalized("Answer in the chat")
        case .openChat: return AppLocalized("Open in chat")
        case .showGoal: return AppLocalized("Show the goal")
        }
    }

    private static func symbol(_ act: NanoMuseServerTask.Act) -> String {
        switch act {
        case .allow, .usePlan: return "checkmark"
        case .decline, .keepPlan: return "xmark"
        case .stop: return "stop"
        case .runNow, .workNow: return "play"
        case .pause: return "pause"
        case .resume: return "play.circle"
        case .delete: return "trash"
        case .answer, .openChat: return "bubble.left"
        case .showGoal: return "target"
        }
    }

    private static func said(_ act: NanoMuseServerTask.Act) -> String {
        switch act {
        case .allow: return AppLocalized("Allowed")
        case .decline: return AppLocalized("Denied")
        case .usePlan: return AppLocalized("Plan updated")
        case .keepPlan: return AppLocalized("Kept your plan")
        case .stop: return AppLocalized("Stopped")
        case .pause: return AppLocalized("Paused")
        case .resume: return AppLocalized("Goes on")
        case .delete: return AppLocalized("Deleted")
        default: return AppLocalized("The server is on it")
        }
    }
}

// MARK: - Tasks: when something happens

// MARK: - Routines that run when something happens

extension NanoMuseServerRoomsData.Trigger {
    var paused: Bool { status == "paused" }

    /// Its name; a watch nobody named has one in the person's language.
    var name: String {
        if let title, !title.isEmpty { return title }
        return kind == "watch" ? AppLocalized("Mail and calendar watch") : text ?? ""
    }

    /// When it runs, in words.
    var when: String {
        let what: String
        switch kind {
        case "mail": what = AppLocalized("On new mail")
        case "watch": what = AppLocalized("On new mail, a changed event or something from the iPhone")
        case "event": what = String(format: AppLocalized("%lld minutes before an event"), lead_minutes ?? 0)
        case "phone": what = AppLocalized("When the iPhone tells something")
        case "arrive", "leave":
            let every = match?.isEmpty ?? true
            if kind == "arrive" { return every ? AppLocalized("When the iPhone arrives at a place with a name") : String(format: AppLocalized("When the iPhone arrives: %@"), match ?? "") }
            return every ? AppLocalized("When the iPhone leaves a place with a name") : String(format: AppLocalized("When the iPhone leaves: %@"), match ?? "")
        case "device": what = AppLocalized("When a device comes online")
        default: what = AppLocalized("When its webhook is called")
        }
        guard let match, !match.isEmpty else { return what }
        return what + ", " + String(format: AppLocalized("with: %@"), match)
    }

    var detail: String {
        guard !paused else { return AppLocalized("Paused") + " · " + when }
        guard let rests, !rests.isEmpty else { return when }
        let names = rests.map { PuckSource.title($0) }.joined(separator: ", ")
        return when + ". " + String(format: AppLocalized("Rests for %@: not read automatically. You can change that under Sources in the settings."), names)
    }

    static let kinds = ["mail", "watch", "event", "arrive", "leave", "phone", "device"]

    static func words(kind: String) -> String {
        switch kind {
        case "mail": return AppLocalized("New mail")
        case "watch": return AppLocalized("New mail, a changed event or something from the iPhone")
        case "event": return AppLocalized("Before an event")
        case "phone": return AppLocalized("The iPhone tells something")
        case "arrive": return AppLocalized("The iPhone arrives at a place")
        case "leave": return AppLocalized("The iPhone leaves a place")
        default: return AppLocalized("A device comes online")
        }
    }
}

extension NanoMuseServerRoomsData.Triggers {
    /// Whether to offer the mail and calendar watch: it can run here and there is none, a paused one included.
    var suggestsWatch: Bool {
        available?["watch"] == true && !items.items.contains { $0.kind == "watch" && ($0.match ?? "").isEmpty }
    }
}

/// What a new routine waits for, when it is not a time.
struct NanoMuseEventChoice {
    var kind = "mail"
    var match = ""
    var lead = 30

    func body(name: String, text: String) -> [String: Any] {
        var body: [String: Any] = ["op": "trigger_new", "kind": kind, "title": name, "text": text, "match": match.trimmingCharacters(in: .whitespacesAndNewlines), "language": NanoMuseLocale.tag]
        if kind == "event" { body["lead_minutes"] = lead }
        return body
    }
}

struct NanoMuseEventFields: View {
    @Binding var choice: NanoMuseEventChoice
    /// The kinds the server can watch; nil for a routine that exists, whose kind stays.
    var available: [String: Bool]?

    var body: some View {
        Section {
            if available != nil {
                Picker(AppLocalized("What has to happen"), selection: $choice.kind) {
                    ForEach(NanoMuseServerRoomsData.Trigger.kinds, id: \.self) { Text(NanoMuseServerRoomsData.Trigger.words(kind: $0)).tag($0) }
                }
            }
            if choice.kind == "event" {
                Stepper(String(format: AppLocalized("%lld minutes before"), choice.lead), value: $choice.lead, in: 0...1440, step: 5)
            }
            if choice.kind == "arrive" || choice.kind == "leave" {
                let names = PuckPlaces.shared.kept.places.map(\.name)
                Picker(AppLocalized("Place"), selection: $choice.match) {
                    Text(AppLocalized("Every place with a name")).tag("")
                    ForEach(choice.match.isEmpty || names.contains(choice.match) ? names : names + [choice.match], id: \.self) { Text($0).tag($0) }
                }
                NavigationLink(AppLocalized("Places")) { PuckPlacesView() }
            } else {
                TextField(AppLocalized("Only with these words (empty: always)"), text: $choice.match)
            }
        } footer: {
            if let available, available[choice.kind] != true { Text(AppLocalized("Connect a mailbox, a calendar or a device on the server first.")) }
        }
    }
}

/// The routine most people want first, offered while there is none.
struct NanoMuseWatchSuggestion: View {
    var onAdded: () -> Void
    @State private var busy = false
    @State private var failure: String?

    var body: some View {
        Section {
            Button(AppLocalized("Add this routine")) {
                busy = true
                Task { @MainActor in
                    do {
                        try await NanoMuseServerPlan.shared.change(["op": "trigger_new", "kind": "watch", "text": "", "language": NanoMuseLocale.tag])
                        UIAccessibility.post(notification: .announcement, argument: AppLocalized("Saved for all devices"))
                        onAdded()
                    } catch { failure = NanoMuseServerRooms.words(error) }
                    busy = false
                }
            }
            .disabled(busy)
            .accessibilityLabel(Text(AppLocalized("Add this routine") + ": " + AppLocalized("Mail and calendar watch")))
        } header: {
            Text(String(format: AppLocalized("Suggestion: %@"), AppLocalized("Mail and calendar watch")))
        } footer: {
            Text(AppLocalized("Goes through each new mail and each changed event, does what can be taken back, and tells you only what matters. Quiet hours apply."))
        }
        .modifier(NanoMuseFailureAlert(failure: $failure))
    }
}

// MARK: - Ideas

/// The server's own proposals; until it has some, a few of the built-in list. One taken up becomes
/// a task, a routine or a goal; one turned down stays away, on every device.
struct NanoMuseServerIdeasRoom: View {
    var chrome: NanoMuseRoomChrome
    var onOpenChat: (String) -> Void
    @ObservedObject private var rooms = NanoMuseServerRooms.shared
    @State private var sections: [NanoMuseIdeaSection] = []
    @State private var all = false
    @State private var working = false
    @State private var failure: String?

    private static let few = 5
    typealias Idea = NanoMuseServerRoomsData.Idea

    var body: some View {
        let ideas = rooms.data?.ideas ?? .init()
        let own = ideas.ideas.items
        let open = Self.open(sections, answered: Set(ideas.answered.items))
        let count = open.reduce(0) { $0 + $1.ideas.count }
        VStack(spacing: 0) {
            NanoMuseRoomHeader(chrome: chrome) {
                NanoMuseRoomMenu(chrome: chrome) {
                    Button { run(["op": "idea_refresh"], AppLocalized("Thinking about what I could do for you…")) } label: { Label(AppLocalized("Refresh ideas"), systemImage: "arrow.clockwise") }
                        .disabled(ideas.busy == true)
                }
            }
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 10) {
                    Text(ideas.busy == true ? AppLocalized("Thinking about what I could do for you…")
                         : own.isEmpty ? AppLocalized("A few things to start with. Your own suggestions come once I know you better.")
                         : AppLocalized("From your goals, your memory and your chats."))
                        .font(.subheadline).foregroundStyle(.secondary)
                    if !own.isEmpty {
                        ForEach(own) { row($0) }
                    } else if all {
                        ForEach(open) { section in
                            Text(section.title).font(.headline).accessibilityAddTraits(.isHeader).padding(.top, 10)
                            ForEach(section.ideas) { row(Self.idea($0)) }
                        }
                    } else {
                        ForEach(Self.first(Self.few, of: open)) { row(Self.idea($0)) }
                        if count > Self.few {
                            Button(String(format: AppLocalized("Show all %lld ideas"), count)) { all = true }
                                .buttonStyle(.bordered).tint(NanoMuseTones.action)
                        }
                    }
                }
                .padding(16)
            }
        }
        .background(ChatColors.background.ignoresSafeArea())
        .onAppear {
            rooms.refresh()
            if sections.isEmpty { sections = NanoMuseIdeas.load() }
        }
        .modifier(NanoMuseFailureAlert(failure: $failure))
    }

    /// The built-in list without what has been answered.
    static func open(_ sections: [NanoMuseIdeaSection], answered: Set<String>) -> [NanoMuseIdeaSection] {
        sections.compactMap { section in
            var left = section
            left.ideas = section.ideas.filter { !answered.contains("cat:" + $0.id) }
            return left.ideas.isEmpty ? nil : left
        }
    }

    /// The first of each section in turn, so that a few show the breadth.
    static func first(_ count: Int, of sections: [NanoMuseIdeaSection]) -> [NanoMuseIdea] {
        let depth = sections.map(\.ideas.count).max() ?? 0
        return Array((0..<depth).flatMap { i in sections.compactMap { i < $0.ideas.count ? $0.ideas[i] : nil } }.prefix(count))
    }

    static func idea(_ idea: NanoMuseIdea) -> Idea {
        Idea(id: "cat:" + idea.id, title: idea.title, detail: idea.body, prompt: idea.promptText, kind: idea.kind.rawValue.lowercased(), time: idea.time, category: idea.category)
    }

    private func row(_ idea: Idea) -> some View {
        let becomes: String
        switch idea.kind {
        case "routine": becomes = String(format: AppLocalized("Becomes a routine, daily at %@"), (idea.time ?? "").isEmpty ? "09:00" : idea.time ?? "")
        case "goal": becomes = AppLocalized("Becomes a goal")
        default: becomes = AppLocalized("Becomes a task in the chat")
        }
        return NanoMuseRoomRow(symbol: idea.kind == "routine" ? "clock" : idea.kind == "goal" ? "target" : "lightbulb",
                               title: idea.title, facts: [becomes], text: idea.detail ?? "", buttons: 2, acts: [
            NanoMuseRowAct(title: AppLocalized("ideas.do"), symbol: "checkmark", primary: true) { accept(idea) },
            NanoMuseRowAct(title: AppLocalized("ideas.no"), symbol: "xmark") { run(body("idea_dismiss", idea), AppLocalized("It will not come back.")) },
        ])
    }

    /// A built-in idea is only known here, so its words go along.
    private func body(_ op: String, _ idea: Idea) -> [String: Any] {
        var body: [String: Any] = ["op": op, "id": idea.id, "language": NanoMuseLocale.tag]
        if idea.id.hasPrefix("cat:") {
            body["idea"] = ["title": idea.title, "detail": idea.detail ?? "", "prompt": idea.prompt ?? "", "kind": idea.kind ?? "chat", "time": idea.time ?? "", "category": idea.category ?? ""]
        }
        return body
    }

    private func accept(_ idea: Idea) {
        guard !working else { return }
        working = true
        Task { @MainActor in
            defer { working = false }
            do {
                let made = try await NanoMuseServerPlan.shared.change(body("idea_accept", idea))
                let said = made.hasPrefix("routine:") ? AppLocalized("The routine is set. You find it under Tasks, Routines.")
                    : made.hasPrefix("goal:") ? AppLocalized("It is a goal now. You find it under Tasks, Goals.") : AppLocalized("The server is on it")
                UIAccessibility.post(notification: .announcement, argument: said)
                if made.hasPrefix("chat:") { onOpenChat(String(made.dropFirst(5))) }
            } catch { failure = NanoMuseServerRooms.words(error) }
        }
    }

    private func run(_ change: [String: Any], _ said: String) {
        NanoMuseServerRooms.run(change, said: said) { failure = $0 }
    }
}

// MARK: - Library

/// The server's files on every device: search, favourites, a copy to share, and the way back to
/// the chat. What lies only on this iPhone is one step away in the menu.
struct NanoMuseLibraryTab: View {
    var chrome: NanoMuseRoomChrome
    var sessionId: String?
    var onOpenChat: (String) -> Void
    @ObservedObject private var plan = NanoMuseServerPlan.shared
    @State private var onPhone = false

    var body: some View {
        if plan.plan.rooms != nil, !onPhone {
            NanoMuseServerLibraryRoom(chrome: chrome, onOpenChat: onOpenChat, onPhone: { onPhone = true })
        } else {
            NanoMuseLibraryRoom(chrome: chrome, sessionId: sessionId, onServer: plan.plan.rooms == nil ? nil : { onPhone = false })
        }
    }
}

private struct NanoMuseServerLibraryRoom: View {
    var chrome: NanoMuseRoomChrome
    var onOpenChat: (String) -> Void
    var onPhone: () -> Void
    @ObservedObject private var rooms = NanoMuseServerRooms.shared
    @State private var shelf = "artifact"
    @State private var query = ""
    @State private var preview: Local?
    @State private var share: NanoMuseShareTarget?
    @State private var loading: String?
    @State private var failure: String?

    /// A copy on this iPhone, for the preview.
    private struct Local: Identifiable {
        let url: URL
        let page: Bool
        var id: String { url.path }
    }

    var body: some View {
        let files = rooms.files.map { NanoMuseServerFile.shown($0, shelf: shelf, query: query) }
        VStack(spacing: 0) {
            NanoMuseRoomHeader(chrome: chrome) {
                NanoMuseRoomMenu(chrome: chrome) {
                    Button { Task { await rooms.loadFiles() } } label: { Label(AppLocalized("Refresh"), systemImage: "arrow.clockwise") }
                    Button(action: onPhone) { Label(AppLocalized("Files on this iPhone"), systemImage: "iphone") }
                }
            }
            HStack(spacing: 8) {
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary).accessibilityHidden(true)
                TextField(AppLocalized("Search files"), text: $query)
                    .autocorrectionDisabled()
                    .submitLabel(.search)
                    .onSubmit { UIAccessibility.post(notification: .announcement, argument: String(format: AppLocalized("Files found: %lld"), files?.count ?? 0)) }
                if !query.isEmpty {
                    Button { query = "" } label: { Image(systemName: "xmark.circle.fill").foregroundStyle(.secondary) }
                        .buttonStyle(.plain)
                        .accessibilityLabel(Text(AppLocalized("Clear the search")))
                }
            }
            .padding(.horizontal, 14).padding(.vertical, 9)
            .background(NanoMuseTones.fill, in: Capsule())
            .padding(.horizontal, 16).padding(.bottom, 8)
            if query.isEmpty {
                Picker(AppLocalized("Library"), selection: $shelf) {
                    Text(AppLocalized("Artifacts")).tag("artifact")
                    Text(AppLocalized("Media")).tag("media")
                    Text(AppLocalized("Spaces")).tag("space")
                    Text(AppLocalized("Favourites")).tag("starred")
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .padding(.horizontal, 16).padding(.bottom, 8)
            }
            if let files, !files.isEmpty {
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 10) {
                        if !query.isEmpty { Text(String(format: AppLocalized("Files found: %lld"), files.count)).font(.footnote).foregroundStyle(.secondary) }
                        ForEach(files) { row($0) }
                    }
                    .padding(16)
                }
                .refreshable { await rooms.loadFiles() }
            } else if files == nil, let failure = rooms.failure {
                VStack(spacing: 12) {
                    Text(failure).foregroundStyle(.secondary).multilineTextAlignment(.center)
                    Button(AppLocalized("Try again")) { Task { await rooms.loadFiles() } }.buttonStyle(.bordered)
                }
                .padding(28).frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if files == nil {
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            } else if !query.isEmpty {
                NanoMuseEmptyState(symbol: "magnifyingglass", title: AppLocalized("No files match."), message: "")
            } else if shelf == "starred" {
                NanoMuseEmptyState(symbol: "star", title: AppLocalized("No favourites yet"), message: AppLocalized("Mark a file as a favourite and it stays here, on every device."))
            } else {
                NanoMuseEmptyState(symbol: "doc.text", title: AppLocalized("Nothing created yet"), message: AppLocalized("What I make for you shows up here, on every device."))
            }
        }
        .background(ChatColors.background.ignoresSafeArea())
        .task(id: rooms.data?.stamp ?? "") { await rooms.loadFiles() }
        .modifier(NanoMuseFailureAlert(failure: $failure))
        .sheet(item: $preview) { local in
            if local.page { MinisHTMLPreviewView(fileURL: local.url, sourceSessionId: nil) }
            else { NanoMuseFilePreview(url: local.url) }
        }
        .sheet(item: $share) { NanoMuseShareSheet(items: [$0.url]) }
    }

    private func row(_ file: NanoMuseServerFile) -> some View {
        let starred = file.starred == true
        let chat = file.chat ?? ""
        let origin = chat == "main" ? AppLocalized("Main chat") : file.thread_title ?? ""
        var acts = [
            NanoMuseRowAct(title: starred ? AppLocalized("Remove from favourites") : AppLocalized("Add to favourites"), symbol: starred ? "star.slash" : "star") {
                Task { @MainActor in
                    do {
                        try await rooms.star(file)
                        UIAccessibility.post(notification: .announcement, argument: starred ? AppLocalized("No longer a favourite") : AppLocalized("Favourite"))
                    } catch { failure = NanoMuseServerRooms.words(error) }
                }
            },
            NanoMuseRowAct(title: AppLocalized("Share"), symbol: "square.and.arrow.up") { fetch(file) { share = NanoMuseShareTarget(url: $0) } },
        ]
        if !chat.isEmpty { acts.append(NanoMuseRowAct(title: AppLocalized("Open in chat"), symbol: "bubble.left") { onOpenChat(chat) }) }
        return NanoMuseRoomRow(
            symbol: file.kind == "media" ? "photo" : file.kind == "space" ? "globe" : "doc.text", title: file.name,
            facts: [loading == file.path ? AppLocalized("Loading…") : "", starred ? AppLocalized("Favourite") : "",
                    NanoMuseServerRooms.date(file.modified).map(NanoMuseDrawer.when) ?? "",
                    ByteCountFormatter.string(fromByteCount: file.size ?? 0, countStyle: .file), origin].filter { !$0.isEmpty },
            acts: acts, open: { fetch(file) { preview = Local(url: $0, page: file.kind == "space") } })
    }

    private func fetch(_ file: NanoMuseServerFile, then: @escaping (URL) -> Void) {
        guard loading == nil else { return }
        loading = file.path
        UIAccessibility.post(notification: .announcement, argument: AppLocalized("Loading…"))
        Task { @MainActor in
            do { then(try await NanoMuseCloud.serverFile(file.path)) } catch { failure = NanoMuseServerRooms.words(error) }
            loading = nil
        }
    }
}

// MARK: - Saved posts

/// "Save" among a card's VoiceOver actions, when there is a server to keep it.
struct NanoMuseSaveAction: ViewModifier {
    var label: String?
    var save: () -> Void

    func body(content: Content) -> some View {
        if let label { content.accessibilityAction(named: Text(label), save) } else { content }
    }
}

struct NanoMuseSavedPostsSheet: View {
    var onReply: (PuckReplyTo) -> Void = { _ in }
    @ObservedObject private var rooms = NanoMuseServerRooms.shared
    @Environment(\.dismiss) private var dismiss
    @State private var failure: String?
    /// Goes up when a picture may be loaded or is, so that the actions are the right ones.
    @State private var turn = 0

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 12) {
                    let posts = rooms.data?.posts.items ?? []
                    if posts.isEmpty {
                        Text(AppLocalized("Save a post and it stays here, on every device.")).foregroundStyle(.secondary)
                    }
                    ForEach(posts) { post in
                        VStack(alignment: .leading, spacing: 8) {
                            Text(post.title).font(.body.weight(.semibold))
                            NanoMuseInlineMarkdown(text: post.body).font(.subheadline)
                            PuckPostPictures(text: post.body, known: post.pictures).font(.subheadline)
                            HStack {
                                Button(AppLocalized("Reply")) { reply(post) }.buttonStyle(.bordered)
                                Button(AppLocalized("Remove")) { remove(post) }.buttonStyle(.bordered)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(14)
                        .background(NanoMuseTones.surface, in: RoundedRectangle(cornerRadius: 16, style: .continuous))
                        .accessibilityElement(children: .ignore)
                        .accessibilityLabel(Text([post.title, NanoMuseSpoken.plain(post.body)].joined(separator: ", ")))
                        .nanoMuseRotorActions((turn >= 0 ? PuckPostPictures.actions(post.body, post.pictures) : []) + PuckLinks.actions(PuckFeed.links(post.body), speaker: post.title) + [NanoMuseMessageAction(title: AppLocalized("Reply"), run: { reply(post) }), NanoMuseMessageAction(title: AppLocalized("Remove"), run: { remove(post) })])
                    }
                }
                .padding(16)
            }
            .background(NanoMuseTones.canvas.ignoresSafeArea())
            .navigationTitle(AppLocalized("Saved posts"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button { dismiss() } label: { Label(AppLocalized("Done"), systemImage: "checkmark") }
                }
            }
            .onReceive(NotificationCenter.default.publisher(for: PuckPictures.changed)) { _ in turn += 1 }
            .modifier(NanoMuseFailureAlert(failure: $failure))
        }
    }

    private func reply(_ post: NanoMuseServerRoomsData.Post) { onReply(PuckReplyTo(post: post.id, title: post.title, text: post.body)) }

    private func remove(_ post: NanoMuseServerRoomsData.Post) {
        NanoMuseServerRooms.run(["op": "post_save", "id": post.id, "on": false], said: AppLocalized("Removed from the saved posts")) { failure = $0 }
    }
}
