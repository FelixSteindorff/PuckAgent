//
//  PuckConfirm.swift
//  nanoMuse
//
//  Buying, and deleting for good, can take more than a yes: Face ID or the PIN (docs/sentinel.md,
//  "Confirming by hand"). The server hands out a text about exactly the step that waits; this
//  phone shows it, signs it with a key in the Secure Enclave or sends the PIN with it, and the
//  server checks that. All of it is sealed for the server, so the relay reads no PIN. A no needs
//  nothing. The vault's key, seal and way with a face are used here too (PuckTresorKey,
//  PuckTresorSeal); the key itself is another one, so that either can be removed alone.
//
//  The agent on this phone has no tool for any of this, on purpose.
//

import CryptoKit
import SwiftUI
import UIKit

/// What is set up on the server.
struct PuckConfirmView: Decodable, Equatable {
    struct Key: Decodable, Equatable, Identifiable {
        let id: String
        let name: String
        var host: String?
        var added: Double?
    }

    /// The guard of the password vault, where that one confirms (docs/sentinel.md, "Where the vault confirms").
    struct Vault: Decodable, Equatable {
        let id: String
        let key: String
    }

    let id: String
    let key: String
    var active: Bool
    /// The server cannot read its own setup: nothing can be confirmed.
    var damaged: Bool?
    var pin: Bool
    var pin_locked: Bool
    var passkeys: [Key]
    var devices: [Key]
    /// Set: the PIN, the passkeys and the devices are the vault's, and so is every proof.
    var tresor: Vault?
    /// Why the vault can confirm nothing just now.
    var tresor_error: String?

    var count: Int { (pin ? 1 : 0) + passkeys.count + devices.count }
}

/// A text as the server handed it out, signed as it came, and until when it is good on this phone's clock.
struct PuckConfirmText: Equatable {
    /// What is shown of a step.
    struct Step: Equatable {
        var kind = ""
        var summary = ""
        /// For a command: the whole of it, where it runs, and on which other computer.
        var command = ""
        /// The command is longer than what is shown of it.
        var cut = false
        var folder = ""
        var device = ""
        var amount = ""
        var place = ""
        var purpose = ""
        /// All of it without what is new in every text: two of them are about the same when this is equal.
        fileprivate var whole: NSDictionary = [:]

        var deletes: Bool { kind == "destroy" }
        var title: String { deletes ? AppLocalized("Delete this for good?") : AppLocalized("Buy this?") }
    }

    let nonce: String
    let details: String
    let until: Date
    let step: Step

    /// `asked`: when the server was asked, so that no text is taken for good too long.
    static func read(_ answer: [String: Any], about: String, server: String, card: String? = nil, asked: Date = Date()) throws -> PuckConfirmText {
        guard let nonce = answer["nonce"] as? String, let details = answer["details"] as? String, let seconds = (answer["seconds"] as? NSNumber)?.doubleValue,
              var whole = try? JSONSerialization.jsonObject(with: Data(details.utf8)) as? [String: Any],
              whole["for"] as? String == about, card == nil || whole["id"] as? String == card else { throw PuckTresorError("strange_request") }
        guard whole["server"] as? String == server else { throw PuckTresorError("other_server") }
        whole["nonce"] = nil
        whole["until"] = nil
        func word(_ name: String) -> String { (whole[name] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines) }
        let step = Step(kind: word("kind"), summary: word("summary"), command: word("command"), cut: whole["command_cut"] as? Bool == true, folder: word("folder"), device: word("device"), amount: word("amount"),
                        place: [word("service"), word("target")].filter { !$0.isEmpty }.joined(separator: ", "), purpose: word("purpose"), whole: whole as NSDictionary)
        return PuckConfirmText(nonce: nonce, details: details, until: asked.addingTimeInterval(seconds), step: step)
    }
}

/// What this phone keeps: the server's key as it was the first time, and its own.
struct PuckConfirmKept: PuckKept, Equatable {
    static let place = "confirm"

