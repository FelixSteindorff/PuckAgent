//
//  PuckOldSecrets.swift
//  Puck
//
//  Variables and tool connections of the agent that ran on this phone. Your server keeps its own; nothing
//  here is used any more. They can hold keys, so they stay until the person deletes them: one page shows
//  what is left, hands out a value on request and deletes it on this iPhone alone.
//

import SwiftUI
import UniformTypeIdentifiers

struct PuckOldSecret: Identifiable, Equatable {
    struct Value: Equatable { var name: String; var text: String }

    /// The entry of the store it is in.
    enum Kind: Equatable { case variable(id: String), connection(id: String) }

    var kind: Kind
    var name: String
    var note = ""
    /// What may be shown openly: the name of a server, or a command.
    var address = ""
    var values: [Value] = []

    var id: String { if case .variable(let id) = kind { return "variable " + id } else { return "connection " + name } }

    @MainActor
    static var all: [PuckOldSecret] {
        EnvVarStore.shared.entries.map { entry in
            PuckOldSecret(kind: .variable(id: entry.id), name: entry.key, note: entry.note,
                          values: EnvVarStore.loadValueSync(forKey: entry.key).map { [Value(name: AppLocalized("Value"), text: $0)] } ?? [])
        } + MCPStore.shared.servers.map(connection)
    }

    @MainActor
    static func connection(_ server: MCPServerConfig) -> PuckOldSecret {
        var out = PuckOldSecret(kind: .connection(id: server.id), name: server.id, note: server.note ?? "")
        if let url = server.url, !url.isEmpty {
            // a key may stand anywhere in it, in the path too
            out.address = URLComponents(string: url)?.host ?? ""
            out.values.append(Value(name: AppLocalized("Whole address"), text: url))
        } else if let command = server.command, !command.isEmpty {
            out.address = command
            if let args = server.args, !args.isEmpty { out.values.append(Value(name: AppLocalized("Arguments"), text: args.joined(separator: " "))) }
        }
        for (name, text) in [server.headers, server.env].flatMap({ ($0 ?? [:]).sorted { $0.key < $1.key } }) { out.values.append(Value(name: name, text: text)) }
        if let secret = MCPOAuthController.clientSecret(server: server.id) { out.values.append(Value(name: AppLocalized("Client secret"), text: secret)) }
        if let tokens = MCPOAuthController.tokens(server: server.id) {
            out.values.append(Value(name: AppLocalized("Access token"), text: tokens.accessToken))
            if let refresh = tokens.refreshToken { out.values.append(Value(name: AppLocalized("Refresh token"), text: refresh)) }
        }
        out.values.removeAll { $0.text.isEmpty }
        return out
    }

    /// Here only. A connection shared with the account stays there and on its other devices.
    @MainActor
    func delete() {
        switch kind {
        case .variable(let id): EnvVarStore.shared.delete(id: id)
        case .connection(let id): MCPStore.shared.delete(id: id)
        }
    }

    // MARK: Connections that came through the account

    /// name → the JSON last applied, as versions before 1.2.0 noted it.
    static let sharedKey = "nanomuse.account.connectors"

    /// Signed out: what the account put here, and its keys, leave with it.
    @MainActor
    static func forgetShared() {
        for name in (UserDefaults.standard.dictionary(forKey: sharedKey) ?? [:]).keys { MCPStore.shared.delete(id: name) }
        UserDefaults.standard.removeObject(forKey: sharedKey)
    }
}

/// The row in the settings, as long as there is something.
struct PuckOldSecretsRow: View {
    @ObservedObject private var variables = EnvVarStore.shared
    @ObservedObject private var connections = MCPStore.shared

    var body: some View {
        if !variables.entries.isEmpty || !connections.servers.isEmpty {
            NanoMuseRowDivider()
            NanoMuseLinkRow(title: PuckOldSecretsView.title) { PuckOldSecretsView() }
        }
    }
}

