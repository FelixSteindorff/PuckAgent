import CryptoKit
import SwiftUI
import XCTest
@testable import Minis

/// Confirming by hand: the bytes of the server, what is shown before a proof, and how it goes wrong.
@MainActor
final class PuckConfirmTests: XCTestCase {
    private var window: UIWindow!
    private var confirm: PuckConfirm { .shared }
    private var calls: [String] = []

    override func setUp() async throws {
        XCTAssertTrue(AccessibilityOn.ready)
        confirm.forget()
        calls = []
    }

    override func tearDown() async throws {
        window?.isHidden = true
        window = nil
        confirm.forget()
        confirm.tell = nil
        confirm.hub = { _, _ in throw PuckTresorError("disconnected") }
        PuckConfirmKept.delete(NanoMuseAccountData.shared.current)
    }

    private func keep(_ kept: PuckConfirmKept) { try? kept.save(NanoMuseAccountData.shared.current) }

    private func bytes(_ text: String) throws -> Data { try XCTUnwrap(PuckTresorSeal.unb64(text)) }

    // MARK: The bytes, made with the server's own puck_proof

    private static let serverKey = #"BD4BS4dJDqEYt81BfoDNb15qEYVwPg1tepd-Fpr9fU6o8gelmqf_ZCOBQvs6gCBbHpwcJSHWsOyQqjxxhrwDLPE"#
    private static let mine = #"-1ICXKpPHFKtBa0_FoBDDDdjxe423_T6jqQZuuwiW3U"#
    private static let body = #"{"call":"step","id":"a1"}"#
    private static let nonce = #"tOEkbW-7FrT6jP3r"#
    private static let sealed = #"40gMJJsogNzlhAU7ScAaRL_bSxys8REOIisyGJkTC4WAPLsHBq2PmTo"#
    private static let answerNonce = #"EOhNjuJcu_8LNI1-"#
    private static let answerData = #"XypnVcNW10OI87b2ZqEzRUteUnCEmrxpXgeLXMbTr0BMlGcE--6-svIVz_fkBw"#
    private static let details = #"{"server": "s", "nonce": "n", "until": 1, "for": "step", "id": "a1", "summary": "Tee für 4,50 €"}"#
    private static let signed = #"cHVjay1jb25maXJtLXN0ZXAKeyJzZXJ2ZXIiOiAicyIsICJub25jZSI6ICJuIiwgInVudGlsIjogMSwgImZvciI6ICJzdGVwIiwgImlkIjogImExIiwgInN1bW1hcnkiOiAiVGVlIGbDvHIgNCw1MCDigqwifQ"#
    private static let key = #"MFkwEwYHKoZIzj0CAQYIKoZIzj0DAQcDQgAECkhGzsSkmBVNCcVYnH-Od_-a3pB9WZxaZFlppDaeZzNk2bzrBPDekne4WV8sCrJ5xGTr3of4GWqz0vbQd_IGfQ"#
    private static let signature = #"MEYCIQC_P1SxJ-wpImiLiZELB8DZ0TnxI-bP3zwMAAoPow1rHQIhANEY10iN8n_CLjV_3rfq7xGhb5ddOYJTOGr7OL9G9Fbj"#

    func testTheSealIsTheServers() throws {
        let sealed = try PuckTresorSeal.seal(Data(Self.body.utf8), for: bytes(Self.serverKey), label: "puck-confirm-1",
                                             with: .init(rawRepresentation: bytes(Self.mine)), nonce: .init(data: bytes(Self.nonce)))
        XCTAssertEqual(sealed.message["data"] as? String, Self.sealed)
        let answer = ["nonce": Self.answerNonce, "data": Self.answerData]
        XCTAssertNoThrow(try sealed.open(answer))
        // what is sealed for the vault does not open here, and the other way round
        let vault = try PuckTresorSeal.seal(Data(Self.body.utf8), for: bytes(Self.serverKey), with: .init(rawRepresentation: bytes(Self.mine)), nonce: .init(data: bytes(Self.nonce)))
        XCTAssertNotEqual(vault.message["data"] as? String, Self.sealed)
        XCTAssertThrowsError(try vault.open(answer))
    }