    var serverId: String
    var serverKey: String
    /// The server's id for this phone's key, and the Secure Enclave's handle on it.
    var device: String?
    var handle: Data?
    var faces: Data?
}

/// What this phone proves with: its own key, or the one it has from its pairing with the vault.
struct PuckConfirmHere: Equatable {
    var device: String?
    var handle: Data?
    var faces: Data?
    /// With the vault: the guard's key and its word for this phone, both from the pairing. Never what Puck says now.
    var guardKey: String?
    var client: String?

    init?(_ view: PuckConfirmView, _ kept: PuckConfirmKept?, _ pairing: PuckTresorPairing?) {
        if let vault = view.tresor {
            guard let pairing, pairing.guardId == vault.id else { return nil }
            (device, handle, faces, guardKey, client) = (pairing.device, pairing.handle, pairing.faces, pairing.guardKey, pairing.client)
        } else {
            (device, handle, faces) = (kept?.device, kept?.handle, kept?.faces)
        }
    }
}

/// A question whose yes takes a proof, ready to be shown.
struct PuckConfirmAsk: Equatable {
    let card: String
    var view: PuckConfirmView?
    var text: PuckConfirmText?
    /// Why it cannot be confirmed here just now.
    var problem = ""
}

@MainActor
final class PuckConfirm: ObservableObject {
    static let shared = PuckConfirm()

    @Published private(set) var view: PuckConfirmView?
    @Published private(set) var kept: PuckConfirmKept?
    /// How this phone is paired with the password vault, if it is.
    @Published var pairing: PuckTresorPairing?
    /// Why the server could not be asked just now.
    @Published private(set) var failure: String?
    /// The proof for this question is on its way: its sheet waits for what comes of that.
    var deciding: String?

    /// Tests stand in for the hub and for the face.
    var hub: (_ action: String, _ args: [String: Any]) async throws -> [String: Any] = PuckConfirm.ask
    var tell: ((_ call: String, _ body: [String: Any]) async throws -> [String: Any])?
    var sign: (_ data: Data, _ here: PuckConfirmHere, _ reason: String) async throws -> Data = { data, here, reason in
        guard let handle = here.handle else { throw PuckTresorError("not_confirmed") }
        return try await PuckTresorKey.sign(data, handle: handle, faces: here.faces, reason: reason)
    }

    private init() {}

    private var account: String { NanoMuseAccountData.shared.current }

    // MARK: The server

    private static func ask(_ action: String, _ args: [String: Any]) async throws -> [String: Any] {
        guard let server = NanoMuseServerChat.shared.server, server.online else { throw PuckTresorError("disconnected") }
        guard server.actions.contains("confirm.person") else { throw PuckTresorError("old_server") }
        do {
            return try await NanoMuseHub.shared.call(to: server.id, action: action, args: args, timeout: 30)
        } catch let error as HubError {
            throw PuckTresorError(error.code)
        }
    }

    nonisolated static func read(_ answer: [String: Any]) throws -> PuckConfirmView {
        guard let data = try? JSONSerialization.data(withJSONObject: answer),
              let view = try? JSONDecoder().decode(PuckConfirmView.self, from: data) else { throw PuckTresorError("strange_request") }
        return view
    }

    @discardableResult
    func load() async throws -> PuckConfirmView {
        kept = PuckConfirmKept.load(account) ?? kept
        pairing = PuckTresorPairing.load(account)
        do {
            let now = try Self.read(try await hub("confirm.status", [:]))
            view = now
            failure = nil
            return now
        } catch {
            failure = Self.words(error)
            throw error
        }
    }

    /// The server's key is remembered the first time. Another one later is never taken over silently:
    /// whoever stands between could have put it there.
    private func known(_ view: PuckConfirmView) throws -> PuckConfirmKept {
        if let kept {
            guard kept.serverId == view.id, kept.serverKey == view.key else { throw PuckTresorError("other_server") }
            return kept
        }
        let new = PuckConfirmKept(serverId: view.id, serverKey: view.key)
        try? new.save(account) // without a passcode it lasts as long as the app runs
        kept = new
        return new
    }

