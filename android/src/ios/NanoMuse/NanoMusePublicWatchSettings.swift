import SwiftUI

struct NanoMusePublicWatchSettings: View {
    @ObservedObject private var watches = NanoMusePublicWatches.shared
    @ObservedObject private var locks = SessionLockStore.shared
    @State private var kind = "github_repo"
    @State private var target = ""
    @State private var scholar: NanoMuseWatchRow?
    @State private var failed = false

    private static let kinds = ["github_repo", "github_user", "research_author", "research_work", "research_topic", "feed"]
    private func name(_ kind: String) -> String {
        switch kind {
        case "github_repo": return AppLocalized("GitHub repository")
        case "github_user": return AppLocalized("GitHub account")
        case "research_author": return AppLocalized("Researcher (OpenAlex or ORCID)")
        case "research_work": return AppLocalized("Paper (DOI)")
        case "research_topic": return AppLocalized("Research topic")
        case "scholar_profile": return "Google Scholar"
        default: return "RSS / Atom"
        }
    }
    private func hint(_ kind: String) -> String {
        switch kind {
        case "github_repo": return "owner/repository"
        case "github_user": return "https://github.com/…"
        case "research_author": return "A… / ORCID"
        case "research_work": return "10.…/…"
        case "research_topic": return AppLocalized("Research topic")
        default: return "https://…"
        }
    }
    private func origin(_ row: NanoMuseWatchRow) -> String {
        switch row.origin {
        case "recurring": return AppLocalized("Mentioned more than once")
        case "chat": return AppLocalized("From your chat")
        case "connected": return AppLocalized("From a connected source")
        default: return AppLocalized("Added by you")
        }
    }
    private func name(status: String) -> String {
        switch status {
        case "suggested": return AppLocalized("Suggested sources")
        case "active": return AppLocalized("Following")
        default: return AppLocalized("Paused")
        }
    }