    func testTheSignedTextIsTheServers() throws {
        let text = PuckTresorSeal.step(Self.details)
        XCTAssertEqual(PuckTresorSeal.b64(text), Self.signed)
        let key = try P256.Signing.PublicKey(derRepresentation: bytes(Self.key))
        XCTAssertTrue(try key.isValidSignature(.init(derRepresentation: bytes(Self.signature)), for: text))
    }

    // MARK: The text of a step

    private func answer(_ change: [String: Any] = [:], nonce: String = "n1", seconds: Double = 300) throws -> [String: Any] {
        let details: [String: Any] = ["server": "s", "nonce": nonce, "until": 1, "for": "step", "id": "a1", "kind": "buy", "summary": "Order the tea",
                                      "amount": "12,50 €", "service": "shop.example", "target": "Buy now", "purpose": "Tea for Sunday"].merging(change) { $1 }
        return ["nonce": nonce, "details": String(decoding: try JSONSerialization.data(withJSONObject: details), as: UTF8.self), "seconds": seconds]
    }

    private func read(_ change: [String: Any] = [:], nonce: String = "n1", seconds: Double = 300) throws -> PuckConfirmText {
        try .read(answer(change, nonce: nonce, seconds: seconds), about: "step", server: "s", card: "a1")
    }

    private func code(_ work: () throws -> Void) -> String? {
        do { try work(); return nil } catch { return (error as? PuckTresorError)?.code }
    }

    func testOnlyTheTextOfThisQuestionIsShown() throws {
        let text = try read(["tresor": ["new": true]])
        XCTAssertEqual(text.step.summary, "Order the tea")
        XCTAssertEqual(text.step.amount, "12,50 €")
        XCTAssertEqual(text.step.place, "shop.example, Buy now")
        XCTAssertFalse(text.step.deletes)
        XCTAssertEqual(code { _ = try read(["id": "a2"]) }, "strange_request")
        XCTAssertEqual(code { _ = try read(["for": "change"]) }, "strange_request")
        XCTAssertEqual(code { _ = try read(["server": "x"]) }, "other_server")
        XCTAssertEqual(code { _ = try PuckConfirmText.read(["nonce": "n"], about: "step", server: "s") }, "strange_request")
        // a new text about the same is the same step, any other word makes another
        XCTAssertEqual(try read(nonce: "n2").step, try read().step)
        XCTAssertNotEqual(try read(["amount": "125,00 €"]).step, try read().step)
        XCTAssertNotEqual(try read(["fingerprint": "other"]).step, try read().step)
    }

    // MARK: The setup

    private func state(_ change: [String: Any] = [:]) -> [String: Any] {
        ["id": "s", "key": Self.serverKey, "active": true, "pin": true, "pin_locked": false, "passkeys": [Any](), "devices": [Any](),
         "later": ["unknown": 1]].merging(change) { $1 }
    }

    func testWhatIsSetUpIsReadAndSaysWhatHelps() throws {
        XCTAssertEqual(try PuckConfirm.read(state()).count, 1)
        XCTAssertThrowsError(try PuckConfirm.read(["id": "s"]))
        let key: [String: Any] = ["id": "p", "name": "Laptop", "host": "puck.example"]
        let only = try PuckConfirm.read(state(["pin": false, "passkeys": [key]]))
        XCTAssertFalse(PuckConfirm.ways(only, nil).pin)
        XCTAssertTrue(PuckConfirm.elsewhere(only).contains("Laptop (puck.example)"))
        XCTAssertTrue(PuckConfirm.elsewhere(only).contains(AppLocalized("To confirm on this iPhone as well, first set a PIN in the web app, under Settings.")))
        XCTAssertFalse(PuckConfirm.ways(try PuckConfirm.read(state(["pin_locked": true])), nil).pin)
        XCTAssertFalse(PuckConfirm.ways(try PuckConfirm.read(state(["damaged": true])), nil).pin)
        let mine = PuckConfirmKept(serverId: "s", serverKey: "k", device: "d", handle: Data([1]))
        let phone: [String: Any] = ["id": "d", "name": "iPhone"]
        XCTAssertTrue(PuckConfirm.ways(try PuckConfirm.read(state(["devices": [phone]])), mine).face)
        XCTAssertFalse(PuckConfirm.ways(try PuckConfirm.read(state()), mine).face, "taken away on another device")
    }

