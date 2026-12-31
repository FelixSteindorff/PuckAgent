//
//  NanoMuseReadAloud.swift
//  nanoMuse
//
//  Which answers this phone reads aloud by itself: a setting of the phone, because it is about who
//  else is in the room. Without a choice: an answer to something that was spoken. *Read replies* in
//  the chat's menu is the choice *Always*. The server's voice reads; where none is chosen there,
//  the voice chosen on this phone does. Something very personal is read by itself only with
//  headphones; without them the person is asked.
//

import AVFoundation
import Foundation
import UIKit

@MainActor
final class NanoMuseReadAloud: ObservableObject {
    static let shared = NanoMuseReadAloud()

    enum Choice: String, CaseIterable, Identifiable {
        case never, spoken, always
        var id: String { rawValue }
        var words: String {
            switch self {
            case .never: return AppLocalized("Never")
            case .spoken: return AppLocalized("When I sent a voice message")
            case .always: return AppLocalized("Always")
            }
        }
    }

    /// An answer that is not read by itself, because it is very personal.
    struct Question: Equatable, Identifiable {
        let session: String
        let mid: String
        let text: String
        var id: String { mid }
    }

    static let key = "puck.voice.read_never"
    @Published var question: Question?

    /// *Always* lives where *Read replies* always had its switch, so the two are one.
    var choice: Choice {
        get { Self.choice(always: VoiceOutputState.shared.isEnabled, never: UserDefaults.standard.bool(forKey: Self.key)) }
        set {
            objectWillChange.send()
            UserDefaults.standard.set(newValue == .never, forKey: Self.key)
            VoiceOutputState.shared.isEnabled = newValue == .always
            if newValue == .always { VoiceOutputState.shared.isMuted = false }
        }
    }

    nonisolated static func choice(always: Bool, never: Bool) -> Choice { always ? .always : never ? .never : .spoken }

    enum What: Equatable { case nothing, read, ask }

    nonisolated static func what(_ choice: Choice, muted: Bool, spoken: Bool, personal: Bool, headphones: Bool) -> What {
        guard !muted, choice == .always || (choice == .spoken && spoken) else { return .nothing }
        return personal && !headphones ? .ask : .read
    }

    /// Something only this person hears. iOS does not tell a Bluetooth loudspeaker from headphones.
    static var headphones: Bool {
        let alone: Set<AVAudioSession.Port> = [.headphones, .bluetoothA2DP, .bluetoothLE, .bluetoothHFP]
        return AVAudioSession.sharedInstance().currentRoute.outputs.contains { alone.contains($0.portType) }
    }

    /// An answer is there. True when it is read now, so that nothing else says it.
    @discardableResult
    func answered(_ text: String, mid: String, spoken: Bool, personal: Bool, in vm: AIChatViewModel) -> Bool {
        question = nil
        // Not during a call either: Puck says it there, and the voices would speak at once.
        guard PuckCall.shared.phase == .idle, !text.isEmpty, UIApplication.shared.applicationState != .background, AIChatViewModel.activeSessionId == vm.sessionId,
              NanoMuseVoiceRecorder.shared.phase == .idle else { return false }
        switch Self.what(choice, muted: choice == .always && VoiceOutputState.shared.isMuted, spoken: spoken, personal: personal, headphones: Self.headphones) {
        case .nothing: return false
        case .ask:
            question = Question(session: vm.sessionId ?? "", mid: mid, text: text)
            // After the chat's own "Reply complete".
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 1_500_000_000)
                if self.question?.mid == mid { NanoMuseVoiceOver.say(AppLocalized("The answer is very personal. Read it aloud?")) }
            }
            return false
        case .read:
            read(text, mid: mid, in: vm)
            return true
        }
    }

    /// Whether an answer is being read, or fetched to be read.
    var reading: Bool { NanoMuseVoicePlayer.shared.now?.key.hasPrefix("read:") == true || VoiceOutputState.shared.isReadingAloud }

    /// Reads it, with the server's voice if there is one.
    func read(_ text: String, mid: String, in vm: AIChatViewModel) {
        guard !PuckCall.shared.keepsQuiet() else { return }
        question = nil
        guard NanoMuseServerPlan.shared.plan.voice?.speak == true else { return stand(in: vm, text) }
        vm.stopSpeechForThisSession()
        Task { @MainActor in
            do {
                try await NanoMuseVoicePlayer.shared.read("read:" + mid, text)
            } catch {
                stand(in: vm, text)
            }
        }
    }

    /// The voice chosen on this phone.
    private func stand(in vm: AIChatViewModel, _ text: String) {
        vm.stopSpeechForThisSession()
        vm.nmReadsOnce = true
        defer { vm.nmReadsOnce = false }
        for piece in NanoMuseSpokenText.pieces(text) { vm.speakQueued(piece) }
    }

    func stop() {
        question = nil
        NanoMuseVoicePlayer.shared.stop()
    }
}

/// An answer for a voice of this phone: the words without the marks, and no secrets. The server
/// does the same for its own voice (nanomuse/speech/text.py); this is the short form of it, and
/// rather leaves out too much.
enum NanoMuseSpokenText {
    private static let announced = try? NSRegularExpression(
        pattern: #"(?i)(?:passw(?:or|ö)r?t|kennwort|password|passphrase|passcode|contraseña|mot de passe|пароль|\b\w*code\b|\bcódigo\b|\bкод\b|\bpin\b|\btan\b|密码|密碼|验证码|驗證碼|パスワード|暗証番号|コード|비밀번호|인증번호|코드)"#)
    /// Letters and figures in one: `A7-B9-22`, `Tiger2026!`. Not `16:30`, `2026`, `3D` or `3-Zimmer-Wohnung`.
    private static let mixed = try? NSRegularExpression(
        pattern: #"(?<![\w/.-])(?:(?=[\w!#$%&*+=?@]*\d)(?=[\w!#$%&*+=?@]*[A-Za-z])[\w!#$%&*+=?@]{8,}|(?=[A-Z0-9-]*\d)(?=[A-Z0-9-]*[A-Z])[A-Z0-9]{2,}(?:-[A-Z0-9]{2,})+(?![\w-]))"#)
    private static let digit = try? NSRegularExpression(pattern: #"\d"#)

    static func holdsSecret(_ text: String) -> Bool {
        func has(_ pattern: NSRegularExpression?) -> Bool { pattern?.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) != nil }
        return has(mixed) || (has(announced) && (has(digit) || text.contains(":") || text.contains("：")))
    }

    static func pieces(_ markdown: String) -> [String] {
        let instead = AppLocalized("There is something here that looks like a password or a code. It is in the chat.")
        let parts = NanoMuseMessagePart.split(markdown).filter { $0.kind != .code }.map(\.said)
        var out: [String] = []
        var follows = false
        for part in parts {
            let secret = follows || holdsSecret(part)
            // The code itself may stand in the line after the one that announces it.
            let end = part.last.map { ":：".contains($0) } ?? false
            follows = end && announced?.firstMatch(in: part, range: NSRange(part.startIndex..., in: part)) != nil
            if !secret { out.append(part) } else if out.last != instead { out.append(instead) }
        }
        return out
    }
}