    /// The person knows why the server has another key: begins anew with this one.
    func startOver() async {
        PuckConfirmKept.delete(account)
        kept = nil
        _ = try? await load()
    }

    var changedServer: Bool { kept.map { $0.serverId != view?.id || $0.serverKey != view?.key } == true && view != nil }

    private func send(_ call: String, _ body: [String: Any], _ view: PuckConfirmView) async throws -> [String: Any] {
        let kept = try known(view)
        if let tell { return try await tell(call, body) }
        guard let key = PuckTresorSeal.unb64(kept.serverKey) else { throw PuckTresorError("strange_request") }
        let sealed = try PuckTresorSeal.seal(JSONSerialization.data(withJSONObject: body.merging(["call": call]) { $1 }), for: key, label: "puck-confirm-1")
        let answer = try await hub("confirm.person", sealed.message.filter { $0.key != "pair" })
        guard let plain = try? sealed.open(answer), let out = try? JSONSerialization.jsonObject(with: plain) as? [String: Any] else { throw PuckTresorError("other_server") }
        if let code = out["error"] as? String { throw PuckTresorError(code, left: (out["left"] as? NSNumber)?.intValue) }
        return out
    }

    // MARK: A step

    /// Nil when a plain yes is enough.
    func ask(_ card: String) async -> PuckConfirmAsk? {
        do {
            let view = try await load()
            guard view.active else { return nil }
            guard view.damaged != true else { throw PuckTresorError("damaged") }
            return PuckConfirmAsk(card: card, view: view, text: try await text(card))
        } catch {
            // it is known to take one, the server just does not answer, or answered this
            guard view?.active == true || NanoMuseServerRooms.shared.data?.confirm == true else { return nil }
            return PuckConfirmAsk(card: card, view: view, problem: Self.words(error))
        }
    }

    func text(_ card: String) async throws -> PuckConfirmText {
        guard let view else { throw PuckTresorError("disconnected") }
        let asked = Date()
        return try PuckConfirmText.read(try await send("step", ["id": card], view), about: "step", server: view.id, card: card, asked: asked)
    }

    func confirm(_ card: String, _ text: PuckConfirmText, _ proof: [String: Any]) async throws {
        guard let view else { throw PuckTresorError("disconnected") }
        deciding = card
        defer { deciding = nil }
        _ = try await send("confirm", ["id": card, "nonce": text.nonce, "proof": try given(proof, text, view)], view)
    }

    // MARK: How this phone can confirm

    nonisolated static func ways(_ view: PuckConfirmView?, _ kept: PuckConfirmKept?, _ pairing: PuckTresorPairing? = nil) -> (face: Bool, pin: Bool) {
        // the vault tries a PIN only from who once had its code
        guard let view, view.damaged != true, view.tresor_error == nil, let here = PuckConfirmHere(view, kept, pairing) else { return (false, false) }
        return (here.handle != nil && view.devices.contains { $0.id == here.device }, view.pin && !view.pin_locked)
    }

    func faceProof(_ text: PuckConfirmText, reason: String) async throws -> [String: Any] {
        guard let view, let here = PuckConfirmHere(view, kept, pairing), let device = here.device else { throw PuckTresorError("not_confirmed") }
        let signature = try await sign(PuckTresorSeal.step(text.details), here, reason)
        return ["kind": "device", "id": device, "signature": PuckTresorSeal.b64(signature)]
    }

    /// The proof as the server takes it, or sealed once more for the guard of the vault, for this text only.
    private func given(_ proof: [String: Any], _ text: PuckConfirmText, _ view: PuckConfirmView) throws -> [String: Any] {
        guard view.tresor != nil else { return proof }
        guard let here = PuckConfirmHere(view, kept, pairing), let key = here.guardKey.flatMap(PuckTresorSeal.unb64) else { throw PuckTresorError("code_needed") }
        let about = PuckTresorSeal.b64(Data(SHA256.hash(data: PuckTresorSeal.step(text.details))))
        let body: [String: Any] = ["client": here.client ?? "", "about": about, "proof": proof]
        let sealed = try PuckTresorSeal.seal(JSONSerialization.data(withJSONObject: body), for: key, label: "puck-confirm-1")
        return ["kind": "tresor", "sealed": sealed.message.filter { $0.key != "pair" }]
    }

