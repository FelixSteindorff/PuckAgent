//
//  NanoMuseOldProviders.swift
//  nanoMuse
//
//  Providers live on the server. What an earlier version of this app kept on the phone is handed
//  over once: the server gets what it does not have, is asked whether it has it, and only then
//  the sync in this app ends. Nothing is deleted by that. The entries that stay are listed at the
//  end of the page *Models*, with a button that deletes them here and never on the server.
//

import SwiftUI

/// A provider that is still kept on this iPhone.
struct NanoMuseOldProvider: Identifiable, Equatable {
    enum State: Equatable {
        case has, otherKey, unsure, unused, off, removed, missing, noKey, signIn, thisDevice

        var words: String {
            switch self {
            case .has: return AppLocalized("The server has this provider.")
            case .otherKey: return AppLocalized("The server has this provider, with a different key.")
            case .unsure: return AppLocalized("The server has this provider. Whether its key is the same cannot be told.")
            case .unused: return AppLocalized("The server keeps this provider but cannot use it.")
            case .off: return AppLocalized("Not in use on the server, because it was switched off.")
            case .removed: return AppLocalized("Not handed over: it was removed on the server or on another device.")
            case .missing: return AppLocalized("Not handed over: the server does not have it.")
            case .noKey: return AppLocalized("Not handed over: there is no key for it on this iPhone.")
            case .signIn: return AppLocalized("Not handed over: a sign-in cannot be copied. Sign in again on the page Models.")
            case .thisDevice: return AppLocalized("Not handed over: only this iPhone can reach its address.")
            }
        }
    }

    let id: String
    let label: String
    let address: String
    let state: State
}

extension NanoMuseProviderSync {
    /// What the sign-in was called in nanoMuse's app; it still is where it was made there.
    private static let formerLabel = "nanoMuse Cloud" // puck-brand: keep

    /// Everything kept here except sign-ins on a Puck Server. That is this phone's own, and that
    /// of another iPhone with the same Apple ID: its entry comes through iCloud, its key does not.
    private var old: [ProviderInstance] {
        let servers = Set(way.relayAddresses().map(Self.normalizeBaseURLForId))
        return way.instances().filter { inst in
            inst.id != way.relay()
                && ![NanoMuseCloud.label, Self.formerLabel].contains(inst.label)
                && !servers.contains(Self.normalizeBaseURLForId(inst.customBaseURL ?? ""))
                && !(way.key(inst.id) ?? "").hasPrefix("nm_")
        }
    }

    /// Gives the server the providers it does not have, looks whether they arrived, and ends the
    /// sync of this app. False when something of that was not possible: then nothing has changed
    /// here, and the next sync tries again. What is there already is neither overwritten nor,
    /// when it was removed, brought back.
    func handOver() async -> Bool {
        let account = who
        do {
            let before = try await way.list(0)
            // an older relay would lose a key when this phone's copies go
            guard before["keeps_keys"] as? Bool == true, try await NanoMuseModelsPage.parse(way.page()).on else { return false }
            var sent: [String: String] = [:]
            if before["enabled"] as? Bool ?? true {
                let there = Set(Self.records(before).keys)
                let mine = Set(old.map(\.id))
                for entry in collectSyncable() where mine.contains(entry.instance.id) && entry.instance.isEnabled && !there.contains(entry.syncId) {
                    guard who == account, way.signedIn() else { return false }
                    do {
                        _ = try await way.put(entry.syncId, entry.payload)
                        sent[entry.syncId] = entry.payload["api_key"] as? String ?? ""
                    } catch let error as NanoMuseCloudError where error.status == 400 || error.code == "provider_limit" {
                        continue // not taken: the list says so
                    }
                }
            }
            if !sent.isEmpty {
                let after = Self.records(try await way.list(0))
                for (id, key) in sent {
                    guard let item = after[id], item["deleted"] as? Bool != true, item["api_key"] as? String ?? "" == key else { return false }
                }
            }
            guard who == account, way.signedIn() else { return false }
            retire()
            return true
        } catch {
            return false
        }
    }

    /// What is still kept here, and how each stands on the server; nil when it cannot be asked.
    func leftovers() async -> [NanoMuseOldProvider]? {
        guard retired else { return [] }
        let kept = old
        guard !kept.isEmpty else { return [] }
        guard let reply = try? await way.list(0), reply["keeps_keys"] as? Bool == true,
              let page = try? await NanoMuseModelsPage.parse(way.page()) else { return nil }
        let records = Self.records(reply), used = Set(page.providers.compactMap(\.record))
        return kept.map { inst in
            NanoMuseOldProvider(id: inst.id, label: inst.label, address: Self.hostnameOf(inst.effectiveCustomBaseURL ?? Self.defaultBaseURLOf(inst.providerType)),
                                state: state(inst, records: records, used: used))
        }
    }

