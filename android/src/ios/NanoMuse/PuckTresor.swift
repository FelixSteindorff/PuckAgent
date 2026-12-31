//
//  PuckTresor.swift
//  Puck
//
//  The password vault as this phone sees it (tresor/README.md): whether a request waits, the
//  pairing with the vault's guard, and the answers. Everything but "does something wait?" is
//  sealed for the guard. A request comes up as a sheet wherever the app is (PuckTresorSheet);
//  "Later" leaves it behind the button under the conversation.
//
//  The agent on this phone has no tool for any of this, on purpose.
//

import SwiftUI
import UIKit

/// A request as it is shown. `text` is what the guard wrote, and what gets signed.
struct PuckTresorRequest: Equatable, Identifiable {
    struct Details: Decodable, Equatable {
        let `guard`: String
        let id: String
        let nonce: String
        let site: String
        let page: String
        let reason: String
        let words: String
        let named: Bool
        let until: Double
        let minutes: Int
    }

    let text: String
    let details: Details
    var id: String { details.id }

    /// Nothing is shown that could not be approved as it stands.
    static func read(_ text: String, from guardId: String, now: Date = Date()) throws -> PuckTresorRequest {
        guard let details = try? JSONDecoder().decode(Details.self, from: Data(text.utf8)),
              !details.id.isEmpty, !details.nonce.isEmpty, !details.site.isEmpty, (1...720).contains(details.minutes) else { throw PuckTresorError("strange_request") }
        guard details.guard == guardId else { throw PuckTresorError("not_the_guard") }
        guard details.until > now.timeIntervalSince1970 else { throw PuckTresorError("too_late") }
        return PuckTresorRequest(text: text, details: details)
    }

    /// For how long, as the web app offers it.
    var choices: [Int] { [15, 30, 60, 120, 240].filter { $0 < details.minutes } + [details.minutes] }

    /// The website letter by letter: `shop.com` and `sh0p.com` sound nearly the same.
    var spelled: String {
        details.site.map { sign -> String in
            switch sign {
            case ".": return AppLocalized("dot")
            case "-": return AppLocalized("hyphen")
            default: return String(sign)
            }
        }.joined(separator: ", ")
    }
}

/// The guard's answer about itself.
struct PuckTresorView: Decodable, Equatable {
    struct Key: Decodable, Equatable, Identifiable {
        let id: String
        let name: String
        var host: String?
        var used: Double?
        /// A connected app's key, and whether it is this phone.
        var device: String?
        var you: Bool?
    }
    struct Pin: Decodable, Equatable { var locked: Bool }
    struct Vault: Decodable, Equatable {
        var open: Bool
        var site: String?
        var locks_in: Double?
    }

    var missing: String
    var pin: Pin?
    var passkeys: [Key]
    var devices: [Key]
    var clients: [Key]
    var web: Bool
    var vault: Vault
    var request: String?

    var me: Key? { clients.first { $0.you == true } }
}

@MainActor
final class PuckTresor: ObservableObject {
    static let shared = PuckTresor()

    @Published private(set) var pairing: PuckTresorPairing?
    @Published private(set) var view: PuckTresorView?
    /// A request waits, whether this phone may see it or not.
    @Published private(set) var waiting = false
    @Published private(set) var request: PuckTresorRequest?
    /// Why the vault could not be read just now.
    @Published private(set) var failure: String?

    private var later: Set<String> = []
    private var answered: Set<String> = []
    private var stamp: Int?
    /// The answer to it is on its way: the sheet waits for what comes of that, whatever a look says.
    private var deciding: String?
    private var looking = false
    private var again = false
    private var watchers: [NSObjectProtocol] = []

    private init() {
        watchers = [NotificationCenter.default.addObserver(forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main) { _ in
            Task { @MainActor in PuckTresor.shared.look() }
        }]
    }

    private var account: String { NanoMuseAccountData.shared.current }

    /// The server, when it has a vault behind it.
    var server: HubDevice? {
        guard let server = NanoMuseServerChat.shared.server, server.actions.contains("tresor.person") else { return nil }
        return server
    }

    // MARK: Learning that something waits