    func testWithoutASetupAPlainYesStays() async throws {
        confirm.hub = { _, _ in self.state(["active": false, "pin": false]) }
        let ask = await confirm.ask("a1")
        XCTAssertNil(ask)
    }

    func testAnotherKeyOfTheServerConfirmsNothing() async throws {
        confirm.tell = { call, _ in self.calls.append(call); return try self.answer() }
        confirm.hub = { _, _ in self.state() }
        let first = await confirm.ask("a1")
        XCTAssertNotNil(first?.text)
        confirm.hub = { _, _ in self.state(["key": "another"]) }
        let ask = await confirm.ask("a1")
        XCTAssertNil(ask?.text)
        XCTAssertEqual(ask?.problem, PuckConfirm.words(PuckTresorError("other_server")))
        XCTAssertEqual(calls, ["step"], "nothing is sent to the other key")
        XCTAssertTrue(confirm.changedServer)
        XCTAssertEqual(confirm.kept?.serverKey, Self.serverKey)
        await confirm.startOver()
        XCTAssertFalse(confirm.changedServer)
    }

    func testAServerThatDoesNotAnswerLeavesNoPlainYes() async throws {
        confirm.tell = { _, _ in throw PuckTresorError("disconnected") }
        confirm.hub = { _, _ in self.state() }
        let ask = await confirm.ask("a1")
        XCTAssertNil(ask?.text)
        XCTAssertFalse(try XCTUnwrap(ask).problem.isEmpty)
    }

    // MARK: The proof

    private func proof(_ text: PuckConfirmText, again: @escaping () async throws -> PuckConfirmText = { throw PuckTresorError("disconnected") },
                       submit: @escaping (PuckConfirmText, [String: Any]) async throws -> Void = { _, _ in }) -> PuckProof {
        PuckProof(text, ways: (true, true), reason: "", again: again, submit: submit)
    }

    func testATextIsRenewedWithoutAWord() async throws {
        let one = proof(try read(), again: { self.calls.append("again"); return try self.read(nonce: "n2") })
        try await one.fresh()
        XCTAssertEqual(calls, [], "it is still good")
        try await one.fresh(now: Date().addingTimeInterval(290))
        XCTAssertEqual(one.text.nonce, "n2")
        XCTAssertEqual(one.failure, "")
        XCTAssertEqual(one.stumbled.count, 0, "the cursor stays")
    }

    func testAnotherPriceIsReadAgainBeforeItCounts() async throws {
        let one = proof(try read(seconds: 5), again: { try self.read(["amount": "125,00 €"], nonce: "n2") }, submit: { _, _ in self.calls.append("sent") })
        await one.pin("a-good-one")
        XCTAssertEqual(calls, [])
        XCTAssertEqual(one.step.amount, "125,00 €")
        XCTAssertEqual(one.failure, PuckConfirm.words(PuckTresorError("changed")))
        XCTAssertFalse(one.over)
        await one.pin("a-good-one")
        XCTAssertEqual(calls, ["sent"], "read again, it can be confirmed")
    }

