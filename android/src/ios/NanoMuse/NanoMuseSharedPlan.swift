//
//  NanoMuseSharedPlan.swift
//  nanoMuse
//
//  Goals and routines that belong to the account, not to one phone. The server keeps and carries
//  them out (NanoMuseServerPlan); here are the way over for what was made on this phone, and the
//  rows and editors that change them from it.
//

import SwiftUI
import UIKit

// MARK: - Cadence

/// `daily 08:00`, `weekdays 07:30`, `weekly mon 09:00`, `monthly 1 09:00`, or "" for none.
struct NanoMuseCadence: Equatable {
    enum Kind: String, CaseIterable, Identifiable {
        case none = "", daily, weekdays, weekly, monthly
        var id: String { rawValue }
    }

    static let days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

    var kind: Kind = .none
    /// 0 is Monday.
    var weekday = 0
    var monthDay = 1
    var hour = 9
    var minute = 0

    init(kind: Kind = .daily, hour: Int = 9, minute: Int = 0) {
        self.kind = kind
        self.hour = hour
        self.minute = minute
    }

    init(spec: String) {
        let parts = spec.lowercased().split(separator: " ").map(String.init)
        kind = Kind(rawValue: parts.first ?? "") ?? .none
        for part in parts.dropFirst() {
            if let at = NanoMuseDay.parseClock(part) { hour = at.hour; minute = at.minute }
            else if let day = Self.days.firstIndex(of: part) { weekday = day }
            else if let day = Int(part), (1...31).contains(day) { monthDay = day }
        }
    }

    var spec: String {
        let time = NanoMuseDay.clock(hour: hour, minute: minute)
        switch kind {
        case .none: return ""
        case .daily, .weekdays: return "\(kind.rawValue) \(time)"
        case .weekly: return "weekly \(Self.days[weekday]) \(time)"
        case .monthly: return "monthly \(monthDay) \(time)"
        }
    }

    static func dayName(_ index: Int) -> String {
        let names = Calendar.current.standaloneWeekdaySymbols // Sunday first
        return names[(index + 1) % 7]
    }

    var words: String {
        let time = NanoMuseDay.clock(hour: hour, minute: minute)
        switch kind {
        case .none: return ""
        case .daily: return String(format: AppLocalized("Daily · %@"), time)
        case .weekdays: return String(format: AppLocalized("Weekdays · %@"), time)
        case .weekly: return "\(Self.dayName(weekday)) · \(time)"
        case .monthly: return "\(AppLocalized("Every month")), \(monthDay). · \(time)"
        }
    }
}

// MARK: - From this phone to the server

@MainActor
enum NanoMusePlanHandover {
    private static var running = false

    /// Everything made here that the server should have; what it does not take stays and is tried
    /// again with the next sync.
    static func run() {
        guard NanoMuseServerPlan.shared.writable, !running else { return }
        let goals = NanoMuseGoalStore.shared.tracking
        let routines = NanoMuseScheduler.shared.visible.filter(belongsOnServer)
        guard !goals.isEmpty || !routines.isEmpty else { return }
        running = true
        Task { @MainActor in
            defer { running = false }
            for goal in goals where NanoMuseGoalStore.shared.goal(id: goal.id) != nil {
                guard await move(goal) else { return }
            }
            for routine in routines where NanoMuseScheduler.shared.routine(id: routine.id) != nil {
                do { try await move(routine) } catch { return }
            }
        }
    }

    private static func belongsOnServer(_ routine: NanoMuseRoutine) -> Bool {
        guard routine.onDevice != true, !namesPhone(routine.label + " " + routine.prompt) else { return false }
        return !(routine.repeatMode == .once && routine.lastFiredAt != nil)
    }

    /// Work that says it needs the phone stays on it.
    nonisolated static func namesPhone(_ text: String) -> Bool {
        let words = ["iphone", "ipad", "this phone", "apple health", "healthkit", "shortcut", "kurzbefehl", "auf dem handy", "手机", "快捷指令"]
        let low = text.lowercased()
        return words.contains { low.contains($0) }
    }

