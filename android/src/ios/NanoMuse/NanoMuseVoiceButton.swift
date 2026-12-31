//
//  NanoMuseVoiceButton.swift
//  nanoMuse
//
//  The button for voice messages in the composer. It works as in other messengers: hold and speak,
//  let go to send, up to lock, to the side to discard. A tap begins a locked recording, and the same
//  button in the same place then sends it.
//
//  With VoiceOver a double tap that is held hands the touches through to the element, after three
//  rising tones: the same holding, sliding and letting go. That is why the button works on the
//  touches themselves and has no gesture recogniser, which would wait for its own time to pass. A
//  plain double tap is the tap.
//

import SwiftUI
import UIKit

/// What a finger on the button means. No views and no clock of its own, so it can be tested.
struct NanoMuseVoiceTouch {
    /// Shorter than this is a tap.
    static let tap: TimeInterval = 0.4
    static let lockAt: CGFloat = 60
    static let discardAt: CGFloat = 80

    enum Act: Equatable { case none, start, lock, send, discard, interrupt }

    private var from: CGPoint?
    private var since: TimeInterval = 0

    /// `running`: a locked recording is under way, and this touch ends it when it lets go.
    private var ends = false

    mutating func began(_ point: CGPoint, at time: TimeInterval, running: Bool) -> Act {
        (from, since, ends) = (point, time, running)
        return running ? .none : .start
    }

    mutating func moved(_ point: CGPoint) -> Act {
        guard let from, !ends else { return .none }
        let across = abs(point.x - from.x), up = from.y - point.y
        guard up >= Self.lockAt || across >= Self.discardAt else { return .none }
        self.from = nil
        // Whichever way it went further.
        return up >= Self.lockAt && up >= across ? .lock : .discard
    }

    mutating func ended(at time: TimeInterval, inside: Bool) -> Act {
        guard from != nil else { return .none }
        from = nil
        if ends { return inside ? .send : .none }
        return time - since < Self.tap ? .lock : .send
    }

    /// Taken away by the system: that is not letting go.
    mutating func cancelled() -> Act {
        defer { from = nil }
        return from == nil || ends ? .none : .interrupt
    }
}

final class NanoMuseVoiceControl: UIControl {
    /// The one on the screen, for the two-finger double tap from anywhere in the chat.
    private(set) static weak var shown: NanoMuseVoiceControl?

    var chat = ""
    private var touch = NanoMuseVoiceTouch()
    private let recorder = NanoMuseVoiceRecorder.shared
    private let disc = UIView()
    private let picture = UIImageView()

    override init(frame: CGRect) {
        super.init(frame: frame)
        disc.isUserInteractionEnabled = false
        disc.layer.cornerRadius = 16
        picture.contentMode = .center
        for view in [disc, picture] {
            view.translatesAutoresizingMaskIntoConstraints = false
            addSubview(view)
            NSLayoutConstraint.activate([view.centerXAnchor.constraint(equalTo: centerXAnchor), view.centerYAnchor.constraint(equalTo: centerYAnchor),
                                         view.widthAnchor.constraint(equalToConstant: 32), view.heightAnchor.constraint(equalToConstant: 32)])
        }
        isAccessibilityElement = true
        // VoiceOver is silent while a session begins, so its voice is not in the recording.
        accessibilityTraits = [.button, .startsMediaSession]
        look()
    }

    required init?(coder: NSCoder) { nil }

    private var on: Bool { recorder.phase != .idle && recorder.chat == chat }

    /// How it looks and what it is called now. The element stays the same one in the same place.
    func look() {
        let locked = on && recorder.mode == .locked
        picture.image = UIImage(systemName: locked ? "arrow.up" : "waveform", withConfiguration: UIImage.SymbolConfiguration(pointSize: locked ? 15 : 19, weight: locked ? .semibold : .regular))
        picture.tintColor = on ? .white : .label
        disc.backgroundColor = on ? .systemRed : .clear
        let held = on && !locked
        if disc.transform.isIdentity == held {
            UIView.animate(withDuration: UIAccessibility.isReduceMotionEnabled ? 0 : 0.15) { self.disc.transform = held ? CGAffineTransform(scaleX: 1.5, y: 1.5) : .identity }
        }
        let label = on ? AppLocalized("Send voice message") : AppLocalized("Record a voice message")
        if accessibilityLabel != label {
            accessibilityLabel = label
            accessibilityHint = on ? nil : AppLocalized("Double tap to begin, double tap again to send. Or double tap and hold while you speak: let go to send, slide up to lock, to the side to discard.")
        }
        accessibilityCustomActions = on
            ? [UIAccessibilityCustomAction(name: AppLocalized("Discard recording")) { [weak self] _ in self?.discard() ?? false }]
            : [UIAccessibilityCustomAction(name: AppLocalized("Record hands-free")) { [weak self] _ in self?.toggle() ?? false }]
    }