    /// The rooms name since when a request waits (`vault_waits`, 0 when none does).
    func settle() {
        let now = NanoMuseServerRooms.shared.data?.vault_waits ?? 0
        guard now != stamp else { return }
        stamp = now
        look()
    }

    /// Asks the guard, one at a time: when the rooms moved, the app came to the front, a request was opened.
    func look() {
        guard UIApplication.shared.applicationState == .active, NanoMuseCloud.isSignedIn else { return }
        guard !looking else { again = true; return }
        looking = true
        Task { @MainActor in
            await ask()
            looking = false
            if again { again = false; look() }
        }
    }

    private func ask() async {
        guard let server = await reach() else { return clear() }
        do {
            let status = try await NanoMuseHub.shared.call(to: server.id, action: "tresor.status", timeout: 20)
            waiting = status["waiting"] as? Bool == true
            guard waiting, pairing?.complete == true else { return gone() }
            try await refresh()
        } catch {
            // it stays as it was; the next look says more
            failure = Self.words(error)
        }
    }

    /// The server once it can be asked: right after the app opens the connection may still be on its way.
    private func reach() async -> HubDevice? {
        for _ in 0..<20 where !(NanoMuseHub.shared.connected && NanoMuseServerChat.shared.server?.online == true) {
            try? await Task.sleep(nanoseconds: 300_000_000)
        }
        if server != nil { pairing = PuckTresorPairing.load(account) }
        return server
    }

    /// For the page, which shows how the vault stands also while nothing waits.
    func load() async {
        guard await reach() != nil else { failure = Self.words(PuckTresorError("disconnected")); return }
        if pairing?.complete == true { try? await refresh() }
    }

    /// The guard's view of itself, and the request that waits.
    func refresh() async throws {
        do {
            take(try await tell("state"))
            failure = nil
        } catch {
            failure = Self.words(error)
            // a bad connection leaves the sheet where it is
            if Self.over(error) { gone(Self.words(error)) }
            throw error
        }
    }

    private func take(_ now: PuckTresorView) {
        view = now
        guard let text = now.request, let pairing, pairing.complete else {
            waiting = false
            return gone()
        }
        do {
            let next = try PuckTresorRequest.read(text, from: pairing.guardId)
            waiting = !answered.contains(next.id)
            guard waiting else { return gone() }
            if request?.id != next.id { gone() }
            request = next
            if !later.contains(next.id) { PuckTresorPresenter.shared.show(next) }
        } catch {
            failure = Self.words(error)
            gone()
        }
    }

    /// No request is open any more, or none this phone may see.
    private func gone(_ why: String = AppLocalized("The request is no longer open.")) {
        guard let old = request, deciding != old.id else { return }
        request = nil
        guard PuckTresorPresenter.shared.close(old.id) else { return }
        Self.announce(why)
    }

    /// The button under the conversation, also after "Later".
    func open() {
        if let request {
            later.remove(request.id)
            PuckTresorPresenter.shared.show(request)
        } else {
            PuckTresorPresenter.shared.showPage()
        }
    }

    func putOff(_ id: String) {
        later.insert(id)
        guard deciding == id else { return }
        deciding = nil
        look()
    }

    private func clear() {
        gone()
        (pairing, view, waiting, failure) = (nil, nil, false, nil)
    }

    /// Another account, or none. The pairing stays in the keychain under the account it belongs to.
    func forget() {
        clear()
        (later, answered, stamp) = ([], [], nil)
    }

    // MARK: The calls

    private func send(_ body: [String: Any], to key: Data, code: String = "") async throws -> [String: Any] {
        guard let server else { throw PuckTresorError("disconnected") }
        let sealed = try PuckTresorSeal.seal(JSONSerialization.data(withJSONObject: body), for: key, code: code)
        let answer: [String: Any]
        do {
            // opening the vault can take a while
            answer = try await NanoMuseHub.shared.call(to: server.id, action: "tresor.person", args: sealed.message, timeout: 130)
        } catch let error as HubError {
            throw PuckTresorError(error.code)
        }
        // somebody answered who is not the guard this was sealed for
        guard let plain = try? sealed.open(answer), let out = try? JSONSerialization.jsonObject(with: plain) as? [String: Any] else { throw PuckTresorError("not_the_guard") }
        if let code = out["error"] as? String { throw PuckTresorError(code, paired: out["paired"] as? Bool) }
        return out
    }