    /// True when the server has the goal now; its conversation stays in the chats here.
    static func move(_ goal: NanoMuseGoal, firstCheck: String = "") async -> Bool {
        guard NanoMuseServerPlan.shared.writable, let g = NanoMuseGoalStore.shared.goal(id: goal.id) else { return false }
        var body: [String: Any] = [
            "op": "goal_new", "title": g.title,
            "description": [g.why, firstCheck].filter { !$0.isEmpty }.joined(separator: "\n"),
            "category": category(g.category), "due": g.due ?? "",
            "steps": g.steps.map { ["title": $0.text, "done": $0.done] as [String: Any] },
            "paused": g.status == .paused,
        ]
        if g.hasScheduledChecks {
            var cadence = NanoMuseCadence(kind: g.checkEveryHours >= 24 * 7 ? .weekly : .daily, hour: g.checkHour, minute: g.checkMinute)
            cadence.weekday = (Calendar.current.component(.weekday, from: Date()) + 5) % 7
            body["check_in"] = cadence.spec
        }
        if let note = g.lastNote, !note.isEmpty { body["note"] = note }
        guard (try? await NanoMuseServerPlan.shared.change(body)) != nil else { return false }
        NanoMuseGoalFlow.delete(g)
        return true
    }

    static func move(_ routine: NanoMuseRoutine) async throws {
        let label = routine.label.trimmingCharacters(in: .whitespacesAndNewlines)
        let prompt = routine.prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        var body: [String: Any] = [
            "op": "routine_new", "kind": "task", "paused": !routine.enabled,
            "title": String(label.prefix(80)), "text": prompt.isEmpty ? label : prompt,
        ]
        let time = NanoMuseDay.clock(hour: routine.hour, minute: routine.minute)
        switch routine.repeatMode {
        case .daily: body["repeat"] = "daily \(time)"
        case .weekdays: body["repeat"] = "weekdays \(time)"
        case .once: body["at"] = ISO8601DateFormatter().string(from: nextTime(hour: routine.hour, minute: routine.minute))
        }
        try await NanoMuseServerPlan.shared.change(body)
        NanoMuseScheduler.shared.delete(routine.id)
    }

    private static func nextTime(hour: Int, minute: Int) -> Date {
        Calendar.current.nextDate(after: Date(), matching: DateComponents(hour: hour, minute: minute), matchingPolicy: .nextTime) ?? Date().addingTimeInterval(3600)
    }

    private static func category(_ category: NanoMuseGoalCategory) -> String {
        switch category {
        case .interests: return "creative"
        case .productivity: return "other"
        default: return category.rawValue
        }
    }
}

// MARK: - Goals room: the server's goals and routines

/// One VoiceOver stop per entry: a double tap edits it, the actions do the rest.
struct NanoMuseServerPlanSection: View {
    enum Part { case all, goals, routines }
    /// Only the goals with what matters to the person, or only what repeats.
    var part = Part.all
    var onNewGoal: (() -> Void)?
    var onNewRoutine: () -> Void = {}
    @ObservedObject private var store = NanoMuseServerPlan.shared
    @ObservedObject private var rooms = NanoMuseServerRooms.shared
    @State private var editingEvent: NanoMuseServerRoomsData.Trigger?
    @State private var editingGoal: NanoMuseServerPlan.Goal?
    @State private var editingRoutine: NanoMuseServerPlan.Routine?
    @State private var deleting: Removal?
    @State private var failure: String?
    @State private var naming = false
    @State private var topic = ""

    private struct Removal {
        let op: String
        let id: String
        let title: String
    }

    private struct Act {
        let title: String
        let symbol: String
        var destructive = false
        let run: () -> Void
    }

    private var goals: [NanoMuseServerPlan.Goal] { part == .routines ? [] : store.plan.goals }
    /// What comes once is under Now, in *Planned or waiting*.
    private var routines: [NanoMuseServerPlan.Routine] {
        part == .goals ? [] : part == .all ? store.plan.routines : store.plan.routines.filter { !($0.repeat ?? "").isEmpty }
    }

    /// Running ones first, those at a time before those on an event; the paused ones last.
    private enum Entry: Identifiable {
        case timed(NanoMuseServerPlan.Routine)
        case event(NanoMuseServerRoomsData.Trigger)

        var id: String {
            switch self {
            case .timed(let routine): return routine.id
            case .event(let event): return event.id
            }
        }