    // MARK: Touches

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent?) {
        guard let one = touches.first else { return }
        act(touch.began(one.location(in: nil), at: one.timestamp, running: on))
    }

    override func touchesMoved(_ touches: Set<UITouch>, with event: UIEvent?) {
        guard let one = touches.first else { return }
        act(touch.moved(one.location(in: nil)))
    }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent?) {
        guard let one = touches.first else { return }
        act(touch.ended(at: one.timestamp, inside: bounds.insetBy(dx: -30, dy: -30).contains(one.location(in: self))))
    }

    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent?) { act(touch.cancelled()) }

    /// A scroll view or a swipe back must not take the finger that holds it.
    override func gestureRecognizerShouldBegin(_ gestureRecognizer: UIGestureRecognizer) -> Bool { false }

    private func act(_ what: NanoMuseVoiceTouch.Act) {
        switch what {
        case .none: break
        case .start:
            let chat = chat
            Task { @MainActor in await recorder.start(chat, .hold) }
        case .lock:
            // The start may still be on its way when a tap is this short.
            Task { @MainActor in recorder.lock() }
        case .send: Task { @MainActor in recorder.send() }
        case .discard: Task { @MainActor in recorder.discard() }
        case .interrupt: Task { @MainActor in recorder.interrupt() }
        }
    }

    // MARK: Without holding

    /// Begins a locked recording, or sends the one that runs.
    @discardableResult
    func toggle() -> Bool {
        if recorder.phase != .idle {
            recorder.send()
        } else {
            let chat = chat
            Task { @MainActor in await recorder.start(chat, .locked) }
        }
        return true
    }

    private func discard() -> Bool {
        guard recorder.phase != .idle else { return false }
        recorder.discard()
        return true
    }

    override func accessibilityActivate() -> Bool { toggle() }
    override func accessibilityPerformEscape() -> Bool { discard() }
    override func accessibilityPerformMagicTap() -> Bool { PuckCall.shared.magicTap() || toggle() }

    /// The two-finger double tap, wherever VoiceOver stands in the chat. Not when something lies
    /// over the chat: a recording nobody expects must not begin.
    static func magicTap() -> Bool {
        guard let control = shown, let window = control.window else { return false }
        let middle = control.convert(CGPoint(x: control.bounds.midX, y: control.bounds.midY), to: window)
        guard let hit = window.hitTest(middle, with: nil), hit === control || hit.isDescendant(of: control) else { return false }
        return control.toggle()
    }

    // MARK: On the screen

    override func didMoveToWindow() {
        super.didMoveToWindow()
        if window != nil {
            Self.shown = self
            return
        }
        // The chat was left: nothing records where nobody sees it. The composer may only have
        // been drawn anew; then another button of the same chat is there a moment later.
        let chat = chat
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 400_000_000)
            let still = Self.shown.map { $0.window != nil && $0.chat == chat } ?? false
            if !still, recorder.phase != .idle, recorder.chat == chat { recorder.interrupt() }
        }
    }
}

struct NanoMuseVoiceButton: UIViewRepresentable {
    let chat: String
    @ObservedObject private var recorder = NanoMuseVoiceRecorder.shared

    init(chat: String) { self.chat = chat }

    func makeUIView(context: Context) -> NanoMuseVoiceControl { NanoMuseVoiceControl() }

    func updateUIView(_ view: NanoMuseVoiceControl, context: Context) {
        view.chat = chat
        view.look()
    }
}

// MARK: - Above the field

/// While a recording runs, what waits, and what there is to say. No word of it is read out while
/// the microphone is open.
struct NanoMuseVoiceBar: View {
    let vm: AIChatViewModel
    let chat: String
    @ObservedObject private var recorder = NanoMuseVoiceRecorder.shared
    @ObservedObject private var aloud = NanoMuseReadAloud.shared

    var body: some View {
        // Nothing to show takes no room, and is still there to notice when there is.
        VStack(spacing: 0) {
            if !empty { rows.padding(.horizontal, 6).padding(.top, 8) }
        }
        .onAppear { NanoMuseServerChat.shared.opened(vm) }
    }