    /// Why it cannot be done here, and what can.
    nonisolated static func elsewhere(_ view: PuckConfirmView, _ pairing: PuckTresorPairing? = nil) -> String {
        if view.damaged == true { return words(PuckTresorError("damaged")) }
        if let why = view.tresor_error { return words(PuckTresorError(why), vault: true) }
        let vault = view.tresor != nil
        let others = (view.devices + view.passkeys).map { key in key.host.map { "\(key.name) (\($0))" } ?? key.name }
        if view.pin_locked, others.isEmpty { return words(PuckTresorError("pin_locked"), vault: vault) }
        if vault, !view.pin, others.isEmpty { return words(PuckTresorError("tresor_empty")) }
        if let vault = view.tresor, pairing?.guardId != vault.id { return words(PuckTresorError("code_needed"), vault: true) }
        var all = view.pin_locked ? [AppLocalized("The PIN is blocked after five wrong tries.")] : []
        all.append(String(format: AppLocalized("This iPhone cannot confirm it. Use one of these: %@."), others.joined(separator: ", ")))
        if !view.pin, !vault { all.append(AppLocalized("To confirm on this iPhone as well, first set a PIN in the web app, under Settings.")) }
        return all.joined(separator: " ")
    }

    // MARK: The setup

    func begin(_ wish: [String: Any]) async throws -> PuckConfirmText {
        guard let view else { throw PuckTresorError("disconnected") }
        let asked = Date()
        return try PuckConfirmText.read(try await send("begin", wish, view), about: "change", server: view.id, asked: asked)
    }

    func change(_ wish: [String: Any], _ more: [String: Any], _ text: PuckConfirmText, _ proof: [String: Any]?) async throws {
        guard let view else { throw PuckTresorError("disconnected") }
        var body = wish.merging(more) { $1 }
        body["nonce"] = text.nonce
        if let proof { body["proof"] = try given(proof, text, view) }
        let now = try Self.read(try await send("change", body, view))
        if let kept, let mine = kept.device, !now.devices.contains(where: { $0.id == mine }) { try? keep(nil, nil, nil) }
        self.view = now
    }

    /// A new key for this phone. The face is asked for once, to try it out before anything changes.
    func newKey() async throws -> PuckTresorKey.Made {
        let made = try PuckTresorKey.make()
        _ = try await PuckTresorKey.sign(Data("puck-confirm-try".utf8), handle: made.handle, faces: PuckTresorKey.faces().set, reason: AppLocalized("Try out how you confirm"))
        return made
    }

    func changePhone(_ made: PuckTresorKey.Made, _ wish: [String: Any], _ text: PuckConfirmText, _ proof: [String: Any]?) async throws {
        let before = Set((view?.devices ?? []).map(\.id))
        try await change(wish, [:], text, proof)
        guard let new = view?.devices.last(where: { !before.contains($0.id) }) else { throw PuckTresorError("strange_request") }
        try keep(new.id, made.handle, PuckTresorKey.faces().set)
    }

    private func keep(_ device: String?, _ handle: Data?, _ faces: Data?) throws {
        guard var kept else { return }
        (kept.device, kept.handle, kept.faces) = (device, handle, faces)
        self.kept = kept
        try kept.save(account)
    }

    /// Another account, or none. What is kept stays in the keychain under the account it belongs to.
    func forget() { (view, kept, pairing, failure, deciding) = (nil, nil, nil, nil, nil) }

    // MARK: Words

    /// Trying again with the same question is of no use.
    nonisolated static func over(_ error: Error) -> Bool {
        ["too_late", "damaged", "other_server", "not_set_up", "tresor_changed", "tresor_old", "tresor_empty"].contains((error as? PuckTresorError)?.code)
    }