    var body: some View {
        Form {
            if locks.appIsLocked {
                Text(AppLocalized("Sources unavailable."))
            } else if let obstacle = watches.obstacle {
                Section {
                    Text(obstacle.words)
                    Button(AppLocalized("Try again")) { Task { await watches.load() } }
                }
            } else if !watches.loaded {
                ProgressView().accessibilityLabel(Text(AppLocalized("Loading…")))
            } else {
                Section {
                    Toggle(AppLocalized("Follow public sources"), isOn: Binding(get: { watches.enabled }, set: { edit(["enabled": $0]) }))
                        .tint(NanoMuseTones.action)
                } footer: {
                    Text(AppLocalized("Your server follows these sources for all your devices. The first check sets a baseline. Suggestions wait for your confirmation."))
                }
                ForEach(["suggested", "active", "paused"], id: \.self) { status in
                    let items = watches.rows.filter { $0.status == status }
                    if !items.isEmpty {
                        Section { ForEach(items) { row in rowView(row) } } header: { Text(name(status: status)) }
                    }
                }
                if watches.enabled {
                    Section {
                        Picker(AppLocalized("Source"), selection: $kind) {
                            ForEach(Self.kinds, id: \.self) { k in Text(name(k)).tag(k) }
                        }
                        field(kind, $target)
                        Button(AppLocalized("Add")) {
                            let given = target
                            Task { if await change(["kind": kind, "target": given]) { target = "" } }
                        }.disabled(target.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    } header: { Text(AppLocalized("Add a source")) }
                }
            }
            if !watches.kept.isEmpty, !locks.appIsLocked {
                Section {
                    ForEach(watches.kept) { row in
                        VStack(alignment: .leading, spacing: 5) {
                            Text(row.label).font(.body).textSelection(.enabled)
                            Text(name(row.kind)).font(.footnote).foregroundStyle(.secondary)
                            Button(AppLocalized("Remove"), role: .destructive) { watches.forget(row) }.buttonStyle(.borderless)
                                .accessibilityLabel(Text(AppLocalized("Remove") + ", " + row.label))
                        }.padding(.vertical, 3)
                    }
                } header: {
                    Text(AppLocalized("Only on this iPhone"))
                } footer: {
                    Text(AppLocalized("Your server does not have these yet, and nobody checks them meanwhile. It follows up to 16 sources at once; the app offers them again by itself."))
                }
            }
        }
        .disabled(watches.busy)
        .navigationTitle(AppLocalized("Public sources"))
        .task { await watches.load() }
        .sheet(item: $scholar) { row in
            NanoMuseScholarBinding { bindingKind, verified in
                let ok = await watches.edit(["watch_id": row.id, "action": "confirm", "kind": bindingKind, "target": verified])
                if ok { scholar = nil }
                return ok
            }
        }
        .alert(AppLocalized("Check the source and try again."), isPresented: $failed) { Button(AppLocalized("OK")) {} }
    }

    @ViewBuilder private func rowView(_ row: NanoMuseWatchRow) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(row.label).font(.body).textSelection(.enabled)
            Text(name(row.kind) + " · " + origin(row)).font(.footnote).foregroundStyle(.secondary)
            if row.unavailable { Text(AppLocalized("Source unavailable. Will retry.")).font(.footnote).foregroundStyle(.secondary) }
            if let checked = row.lastChecked {
                HStack(spacing: 4) {
                    Text(AppLocalized("Last checked"))
                    Text(checked, style: .relative)
                }.font(.caption).foregroundStyle(.secondary).accessibilityElement(children: .combine)
            }
            HStack(spacing: 18) {
                if row.status == "suggested" {
                    step(AppLocalized("Follow"), row) {
                        if row.kind == "scholar_profile" { scholar = row } else { edit(["watch_id": row.id, "action": "confirm"]) }
                    }.disabled(!watches.enabled)
                } else if row.status == "paused" {
                    step(AppLocalized("Resume"), row) { edit(["watch_id": row.id, "action": "resume"]) }.disabled(!watches.enabled)
                } else {
                    step(AppLocalized("Pause"), row) { edit(["watch_id": row.id, "action": "pause"]) }
                }
                step(AppLocalized("Remove"), row, role: .destructive) { edit(["watch_id": row.id, "action": "dismiss"]) }
            }.buttonStyle(.borderless)
        }.padding(.vertical, 3)
    }

    /// VoiceOver hears which source a button is about.
    private func step(_ title: String, _ row: NanoMuseWatchRow, role: ButtonRole? = nil, _ act: @escaping () -> Void) -> some View {
        Button(title, role: role, action: act).accessibilityLabel(Text(title + ", " + row.label))
    }
    private func field(_ type: String, _ value: Binding<String>) -> some View {
        TextField(hint(type), text: value).textInputAutocapitalization(.never).autocorrectionDisabled()
    }
    private func edit(_ fields: [String: Any]) { Task { await change(fields) } }

    /// The list moves under VoiceOver when an entry changes its section: say where it is now.
    @discardableResult
    private func change(_ fields: [String: Any]) async -> Bool {
        let ok = await watches.edit(fields)
        if !ok {
            if watches.obstacle == nil { failed = true }
        } else if let id = fields["watch_id"] as? String, let row = watches.rows.first(where: { $0.id == id }) {
            NanoMuseQuietly.say(row.label + ", " + name(status: row.status))
        }
        return ok
    }
}

private struct NanoMuseScholarBinding: View {
    let confirm: (String, String) async -> Bool
    @State private var byPaper = false
    @State private var value = ""
    @State private var invalid = false
    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Picker(AppLocalized("Source"), selection: $byPaper) {
                        Text(AppLocalized("Researcher (OpenAlex or ORCID)")).tag(false)
                        Text(AppLocalized("Paper (DOI)")).tag(true)
                    }
                    TextField(byPaper ? "10.…/…" : "A… / ORCID", text: $value)
                        .textInputAutocapitalization(.never).autocorrectionDisabled()
                    Button(AppLocalized("Follow")) {
                        Task { invalid = !(await confirm(byPaper ? "research_work" : "research_author", value)) }
                    }.disabled(value.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    if invalid { Text(AppLocalized("Check the source and try again.")).foregroundStyle(.secondary) }
                } footer: {
                    Text(AppLocalized("Enter a verified researcher ID or a paper DOI for this profile."))
                }
            }.navigationTitle("Google Scholar")
        }
    }
}
