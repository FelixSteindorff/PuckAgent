//
//  NanoMuseRemoteApproval.swift
//  nanoMuse
//
//  A task sent to another device of the account ("@Mac tidy the downloads") runs on that
//  device's Muse. When a step there needs a yes, the question comes back over the hub as an
//  `event {stage:"approval"}` and is answered where the task was typed (docs/hub.md,
//  docs/every-device.md); the answer goes back as `approve {approval_id, allow}`. This is the
//  card. It takes yes or no and nothing else: what a yes covers is the asking side's to say
//  (`covers`, docs/sentinel.md), and this phone keeps no permission of its own. A question
//  nobody answers in time is a no; one the person at the other device answered first
//  (`approval_result`) leaves without an answer from here.
//
//  The same card answers a computer's own question (a pushed `approval` event, docs/hub.md): a step of a
//  scheduled task there, asked here because nobody may be at that computer. The computer's
//  `approval_result` takes the card away once it was decided there or on another phone.
//

import Foundation
import SwiftUI

/// The fields of one `approval` event, read where the frame lands so the hub's dictionary
/// never crosses into the card's work.
struct NanoMuseRemoteQuestion: Sendable {
    /// The `approval_id`.
    let id: String
    let preview: String
    let risk: String
    let reason: String
    /// The step's complete name; the reasons for a no are kept under it.
    let grantTarget: NanoMuseApprovalGrantTarget?
    /// Seconds the other side waits before it takes silence as a no; 0 when it did not say.
    let timeout: Int
    /// `task` when one yes covers this kind of step for the whole task.
    let covers: String?
    /// A yes takes a confirmation where one is set up on the server (PuckConfirm).
    var byHand: Bool