    /// `vault`: the password vault confirms, not what is set up here.
    nonisolated static func words(_ error: Error, vault: Bool = false) -> String {
        let face = BiometricAuth.biometryDisplayName
        let error = error as? PuckTresorError
        switch error?.code ?? "" {
        case "wrong_pin":
            let left = error?.left ?? 0
            return left == 1 ? AppLocalized("Wrong PIN. One try is left.") : String(format: AppLocalized("Wrong PIN. %d tries are left."), left)
        case "pin_locked" where vault: return AppLocalized("The PIN is blocked after five wrong tries. Confirm once with a passkey or the iPhone and it works again, or set a new one in the web app, under Connections, Passwords.")
        case "code_needed": return AppLocalized("The password vault confirms this, and this iPhone is not paired with it. Pair it under Connectors, Passwords, with a code from the server.")
        case "web_off": return AppLocalized("The password vault takes no PIN and no passkey now. Confirm with a paired iPhone.")
        case "tresor_away": return AppLocalized("The password vault does not answer, and it has to confirm this. Is its container running? Nothing was done.")
        case "tresor_changed": return AppLocalized("Another password vault is there than the one this was set up with. If that is right, run nanomuse confirm reset on the server, restart it, and set this up again.")
        case "tresor_old": return AppLocalized("The password vault on this server is older than Puck and cannot do this yet. Update its container.")
        case "tresor_empty": return AppLocalized("Nothing in the password vault can confirm this now. Pair this iPhone under Connectors, Passwords, or set up a PIN or a passkey in the web app, under Connections, Passwords.")
        case "in_tresor": return AppLocalized("The password vault confirms this now. Its PIN, passkeys and phones are changed under Connectors, Passwords, or in the web app.")
        case "face_changed" where vault: return PuckTresor.words(PuckTresorError("face_changed"))
        case "pin_locked": return AppLocalized("The PIN is blocked after five wrong tries. Confirm once with a passkey or the iPhone and it works again. Without either, run nanomuse confirm reset on the server.")
        case "weak_pin": return AppLocalized("Choose a PIN with at least six characters that is not a simple row such as 123456 or 111111.")
        case "not_confirmed": return AppLocalized("The server did not accept this confirmation. Nothing was done.")
        case "too_late", "not_set_up": return AppLocalized("This is no longer open, or the time was up. Nothing was done.")
        case "changed": return AppLocalized("The step has changed in the meantime. Nothing was confirmed. Read it again from the top.")
        case "too_many": return AppLocalized("There are twenty of these already. Remove one first.")
        case "damaged": return AppLocalized("The setup on the server is damaged. Buying and deleting for good stay locked. Run nanomuse confirm reset on the server, restart it, and set this up again.")
        case "other_server", "unreadable": return AppLocalized("Your server shows another key than the one this iPhone remembers, so nothing is confirmed. If you did not set the server up anew, look at it first. Otherwise set this up again.")
        case "strange_request": return AppLocalized("The server sent something this app does not understand, so nothing is confirmed. Update the app, or answer in the web app.")
        case "old_server", "unknown_action": return AppLocalized("Your server needs an update for this.")
        case "face_changed": return String(format: AppLocalized("%@ was set up anew on this iPhone, so it no longer confirms anything here. Use the PIN, and add this iPhone again."), face)
        case "face_failed": return String(format: AppLocalized("%@ did not recognise you. Nothing was confirmed."), face)
        case "face_cancelled": return AppLocalized("Not confirmed. Nothing was done.")
        case "no_face": return AppLocalized("Set up a passcode and Face ID or Touch ID in the iPhone's settings first. Without them, use a PIN.")
        case "no_enclave", "keychain": return AppLocalized("This iPhone could not keep the key for confirming. Make sure a passcode is set, or use a PIN.")
        default: return PuckTresor.words(error ?? PuckTresorError(""))
        }
    }
}