    func testAWrongPinSaysHowManyTriesAreLeft() async throws {
        var left = 2
        let one = proof(try read(), submit: { _, proof in
            XCTAssertEqual(proof["pin"] as? String, "typed")
            left -= 1
            throw left == 0 ? PuckTresorError("pin_locked") : PuckTresorError("wrong_pin", left: left)
        })
        await one.pin("typed")
        XCTAssertEqual(one.failure, AppLocalized("Wrong PIN. One try is left."))
        XCTAssertEqual(one.stumbled.place, .pin)
        XCTAssertTrue(PuckConfirm.words(PuckTresorError("wrong_pin", left: 3)).contains("3"))
        await one.pin("typed")
        XCTAssertFalse(one.ways.pin)
        XCTAssertTrue(one.ways.face, "the iPhone still can, and frees the PIN again")
        XCTAssertEqual(one.stumbled.count, 2)
        XCTAssertFalse(one.over)
    }

    func testTheProofIsMadeForTheTextThatWasShown() async throws {
        let phone: [String: Any] = ["id": "d", "name": "iPhone"]
        var sent: [String: Any] = [:], signed = Data()
        confirm.hub = { _, _ in self.state(["devices": [phone]]) }
        confirm.tell = { call, body in
            if call == "confirm" { sent = body; XCTAssertEqual(self.confirm.deciding, "a1") }
            return try self.answer()
        }
        keep(PuckConfirmKept(serverId: "s", serverKey: Self.serverKey, device: "d", handle: Data([1])))
        let asked = await confirm.ask("a1")
        let ask = try XCTUnwrap(asked)
        let sign = confirm.sign
        defer { confirm.sign = sign }
        confirm.sign = { data, _, _ in signed = data; return Data([7]) }
        try XCTSkipIf(confirm.kept?.device == nil, "no passcode, no keychain entry")
        let text = try XCTUnwrap(ask.text)
        try await confirm.confirm("a1", text, confirm.faceProof(text, reason: ""))
        XCTAssertEqual(signed, PuckTresorSeal.step(text.details))
        XCTAssertEqual(sent["nonce"] as? String, "n1")
        XCTAssertEqual((sent["proof"] as? [String: Any])?["kind"] as? String, "device")
        XCTAssertNil(confirm.deciding)
    }

    // MARK: Where the password vault confirms

    private let guardKey = P256.KeyAgreement.PrivateKey()

    private func paired(_ id: String = "g", complete: Bool = true) -> PuckTresorPairing {
        var pairing = PuckTresorPairing(guardId: id, guardKey: PuckTresorSeal.b64(guardKey.publicKey.x963Representation), client: "word")
        if complete { (pairing.device, pairing.handle) = ("v1", Data([2])) }
        return pairing
    }

    /// The server names another key for the guard here: it must not be used.
    private func vaultState(_ change: [String: Any] = [:]) -> [String: Any] {
        state(["tresor": ["id": "g", "key": Self.serverKey], "devices": [["id": "v1", "name": "iPhone"]]].merging(change) { $1 })
    }

    /// What the guard reads of a proof.
    private func opened(_ proof: [String: Any]) throws -> [String: Any] {
        XCTAssertEqual(proof["kind"] as? String, "tresor")
        let sealed = try XCTUnwrap(proof["sealed"] as? [String: String])
        XCTAssertEqual(Set(sealed.keys), ["key", "nonce", "data"])
        let sender = try bytes(XCTUnwrap(sealed["key"])), mine = guardKey.publicKey.x963Representation
        let both = try guardKey.sharedSecretFromKeyAgreement(with: .init(x963Representation: sender)).hkdfDerivedSymmetricKey(
            using: SHA256.self, salt: Data(), sharedInfo: Data("puck-confirm-1".utf8) + sender + mine, outputByteCount: 64)
        let there = SymmetricKey(data: both.withUnsafeBytes { Data($0) }.prefix(32))
        let plain = try AES.GCM.open(.init(combined: bytes(XCTUnwrap(sealed["nonce"])) + bytes(XCTUnwrap(sealed["data"]))), using: there)
        return try XCTUnwrap(JSONSerialization.jsonObject(with: plain) as? [String: Any])
    }