    private func raw(_ call: String, _ more: [String: Any] = [:]) async throws -> [String: Any] {
        guard let pairing, let key = PuckTresorSeal.unb64(pairing.guardKey) else { throw PuckTresorError("code_needed", paired: false) }
        return try await send(more.merging(["call": call, "client": pairing.client]) { $1 }, to: key)
    }

    private func tell(_ call: String, _ more: [String: Any] = [:]) async throws -> PuckTresorView {
        try Self.read(try await raw(call, more))
    }

    nonisolated static func read(_ answer: [String: Any]) throws -> PuckTresorView {
        guard let data = try? JSONSerialization.data(withJSONObject: answer),
              let view = try? JSONDecoder().decode(PuckTresorView.self, from: data) else { throw PuckTresorError("strange_request") }
        return view
    }

    /// Introduces this phone with the code from the server. The face is asked for before the code
    /// is used, so that a phone that cannot approve does not use it up.
    func pair(code: String, name: String) async throws {
        guard let server else { throw PuckTresorError("disconnected") }
        let made = try PuckTresorKey.make()
        let faces = PuckTresorKey.faces().set
        _ = try await PuckTresorKey.sign(Data("puck-tresor-try".utf8), handle: made.handle, faces: faces, reason: AppLocalized("Try out how you approve logins"))
        let status: [String: Any]
        do {
            status = try await NanoMuseHub.shared.call(to: server.id, action: "tresor.status", timeout: 20)
        } catch let error as HubError {
            throw PuckTresorError(error.code)
        }
        guard let id = status["id"] as? String, let text = status["key"] as? String, let key = PuckTresorSeal.unb64(text) else { throw PuckTresorError("unreachable") }
        // Whoever cannot open this with the code cannot answer it: that proves the key.
        let first = try await send(["call": "pair", "name": name, "client": pairing?.client ?? ""], to: key, code: PuckTresorSeal.tidy(code))
        guard let client = first["client"] as? String else { throw PuckTresorError("strange_request") }
        // An older key of this phone at the same guard counts until the new one is there.
        var new = pairing?.guardId == id ? pairing! : PuckTresorPairing(guardId: id, guardKey: text, client: client)
        (new.guardKey, new.client) = (text, client)
        try new.save(account)
        pairing = new
        let now = try await tell("change", ["what": "device", "name": name, "key": made.key])
        (new.device, new.handle, new.faces) = (now.me?.device, made.handle, faces)
        guard new.complete else { throw PuckTresorError("strange_request") }
        try new.save(account)
        pairing = new
        take(now)
        failure = nil
        look()
    }

    /// Yes takes the face; no does not.
    func decide(_ request: PuckTresorRequest, approve: Bool, minutes: Int) async throws {
        deciding = request.id
        do {
            try await answer(request, approve, minutes)
            deciding = nil
        } catch {
            // the sheet stays to say why, until it is closed
            if !Self.final(error) { deciding = nil }
            throw error
        }
    }

    private func answer(_ request: PuckTresorRequest, _ approve: Bool, _ minutes: Int) async throws {
        var body: [String: Any] = ["id": request.id, "approve": approve]
        if approve {
            guard let pairing, let device = pairing.device, let handle = pairing.handle else { throw PuckTresorError("code_needed", paired: false) }
            let signature = try await PuckTresorKey.sign(PuckTresorSeal.approval(request.text, minutes: minutes), handle: handle, faces: pairing.faces,
                                                         reason: String(format: AppLocalized("Approve the login for %@"), request.details.site))
            body["minutes"] = minutes
            body["proof"] = ["kind": "device", "id": device, "signature": PuckTresorSeal.b64(signature)]
        }
        let answer = try await tell("decide", body)
        answered.insert(request.id)
        PuckTresorPresenter.shared.close(request.id)
        self.request = nil
        waiting = false
        view = answer
        Self.announce(approve ? String(format: AppLocalized("Approved for %@."), request.details.site) : AppLocalized("Refused. Puck does not ask again for this."))
    }

