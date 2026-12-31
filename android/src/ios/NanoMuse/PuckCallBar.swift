//
//  PuckCallBar.swift
//  Puck
//
//  The running call on every page, above everything else and the first thing VoiceOver reads:
//  *Hang up*, *Mute*, a yes and a no when one is wanted, and how the call stands. After it ended by itself
//  the reason stands here until it is put away, and VoiceOver is brought to it.
//

import SwiftUI

struct PuckCallBar: View {
    @ObservedObject private var call = PuckCall.shared
    @AccessibilityFocusState private var onHangUp: Bool
    @AccessibilityFocusState private var onReason: Bool
    private let place = PuckPlace.shared

    private var on: Bool { call.phase != .idle }
    private var shown: Bool { on || call.said != nil || call.ending != nil }

    var body: some View {
        VStack(spacing: 8) {
            if on {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 8) { buttons }
                    VStack(spacing: 8) { buttons }
                }
            }
            if !on, let why = call.ending {
                Text(why)
                    .font(.footnote)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: .infinity)
                    .accessibilityFocused($onReason)
                    .puckPlace(.reason)
                Button { call.putAway() } label: {
                    Text(AppLocalized("Close")).frame(maxWidth: .infinity, minHeight: 32)
                }
                .buttonStyle(.bordered)
                .puckPlace(.close)
            } else if on || call.said != nil {
                Text(call.said ?? Self.state(call))
                    .font(.footnote)
                    .multilineTextAlignment(.center)
                    .frame(maxWidth: .infinity)
                    .puckPlace(.state)
            }
        }
        .padding(shown ? 10 : 0)
        .background(.bar)
        .background(GeometryReader { box in
            Color.clear
                .onAppear { call.height = box.size.height }
                .nmOnChange(of: box.size.height) { call.height = $0 }
        })
        .accessibilityElement(children: .contain)
        .accessibilityHidden(!shown)
        .accessibilitySortPriority(PuckReading.call)
        .frame(maxHeight: .infinity, alignment: .top)
        .nmOnChange(of: on) { began in
            guard began else { return }
            // Once, when it begins; the cursor is the person's after that.
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 600_000_000)
                onHangUp = true
            }
        }
        .task(id: call.endings) { await bringToTheReason() }
    }

    /// Once the sound has changed and the app is in front, also after the phone was locked. Whoever was
    /// not at the bar when it ended hears it and stays where they are.
    private func bringToTheReason() async {
        guard let why = call.ending else { return }
        let goes = place.toTheReason
        do {
            repeat { try await Task.sleep(nanoseconds: 1_000_000_000) } while UIApplication.shared.applicationState != .active || SessionLockStore.shared.appIsLocked
            guard call.ending == why else { return } // put away, or called again
            onReason = goes
            try await Task.sleep(nanoseconds: 700_000_000)
        } catch { return }
        // a sheet lies over the page, or the cursor was held elsewhere
        if !onReason, call.ending == why { UIAccessibility.post(notification: .announcement, argument: why) }
    }

    @ViewBuilder private var buttons: some View {
        Button { call.hangUp() } label: {
            Label(AppLocalized("Hang up"), systemImage: "phone.down.fill").frame(maxWidth: .infinity, minHeight: 32)
        }
        .buttonStyle(.borderedProminent)
        .tint(.red)
        .accessibilityFocused($onHangUp)
        .puckPlace(.hangUp)
        Button { call.mute(!call.muted) } label: {
            Label(call.muted ? AppLocalized("Unmute") : AppLocalized("Mute"), systemImage: call.muted ? "mic.slash.fill" : "mic.fill")
                .frame(maxWidth: .infinity, minHeight: 32)
        }
        .buttonStyle(.bordered)
        .puckPlace(.mute)
        if let proof = call.proof {
            Button { PuckServerApprovals.shared.called(proof.card, again: true) } label: {
                Label(AppLocalized("Look and confirm"), systemImage: "checkmark.shield").frame(maxWidth: .infinity, minHeight: 32)
            }
            .buttonStyle(.bordered)
            .accessibilityHint(proof.about)
            .puckPlace(.proof)
        }
        if let question = call.question {
            Button { call.yes() } label: {
                Label(AppLocalized("Yes, do it"), systemImage: "checkmark").frame(maxWidth: .infinity, minHeight: 32)
            }
            .buttonStyle(.bordered)
            .accessibilityHint(question.about)
            .puckPlace(.yes)
            Button { call.no() } label: {
                Label(AppLocalized("No"), systemImage: "xmark").frame(maxWidth: .infinity, minHeight: 32)
            }
            .buttonStyle(.bordered)
            .accessibilityHint(question.about)
            .puckPlace(.no)
        }
    }

    static func state(_ call: PuckCall) -> String {
        switch call.phase {
        case .idle: return ""
        case .opening: return AppLocalized("Calling Puck…")
        case .away: return call.returning ? AppLocalized("The call with Puck comes back") : AppLocalized("Connection lost, trying again…")
        case .held: return AppLocalized("The call with Puck is on hold")
        case .on:
            if call.typing, !call.muted { return AppLocalized("The call does not hear you while you type") }
            if call.reading, !call.muted { return AppLocalized("The call does not hear you while this is open") }
            if call.muted { return AppLocalized("The microphone is off") }
            switch call.doing {
            case .thinking: return AppLocalized("Puck is thinking")
            case .listening: return AppLocalized("Puck is listening")
            case .nothing: return AppLocalized("On a call with Puck")
            }
        }
    }
}

/// The page keeps clear of the bar.
struct PuckCallRoom: ViewModifier {
    @ObservedObject private var call = PuckCall.shared

    func body(content: Content) -> some View {
        content.safeAreaInset(edge: .top, spacing: 0) { Color.clear.frame(height: call.height) }
    }
}

/// *Call Puck*, beside *More* in the head of a chat. Only where the server takes calls, and not
/// during one: then *Hang up* stands above everything.
struct PuckCallButton: View {
    var session: String?
    @ObservedObject private var call = PuckCall.shared
    // which server is there, and what it can do
    @ObservedObject private var hub = NanoMuseHub.shared

    var body: some View {
        if let session, call.phase == .idle, PuckCall.possible {
            NanoMuseRoundButton(symbol: "phone", label: AppLocalized("Call Puck")) { call.start(session: session) }.puckPlace(.call)
        }
    }
}

/// The same button for a side chat, which has the system's bar.
struct PuckCallTool: ViewModifier {
    var id: String
    var draft: Bool
    /// A draft becomes a chat with its first message.
    @State private var sent: String?
    @ObservedObject private var call = PuckCall.shared
    @ObservedObject private var hub = NanoMuseHub.shared

    func body(content: Content) -> some View {
        content
            .toolbar {
                if let session = draft ? sent : id, call.phase == .idle, PuckCall.possible {
                    // An iPhone Duo would move it into the strip at the side, while the chat's *More*
                    // stays at the top: VoiceOver would then read it after *More*.
                    if #available(iOS 27.1, *) {
                        button(session).axisBehavior(.horizontalOnly)
                    } else {
                        button(session)
                    }
                }
            }
            .onReceive(NotificationCenter.default.publisher(for: .sessionDidCreate)) { note in
                if draft, note.userInfo?["draftId"] as? String == id { sent = note.object as? String }
            }
    }

    private func button(_ session: String) -> ToolbarItem<(), some View> {
        ToolbarItem(placement: .topBarTrailing) {
            Button { call.start(session: session) } label: { Image(systemName: "phone") }
                .accessibilityLabel(Text(AppLocalized("Call Puck")))
                .puckPlace(.call)
        }
    }
}