        var paused: Bool {
            switch self {
            case .timed(let routine): return routine.paused
            case .event(let event): return event.paused
            }
        }
    }

    private var entries: [Entry] {
        let events = part == .goals ? [] : rooms.data?.triggers.items.items ?? []
        let all = routines.map(Entry.timed) + events.map(Entry.event)
        return all.filter { !$0.paused } + all.filter(\.paused)
    }

    private func routineRow(_ entry: Entry) -> some View {
        switch entry {
        case .timed(let routine):
            return row(symbol: "clock", kind: AppLocalized("Routine"), title: routine.name, detail: routine.detail, open: { editingRoutine = routine }, acts: acts(routine))
        case .event(let event):
            return row(symbol: "bolt", kind: AppLocalized("Routine"), title: event.name, detail: event.detail, open: { editingEvent = event }, acts: acts(event))
        }
    }

    var body: some View {
        if store.writable || !store.plan.goals.isEmpty || !store.plan.routines.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                Text(part == .routines ? AppLocalized("Routines") : AppLocalized("On the server")).font(.headline).accessibilityAddTraits(.isHeader)
                Text(part == .routines ? AppLocalized("I do these by myself: at a time, or when something happens. What comes only once is under Now.")
                     : goals.isEmpty && entries.isEmpty
                     ? AppLocalized("Nothing here yet. A goal is something I work on over days, a routine something I do at a set time.")
                     : AppLocalized("The server works on these by itself, day and night. You can change them here or on any other device."))
                    .font(.subheadline).foregroundStyle(.secondary)
                if part == .routines, store.writable {
                    Button(AppLocalized("New routine"), action: onNewRoutine)
                        .buttonStyle(.bordered)
                        .tint(NanoMuseTones.action)
                }
                if part == .routines, entries.isEmpty {
                    Text(AppLocalized("Nothing yet. For example: every weekday morning, summarize the unread mail; or when the landlord writes, draft a reply."))
                        .font(.subheadline).foregroundStyle(.secondary)
                }
                VStack(alignment: .leading, spacing: 0) {
                    ForEach(goals) { goal in
                        row(symbol: "target", kind: AppLocalized("Goal"), title: goal.title, detail: goal.detail, open: { editingGoal = goal }, acts: acts(goal))
                    }
                    ForEach(entries) { routineRow($0) }
                }
                if store.writable, part != .routines {
                    HStack(spacing: 12) {
                        if let onNewGoal { Button(AppLocalized("New goal"), action: onNewGoal) }
                        if part != .goals { Button(AppLocalized("New routine"), action: onNewRoutine) }
                    }
                    .buttonStyle(.bordered)
                    .tint(NanoMuseTones.action)
                }
                if part != .routines, let interests = store.plan.interests { interestList(interests) }
            }
            .sheet(item: $editingGoal) { NanoMuseServerGoalEditor(goal: $0) }
            .sheet(item: $editingRoutine) { NanoMuseServerRoutineEditor(routine: $0) }
            .sheet(item: $editingEvent) { NanoMuseServerEventEditor(event: $0) }
            .onAppear { if part != .goals { rooms.refresh() } }
            .alert(deleting?.title ?? "", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } })) {
                Button(AppLocalized("Delete"), role: .destructive) {
                    if let gone = deleting { change(["op": gone.op, "id": gone.id], said: AppLocalized("Deleted")) }
                    deleting = nil
                }
                Button(AppLocalized("Cancel"), role: .cancel) { deleting = nil }
            } message: { Text(AppLocalized("It goes from every device.")) }
            .alert(AppLocalized("Not saved"), isPresented: Binding(get: { failure != nil }, set: { if !$0 { failure = nil } })) {
                Button(AppLocalized("OK"), role: .cancel) {}
            } message: { Text(failure ?? "") }
        }
    }

    @ViewBuilder
    private func interestList(_ interests: [NanoMuseServerPlan.Interest]) -> some View {
        Text(AppLocalized("What matters to you")).font(.headline).accessibilityAddTraits(.isHeader).padding(.top, 16)
        Text(AppLocalized("Learned from what you ask, like and dislike. What ranks high is brought up more often. Set a level yourself and it stays."))
            .font(.subheadline).foregroundStyle(.secondary)
        VStack(alignment: .leading, spacing: 0) {
            ForEach(interests) { interest in
                row(symbol: "heart", kind: AppLocalized("Interest"), title: interest.topic, detail: interest.detail, open: nil, acts: acts(interest))
            }
        }
        if store.writable {
            Button(AppLocalized("New interest")) { topic = ""; naming = true }
                .buttonStyle(.bordered)
                .tint(NanoMuseTones.action)
                .alert(AppLocalized("New interest"), isPresented: $naming) {
                    TextField(AppLocalized("Topic"), text: $topic)
                    Button(AppLocalized("Add")) {
                        let named = topic.trimmingCharacters(in: .whitespacesAndNewlines)
                        if !named.isEmpty { change(["op": "interest_new", "topic": named], said: AppLocalized("Saved for all devices")) }
                    }
                    Button(AppLocalized("Cancel"), role: .cancel) {}
                }
        }
    }

    private func acts(_ interest: NanoMuseServerPlan.Interest) -> [Act] {
        var all = NanoMuseServerPlan.Interest.levels.map { level in
            Act(title: NanoMuseServerPlan.Interest.words(level), symbol: interest.chosen == true && interest.level == level ? "checkmark" : "circle") {
                change(["op": "interest_level", "id": interest.id, "level": level], said: NanoMuseServerPlan.Interest.words(level))
            }
        }
        if interest.chosen == true {
            all.append(Act(title: AppLocalized("Automatic"), symbol: "wand.and.stars") { change(["op": "interest_level", "id": interest.id, "level": 0], said: AppLocalized("Automatic")) })
        }
        all.append(Act(title: AppLocalized("Delete"), symbol: "trash", destructive: true) { deleting = Removal(op: "interest_delete", id: interest.id, title: interest.topic) })
        return all
    }

    private func change(_ body: [String: Any], said: String) {
        Task { @MainActor in
            do {
                try await store.change(body)
                UIAccessibility.post(notification: .announcement, argument: said)
            } catch { failure = error.localizedDescription }
        }
    }

    private func acts(_ goal: NanoMuseServerPlan.Goal) -> [Act] {
        var all = [Act(title: AppLocalized("Edit"), symbol: "pencil") { editingGoal = goal }]
        if !(goal.waiting_for ?? "").isEmpty {
            all.append(Act(title: AppLocalized("It arrived"), symbol: "tray.and.arrow.down") { change(["op": "goal_change", "id": goal.id, "waiting_for": ""], said: AppLocalized("Goes on")) })
        }
        if !goal.paused {
            all.append(Act(title: AppLocalized("Work on it now"), symbol: "play") { change(["op": "goal_run", "id": goal.id], said: AppLocalized("The server is on it")) })
        }
        all.append(Act(title: goal.paused ? AppLocalized("Resume") : AppLocalized("Pause"), symbol: goal.paused ? "play.circle" : "pause") {
            change(["op": "goal_change", "id": goal.id, "status": goal.paused ? "active" : "paused"], said: goal.paused ? AppLocalized("Goes on") : AppLocalized("Paused"))
        })
        all.append(Act(title: AppLocalized("Mark as done"), symbol: "checkmark") { change(["op": "goal_change", "id": goal.id, "status": "done"], said: AppLocalized("Done")) })
        all.append(Act(title: AppLocalized("Delete"), symbol: "trash", destructive: true) { deleting = Removal(op: "goal_delete", id: goal.id, title: goal.title) })
        return all
    }

    private func acts(_ routine: NanoMuseServerPlan.Routine) -> [Act] {
        acts(op: "routine", id: routine.id, name: routine.name, paused: routine.paused) { editingRoutine = routine }
    }

    private func acts(_ event: NanoMuseServerRoomsData.Trigger) -> [Act] {
        acts(op: "trigger", id: event.id, name: event.name, paused: event.paused) { editingEvent = event }
    }

    /// The same for every routine, whatever sets it going.
    private func acts(op: String, id: String, name: String, paused: Bool, edit: @escaping () -> Void) -> [Act] {
        var all = [Act(title: AppLocalized("Edit"), symbol: "pencil", run: edit)]
        if !paused {
            all.append(Act(title: AppLocalized("Run now"), symbol: "play") { change(["op": op + "_run", "id": id], said: AppLocalized("The server is on it")) })
        }
        all.append(Act(title: paused ? AppLocalized("Resume") : AppLocalized("Pause"), symbol: paused ? "play.circle" : "pause") {
            change(["op": op + "_change", "id": id, "paused": !paused], said: paused ? AppLocalized("Goes on") : AppLocalized("Paused"))
        })
        all.append(Act(title: AppLocalized("Delete"), symbol: "trash", destructive: true) { deleting = Removal(op: op + "_delete", id: id, title: String(name.prefix(80))) })
        return all
    }

    @ViewBuilder
    private func row(symbol: String, kind: String, title: String, detail: String, open: (() -> Void)?, acts: [Act]) -> some View {
        let writable = store.writable
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: symbol).font(.system(size: 20)).foregroundStyle(NanoMuseTones.action).frame(width: 24)
            VStack(alignment: .leading, spacing: 3) {
                Text(title).font(.body.weight(.semibold)).lineLimit(3)
                if !detail.isEmpty { Text(detail).font(.footnote).foregroundStyle(.secondary) }
            }
            Spacer(minLength: 0)
            if writable {
                Menu {
                    ForEach(Array(acts.enumerated()), id: \.offset) { _, act in
                        Button(role: act.destructive ? .destructive : nil, action: act.run) { Label(act.title, systemImage: act.symbol) }
                    }
                } label: {
                    Image(systemName: "ellipsis").font(.body).foregroundStyle(.secondary).frame(width: 28, height: 28).contentShape(Rectangle())
                }
            }
        }
        .padding(.vertical, 10)
        .contentShape(Rectangle())
        .onTapGesture { if writable { open?() } }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text("\(kind): \(title)"))
        .accessibilityValue(Text(detail))
        .accessibilityAddTraits(writable && open != nil ? .isButton : [])
        .accessibilityAction { if writable { open?() } }
        .nanoMuseRotorActions(writable ? acts.map { NanoMuseMessageAction(title: $0.title, run: $0.run) } : [])
    }
}

