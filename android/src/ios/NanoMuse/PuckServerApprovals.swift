//
//  PuckServerApprovals.swift
//  nanoMuse
//
//  An approval the server waits for in a run this phone did not start: a message written in the
//  web app or in the desktop app, a goal, a routine. The Tasks room has listed it all along
//  (`tasks.waiting` of the rooms); with its chat open it also comes as the sheet a run of this
//  phone's own brings (NanoMuseRemoteApproval). "Later" puts the sheet away, and the button
//  "… is waiting for you" under the conversation opens it again. The answer is the change the
//  Tasks room makes (`approval_decide`), so whoever answers first decides.
//

import SwiftUI

@MainActor
final class PuckServerApprovals: ObservableObject {
    static let shared = PuckServerApprovals()

    /// What waits in the chat on screen, without what this phone was asked itself.
    @Published private(set) var waiting: [NanoMuseServerTask] = []

    /// The chat on screen as the server names it, `main` or a sync id; nil when none is.
    var place: String? { didSet { if place != oldValue { settle() } } }

    /// Put away with "Later", or out of time here.
    private var later: Set<String> = []
    /// Answered here; the room may list it a moment longer.
    private var answered: Set<String> = []
    /// Asked of this phone itself, over the hub.
    private var own: Set<String> = []
    private var showing: Set<String> = []
    /// Asked on the running call: these come up on every page.
    private var spoken: Set<String> = []

    /// A run of this phone's own brings its card over the hub, at about the same time.
    private static let patience: UInt64 = 1_200_000_000

    private init() {}

    /// The main chat shows every approval, a side chat its own.
    /// What Puck asked on the running call belongs to every page.
    nonisolated static func rows(_ all: [NanoMuseServerTask], in place: String?, spoken: Set<String> = []) -> [NanoMuseServerTask] {
        all.filter { $0.kind == "approval" && $0.state == "waiting" && (spoken.contains($0.id) || place == "main" || (place != nil && $0.chat == place)) }
    }

    /// The rooms or the chat on screen changed.
    func settle() {
        let all = NanoMuseServerRooms.shared.data?.tasks.waiting.items ?? []
        let ids = Set(all.map(\.id))
        for id in showing.subtracting(ids).subtracting(answered) { NanoMuseRemoteApprovals.shared.settled(Self.card(id)) }
        let now = Self.rows(all, in: place, spoken: spoken).filter { !own.contains($0.id) && !answered.contains($0.id) }
        if now != waiting { waiting = now }
        for row in now where !later.contains(row.id) { show(row, after: spoken.contains(row.id) ? 0 : Self.patience) }
    }

    /// Those the room does not list yet.
    private var calling: Set<String> = []

    /// Puck asked it on the call. The room is asked until it lists it. `again`: also after "Later".
    func called(_ id: String, again: Bool) {
        spoken.insert(id)
        if again { later.remove(id) }
        settle()
        guard !later.contains(id), !showing.contains(id), calling.insert(id).inserted else { return }
        Task { @MainActor in
            for _ in 0..<8 where !showing.contains(id) && PuckCall.shared.proof?.card == id {
                NanoMuseServerRooms.shared.refresh(force: true)
                try? await Task.sleep(nanoseconds: 1_000_000_000)
            }
            calling.remove(id)
        }
    }

    /// Puck itself says on the call what became of it.
    func saidOnCall(_ id: String) -> Bool { spoken.contains(id) && PuckCall.shared.phase == .on }

    func callIsOver() {
        guard !spoken.isEmpty else { return }
        spoken = []
        settle()
    }

    /// The button: the first one that waits, also after "Later".
    func open() {
        guard let row = waiting.first else { return }
        later.remove(row.id)
        show(row, after: 0)
    }

    /// Its notification was tapped: show it, even when it was put away before.
    func wanted(_ id: String) {
        later.remove(id)
        settle()
        NanoMuseServerRooms.shared.refresh(force: true)
    }

