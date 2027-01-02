//
//  PuckSources.swift
//  Puck
//
//  What Puck may read, and when (docs/hub.md, `source.`): for each source, or for its group, off,
//  only on request or automatic. The server keeps the choices and holds to them, also for what it
//  asks of this iPhone; here they are shown and changed. The web app's page is
//  `web/src/components/SourcesCard.tsx`.
//

import SwiftUI
import UIKit

enum PuckReach: String, CaseIterable {
    case automatic
    case onRequest = "on_request"
    case off

    var words: String {
        switch self {
        case .automatic: return AppLocalized("Automatically")
        case .onRequest: return AppLocalized("Only on request")
        case .off: return AppLocalized("Off")
        }
    }
}

struct PuckSource: Identifiable, Equatable {
    /// "mail", "phone.photos", "mcp:<server>", …
    let id: String
    /// Of a connected service; the others have words of the app's.
    let name: String
    let reach: PuckReach
    /// Its own answer; nil while it goes by its group.
    let own: PuckReach?
    /// The routines that wait for it and rest; "" for a watch nobody named.
    let resting: [String]
    /// Of a messenger: whether the service says which of its tools read messages.
    let reads: Bool
    /// Its tools with a rule of their own in config.toml.
    let exceptions: [String]
    /// How much the server has of what this iPhone told by itself.
    let kept: Int

    init?(_ json: [String: Any]) {
        guard let id = json["id"] as? String, let reach = (json["reach"] as? String).flatMap(PuckReach.init(rawValue:)) else { return nil }
        self.id = id
        self.reach = reach
        name = json["name"] as? String ?? ""
        own = (json["own"] as? String).flatMap(PuckReach.init(rawValue:))
        resting = json["resting"] as? [String] ?? []
        reads = json["reads"] as? Bool ?? true
        exceptions = json["exceptions"] as? [String] ?? []
        kept = json["kept"] as? Int ?? 0
    }

    var title: String { Self.title(id, name: name) }

    static func title(_ id: String, name: String = "") -> String {
        switch id {
        case "mail": return AppLocalized("Mailboxes")
        case "calendar": return AppLocalized("Calendars")
        case "contacts": return AppLocalized("Contacts")
        case "phone.photos": return AppLocalized("Photos")
        case "phone.location": return AppLocalized("Location")
        case "phone.health": return AppLocalized("Health")
        case "phone.homekit": return "HomeKit"
        case "phone.calendar": return AppLocalized("Calendar and reminders")
        case "phone.clipboard": return AppLocalized("Clipboard")
        case "phone.movement": return AppLocalized("Movement")
        case "phone.shortcuts": return AppLocalized("Shortcuts")
        default: return name.isEmpty ? id : name
        }
    }

    private static func list(_ titles: [String]) -> String {
        titles.map { $0.isEmpty ? AppLocalized("Mail and calendar watch") : $0 }.joined(separator: ", ")
    }

    static func restWords(_ titles: [String]) -> String {
        String(format: AppLocalized("These routines rest because of it: %@."), list(titles))
    }

    /// What is to be said about it besides its level.
    var notes: String {
        var all: [String] = []
        if !resting.isEmpty { all.append(Self.restWords(resting)) }
        if !exceptions.isEmpty { all.append(String(format: AppLocalized("A rule of its own in config.toml: %@."), exceptions.joined(separator: ", "))) }
        if !reads { all.append(AppLocalized("This service does not say which of its tools read messages. They count under Other services.")) }
        return all.joined(separator: " ")
    }
}

struct PuckSourceGroup: Identifiable, Equatable {
    let id: String
    let reach: PuckReach
    let sources: [PuckSource]

    init?(_ json: [String: Any]) {
        guard let id = json["id"] as? String, let reach = (json["reach"] as? String).flatMap(PuckReach.init(rawValue:)) else { return nil }
        self.id = id
        self.reach = reach
        sources = (json["sources"] as? [[String: Any]] ?? []).compactMap(PuckSource.init)
    }

    var title: String {
        switch id {
        case "mail": return AppLocalized("Mail")
        case "calendar": return AppLocalized("Calendar and contacts")
        case "messages": return AppLocalized("Private messages")
        case "phone": return "iPhone"
        case "home": return AppLocalized("At home")
        case "other": return AppLocalized("Other services")
        default: return id
        }
    }
}

