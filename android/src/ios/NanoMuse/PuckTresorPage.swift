//
//  PuckTresorPage.swift
//  Puck
//
//  Connectors, Passwords: pairs this iPhone with the password vault, shows how it stands and who
//  may approve, and takes a lost device off the list. The account, the collection and the PIN are
//  set up in the web app.
//

import SwiftUI
import UIKit

struct PuckTresorPage: View {
    @ObservedObject private var tresor = PuckTresor.shared
    @State private var code = ""
    @State private var name = UIDevice.current.name
    @State private var busy = false
    @State private var note = ""
    @State private var again = false
    @State private var leaving: Leaving?
    @AccessibilityFocusState private var noted: Bool

    private struct Leaving: Identifiable {
        let kind: String
        let key: PuckTresorView.Key
        var id: String { kind + key.id }
    }

    private var paired: Bool { tresor.pairing?.complete == true }

    var body: some View {
        List {
            if !note.isEmpty || tresor.failure != nil {
                Section { Text(note.isEmpty ? tresor.failure ?? "" : note).accessibilityFocused($noted) }
            }
            if !paired || again {
                pairing
            } else if let view = tresor.view {
                state(view)
                ways(view)
                browsers(view)
            } else if tresor.failure == nil {
                Section { ProgressView(AppLocalized("Loading…")) }
            }
            if paired, !again {
                Section {
                    Button(AppLocalized("Pair this iPhone again")) { again = true }
                } footer: {
                    Text(AppLocalized("Needed when Face ID or Touch ID was set up anew, or when the vault was. It takes a code from the server."))
                }
            }
        }
        .navigationTitle(AppLocalized("Passwords"))
        .navigationBarTitleDisplayMode(.inline)
        .task { await tresor.load() }
        .refreshable { await tresor.load() }
        .confirmationDialog(leaving.map(question) ?? "", isPresented: Binding(get: { leaving != nil }, set: { if !$0 { leaving = nil } }), titleVisibility: .visible, presenting: leaving) { one in
            Button(AppLocalized("Remove"), role: .destructive) {
                run(String(format: AppLocalized("Removed: %@"), one.key.name)) { try await tresor.remove(one.kind, one.key) }
            }
            Button(AppLocalized("Cancel"), role: .cancel) {}
        }
    }

    // MARK: Pairing

    @ViewBuilder
    private var pairing: some View {
        Section {
            Text(AppLocalized("Pair this iPhone, and you can approve Puck's requests for a saved login here with Face ID or Touch ID. The web app stays as another way."))
            Text(AppLocalized("On the server, in Puck's folder, run this command. It shows a code that works once, for ten minutes. Type it only here, never into the chat."))
            Text(verbatim: "sudo bash server/tresor-code.sh").monospaced().textSelection(.enabled)
        }
        Section {
            TextField(AppLocalized("Code from the server"), text: $code)
                .textInputAutocapitalization(.characters)
                .autocorrectionDisabled()
                .monospaced()
            TextField(AppLocalized("Name of this iPhone"), text: $name)
            Button(busy ? AppLocalized("One moment…") : AppLocalized("Pair")) {
                run(AppLocalized("This iPhone is paired. It asks you here when Puck needs a login.")) {
                    try await tresor.pair(code: code, name: String(name.trimmingCharacters(in: .whitespaces).prefix(60)))
                    code = ""
                    again = false
                }
            }
            .disabled(busy || PuckTresorSeal.tidy(code).count < 16 || name.trimmingCharacters(in: .whitespaces).isEmpty)
            if again { Button(AppLocalized("Cancel"), role: .cancel) { again = false } }
        } footer: {
            Text(AppLocalized("You are asked for your face or finger once, to try it out. The key for approving stays in this iPhone."))
        }
    }

    // MARK: How it stands

