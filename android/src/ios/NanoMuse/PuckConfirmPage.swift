//
//  PuckConfirmPage.swift
//  nanoMuse
//
//  Where Face ID and the PIN for buying and deleting for good are set up, changed and taken away.
//  The first one needs nothing; every change after that takes one that is there already. A passkey
//  is made in a browser.
//

import SwiftUI
import UIKit

struct PuckConfirmPage: View {
    @ObservedObject private var confirm = PuckConfirm.shared
    @State private var name = UIDevice.current.name
    @State private var pin = ""
    @State private var again = ""
    @State private var busy = false
    @State private var note = ""
    @State private var asked: Change?
    /// Offered once this iPhone is added and there is no PIN.
    @State private var offering = false
    @State private var offer = false
    @AccessibilityFocusState private var focus: Place?

    private enum Place: Hashable { case note, pin }

    /// A change that waits for its proof.
    private struct Change: Identifiable {
        let id = UUID()
        let about: String
        let proof: PuckProof
    }

    private var face: String { BiometricAuth.biometryDisplayName }

    var body: some View {
        List {
            if !note.isEmpty { Section { Text(note).accessibilityFocused($focus, equals: .note) } }
            if confirm.changedServer {
                Section {
                    Text(PuckConfirm.words(PuckTresorError("other_server")))
                    Button(AppLocalized("Set up anew")) { Task { await confirm.startOver() } }
                }
            } else if let view = confirm.view {
                standing(view)
                if view.tresor != nil, view.damaged != true { vault(view) } else if view.damaged != true {
                    if view.active, !able(view) { Section { Text(PuckConfirm.elsewhere(view, confirm.pairing)) } } else {
                        if !here(view) { phone }
                        pinSection(view)
                    }
                    if PuckTresor.shared.server != nil {
                        Section { Text(AppLocalized("The PIN, passkeys and phones of the password vault can confirm this as well, so that you need only one PIN. Switch that on in the web app, under Settings, Sentinel.")) }
                    }
                }
            } else {
                Section { if let failure = confirm.failure { Text(failure) } else { ProgressView(AppLocalized("Loading…")) } }
            }
        }
        .navigationTitle(AppLocalized("Confirm buying and deleting"))
        .navigationBarTitleDisplayMode(.inline)
        .task { _ = try? await confirm.load() }
        .refreshable { _ = try? await confirm.load() }
        .sheet(item: $asked) { one in
            PuckConfirmFrame(title: AppLocalized("Confirm the change"), later: { asked = nil }) { ready, focus in
                Text(one.about).font(.title3.bold())
                Text(AppLocalized("This takes one of the ways that are set up already.")).foregroundStyle(.secondary)
                PuckProve(proof: one.proof, ready: ready, focus: focus)
                Button { asked = nil } label: { PuckWideText(AppLocalized("Cancel")) }.buttonStyle(.bordered).controlSize(.large)
            }
        }
        .alert(AppLocalized("Set a PIN as well?"), isPresented: $offer) {
            Button(AppLocalized("Set a PIN")) { offering = false; land(.pin) }
            Button(AppLocalized("Not now"), role: .cancel) { offering = false; land(.note) }
        } message: {
            Text(String(format: AppLocalized("If %@ is set up anew on this iPhone, it can no longer confirm anything here. Without a PIN, only a command on the server helps then."), face))
        }
    }

    private func here(_ view: PuckConfirmView) -> Bool { PuckConfirm.ways(view, confirm.kept, confirm.pairing).face }

    private func able(_ view: PuckConfirmView) -> Bool {
        let ways = PuckConfirm.ways(view, confirm.kept, confirm.pairing)
        return ways.face || ways.pin
    }

    // MARK: What there is

    private func standing(_ view: PuckConfirmView) -> some View {
        Section {
            Text(view.damaged == true ? PuckConfirm.words(PuckTresorError("damaged")) : view.tresor != nil ? AppLocalized("On. The password vault confirms this, with:") : view.active ? AppLocalized("On. Set up are:") : AppLocalized("Off. A yes in the app is enough."))
            if view.damaged != true {
                ForEach(view.devices) { row(view, "devices", $0.id, $0.id == PuckConfirmHere(view, confirm.kept, confirm.pairing)?.device ? AppLocalized("This iPhone") + ": " + $0.name : $0.name) }
                ForEach(view.passkeys) { one in row(view, "passkeys", one.id, AppLocalized("Passkey") + ": " + one.name + (one.host.map { " (\($0))" } ?? "")) }
                if view.pin { row(view, "pin", "", view.pin_locked ? AppLocalized("PIN, blocked after five wrong tries") : "PIN") }
            }
        } footer: {
            Text(AppLocalized("Before Puck buys something or deletes something of yours for good, it can ask for Face ID, a passkey or a PIN and not only for a yes. Set up once, it holds on every device.")
                + "\n\n" + AppLocalized("If everything is lost: run nanomuse confirm reset on the server and restart it."))
        }
    }

    private func row(_ view: PuckConfirmView, _ kind: String, _ id: String, _ name: String) -> some View {
        ViewThatFits(in: .horizontal) {
            HStack { Text(name).fixedSize(); Spacer(); remove(view, kind, id, name) }
            VStack(alignment: .leading, spacing: 8) { Text(name); remove(view, kind, id, name) }
        }
    }