// MARK: - Editors

private struct NanoMuseCadenceFields: View {
    let title: String
    let none: String
    @Binding var cadence: NanoMuseCadence

    private var time: Binding<Date> {
        Binding(
            get: { Calendar.current.date(from: DateComponents(hour: cadence.hour, minute: cadence.minute)) ?? Date() },
            set: {
                let c = Calendar.current.dateComponents([.hour, .minute], from: $0)
                cadence.hour = c.hour ?? 9
                cadence.minute = c.minute ?? 0
            }
        )
    }

    var body: some View {
        Picker(title, selection: $cadence.kind) {
            Text(AppLocalized("Every day")).tag(NanoMuseCadence.Kind.daily)
            Text(AppLocalized("Weekdays")).tag(NanoMuseCadence.Kind.weekdays)
            Text(AppLocalized("Every week")).tag(NanoMuseCadence.Kind.weekly)
            Text(AppLocalized("Every month")).tag(NanoMuseCadence.Kind.monthly)
            Text(none).tag(NanoMuseCadence.Kind.none)
        }
        if cadence.kind == .weekly {
            Picker(AppLocalized("Day"), selection: $cadence.weekday) {
                ForEach(0..<7, id: \.self) { Text(NanoMuseCadence.dayName($0)).tag($0) }
            }
        }
        if cadence.kind == .monthly {
            Picker(AppLocalized("Day"), selection: $cadence.monthDay) {
                ForEach(1...31, id: \.self) { Text("\($0)").tag($0) }
            }
        }
        if cadence.kind != .none {
            DatePicker(AppLocalized("Time"), selection: time, displayedComponents: .hourAndMinute)
        }
    }
}