    func testAProofForTheVaultIsSealedForItsGuardAndForThisText() async throws {
        var sent: [String: Any] = [:], used: PuckConfirmHere?
        confirm.hub = { _, _ in self.vaultState() }
        confirm.tell = { call, body in if call == "confirm" { sent = body }; return try self.answer() }
        let sign = confirm.sign
        defer { confirm.sign = sign }
        confirm.sign = { _, here, _ in used = here; return Data([7]) }
        _ = try await confirm.load()
        confirm.pairing = paired()
        let text = try await confirm.text("a1")
        try await confirm.confirm("a1", text, confirm.faceProof(text, reason: ""))
        XCTAssertEqual(used?.handle, Data([2]), "the key of the pairing, not the one for confirming")
        let there = try opened(XCTUnwrap(sent["proof"] as? [String: Any]))
        XCTAssertEqual(there["client"] as? String, "word")
        XCTAssertEqual(there["about"] as? String, PuckTresorSeal.b64(Data(SHA256.hash(data: PuckTresorSeal.step(text.details)))))
        XCTAssertEqual((there["proof"] as? [String: Any])?["id"] as? String, "v1")
        try await confirm.confirm("a1", text, ["kind": "pin", "pin": "typed"])
        XCTAssertFalse(String(describing: sent).contains("typed"), "Puck passes on what it cannot read")
        XCTAssertEqual((try opened(XCTUnwrap(sent["proof"] as? [String: Any]))["proof"] as? [String: Any])?["pin"] as? String, "typed")
        // with no pairing nothing is sealed for a key that Puck names
        confirm.pairing = nil
        sent = [:]
        do { try await confirm.confirm("a1", text, ["kind": "pin", "pin": "typed"]); XCTFail("sent") } catch { XCTAssertEqual((error as? PuckTresorError)?.code, "code_needed") }
        XCTAssertTrue(sent.isEmpty)
    }

    func testOnlyAPairedPhoneConfirmsForTheVault() throws {
        let view = try PuckConfirm.read(vaultState())
        let own = PuckConfirmKept(serverId: "s", serverKey: "k", device: "v1", handle: Data([1]))
        XCTAssertFalse(PuckConfirm.ways(view, own).face, "the key for confirming does not count at the vault")
        XCTAssertFalse(PuckConfirm.ways(view, own).pin)
        XCTAssertFalse(PuckConfirm.ways(view, own, paired("another")).face)
        XCTAssertTrue(PuckConfirm.ways(view, nil, paired()) == (true, true))
        XCTAssertTrue(PuckConfirm.ways(view, nil, paired(complete: false)) == (false, true))
        XCTAssertEqual(PuckConfirm.elsewhere(view), PuckConfirm.words(PuckTresorError("code_needed"), vault: true))
        let away = try PuckConfirm.read(vaultState(["tresor_error": "tresor_away"]))
        XCTAssertTrue(PuckConfirm.ways(away, nil, paired()) == (false, false))
        XCTAssertEqual(PuckConfirm.elsewhere(away, paired()), PuckConfirm.words(PuckTresorError("tresor_away")))
        let none = try PuckConfirm.read(vaultState(["pin": false, "devices": [Any]()]))
        XCTAssertEqual(PuckConfirm.elsewhere(none, paired()), PuckConfirm.words(PuckTresorError("tresor_empty")))
    }

    func testEveryWordOfTheVaultHasASentence() {
        let nothing = PuckConfirm.words(PuckTresorError("no such word"))
        let all = ["code_needed", "web_off", "tresor_away", "tresor_changed", "tresor_old", "tresor_empty", "in_tresor", "pin_locked"].map { PuckConfirm.words(PuckTresorError($0), vault: true) }
        XCTAssertFalse(all.contains(nothing))
        XCTAssertEqual(Set(all).count, all.count)
    }