struct PuckSourceList: Equatable {
    let groups: [PuckSourceGroup]
    /// The sources an older switch was taken over for, until the person has read it.
    let taken: [PuckSource]
    /// For how long what the iPhone told stays.
    let keep: Keep?

    struct Keep: Equatable {
        let days: Int
        /// How much each choice deletes at once.
        let wouldGo: [String: Int]

        func question(_ days: Int) -> String? {
            let gone = wouldGo[String(days)] ?? 0
            guard gone > 0 else { return nil }
            return gone == 1 ? AppLocalized("1 entry is older and is deleted at once.") : String(format: AppLocalized("%lld entries are older and are deleted at once."), gone)
        }
    }

    init(_ json: [String: Any]) {
        groups = (json["groups"] as? [[String: Any]] ?? []).compactMap(PuckSourceGroup.init)
        let ids = json["taken"] as? [String] ?? []
        taken = groups.flatMap(\.sources).filter { ids.contains($0.id) }
        keep = (json["keep"] as? [String: Any]).flatMap { keep in
            (keep["days"] as? Int).map { Keep(days: $0, wouldGo: keep["would_go"] as? [String: Int] ?? [:]) }
        }
    }

    func reach(_ id: String) -> PuckReach? {
        groups.flatMap(\.sources).first { $0.id == id }?.reach
    }
}

// MARK: - Asking the server

@MainActor
final class PuckSources: ObservableObject {
    @Published private(set) var list: PuckSourceList?
    @Published private(set) var failure: String?
    /// What was picked and is not answered yet, by what `choose` takes; the pickers stay usable
    /// meanwhile, so that VoiceOver keeps its place.
    @Published private(set) var picked: [String: PuckReach?] = [:]

    private typealias Work = () async throws -> PuckSourceList
    private var waiting: [(id: String, work: Work)] = []
    private var sending = false
    private let ask: (String, [String: Any]) async throws -> PuckSourceList

    init(ask: @escaping (String, [String: Any]) async throws -> PuckSourceList = { try await PuckSources.ask($0, $1) }) {
        self.ask = ask
    }

    private static func ask(_ action: String, _ args: [String: Any] = [:], timeout: TimeInterval = 30) async throws -> PuckSourceList {
        guard let server = NanoMuseServerChat.shared.server else { throw HubError(code: "disconnected", message: "") }
        guard server.actions.contains("source.list") else { throw HubError(code: "old_server", message: "") }
        let owner = NanoMuseAccountData.shared.current
        let list = PuckSourceList(try await NanoMuseHub.shared.call(to: server.id, action: action, args: args, timeout: timeout))
        if owner == NanoMuseAccountData.shared.current { note(list, owner: owner) }
        return list
    }

    func load() async {
        // right after the app opens the connection may still be on its way
        for _ in 0..<20 where NanoMuseServerChat.shared.server == nil && !Task.isCancelled {
            try? await Task.sleep(nanoseconds: 300_000_000)
        }
        await take("list") { try await self.ask("source.list", [:]) }
    }

    /// `id` of a source, or `group:` and the id of a group; nil puts a source back to its group.
    func choose(_ id: String, _ reach: PuckReach?) async {
        picked[id] = .some(reach)
        await take(id) { try await self.ask("source.set", ["id": id, "reach": reach?.rawValue ?? "group"]) }
    }

    func keep(_ days: Int) async {
        await take("keep") { try await self.ask("source.keep", ["days": days]) }
    }

    func forget(_ id: String) async {
        await take("forget:" + id) { try await self.ask("source.forget", ["id": id]) }
        if failure == nil { UIAccessibility.post(notification: .announcement, argument: AppLocalized("Deleted")) }
    }

    func seen() async {
        await take("seen") { try await self.ask("source.seen", [:]) }
    }