    func lock() async throws {
        _ = try await raw("lock")
        try await refresh()
    }

    /// Takes a browser, an app or a passkey off the guard's list, at once and without a code.
    func remove(_ kind: String, _ key: PuckTresorView.Key) async throws {
        let mine = key.you == true || (kind == "devices" && key.id == pairing?.device)
        let now = try await tell("remove", ["kind": kind, "id": key.id])
        if mine { unpair() } else { take(now) }
    }

    /// Forgets the pairing on this phone only, for when the guard does not know it any more.
    func unpair() {
        PuckTresorPairing.delete(account)
        gone()
        (pairing, view, failure) = (nil, nil, nil)
    }

    // MARK: Words

    /// Said and shown once the sheet has gone: closing it makes VoiceOver say where it is again.
    static func announce(_ text: String) {
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 900_000_000)
            MinisToast.show(text)
            NanoMuseVoiceOver.say(text)
        }
    }

    /// The guard does not know this phone any more, or the key is of no use: only a new code helps.
    nonisolated static func over(_ error: Error) -> Bool {
        guard let error = error as? PuckTresorError else { return false }
        return ["unreadable", "not_the_guard", "face_changed"].contains(error.code) || (error.code == "code_needed" && error.paired == false)
    }

    /// Trying again with the same request is of no use.
    nonisolated static func final(_ error: Error) -> Bool {
        over(error) || ["too_late", "unavailable", "not_confirmed"].contains((error as? PuckTresorError)?.code)
    }

    nonisolated static func words(_ error: Error) -> String {
        let face = BiometricAuth.biometryDisplayName
        let code = (error as? PuckTresorError)?.code ?? (error as? HubError)?.code ?? ""
        switch code {
        case "wrong_code": return AppLocalized("That code is wrong. Check it and try again.")
        case "no_code": return AppLocalized("There is no valid code. A code works once and for ten minutes: have the server show a new one.")
        case "code_needed": return AppLocalized("The vault does not know this iPhone any more. Pair it again with a code from the server.")
        case "unreadable", "not_the_guard": return AppLocalized("This is not the vault you paired this iPhone with, or it was set up anew. If you did not expect that, look at your server first. Otherwise pair the iPhone again with a code from the server.")
        case "too_late": return AppLocalized("The request is no longer open.")
        case "not_confirmed": return AppLocalized("The vault did not accept this iPhone's approval. Pair it again with a code from the server, or answer in the web app.")
        case "unavailable": return AppLocalized("The password manager could not be opened. Is it running, and is the master password still the same?")
        case "unreachable": return AppLocalized("The vault does not answer. Is its container running?")
        case "strange_request": return AppLocalized("The vault sent something this app does not understand, so it is not shown. Update the app, or answer in the web app.")
        case "disconnected", "offline", "timeout": return AppLocalized("Puck Server cannot be reached right now. Please try again later.")
        case "unknown_action", "old_server": return AppLocalized("Your server has no password vault.")
        case "face_cancelled": return AppLocalized("Not confirmed. Nothing was approved.")
        case "face_failed": return String(format: AppLocalized("%@ did not recognise you. Nothing was approved. Try again, or answer in the web app."), face)
        case "face_locked": return String(format: AppLocalized("%@ is blocked after too many tries. Lock the iPhone, unlock it with the passcode, then try again."), face)
        case "face_changed": return String(format: AppLocalized("%@ was set up anew on this iPhone, so its approval no longer counts. Pair the iPhone again with a code from the server."), face)
        case "no_face": return AppLocalized("Set up a passcode and Face ID or Touch ID in the iPhone's settings first. Without them, approve in the web app.")
        case "face_off": return String(format: AppLocalized("%@ is switched off for Puck. Switch it on in the iPhone's settings, under Apps, Puck."), face)
        case "no_enclave", "keychain": return AppLocalized("This iPhone could not keep the key for approving. Make sure a passcode is set. Otherwise approve in the web app.")
        default: return AppLocalized("That did not work.")
        }
    }
}