    /// The hub brings this question to the phone as its own.
    func took(_ id: String) {
        own.insert(id)
        waiting.removeAll { $0.id == id }
        if showing.contains(id) { NanoMuseRemoteApprovals.shared.settled(Self.card(id)) }
    }

    /// The connection went before it was answered.
    func released(_ id: String) {
        own.remove(id)
        settle()
    }

    func forget() {
        for id in showing { NanoMuseRemoteApprovals.shared.settled(Self.card(id)) }
        (later, answered, own, waiting) = ([], [], [], [])
        (spoken, calling) = ([], [])
    }

    private static func card(_ id: String) -> String { "server|\(id)" }

    nonisolated static func secondsLeft(_ row: NanoMuseServerTask, asked: Date?, now: Date = Date()) -> Int {
        let whole = row.timeout ?? 600
        guard let asked else { return whole }
        return min(whole, max(0, whole - Int(now.timeIntervalSince(asked))))
    }

    /// The step in the question's sheet: a mail with all of its words, which its notification may only begin.
    nonisolated static func preview(_ row: NanoMuseServerTask) -> String {
        if let whole = row.whole, !whole.isEmpty { return whole }
        return row.title ?? ""
    }

    private func show(_ row: NanoMuseServerTask, after wait: UInt64) {
        guard showing.insert(row.id).inserted else { return }
        Task { @MainActor in
            if wait > 0 { try? await Task.sleep(nanoseconds: wait) }
            let hand = row.by_hand == true ? await PuckConfirm.shared.ask(row.id) : nil
            let still = waiting.contains { $0.id == row.id } && !SessionLockStore.shared.appIsLocked
            let left = Self.secondsLeft(row, asked: NanoMuseServerRooms.date(row.at))
            guard still, left > 0 else {
                showing.remove(row.id)
                return
            }
            let decision = await NanoMuseRemoteApprovals.shared.mirror(request(row, left: left, hand: hand))
            showing.remove(row.id)
            answer(row, decision)
        }
    }

    private func request(_ row: NanoMuseServerTask, left: Int, hand: PuckConfirmAsk?) -> NanoMuseRemoteApprovals.Request {
        let name = NanoMuseServerChat.shared.server?.name ?? NanoMuseHomeView.currentAgentName()
        let elsewhere = row.chat == place ? "" : row.thread_title ?? ""
        return .init(
            id: Self.card(row.id), deviceId: "server", deviceName: name, sessionId: "", risk: .other,
            wireRisk: row.risk ?? "", preview: Self.preview(row),
            reason: [elsewhere, row.purpose ?? "", row.detail ?? ""].filter { !$0.isEmpty }.joined(separator: "\n"),
            grantTarget: nil, timeout: left, fromServer: true, covers: row.covers, hand: hand
        )
    }

    /// "Yes" in the Tasks room: at once, or with the sheet of a step that takes a confirmation.
    func allow(_ row: NanoMuseServerTask, onFail: @escaping @MainActor (String) -> Void) {
        Task { @MainActor in
            if row.by_hand == true, let hand = await PuckConfirm.shared.ask(row.id) { return confirm(row, hand) }
            NanoMuseServerRooms.run(Self.change(row.id, allow: true, reason: nil), said: AppLocalized("Allowed"),
                                    onFail: onFail, instead: { await self.refused(row, $0) })
        }
    }

    /// A plain yes was turned down. The relay passes no more on than that; the server says whether
    /// it is a proof that is missing.
    private func refused(_ row: NanoMuseServerTask, _ error: Error) async -> Bool {
        guard (error as? NanoMuseCloudError)?.code == "bad_request", let hand = await PuckConfirm.shared.ask(row.id) else { return false }
        confirm(row, hand)
        return true
    }