    init?(body: [String: Any]) {
        guard let id = body["approval_id"] as? String, !id.isEmpty else { return nil }
        self.id = id
        preview = ((body["preview"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        risk = (body["risk"] as? String) ?? ""
        reason = ((body["reason"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        grantTarget = NanoMuseApprovalGrantTarget(wire: body["grant_target"])
        timeout = (body["timeout"] as? Int) ?? (body["timeout"] as? Double).map { Int($0) } ?? 0
        covers = body["covers"] as? String
        byHand = body["by_hand"] as? Bool == true
    }
}

/// A computer's pushed `approval` event: a step of one of its scheduled tasks.
struct NanoMuseScheduledQuestion: Sendable {
    let id: String
    let preview: String
    let reason: String
    let app: String
    let taskTitle: String
    let timeout: Int

    init?(args: [String: Any]) {
        guard let id = args["approval_id"] as? String, !id.isEmpty else { return nil }
        self.id = id
        let chinese = Locale.preferredLanguages.first?.hasPrefix("zh") == true
        let zh = chinese ? ((args["preview_zh"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines) : ""
        let en = ((args["preview"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        reason = ((args["reason"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        preview = zh.isEmpty ? (en.isEmpty ? reason : en) : zh
        app = ((args["app"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        taskTitle = (((args["task"] as? [String: Any])?["title"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let seconds = (args["timeout"] as? Int) ?? (args["timeout"] as? Double).map { Int($0) } ?? 0
        timeout = seconds > 0 ? min(max(seconds, 30), 600) : 180
    }
}

@MainActor
final class NanoMuseRemoteApprovals: ObservableObject {
    static let shared = NanoMuseRemoteApprovals()

    /// What the step does, from the `risk` word on the wire: the Android class names
    /// (destructive, outbound, money) and anything else, the runtime's levels included.
    enum Risk: String {
        case delete, send, pay, other

        init(wire: String) {
            switch wire.lowercased() {
            case "destructive", "delete": self = .delete
            case "outbound", "send", "network": self = .send
            case "money", "payment": self = .pay
            default: self = .other
            }
        }
    }

    /// The question as the other device's Muse put it.
    struct Request: Identifiable, Equatable {
        /// The `approval_id`.
        let id: String
        let deviceId: String
        let deviceName: String
        /// The chat the task was typed in.
        let sessionId: String
        let risk: Risk
        /// The exact wire class.
        let wireRisk: String
        let preview: String
        let reason: String
        /// The sender's complete name for the step; nil from an older sender.
        let grantTarget: NanoMuseApprovalGrantTarget?
        /// Seconds the other side waits before it takes silence as a no.
        let timeout: Int
        /// For a computer's own question: the scheduled task asking, and the app it acts in.
        var schedule: Schedule? = nil
        var localHands = false
        /// A run of the server's that this phone did not start (PuckServerApprovals): it can wait.
        var fromServer = false
        /// `task` when one yes covers this kind of step for the whole task.
        var covers: String?
        /// Set when a plain yes is not enough: what is confirmed, and how.
        var hand: PuckConfirmAsk?

        struct Schedule: Equatable {
            let taskTitle: String
            let app: String
        }

        /// The complete step identity. It is never reconstructed from display text.
        var target: String? { grantTarget.map { "task:\($0.identity)" } }
        var declineScope: String? { target.map { NanoMuseDeclineNotes.scope("device", deviceId, wireRisk, $0) } }
    }

    enum Decision {
        case once, timeout, elsewhere, later
        /// The server has the yes already, with its proof.
        case confirmed
        case deny(reason: String?)
    }

    /// What a computer's question ends with: the answer to send back, or none.
    enum ScheduledOutcome {
        /// `once` or `deny`.
        case answer(String)
        case expired
        case withdrawn
    }

    /// What `decide` hands back to the task: the answer to send, or nothing to send.
    enum Outcome {
        case allowed
        case denied(reason: String?)
        case settledElsewhere

        var allow: Bool? {
            switch self {
            case .allowed: return true
            case .denied: return false
            case .settledElsewhere: return nil
            }
        }

        var declineReason: String? {
            if case .denied(let reason) = self { return reason }
            return nil
        }
    }

    /// The questions waiting, first in front.
    @Published private(set) var queue: [Request] = []

    var current: Request? { queue.first }

    private var waiters: [String: CheckedContinuation<Decision, Never>] = [:]
    private var timers: [String: Task<Void, Never>] = [:]
    /// Questions whose way to confirm is being asked for, not shown yet.
    private var preparing: Set<String> = []

    /// Android's RiskGate waits this long when the other side names no timeout.
    static let defaultTimeout = 180

    private init() {
        // The "always" answers of earlier versions no longer answer anything.
        UserDefaults.standard.removeObject(forKey: "nanomuse.remote_approvals.always")
    }

    // MARK: - The question

    /// Answers one `approval` event from `device` about a task typed in `sessionId`: the card,
    /// otherwise the timeout.
    func decide(_ question: NanoMuseRemoteQuestion, from device: HubDevice, sessionId: String) async -> Outcome {
        let id = question.id
        PuckServerApprovals.shared.took(id)
        let preview = question.preview
        var hand: PuckConfirmAsk?
        if question.byHand, device.id == NanoMuseServerChat.shared.server?.id {
            preparing.insert(id)
            hand = await PuckConfirm.shared.ask(id)
            // answered while this phone asked what is set up
            guard preparing.remove(id) != nil else { return .settledElsewhere }
        }
        let request = Request(
            id: id,
            deviceId: device.id,
            deviceName: device.name,
            sessionId: sessionId,
            risk: Risk(wire: question.risk),
            wireRisk: question.risk.lowercased(),
            preview: preview,
            reason: question.reason,
            grantTarget: question.grantTarget,
            timeout: question.timeout > 0 ? min(max(question.timeout, 30), 600) : Self.defaultTimeout,
            covers: question.covers,
            hand: hand
        )
        let connection = NanoMuseHub.shared.connectionScope()
        queue.append(request)
        timers[id] = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(request.timeout) * 1_000_000_000)
            guard !Task.isCancelled else { return }
            self?.resolve(id, .timeout)
        }
        let decision = await withCheckedContinuation { (cont: CheckedContinuation<Decision, Never>) in
            waiters[id] = cont
        }
        queue.removeAll { $0.id == id }
        guard connection() != nil else {
            PuckServerApprovals.shared.released(id)
            return .settledElsewhere
        }
        switch decision {
        case .once:
            return .allowed
        case .deny(let reason):
            return .denied(reason: reason)
        case .timeout where hand == nil:
            return .denied(reason: nil)
        case .timeout, .later:
            if hand != nil { PuckServerApprovals.shared.putOff(id) }
            return .settledElsewhere
        case .elsewhere, .confirmed:
            return .settledElsewhere
        }
    }

    /// A computer's pushed card from `device`: the card, then the answer.
    func ask(_ question: NanoMuseScheduledQuestion, from device: (id: String, name: String)) async -> ScheduledOutcome {
        let id = Self.scheduledId(deviceId: device.id, approvalId: question.id)
        guard waiters[id] == nil else { return .withdrawn }
        let request = Request(
            id: id,
            deviceId: device.id,
            deviceName: device.name,
            sessionId: "",
            risk: .other,
            wireRisk: "scheduled",
            preview: question.preview,
            reason: question.reason,
            grantTarget: nil,
            timeout: question.timeout,
            schedule: Request.Schedule(taskTitle: question.taskTitle, app: question.app)
        )
        queue.append(request)
        timers[id] = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(request.timeout) * 1_000_000_000)
            guard !Task.isCancelled else { return }
            self?.resolve(id, .timeout)
        }
        let decision = await withCheckedContinuation { (cont: CheckedContinuation<Decision, Never>) in
            waiters[id] = cont
        }
        queue.removeAll { $0.id == id }
        switch decision {
        case .once: return .answer("once")
        case .deny: return .answer("deny")
        case .timeout: return .expired
        case .elsewhere, .later, .confirmed: return .withdrawn
        }
    }

    /// Local confirmation for an experimental on-device iPhone Hands step.
    func askLocalHandsApproval(preview: String, reason: String, risk: Risk, critical: Bool) async -> Bool {
        let id = "ios-hands|\(UUID().uuidString)"
        let request = Request(
            id: id,
            deviceId: "local-iphone",
            deviceName: AppLocalized("This iPhone"),
            sessionId: "",
            risk: risk,
            wireRisk: risk.rawValue,
            preview: preview,
            reason: reason,
            grantTarget: nil,
            timeout: 120,
            localHands: true
        )
        queue.append(request)
        timers[id] = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: 120 * 1_000_000_000)
            guard !Task.isCancelled else { return }
            self?.resolve(id, .timeout)
        }
        let decision = await withTaskCancellationHandler {
            await withCheckedContinuation { (cont: CheckedContinuation<Decision, Never>) in
                waiters[id] = cont
            }
        } onCancel: {
            Task { @MainActor [weak self] in self?.resolve(id, .elsewhere) }
        }
        queue.removeAll { $0.id == id }
        guard !Task.isCancelled else { return false }
        switch decision {
        case .once: return true
        case .deny, .timeout, .elsewhere, .later, .confirmed: return false
        }
    }

    /// The sheet for a question the server waits for (PuckServerApprovals sends the answer).
    func mirror(_ request: Request) async -> Decision {
        let id = request.id
        guard waiters[id] == nil else { return .later }
        queue.append(request)
        timers[id] = Task { @MainActor [weak self] in
            try? await Task.sleep(nanoseconds: UInt64(request.timeout) * 1_000_000_000)
            guard !Task.isCancelled else { return }
            self?.resolve(id, .timeout)
        }
        let decision = await withCheckedContinuation { (cont: CheckedContinuation<Decision, Never>) in
            waiters[id] = cont
        }
        queue.removeAll { $0.id == id }
        return decision
    }

    /// The computer's `approval_result`: decided there or on another phone. False when this phone was not asking.
    func close(deviceId: String, approvalId: String) -> Bool {
        let id = Self.scheduledId(deviceId: deviceId, approvalId: approvalId)
        guard waiters[id] != nil else { return false }
        resolve(id, .elsewhere)
        return true
    }

    private static func scheduledId(deviceId: String, approvalId: String) -> String {
        "ask|\(deviceId)|\(approvalId)"
    }

    /// The card's answer.
    func answer(_ id: String, _ decision: Decision) {
        resolve(id, decision)
    }

    func deny(_ id: String, reason: String) {
        guard waiters[id] != nil else { return }
        let text = String(reason.trimmingCharacters(in: .whitespacesAndNewlines).prefix(NanoMuseDeclineNotes.maxLength))
        let note = text.isEmpty ? nil : text
        NanoMuseDeclineNotes.remember(queue.first { $0.id == id }?.declineScope, reason: note)
        resolve(id, .deny(reason: note))
    }

    /// The other side's `approval_result`: decided there, or expired; the card goes without an answer from here.
    func settled(_ id: String) {
        preparing.remove(id)
        // answered by the proof this phone has just sent: its own sheet says how that went
        if let card = queue.first(where: { $0.id == id })?.hand?.card, card == PuckConfirm.shared.deciding { return }
        resolve(id, .elsewhere)
    }

    /// End only remote prompts when their socket closes. Local Hands prompts stay active.
    func withdrawHubRequests() {
        for request in queue where !request.localHands && !request.fromServer {
            resolve(request.id, .elsewhere)
        }
    }

    private func resolve(_ id: String, _ decision: Decision) {
        timers.removeValue(forKey: id)?.cancel()
        guard let cont = waiters.removeValue(forKey: id) else { return }
        cont.resume(returning: decision)
    }
}

// MARK: - The card

/// Shows the question in front, as a sheet over whatever is on screen; the next one follows.
struct NanoMuseRemoteApprovalPresenter: ViewModifier {
    @ObservedObject private var approvals = NanoMuseRemoteApprovals.shared

    func body(content: Content) -> some View {
        content
            .sheet(item: Binding(get: { approvals.current }, set: { _ in })) { request in
                Group {
                if let hand = request.hand {
                    PuckConfirmSheet(ask: hand, confirmed: {
                        approvals.answer(request.id, .confirmed)
                        // on a call Puck says it
                        if !PuckServerApprovals.shared.saidOnCall(hand.card) { PuckTresor.announce(AppLocalized("Confirmed. Puck goes on.")) }
                    }, refuse: { approvals.deny(request.id, reason: "") }, later: { approvals.answer(request.id, .later) })
                    .onAppear { PuckCall.shared.confirming = true }
                    .onDisappear { PuckCall.shared.confirming = false }
                } else {
                    NanoMuseRemoteApprovalSheet(request: request)
                }
                }
                .modifier(PuckCallOnSheet())
            }
    }
}

extension View {
    /// The remote approval card, once, at the root.
    func nanoMuseRemoteApprovalPresenter() -> some View {
        modifier(NanoMuseRemoteApprovalPresenter())
    }
}

struct NanoMuseRemoteApprovalSheet: View {
    let request: NanoMuseRemoteApprovals.Request
    @ObservedObject private var approvals = NanoMuseRemoteApprovals.shared
    @State private var declineReason = ""
    @Environment(\.accessibilityVoiceOverEnabled) private var voiceOver

    private var agentName: String { NanoMuseHomeView.currentAgentName() }

    /// Android's titles for the three classes; a plain one for the rest.
    private var title: String {
        if request.schedule != nil {
            return String(format: AppLocalized("Allow %@ to take this step on %@?"), agentName, request.deviceName)
        }
        switch request.risk {
        case .delete: return String(format: AppLocalized("Allow %@ to delete this?"), agentName)
        case .send: return String(format: AppLocalized("Allow %@ to send this?"), agentName)
        case .pay: return String(format: AppLocalized("Allow %@ to make a payment?"), agentName)
        case .other: return String(format: AppLocalized("Allow %@ to take this step?"), agentName)
        }
    }

    private var waiting: Int { max(0, approvals.queue.count - 1) }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text(lead)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    if !request.reason.isEmpty {
                        Text(PuckReasons.said(request.reason))
                            .font(.subheadline)
                            .foregroundStyle(.secondary)
                    }
                    if waiting > 0 {
                        Text(String(format: AppLocalized("%d more waiting"), waiting))
                            .font(.footnote)
                            .foregroundStyle(.tertiary)
                    }
                }
                Section {
                    Text(request.preview.isEmpty ? AppLocalized("No details were given.") : request.preview)
                        .font(.callout)
                        .textSelection(.enabled)
                } header: {
                    Text(AppLocalized("The step"))
                }
                Section {
                    Button(AppLocalized("approval.yes")) { approvals.answer(request.id, .once) }
                    if request.declineScope != nil || request.fromServer {
                        if let previous = NanoMuseDeclineNotes.reason(request.declineScope) {
                            Text(String(format: AppLocalized("Previous reason: %@"), previous)).font(.footnote)
                        }
                        TextField(AppLocalized("Reason for declining (optional)"), text: $declineReason)
                    }
                    Button(AppLocalized("approval.no"), role: .destructive) { approvals.deny(request.id, reason: declineReason) }
                    if request.fromServer {
                        Button(AppLocalized("Later")) { approvals.answer(request.id, .later) }
                    }
                } footer: {
                    Text(footer)
                }
            }
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
        }
        // Full height with VoiceOver, so that No is on the page without scrolling to it first.
        .presentationDetents(voiceOver ? [.large] : [.puckHalf, .large])
        .interactiveDismissDisabled()
        .accessibilityAction(.escape) { if request.fromServer { approvals.answer(request.id, .later) } }
    }

    /// Where the step runs: for a scheduled task, which task and which app.
    private var lead: String {
        guard let schedule = request.schedule else {
            return String(format: AppLocalized("The step runs on %@, not on this phone."), request.deviceName)
        }
        if schedule.app.isEmpty {
            return String(format: AppLocalized("The scheduled task “%@” is running on %@ and waits for your answer. The step runs there, not on this phone."), schedule.taskTitle, request.deviceName)
        }
        return String(format: AppLocalized("The scheduled task “%@” is running on %@ and wants to act in %@. It waits for your answer; the step runs there, not on this phone."), schedule.taskTitle, request.deviceName, schedule.app)
    }

    /// A server waits an hour, which nobody wants to hear in seconds.
    static func silence(after seconds: Int) -> String {
        seconds < 120
            ? String(format: AppLocalized("No answer in %d seconds counts as a no."), seconds)
            : String(format: AppLocalized("No answer in %d minutes counts as a no."), (seconds + 30) / 60)
    }

    private var footer: String {
        let silence = request.schedule == nil
            ? Self.silence(after: request.timeout)
            : String(format: AppLocalized("No answer in %d seconds leaves the question waiting on %@."), request.timeout, request.deviceName)
        return PuckAskLevel.words(covers: request.covers) + " " + silence
    }
}