    /// One request at a time, in the order of the picks; of several for one picker the last counts.
    private func take(_ id: String, _ work: @escaping Work) async {
        waiting.removeAll { $0.id == id }
        waiting.append((id, work))
        guard !sending else { return }
        sending = true
        defer { sending = false }
        while !waiting.isEmpty {
            let next = waiting.removeFirst()
            do {
                list = try await next.work()
                failure = nil
            } catch {
                // the page was left: nothing to say
                if !Task.isCancelled {
                    failure = NanoMuseServerServices.words(error)
                    UIAccessibility.post(notification: .announcement, argument: failure)
                }
                // it may have been saved all the same
                if next.id != "list", let saved = try? await ask("source.list", [:]) { list = saved }
            }
            if !waiting.contains(where: { $0.id == next.id }) { picked[next.id] = nil }
        }
    }

    // MARK: What the phone reads by itself

    /// The one thing this app looks at with nobody asking is the calendar, for the message about an
    /// overlap (NanoMuseCalendarWatch). It goes by the same choice. Without an answer the last one
    /// counts; a server that does not know these choices has none.
    static func calendarIsAutomatic() async -> Bool {
        do {
            return try await ask("source.list", timeout: 10).reach(calendar) ?? .automatic == .automatic
        } catch {
            if (error as? HubError)?.code == "old_server" { return true }
            return calendarWasAutomatic
        }
    }

    nonisolated private static let calendar = "phone.calendar"
    nonisolated private static let key = "puck.sources.calendarShut"

    /// The account it was last said for, where it was not automatic.
    static var calendarWasAutomatic: Bool {
        UserDefaults.standard.string(forKey: key) != NanoMuseAccountData.dirName(NanoMuseAccountData.shared.current)
    }

    private static func note(_ list: PuckSourceList, owner: String) {
        let phone = list.groups.flatMap(\.sources).filter { $0.id.hasPrefix("phone.") }
        PuckPhoneEvents.shared.levels(Dictionary(phone.map { ($0.id, $0.reach.rawValue) }) { $1 })
        guard let reach = list.reach(calendar) else { return }
        if reach == .automatic { UserDefaults.standard.removeObject(forKey: key) }
        else { UserDefaults.standard.set(NanoMuseAccountData.dirName(owner), forKey: key) }
    }
}

// MARK: - UI

/// Without notifications the relay does not know this iPhone, so nothing wakes it for a question.
private struct PuckAskOffRow: View {
    @ObservedObject private var push = PuckPush.shared

    var body: some View {
        if push.state == .off {
            Text(AppLocalized("Puck cannot ask this iPhone anything while it is closed: notifications from Puck are off.")).font(.footnote).foregroundStyle(.secondary)
            NavigationLink(AppLocalized("Background & notifications")) { NanoMuseBackgroundView() }
        }
    }
}

struct PuckSourcesView: View {
    @StateObject private var sources = PuckSources()
    /// What is asked about before it deletes something.
    @State private var asked: Ask?

    private enum Ask: Equatable {
        case keep(Int, String)
        case forget(PuckSource)

        var words: String {
            switch self {
            case .keep(_, let question): return question
            case .forget(let source): return String(format: AppLocalized("Delete what the iPhone told here (%@)?"), source.title)
            }
        }
    }

    var body: some View {
        Form {
            Section {
                if let failure = sources.failure {
                    Text(failure)
                    Button(AppLocalized("Try again")) { Task { await sources.load() } }
                } else if sources.list == nil {
                    ProgressView(AppLocalized("Loading…"))
                } else if sources.list?.groups.isEmpty == true {
                    Text(AppLocalized("Nothing is connected yet."))
                }
            } footer: {
                Text(AppLocalized("Automatically: also for routines, the Feed and its own thinking. Only on request: when you ask in the chat or on a call, and what it reads stays in that conversation. Off: not at all. This is about reading; sending, buying and deleting are asked about as before."))
            }
            if let taken = sources.list?.taken, !taken.isEmpty { takenOver(taken) }
            ForEach(sources.list?.groups ?? []) { group($0) }
        }
        .navigationTitle(AppLocalized("Sources"))
        .navigationBarTitleDisplayMode(.inline)
        .task { await sources.load() }
        .refreshable { await sources.load() }
        .alert(AppLocalized("Delete what was told?"), isPresented: Binding(get: { asked != nil }, set: { if !$0 { asked = nil } }), presenting: asked) { ask in
            Button(AppLocalized("Delete"), role: .destructive) {
                Task {
                    switch ask {
                    case .keep(let days, _): await sources.keep(days)
                    case .forget(let source): await sources.forget(source.id)
                    }
                }
            }
            Button(AppLocalized("Cancel"), role: .cancel) {}
        } message: { Text($0.words) }
    }