struct PuckOldSecretsView: View {
    @ObservedObject private var variables = EnvVarStore.shared
    @ObservedObject private var connections = MCPStore.shared
    @State private var asks = false

    static var title: String { AppLocalized("Old variables and connections") }

    var body: some View {
        let all = PuckOldSecret.all
        Form {
            Section {
                Text(all.isEmpty ? AppLocalized("There is nothing left here.")
                    : AppLocalized("Left from an earlier version, when Puck still worked on this iPhone. Nothing uses them any more. Your server has its own."))
            }
            section(AppLocalized("Environment Variables"), all.filter { if case .variable = $0.kind { return true } else { return false } })
            section(AppLocalized("Tool connections"), all.filter { if case .connection = $0.kind { return true } else { return false } })
            if !all.isEmpty {
                Section {
                    Button(AppLocalized("Delete all"), role: .destructive) { asks = true }
                } footer: {
                    Text(AppLocalized("Deleting changes nothing on your server or on other devices."))
                }
            }
        }
        .navigationTitle(Self.title)
        .navigationBarTitleDisplayMode(.inline)
        .alert(AppLocalized("Delete all old variables and connections?"), isPresented: $asks) {
            Button(AppLocalized("Delete"), role: .destructive) { all.forEach { $0.delete() } }
            Button(AppLocalized("Cancel"), role: .cancel) {}
        } message: {
            Text(AppLocalized("Keys and sign-ins kept with them are deleted from this iPhone. One that is nowhere else is lost."))
        }
    }

    @ViewBuilder
    private func section(_ title: String, _ rows: [PuckOldSecret]) -> some View {
        if !rows.isEmpty {
            Section(title) {
                ForEach(rows) { row in
                    NavigationLink { PuckOldSecretView(secret: row) } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(row.name)
                            ForEach([row.address, row.note].filter { !$0.isEmpty }, id: \.self) { Text($0).font(.footnote).foregroundStyle(.secondary) }
                        }
                    }
                }
            }
        }
    }
}

private struct PuckOldSecretView: View {
    var secret: PuckOldSecret
    @State private var shown: Set<String> = []
    @State private var asks = false
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        Form {
            if !secret.address.isEmpty || !secret.note.isEmpty {
                Section { ForEach([secret.address, secret.note].filter { !$0.isEmpty }, id: \.self) { Text($0) } }
            }
            ForEach(secret.values, id: \.name) { value in
                let open = shown.contains(value.name)
                Section(value.name) {
                    // read out when a finger goes there, not by itself
                    Text(open ? value.text : "••••••").font(.body.monospaced())
                        .accessibilityLabel(open ? value.text : AppLocalized("Hidden"))
                    Button(open ? AppLocalized("Hide") : AppLocalized("Show")) { if open { shown.remove(value.name) } else { shown.insert(value.name) } }
                    Button(AppLocalized("Copy")) { copy(value.text) }
                }
            }
            Section {
                Button(AppLocalized("Delete"), role: .destructive) { asks = true }
            } footer: {
                Text(AppLocalized("Deleting changes nothing on your server or on other devices."))
            }
        }
        .navigationTitle(secret.name)
        .navigationBarTitleDisplayMode(.inline)
        .nmOnChange(of: scenePhase) { if $0 != .active { shown = [] } }
        .alert(String(format: AppLocalized("Delete %@?"), secret.name), isPresented: $asks) {
            Button(AppLocalized("Delete"), role: .destructive) {
                secret.delete()
                dismiss()
            }
            Button(AppLocalized("Cancel"), role: .cancel) {}
        } message: {
            Text(AppLocalized("Keys and sign-ins kept with them are deleted from this iPhone. One that is nowhere else is lost."))
        }
    }

    private func copy(_ text: String) {
        UIPasteboard.general.setItems([[UTType.utf8PlainText.identifier: text]], options: [.expirationDate: Date().addingTimeInterval(300)])
        UIAccessibility.post(notification: .announcement, argument: AppLocalized("Copied. It leaves the clipboard after five minutes."))
    }
}