    private func confirm(_ row: NanoMuseServerTask, _ hand: PuckConfirmAsk) {
        guard showing.insert(row.id).inserted else { return }
        answered.remove(row.id)
        Task { @MainActor in
            let left = Self.secondsLeft(row, asked: NanoMuseServerRooms.date(row.at))
            let decision = await NanoMuseRemoteApprovals.shared.mirror(request(row, left: max(60, left), hand: hand))
            showing.remove(row.id)
            answer(row, decision)
        }
    }

    /// "Later" to a question of this phone's own run: it waits behind the button like any other.
    func putOff(_ id: String) {
        own.remove(id)
        later.insert(id)
        settle()
        NanoMuseServerRooms.shared.refresh(force: true)
    }

    private func answer(_ row: NanoMuseServerTask, _ decision: NanoMuseRemoteApprovals.Decision) {
        switch decision {
        case .later, .timeout:
            later.insert(row.id)
        case .elsewhere:
            guard !own.contains(row.id), place != nil, !saidOnCall(row.id) else { return }
            // after the sheet has gone: closing it makes VoiceOver say where it is again
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 900_000_000)
                NanoMuseVoiceOver.say(AppLocalized("This has been answered already, perhaps on another device."))
            }
        case .confirmed:
            answered.insert(row.id)
            waiting.removeAll { $0.id == row.id }
            NanoMuseServerRooms.shared.refresh(force: true)
        case .once: send(row, true)
        case .deny(let reason): send(row, false, reason)
        }
    }

    /// What goes to the server.
    nonisolated static func change(_ id: String, allow: Bool, reason: String?) -> [String: Any] {
        var body: [String: Any] = ["op": "approval_decide", "id": id, "approved": allow]
        if let reason, !reason.isEmpty { body["reason"] = reason }
        return body
    }

    private func send(_ row: NanoMuseServerTask, _ allow: Bool, _ reason: String? = nil) {
        answered.insert(row.id)
        waiting.removeAll { $0.id == row.id }
        NanoMuseServerRooms.run(Self.change(row.id, allow: allow, reason: reason),
                                said: saidOnCall(row.id) ? "" : allow ? AppLocalized("Allowed") : AppLocalized("Denied"), onFail: { [weak self] words in
            NanoMuseVoiceOver.say(words)
            // not sent: it waits on, behind the button
            self?.answered.remove(row.id)
            self?.later.insert(row.id)
            self?.settle()
        }, instead: { [weak self] in allow ? await self?.refused(row, $0) ?? false : false })
    }
}

/// "Puck is waiting for you" under the conversation: opens the question.
struct PuckWaitingButton: View {
    @ObservedObject private var approvals = PuckServerApprovals.shared

    var body: some View {
        if let first = approvals.waiting.first {
            PuckWaitingRow(title: title, detail: first.title ?? "") { approvals.open() }
        }
    }

    private var title: String {
        let name = String(format: AppLocalized("%@ is waiting for you"), NanoMuseHomeView.currentAgentName())
        return approvals.waiting.count > 1 ? "\(name) (\(approvals.waiting.count))" : name
    }
}

/// Something that waits for the person, under the conversation.
struct PuckWaitingRow: View {
    let title: String
    let detail: String
    let open: () -> Void

    var body: some View {
        Button(action: open) {
            HStack(spacing: 10) {
                Image(systemName: "hand.raised").foregroundStyle(NanoMuseTones.waiting)
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.subheadline.weight(.medium)).foregroundStyle(.primary)
                    Text(detail).font(.footnote).foregroundStyle(.secondary).lineLimit(2)
                }
                Spacer(minLength: 0)
                Image(systemName: "chevron.right").font(.footnote).foregroundStyle(.tertiary)
            }
            .padding(.horizontal, 14)
            .padding(.vertical, 10)
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .background(NanoMuseTones.surface, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 20, style: .continuous).stroke(NanoMuseTones.waiting))
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(title))
        .accessibilityValue(Text(detail))
        .accessibilityAddTraits(.isButton)
        .accessibilityAction { open() }
    }
}