/// Title, buttons, the error: what both editors share.
private struct NanoMusePlanForm<Fields: View>: View {
    let title: String
    let ready: Bool
    let body_: () -> [String: Any]
    @ViewBuilder let fields: () -> Fields
    @Environment(\.dismiss) private var dismiss
    @State private var saving = false
    @State private var failure: String?

    var body: some View {
        NavigationStack {
            Form { fields() }
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) { Button(AppLocalized("Cancel")) { dismiss() } }
                    ToolbarItem(placement: .confirmationAction) {
                        Button(AppLocalized("Save")) { save() }.disabled(saving || !ready)
                    }
                }
                .alert(AppLocalized("Not saved"), isPresented: Binding(get: { failure != nil }, set: { if !$0 { failure = nil } })) {
                    Button(AppLocalized("OK"), role: .cancel) {}
                } message: { Text(failure ?? "") }
        }
    }

    private func save() {
        saving = true
        Task { @MainActor in
            do {
                try await NanoMuseServerPlan.shared.change(body_())
                UIAccessibility.post(notification: .announcement, argument: AppLocalized("Saved for all devices"))
                dismiss()
            } catch { failure = error.localizedDescription }
            saving = false
        }
    }
}

struct NanoMuseServerGoalEditor: View {
    let goal: NanoMuseServerPlan.Goal
    @State private var title: String
    @State private var about: String
    @State private var hasDue: Bool
    @State private var due: Date
    @State private var cadence: NanoMuseCadence
    @State private var done: Set<Int>
    @State private var doneWhen: String
    @State private var waitingFor: String
    @State private var recheck: Date
    @State private var newStep = ""
    @State private var stepFailure: String?