    @ViewBuilder
    private func remove(_ view: PuckConfirmView, _ kind: String, _ id: String, _ name: String) -> some View {
        // what belongs to the vault is changed there
        if view.tresor == nil, able(view) {
            Button(AppLocalized("Remove"), role: .destructive) {
                let about = view.count == 1 ? AppLocalized("Remove %@? Nothing is left then, and a yes in the app is enough again.") : AppLocalized("Remove %@?")
                start(["what": "remove", "kind": kind, "id": id], String(format: about, name), said: String(format: AppLocalized("Removed: %@"), name))
            }
            .buttonStyle(.borderless)
            .disabled(busy)
            .accessibilityLabel(Text(String(format: AppLocalized("Remove %@"), name)))
        }
    }

    /// Where the vault confirms, nothing is set up here.
    private func vault(_ view: PuckConfirmView) -> some View {
        Section {
            if !able(view) { Text(PuckConfirm.elsewhere(view, confirm.pairing)) }
            NavigationLink(AppLocalized("Passwords")) { PuckTresorPage() }
        } footer: {
            Text(AppLocalized("These belong to the password vault and are changed there. To no longer use it for this, open the web app: Settings, Sentinel."))
        }
    }

    // MARK: What can be added

    private var phone: some View {
        Section {
            TextField(AppLocalized("Name of this iPhone"), text: $name)
            Button(busy ? AppLocalized("One moment…") : String(format: AppLocalized("Confirm with %@ on this iPhone"), face)) { addPhone() }
                .disabled(busy || name.trimmingCharacters(in: .whitespaces).isEmpty)
        } footer: {
            Text(AppLocalized("You are asked for your face or finger once, to try it out. The key for confirming stays in this iPhone."))
        }
    }

    private func pinSection(_ view: PuckConfirmView) -> some View {
        Section {
            SecureField(view.pin ? AppLocalized("New PIN") : "PIN", text: $pin).accessibilityFocused($focus, equals: .pin)
            SecureField(AppLocalized("The PIN again"), text: $again)
            Button(AppLocalized("Save PIN")) { setPin(view) }.disabled(busy || pin.isEmpty || again.isEmpty)
        } footer: {
            Text(AppLocalized("At least six characters, letters allowed. Type it only here, never into the chat: Puck never asks for it there."))
        }
        .textInputAutocapitalization(.never)
        .autocorrectionDisabled()
    }

    private func addPhone() {
        let name = String(name.trimmingCharacters(in: .whitespaces).prefix(60))
        run {
            let made = try await confirm.newKey()
            let wish: [String: Any] = ["what": "device", "name": name, "key": made.key]
            try await go(wish, String(format: AppLocalized("Add this iPhone: %@?"), name), said: AppLocalized("This iPhone now confirms.")) { try await confirm.changePhone(made, wish, $0, $1) } then: {
                guard confirm.view?.pin == false else { return }
                offering = true
                Task { @MainActor in
                    // no alert comes up while the sheet of the proof is still closing
                    try? await Task.sleep(nanoseconds: 800_000_000)
                    offer = true
                }
            }
        }
    }

    private func setPin(_ view: PuckConfirmView) {
        guard pin == again else { return tell(AppLocalized("The two PINs differ.")) }
        let new = pin
        start(["what": "pin"], view.pin ? AppLocalized("Replace the PIN?") : AppLocalized("Add a PIN?"), ["pin": new], said: AppLocalized("PIN is set")) { (pin, again) = ("", "") }
    }

    // MARK: How a change goes

    private func start(_ wish: [String: Any], _ about: String, _ more: [String: Any] = [:], said: String, then: @escaping () -> Void = {}) {
        run { try await go(wish, about, said: said, { try await confirm.change(wish, more, $0, $1) }, then: then) }
    }

    /// The first one at once, any other after a proof.
    private func go(_ wish: [String: Any], _ about: String, said: String, _ send: @escaping (PuckConfirmText, [String: Any]?) async throws -> Void, then: @escaping () -> Void) async throws {
        let view = try await confirm.load()
        let text = try await confirm.begin(wish)
        guard view.active else {
            try await send(text, nil)
            then()
            return tell(said)
        }
        asked = Change(about: about, proof: PuckProof(text, ways: PuckConfirm.ways(view, confirm.kept, confirm.pairing), reason: about, again: { try await confirm.begin(wish) }, submit: {
            try await send($0, $1)
            asked = nil
            then()
            tell(said)
        }))
    }

    private func run(_ work: @escaping @MainActor () async throws -> Void) {
        busy = true
        note = ""
        Task { @MainActor in
            do { try await work() } catch { tell(PuckConfirm.words(error)) }
            busy = false
        }
    }

    private func tell(_ words: String) {
        note = words
        if !offering { land(.note) }
    }

    private func land(_ place: Place) {
        Task { @MainActor in
            // a sheet or the question for the face has just closed
            try? await Task.sleep(nanoseconds: 700_000_000)
            focus = place
        }
    }
}