    private func takenOver(_ taken: [PuckSource]) -> some View {
        let resting = taken.flatMap(\.resting)
        let said = String(format: AppLocalized("You had switched off the background check for this, so it is now read only on request: %@."),
                          taken.map(\.title).joined(separator: ", "))
        return Section {
            Text(resting.isEmpty ? said : said + " " + PuckSource.restWords(resting))
            Button(AppLocalized("Understood")) { Task { await sources.seen() } }
        }
    }

    private func group(_ group: PuckSourceGroup) -> some View {
        let all = "group:" + group.id
        let level = (sources.picked[all] ?? group.reach) ?? group.reach
        return Section {
            Picker(AppLocalized("Whole group"), selection: Binding(get: { level }, set: { reach in choose(all, reach) })) {
                ForEach(PuckReach.allCases, id: \.self) { Text($0.words).tag($0) }
            }
            .accessibilityLabel(String(format: AppLocalized("%@, whole group"), group.title))
            ForEach(group.sources) { source in
                VStack(alignment: .leading, spacing: 2) {
                    Picker(source.title, selection: Binding(get: { sources.picked[source.id] ?? source.own }, set: { reach in choose(source.id, reach) })) {
                        Text(String(format: AppLocalized("Like the group (%@)"), level.words)).tag(PuckReach?.none)
                        ForEach(PuckReach.allCases, id: \.self) { Text($0.words).tag(PuckReach?.some($0)) }
                    }
                    if !source.notes.isEmpty {
                        Text(source.notes).font(.footnote).foregroundStyle(.secondary)
                    }
                }
            }
            if group.id == "phone" {
                PuckPlacesRows { sources.list?.reach($0) }
                PuckHealthRows { sources.list?.reach($0) }
                PuckAskOffRow()
                PuckPhoneEventsRows()
                if let keep = sources.list?.keep { told(group, keep) }
                NavigationLink(AppLocalized("Permissions")) { OffloadPermissionSettingsView() }
            }
        } header: {
            Text(group.title).accessibilityAddTraits(.isHeader)
        } footer: {
            if group.id == "phone" {
                Text(AppLocalized("While Puck is closed on the iPhone, what your shortcuts tell Puck arrives all the same, and so do places once you allow them in the background there. Puck can then also ask the iPhone for the location, movement, health and the calendar. iOS decides whether that works, and the iPhone has to be set to get notifications from Puck. What iOS does not allow Puck stays shut, whatever is chosen here.")
                     + " " + AppLocalized("In the Shortcuts app, add the action Tell Puck to a shortcut or an automation."))
            }
        }
    }

    /// What the server has of what this iPhone told by itself.
    @ViewBuilder
    private func told(_ group: PuckSourceGroup, _ keep: PuckSourceList.Keep) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Picker(AppLocalized("Keep what the iPhone told"), selection: Binding(get: { keep.days }, set: { days in
                guard days != keep.days else { return }
                if let question = keep.question(days) { asked = .keep(days, question) } else { Task { await sources.keep(days) } }
            })) {
                ForEach(NanoMuseServerPlan.Voice.choices, id: \.self) { Text(NanoMuseServerPlan.Voice.words($0)).tag($0) }
            }
            Text(AppLocalized("On your own server. Not at all: a routine still hears of it, then it is deleted. What a routine wrote about it stays in its chat."))
                .font(.footnote).foregroundStyle(.secondary)
        }
        ForEach(group.sources.filter { $0.kept > 0 }) { source in
            Button(String(format: AppLocalized("Delete what was told: %1$@ (%2$lld)"), source.title, source.kept), role: .destructive) { asked = .forget(source) }
        }
    }

    private func choose(_ id: String, _ reach: PuckReach?) {
        Task { await sources.choose(id, reach) }
    }
}