    init(goal: NanoMuseServerPlan.Goal) {
        self.goal = goal
        _title = State(initialValue: goal.title)
        _about = State(initialValue: goal.about ?? "")
        let date = NanoMuseGoalDeadline.date(goal.due)
        _hasDue = State(initialValue: date != nil)
        _due = State(initialValue: date ?? Date())
        _cadence = State(initialValue: NanoMuseCadence(spec: goal.check_in ?? ""))
        _doneWhen = State(initialValue: goal.done_when ?? "")
        _waitingFor = State(initialValue: goal.waiting_for ?? "")
        _recheck = State(initialValue: NanoMuseGoalDeadline.date(goal.recheck) ?? Date().addingTimeInterval(3 * 86400))
        _done = State(initialValue: Set((goal.steps ?? []).filter(\.done).map(\.index)))
    }

    var body: some View {
        NanoMusePlanForm(title: AppLocalized("Edit goal"), ready: !title.trimmingCharacters(in: .whitespaces).isEmpty, body_: change) {
            Section {
                TextField(AppLocalized("Title"), text: $title)
                TextField(AppLocalized("Description"), text: $about, axis: .vertical).lineLimit(2...8)
            }
            Section {
                Toggle(AppLocalized("Due date"), isOn: $hasDue).tint(NanoMuseTones.action)
                if hasDue { DatePicker(AppLocalized("Date"), selection: $due, displayedComponents: .date) }
                NanoMuseCadenceFields(title: AppLocalized("Tells you how it is going"), none: AppLocalized("Never"), cadence: $cadence)
            }
            Section {
                TextField(AppLocalized("Done when"), text: $doneWhen, axis: .vertical)
                TextField(AppLocalized("Waiting for"), text: $waitingFor, axis: .vertical)
                if !waitingFor.trimmingCharacters(in: .whitespaces).isEmpty {
                    DatePicker(AppLocalized("Look again on"), selection: $recheck, displayedComponents: .date)
                }
            } footer: { Text(AppLocalized("While it waits for someone, the server leaves the goal alone until that day.")) }
            Section(AppLocalized("Steps")) {
                ForEach(goal.steps ?? []) { step in
                    Toggle(step.title, isOn: Binding(get: { done.contains(step.index) }, set: { tick(step, $0) })).tint(NanoMuseTones.action)
                }
                TextField(AppLocalized("Another step"), text: $newStep)
                if let stepFailure { Text(stepFailure).font(.footnote).foregroundStyle(.red) }
            }
        }
    }

    private func tick(_ step: NanoMuseServerPlan.Step, _ on: Bool) {
        if on { done.insert(step.index) } else { done.remove(step.index) }
        Task { @MainActor in
            do {
                try await NanoMuseServerPlan.shared.change(["op": "goal_change", "id": goal.id, "step_index": step.index, "step_status": on ? "done" : "pending"])
                stepFailure = nil
            } catch {
                if on { done.remove(step.index) } else { done.insert(step.index) }
                stepFailure = error.localizedDescription
            }
        }
    }