    private func state(_ inst: ProviderInstance, records: [String: [String: Any]], used: Set<String>) -> NanoMuseOldProvider.State {
        guard inst.credentialType == .apiKey else { return .signIn }
        guard let id = record(of: inst) else { return .thisDevice }
        let key = (way.key(inst.id) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let item = records[id]
        let gone = item?["deleted"] as? Bool == true
        if used.contains(id) {
            guard let item, !gone else { return .unsure }
            return key.isEmpty || key == item["api_key"] as? String ? .has : .otherKey
        }
        if gone { return .removed }
        if let item { return item["enabled"] as? Bool == false ? .off : .unused }
        if !inst.isEnabled { return .off }
        return key.isEmpty && !inst.allowsEmptyAPIKey ? .noKey : .missing
    }

    /// Deletes them on this iPhone, and through iCloud on the devices with the same Apple ID.
    /// The server is asked once more whether it keeps its keys then; it is told nothing.
    func deleteOld(_ rows: [NanoMuseOldProvider]) async -> Bool {
        guard retired, let reply = try? await way.list(0), reply["keeps_keys"] as? Bool == true else { return false }
        let kept = Set(old.map(\.id))
        for row in rows where kept.contains(row.id) { way.remove(row.id) }
        return true
    }

    private static func records(_ reply: [String: Any]) -> [String: [String: Any]] {
        let items = reply["providers"] as? [[String: Any]] ?? []
        return Dictionary(items.compactMap { item in (item["id"] as? String).map { ($0, item) } }, uniquingKeysWith: { $1 })
    }
}

// MARK: - At the end of the page Models

/// Shown while something is left and the server can say how it stands.
struct NanoMuseOldProvidersSection: View {
    @ObservedObject var models: NanoMuseServerModels
    @Binding var rows: [NanoMuseOldProvider]

    var body: some View {
        Section {
            NavigationLink(AppLocalized("Old providers on this iPhone")) {
                NanoMuseOldProvidersView(models: models, rows: $rows)
            }
        } footer: {
            Text(AppLocalized("Left from an earlier version. They are not used any more."))
        }
    }
}

struct NanoMuseOldProvidersView: View {
    @ObservedObject var models: NanoMuseServerModels
    @Binding var rows: [NanoMuseOldProvider]
    @State private var asks = false
    @State private var busy = false
    @State private var failed = false
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        Form {
            Section {
                Text(AppLocalized("Your server keeps the providers now. These entries and their keys are left from an earlier version and are not used any more."))
                ForEach(rows) { row in
                    VStack(alignment: .leading, spacing: 2) {
                        Text(row.label)
                        if !row.address.isEmpty { Text(row.address).font(.footnote).foregroundStyle(.secondary) }
                        Text(row.state.words).font(.footnote).foregroundStyle(.secondary)
                    }
                    .accessibilityElement(children: .combine)
                }
            }
            Section {
                Button(AppLocalized("Delete these entries and keys"), role: .destructive) { asks = true }
                    .disabled(busy)
            } footer: {
                VStack(alignment: .leading, spacing: 4) {
                    Text(AppLocalized("Nothing changes on the server."))
                    if failed { Text(Self.failure) }
                }
            }
        }
        .navigationTitle(AppLocalized("Old providers on this iPhone"))
        .navigationBarTitleDisplayMode(.inline)
        .alert(AppLocalized("Delete these entries and keys?"), isPresented: $asks) {
            Button(AppLocalized("Delete"), role: .destructive) { delete() }
            Button(AppLocalized("Cancel"), role: .cancel) {}
        } message: {
            Text(AppLocalized("They go on every device with the same Apple ID, also where an older version of Puck still uses them. The server is not affected. A key that only this list has is lost."))
        }
    }

    private static var failure: String { AppLocalized("Not deleted. Your server cannot be reached right now.") }

    private func delete() {
        busy = true
        Task {
            let done = await NanoMuseProviderSync.shared.deleteOld(rows)
            busy = false
            failed = !done
            guard done else { return models.tell(Self.failure) }
            rows = await NanoMuseProviderSync.shared.leftovers() ?? []
            models.tell(AppLocalized("Deleted. Nothing changed on the server."))
            dismiss()
        }
    }
}