    private var empty: Bool {
        recorder.phase == .idle && recorder.said == nil && recorder.waiting(in: chat).isEmpty
            && (aloud.question == nil || aloud.question?.session != vm.sessionId)
    }

    private var rows: some View {
        VStack(spacing: 6) {
            if let question = aloud.question, question.session == vm.sessionId { ask(question) }
            ForEach(recorder.waiting(in: chat)) { kept($0) }
            if recorder.phase != .idle, recorder.chat == chat {
                running
            } else if let said = recorder.said {
                news(said)
            }
        }
    }

    private var running: some View {
        HStack(spacing: 8) {
            Circle().fill(Color.red).frame(width: 10, height: 10).accessibilityHidden(true)
            TimelineView(.periodic(from: .now, by: 0.5)) { _ in
                let seconds = recorder.seconds
                Text(verbatim: NanoMuseVoiceNote.clock(seconds) + (seconds > NanoMuseVoiceRecorder.mostSeconds - 60 ? " / " + NanoMuseVoiceNote.clock(NanoMuseVoiceRecorder.mostSeconds) : ""))
                    .monospacedDigit()
                    .accessibilityLabel(Text(AppLocalized("Recording")))
                    .accessibilityValue(Text(NanoMuseVoiceNote.spoken(seconds)))
            }
            Text(recorder.phase == .starting ? AppLocalized("Opening the microphone…")
                : recorder.mode == .hold ? AppLocalized("Up to lock, to the side to discard") : AppLocalized("Recording"))
                .font(.footnote)
                .foregroundStyle(.secondary)
                .lineLimit(2)
                .accessibilityHidden(true)
            Spacer(minLength: 4)
            if recorder.mode == .locked { small(AppLocalized("Discard")) { recorder.discard() } }
        }
        .accessibilityAction(.escape) { recorder.discard() }
    }

    private func kept(_ item: NanoMuseVoiceRecorder.Kept) -> some View {
        let title = String(format: AppLocalized("Voice message, %@"), NanoMuseVoiceNote.spoken(item.seconds))
        let state = item.sending ? AppLocalized("Sending…")
            : !item.detail.isEmpty ? String(format: AppLocalized("Not sent: %@"), item.detail)
            : item.why == .limit ? AppLocalized("Eight minutes are the most. Not sent yet.")
            : item.why == .unsent ? AppLocalized("Not sent yet.") : AppLocalized("Interrupted, not sent.")
        return HStack(spacing: 8) {
            VStack(alignment: .leading, spacing: 1) {
                Text(title).font(.subheadline)
                Text(state).font(.footnote).foregroundStyle(.secondary)
            }
            .accessibilityElement(children: .combine)
            Spacer(minLength: 4)
            if !item.sending {
                small(AppLocalized("Send")) { recorder.sendKept(item.id, in: chat) }
                    .accessibilityLabel(Text(verbatim: AppLocalized("Send") + ", " + title))
                small(AppLocalized("Discard")) { recorder.dropKept(item.id) }
                    .accessibilityLabel(Text(verbatim: AppLocalized("Discard") + ", " + title))
            }
        }
    }

    private func news(_ said: NanoMuseVoiceRecorder.News) -> some View {
        HStack(spacing: 8) {
            Text(said.words).font(.footnote).foregroundStyle(.secondary)
            Spacer(minLength: 4)
            if said == .denied, let settings = URL(string: UIApplication.openSettingsURLString) {
                small(AppLocalized("Open Settings")) { UIApplication.shared.open(settings) }
            }
        }
    }

    private func ask(_ question: NanoMuseReadAloud.Question) -> some View {
        HStack(spacing: 8) {
            Text(AppLocalized("The answer is very personal. Read it aloud?")).font(.footnote)
            Spacer(minLength: 4)
            small(AppLocalized("Read aloud")) { aloud.read(question.text, mid: question.mid, in: vm) }
            small(AppLocalized("Not now")) { aloud.question = nil }
        }
    }

    private func small(_ title: String, _ run: @escaping () -> Void) -> some View {
        Button(title, action: run)
            .font(.footnote.weight(.semibold))
            .padding(.horizontal, 12)
            .frame(minHeight: 36)
            .background(Color.primary.opacity(0.07), in: Capsule())
            .buttonStyle(.plain)
    }
}