    private func change() -> [String: Any] {
        var body: [String: Any] = ["op": "goal_change", "id": goal.id]
        if title != goal.title { body["title"] = title }
        if about != goal.about ?? "" { body["description"] = about }
        let until = hasDue ? NanoMuseGoalDeadline.key(due) : ""
        if until != goal.due ?? "" { body["due"] = until }
        if cadence.spec != goal.check_in ?? "" { body["check_in"] = cadence.spec }
        if doneWhen != goal.done_when ?? "" { body["done_when"] = doneWhen }
        let waits = waitingFor.trimmingCharacters(in: .whitespacesAndNewlines)
        if waits != goal.waiting_for ?? "" { body["waiting_for"] = waits }
        let again = waits.isEmpty ? "" : NanoMuseGoalDeadline.key(recheck)
        if !again.isEmpty, again != goal.recheck ?? "" { body["recheck"] = again }
        let step = newStep.trimmingCharacters(in: .whitespacesAndNewlines)
        if !step.isEmpty { body["step_new"] = step }
        return body
    }
}

struct NanoMuseServerRoutineEditor: View {
    let routine: NanoMuseServerPlan.Routine
    @State private var name: String
    @State private var text: String
    @State private var cadence: NanoMuseCadence
    @State private var at: Date

    init(routine: NanoMuseServerPlan.Routine) {
        self.routine = routine
        _name = State(initialValue: String(routine.name.prefix(80)))
        _text = State(initialValue: routine.text)
        _cadence = State(initialValue: NanoMuseCadence(spec: routine.repeat ?? ""))
        _at = State(initialValue: routine.nextDate ?? Date().addingTimeInterval(3600))
    }

    var body: some View {
        NanoMusePlanForm(title: AppLocalized("Edit routine"), ready: !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, body_: change) {
            Section(AppLocalized("Name")) {
                TextField(AppLocalized("Name"), text: $name)
            }
            Section(AppLocalized("What to do")) {
                TextEditor(text: $text).frame(minHeight: 120).accessibilityLabel(Text(AppLocalized("What to do")))
            }
            Section {
                NanoMuseCadenceFields(title: AppLocalized("Repeat"), none: AppLocalized("Once"), cadence: $cadence)
                if cadence.kind == .none { DatePicker(AppLocalized("Date"), selection: $at) }
            }
        }
    }

    private func change() -> [String: Any] {
        var body: [String: Any] = ["op": "routine_change", "id": routine.id, "text": text, "title": name]
        let spec = cadence.spec
        if spec != routine.repeat ?? "" || (spec.isEmpty && at != routine.nextDate) {
            body["repeat"] = spec
            if spec.isEmpty { body["at"] = ISO8601DateFormatter().string(from: at) }
        }
        return body
    }
}

/// A routine that runs when something happens, opened for a change.
struct NanoMuseServerEventEditor: View {
    let event: NanoMuseServerRoomsData.Trigger
    @State private var name: String
    @State private var text: String
    @State private var choice: NanoMuseEventChoice

    init(event: NanoMuseServerRoomsData.Trigger) {
        self.event = event
        _name = State(initialValue: String(event.name.prefix(80)))
        _text = State(initialValue: event.text ?? "")
        _choice = State(initialValue: NanoMuseEventChoice(kind: event.kind, match: event.match ?? "", lead: event.lead_minutes ?? 30))
    }

    var body: some View {
        NanoMusePlanForm(title: AppLocalized("Edit routine"), ready: !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, body_: change) {
            Section(AppLocalized("Name")) {
                TextField(AppLocalized("Name"), text: $name)
            }
            Section(AppLocalized("What to do")) {
                TextEditor(text: $text).frame(minHeight: 120).accessibilityLabel(Text(AppLocalized("What to do")))
            }
            Section(AppLocalized("When it runs")) { Text(event.when) }
            NanoMuseEventFields(choice: $choice, available: nil)
        }
    }

    private func change() -> [String: Any] {
        var body: [String: Any] = ["op": "trigger_change", "id": event.id, "text": text, "match": choice.match.trimmingCharacters(in: .whitespacesAndNewlines)]
        // A name left as it was goes on following the text, or the language.
        if name != String(event.name.prefix(80)) { body["title"] = name }
        if event.kind == "event" { body["lead_minutes"] = choice.lead }
        return body
    }
}
