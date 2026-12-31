//
//  NanoMuseDataControls.swift
//  nanoMuse
//
//  Data controls for a Puck Server account: what goes between the person's devices, and one
//  delete for what the relay keeps of the account beside that (the record, relay 0.29).
//  Nothing is collected to train models, so there is no switch for it.
//  Android: ui/cloud/DataControlsScreen.kt.
//

import SwiftUI

struct NanoMuseDataControlsView: View {
    @State private var info: NanoMuseRelayMedia.Contribute?
    @State private var loading = false
    @State private var busy = false
    @State private var message: String?
    @State private var confirmDelete = false
    @Environment(\.openURL) private var openURL

    var body: some View {
        Form {
            // C7: the conversations shared between the account's devices (NanoMuseSyncSettings.swift).
            NanoMuseSyncSection()
            if !NanoMuseCloud.isSignedIn {
                Section {
                    Text(AppLocalized("Sign in to Puck Server to use it."))
                        .foregroundStyle(.secondary)
                }
            } else {
                Section {
                    if let info, !info.privacyURL.isEmpty, let url = URL(string: info.privacyURL) {
                        Button {
                            openURL(url)
                        } label: {
                            Label(AppLocalized("Privacy policy"), systemImage: "doc.text")
                        }
                    }
                    Text(AppLocalized("Puck does not collect your chats to train models."))
                        .foregroundStyle(.secondary)
                }

                Section {
                    Button(role: .destructive) {
                        confirmDelete = true
                    } label: {
                        Label(AppLocalized("Delete saved records"), systemImage: "trash")
                    }
                    .disabled(busy || loading)
                } footer: {
                    Text(AppLocalized("Removes saved records for this account from the server."))
                }

                if let message {
                    Section {
                        Text(message).font(.footnote).foregroundStyle(.secondary)
                    }
                }
            }
        }
        .navigationTitle(AppLocalized("Data controls"))
        .navigationBarTitleDisplayMode(.inline)
        .overlay {
            if loading && info == nil {
                ProgressView()
            }
        }
        .confirmationDialog(AppLocalized("Delete saved records"), isPresented: $confirmDelete, titleVisibility: .visible) {
            Button(AppLocalized("Delete"), role: .destructive) { deleteSamples() }
            Button(AppLocalized("Cancel"), role: .cancel) {}
        } message: {
            Text(AppLocalized("Your saved records will be removed from the server. This cannot be undone."))
        }
        .task { await load() }
    }

    private func load() async {
        guard NanoMuseCloud.isSignedIn else { return }
        loading = true
        defer { loading = false }
        do {
            let c = try await NanoMuseRelayMedia.contribute()
            info = c
        } catch {
            message = NanoMuseCloud.describe(error)
        }
    }

    private func deleteSamples() {
        busy = true
        Task { @MainActor in
            defer { busy = false }
            do {
                if info?.on == true {
                    // a relay from before 0.38 would go on keeping them
                    try await NanoMuseRelayMedia.stopContributing()
                }
                _ = try await NanoMuseRelayMedia.deleteSamples()
                message = AppLocalized("Saved records deleted.")
                if var c = info {
                    c.on = false
                    c.samples = 0
                    if var r = c.record {
                        r.turns = 0
                        r.own = 0
                        r.files = 0
                        r.mediaBytes = 0
                        c.record = r
                    }
                    info = c
                }
            } catch {
                message = NanoMuseCloud.describe(error)
            }
        }
    }
}