    func testThePageOffersNothingOfItsOwnWhereTheVaultConfirms() async throws {
        confirm.hub = { _, _ in self.vaultState() }
        try await confirm.load()
        let heard = names(try await show(NavigationStack { PuckConfirmPage() }, seconds: 0.8))
        XCTAssertTrue(heard.contains(AppLocalized("On. The password vault confirms this, with:")), "\(heard)")
        XCTAssertTrue(heard.contains(PuckConfirm.words(PuckTresorError("code_needed"), vault: true)), "\(heard)")
        XCTAssertFalse(heard.contains(String(format: AppLocalized("Remove %@"), "PIN")), "\(heard)")
        XCTAssertFalse(heard.contains(AppLocalized("Save PIN")))
    }

    func testTheSettingsLeadThere() async throws {
        let heard = names(try await show(NavigationStack { NanoMuseSettingsHomeView() }, seconds: 0.8))
        let permissions = try XCTUnwrap(heard.firstIndex(of: AppLocalized("Permissions")), "\(heard)")
        XCTAssertEqual(heard[permissions + 1], AppLocalized("Confirm buying and deleting"))
    }

    // MARK: The sheet

    private func leaves(_ object: NSObject, _ depth: Int = 0) -> [NSObject] {
        if depth > 80 || object.accessibilityElementsHidden { return [] }
        if object.isAccessibilityElement { return [object] }
        var children = object.accessibilityElements?.compactMap { $0 as? NSObject } ?? []
        let count = object.accessibilityElementCount()
        if children.isEmpty, count != NSNotFound, count > 0 { children = (0..<count).compactMap { object.accessibilityElement(at: $0) as? NSObject } }
        if children.isEmpty { children = (object as? UIView)?.subviews ?? [] }
        return children.flatMap { leaves($0, depth + 1) }
    }