    private func state(_ view: PuckTresorView) -> some View {
        Section {
            Text(standing(view))
            if tresor.request != nil {
                Button(AppLocalized("Answer the request")) { tresor.open() }
            }
            if view.vault.open {
                Button(AppLocalized("Lock now")) { run("") { try await tresor.lock(); NanoMuseVoiceOver.say(AppLocalized("Locked.")) } }.disabled(busy)
            }
        } footer: {
            Text(AppLocalized("The password manager, the collection and the PIN are set up in the web app, under Connections, Passwords. The history is there too."))
        }
    }

    private func standing(_ view: PuckTresorView) -> String {
        if !view.missing.isEmpty { return AppLocalized("Not set up yet. Finish it in the web app.") }
        guard view.vault.open else { return AppLocalized("Locked. Puck asks when it needs a login.") }
        return String(format: AppLocalized("Open for %@. Locks in %d minutes at the latest."), view.vault.site ?? "", Int(((view.vault.locks_in ?? 0) / 60).rounded(.up)))
    }

    private func ways(_ view: PuckTresorView) -> some View {
        Section {
            ForEach(view.devices) { row("devices", $0, mine: $0.id == tresor.pairing?.device) }
            ForEach(view.passkeys) { row("passkeys", $0) }
            if let pin = view.pin { Text(pin.locked ? AppLocalized("PIN, blocked after five wrong tries") : AppLocalized("PIN is set")) }
        } header: {
            Text(AppLocalized("How you approve"))
        } footer: {
            Text(view.web ? AppLocalized("Something lost? Remove it here: that needs no code and works at once.") : AppLocalized("Approving in the web app is switched off. If this iPhone is lost, only a code from the server helps."))
        }
    }

    @ViewBuilder
    private func browsers(_ view: PuckTresorView) -> some View {
        let all = view.clients.filter { $0.device == nil }
        if !all.isEmpty {
            Section(AppLocalized("Connected browsers")) { ForEach(all) { row("clients", $0) } }
        }
    }

    private func row(_ kind: String, _ key: PuckTresorView.Key, mine: Bool = false) -> some View {
        let name = mine ? AppLocalized("This iPhone") + ": " + key.name : kind == "passkeys" ? AppLocalized("Passkey") + ": " + key.name : key.name
        let used = key.used.map { String(format: AppLocalized("Last used %@"), Date(timeIntervalSince1970: $0).formatted(date: .abbreviated, time: .omitted)) }
        return ViewThatFits(in: .horizontal) {
            HStack { text(name, used).fixedSize(); Spacer(); remove(kind, key, name) }
            VStack(alignment: .leading, spacing: 8) { text(name, used); remove(kind, key, name) }
        }
    }

    private func text(_ name: String, _ used: String?) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(name)
            if let used { Text(used).font(.footnote).foregroundStyle(.secondary) }
        }
        .accessibilityElement(children: .combine)
    }

    private func remove(_ kind: String, _ key: PuckTresorView.Key, _ name: String) -> some View {
        Button(AppLocalized("Remove"), role: .destructive) { leaving = Leaving(kind: kind, key: key) }
            .buttonStyle(.borderless)
            .disabled(busy)
            .accessibilityLabel(Text(String(format: AppLocalized("Remove %@"), name)))
    }

    private func question(_ one: Leaving) -> String {
        String(format: AppLocalized("Remove %@? It can then no longer approve or see requests. To add it again you need a code from the server."), one.key.name)
    }

    private func run(_ said: String, _ work: @escaping @MainActor () async throws -> Void) {
        busy = true
        note = ""
        Task { @MainActor in
            do {
                try await work()
                note = said
            } catch {
                note = PuckTresor.words(error)
                if paired, PuckTresor.over(error) { again = true }
            }
            busy = false
            // the question for the face has just closed; VoiceOver lands on what came of it
            try? await Task.sleep(nanoseconds: 700_000_000)
            if !note.isEmpty { noted = true }
        }
    }
}