    private func show<V: View>(_ view: V, seconds: Double = 0.3) async throws -> [NSObject] {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: view)
        window.isHidden = false
        try await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
        window.layoutIfNeeded()
        return leaves(try XCTUnwrap(window.rootViewController?.view))
    }

    private func names(_ all: [NSObject]) -> [String] { all.map { $0.accessibilityLabel ?? "" } }

    func testEverythingIsHeardBeforeTheWaysToConfirm() async throws {
        let text = try read(["command": "rm -r /data/old", "command_cut": true, "folder": "/data", "kind": "destroy", "device": "unknown-id"])
        let view = try PuckConfirm.read(state())
        var answers: [String] = []
        let found = try await show(PuckConfirmSheet(ask: .init(card: "a1", view: view, text: text), confirmed: { answers.append("yes") }, refuse: { answers.append("no") }, later: { answers.append("later") }), seconds: 1.6)
        let heard = names(found)
        let order = [AppLocalized("Delete this for good?"), "Order the tea", AppLocalized("Command") + ": rm -r /data/old",
                     AppLocalized("This is not the whole command: it is longer than 8,000 characters, and only the beginning is shown."), AppLocalized("Folder") + ": /data",
                     AppLocalized("Computer") + ": unknown-id", AppLocalized("Amount on the page") + ": 12,50 €", AppLocalized("Where") + ": shop.example, Buy now",
                     AppLocalized("You asked for") + ": Tea for Sunday", AppLocalized("This counts for this one step only.")]
        XCTAssertEqual(Array(heard.prefix(order.count)), order, "\(heard)")
        XCTAssertTrue(found[0].accessibilityTraits.contains(.header))
        let pin = try XCTUnwrap(heard.firstIndex(of: AppLocalized("Confirm with PIN")), "\(heard)")
        XCTAssertGreaterThan(pin, order.count - 1)
        XCTAssertTrue(found[pin].accessibilityTraits.contains(.notEnabled), "nothing typed yet")
        let no = try XCTUnwrap(heard.firstIndex(of: AppLocalized("Refuse")))
        XCTAssertEqual(heard.last, AppLocalized("Later"))
        XCTAssertGreaterThan(no, pin)
        XCTAssertTrue(found[no].accessibilityActivate())
        XCTAssertEqual(answers, ["no"], "a no takes no proof")
    }

    func testWithoutAWayHereTheSheetSaysWhatHelps() async throws {
        let key: [String: Any] = ["id": "p", "name": "Laptop", "host": "puck.example"]
        let view = try PuckConfirm.read(state(["pin": false, "passkeys": [key]]))
        let heard = names(try await show(PuckConfirmSheet(ask: .init(card: "a1", view: view, text: try read(["amount": ""])), confirmed: {}, refuse: {}, later: {})))
        XCTAssertTrue(heard.contains(PuckConfirm.elsewhere(view)), "\(heard)")
        XCTAssertTrue(heard.contains(AppLocalized("Puck could not read an amount. Look at the page before you confirm.")))
        XCTAssertTrue(heard.contains(AppLocalized("Refuse")))
        XCTAssertFalse(heard.contains(AppLocalized("Confirm with PIN")))
        let broken = names(try await show(PuckConfirmSheet(ask: .init(card: "a1", problem: "Why not"), confirmed: {}, refuse: {}, later: {})))
        XCTAssertEqual(broken, [AppLocalized("This takes a confirmation"), "Why not", AppLocalized("Refuse"), AppLocalized("Later")])
    }

    func testThePageSaysWhatIsSetUpAndNamesWhatIsRemoved() async throws {
        let key: [String: Any] = ["id": "p", "name": "Laptop", "host": "puck.example"]
        confirm.hub = { _, _ in self.state(["passkeys": [key]]) }
        try await confirm.load()
        let heard = names(try await show(NavigationStack { PuckConfirmPage() }, seconds: 0.8))
        XCTAssertTrue(heard.contains(AppLocalized("On. Set up are:")), "\(heard)")
        XCTAssertTrue(heard.contains(String(format: AppLocalized("Remove %@"), "PIN")), "\(heard)")
        XCTAssertTrue(heard.contains(String(format: AppLocalized("Remove %@"), AppLocalized("Passkey") + ": Laptop (puck.example)")), "\(heard)")
    }

    // MARK: The question itself

    func testTheQuestionSaysThatItTakesAConfirmation() throws {
        XCTAssertTrue(try XCTUnwrap(NanoMuseRemoteQuestion(body: ["approval_id": "a", "by_hand": true, "kind": "buy", "amount": "1 €"])).byHand)
        XCTAssertFalse(try XCTUnwrap(NanoMuseRemoteQuestion(body: ["approval_id": "a"])).byHand)
        let row = try JSONDecoder().decode(NanoMuseServerTask.self, from: Data(#"{"id": "a", "title": "t", "kind": "approval", "by_hand": true, "amount": "1 €", "kind_of_step": "buy"}"#.utf8))
        XCTAssertEqual(row.by_hand, true)
    }

    /// The server tells every device that a question is answered, also the one whose proof answered it.
    func testTheSheetIsNotTakenAwayByItsOwnProof() async throws {
        let approvals = NanoMuseRemoteApprovals.shared
        let hand = PuckConfirmAsk(card: "a1", problem: "Why not")
        let answer = Task { await approvals.mirror(.init(id: "server|a1", deviceId: "server", deviceName: "Puck", sessionId: "", risk: .other, wireRisk: "sensitive",
                                                         preview: "Buy", reason: "", grantTarget: nil, timeout: 60, fromServer: true, hand: hand)) }
        while approvals.current?.id != "server|a1" { await Task.yield() }
        confirm.deciding = "a1"
        approvals.settled("server|a1")
        XCTAssertEqual(approvals.current?.id, "server|a1")
        confirm.deciding = nil
        approvals.settled("server|a1")
        guard case .elsewhere = await answer.value else { return XCTFail("answered on another device") }
        XCTAssertNil(approvals.current)
    }
}
