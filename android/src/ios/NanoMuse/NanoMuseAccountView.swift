import SwiftUI

/// The sections of the account page under the identity line, in the order of the Android
/// account screen: the password, the devices holding a key, the operator's limit when there is
/// one, with the ways on when it is nearly used, what was used by kind and by model, the
/// account's timeline.
/// Lives inside `NanoMuseCloudView`'s `Form`, which adds the links and the ways out below.
/// Everything comes from the relay each time the page opens; nothing of it is kept on the phone.
struct NanoMuseAccountSections: View {
    /// The parent's view of the balance, refreshed together with the sheet.
    @Binding var account: NanoMuseCloudAccount?

    @State private var sheet: NanoMuseSheet?
    @State private var sessions: [NanoMuseSession] = []
    @State private var events: [NanoMuseEvent] = []
    @State private var error: String?
    @State private var usageScope = 0

    var body: some View {
        Group {
            passwordSection
            sessionsSection
            limitSection
            usageSection
            if !events.isEmpty { timelineSection }
        }
        .task { await load() }
    }

    // MARK: - The operator's limit

    @ViewBuilder
    private var limitSection: some View {
        if let sheet {
            if sheet.offersModels, let spend = sheet.spend, let used = spend.limitUsed {
                Section {
                    VStack(alignment: .leading, spacing: 6) {
                        ProgressView(value: Double(used), total: 100)
                            .accessibilityHidden(true)
                        Text(String(format: AppLocalized("The operator of this server set a limit for your account. %d%% of it is used."), used))
                            .font(.subheadline)
                    }
                    .padding(.vertical, 4)
                    if spend.low { waysOn }
                } header: {
                    Text(AppLocalized("Usage limit"))
                }
            }
        } else {
            Section {
                if let error {
                    Text(error).foregroundStyle(.red).font(.subheadline)
                } else {
                    HStack { ProgressView(); Text(AppLocalized("Loading…")).foregroundStyle(.secondary) }
                }
            }
        }
    }

    /// When the limit is nearly or fully used: another model is chosen on the server.
    private var waysOn: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(AppLocalized("The operator can raise it. You can also choose a model of your own provider. Sign-in and your devices keep working either way."))
                .font(.subheadline)
            NavigationLink(AppLocalized("Models")) { NanoMuseModelsView() }
        }
        .padding(.vertical, 4)
    }

    // MARK: - Usage

    @ViewBuilder
    private var usageSection: some View {
        if let sheet {
            Section {
                Picker(AppLocalized("Usage"), selection: $usageScope) {
                    Text(AppLocalized("Today")).tag(0)
                    Text(AppLocalized("All time")).tag(1)
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                let rows = usageScope == 0 ? sheet.today : sheet.total
                if rows.isEmpty {
                    Text(AppLocalized("Nothing used yet.")).foregroundStyle(.secondary).font(.subheadline)
                } else {
                    ForEach(rows) { row in usageLine(row, label: kindWord(row.kind)) }
                }
                if usageScope == 1 {
                    ForEach(sheet.byModel) { row in usageLine(row, label: row.model ?? row.kind) }
                }
            } header: {
                Text(AppLocalized("Usage"))
            }
        }
    }

    private func usageLine(_ row: NanoMuseSheet.UsageRow, label: String) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(label)
                let tokens = (row.promptTokens + row.completionTokens).formatted()
                let requests = row.requests.formatted()
                Text(String(format: AppLocalized("%@ requests · %@ tokens"), requests, tokens))
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
        }
    }

    private func kindWord(_ kind: String) -> String {
        switch kind {
        case "chat": return AppLocalized("models.slot.chat") // 对话, as the Models page and Android's usage rows
        case "image": return AppLocalized("Images")
        case "video": return AppLocalized("Video")
        case "realtime": return AppLocalized("Calls")
        default: return kind
        }
    }

    // MARK: - Password

    @State private var passwordOpen = false
    @State private var currentPassword = ""
    @State private var newPassword = ""
    @State private var passwordBusy = false
    @State private var passwordNote: String?

    private var passwordSection: some View {
        Section {
            if passwordOpen {
                if sheet?.hasPassword == true {
                    SecureField(AppLocalized("Current password"), text: $currentPassword)
                        .textContentType(.password)
                }
                SecureField(sheet?.hasPassword == true ? AppLocalized("New password (8 or more)") : AppLocalized("Password (8 or more)"), text: $newPassword)
                    .textContentType(.newPassword)
                HStack {
                    Button(AppLocalized("Save")) { Task { await savePassword() } }
                        .disabled(passwordBusy || !passwordValid)
                    Spacer()
                    Button(AppLocalized("Cancel"), role: .cancel) { passwordOpen = false; newPassword = ""; currentPassword = "" }
                        .disabled(passwordBusy)
                }
            } else {
                Button {
                    passwordNote = nil
                    passwordOpen = true
                } label: {
                    Label(sheet?.hasPassword == true ? AppLocalized("Change password") : AppLocalized("Add a password"), systemImage: "lock")
                }
            }
        } header: {
            Text(AppLocalized("Password"))
        } footer: {
            if let passwordNote {
                Text(passwordNote)
            } else if passwordOpen && sheet?.hasPassword == true {
                Text(AppLocalized("Leave the new password empty to remove it."))
            } else {
                Text(AppLocalized("With one, you can sign in without waiting for a code. Codes keep working either way."))
            }
        }
    }

    private var passwordValid: Bool {
        let has = sheet?.hasPassword == true
        if has && currentPassword.isEmpty { return false }
        if newPassword.isEmpty { return has } // removal
        return newPassword.count >= 8
    }

    private func savePassword() async {
        passwordBusy = true
        defer { passwordBusy = false }
        do {
            try await NanoMuseCloud.setPassword(newPassword, current: currentPassword.isEmpty ? nil : currentPassword)
            passwordNote = newPassword.isEmpty ? AppLocalized("Password removed.") : AppLocalized("Saved.")
            passwordOpen = false
            newPassword = ""
            currentPassword = ""
            await load()
        } catch {
            passwordNote = NanoMuseCloud.describe(error)
        }
    }

    // MARK: - Sessions

    @State private var sessionBusy: String?

    private var sessionsSection: some View {
        Section {
            if sessions.isEmpty {
                Text(AppLocalized("No device holds a key.")).foregroundStyle(.secondary).font(.subheadline)
            }
            ForEach(sessions) { s in
                HStack {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(s.device.isEmpty ? AppLocalized("A device") : s.device) + Text(s.current ? " · \(AppLocalized("this phone"))" : "")
                        let via = s.via == "password" ? AppLocalized("a password") : AppLocalized("a code")
                        let when = (s.lastUsedAt ?? s.createdAt).formatted(.relative(presentation: .named))
                        Text(String(format: AppLocalized("Signed in with %@ · last used %@"), via, when))
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    if !s.current {
                        Button(AppLocalized("Sign out")) { Task { await revoke(s.prefix) } }
                            .font(.caption)
                            .disabled(sessionBusy != nil)
                    }
                }
            }
        } header: {
            Text(AppLocalized("Signed in on"))
        }
    }

    private func revoke(_ prefix: String) async {
        sessionBusy = prefix
        defer { sessionBusy = nil }
        do {
            try await NanoMuseCloud.revokeSession(prefix: prefix)
            sessions = (try? await NanoMuseCloud.sessions()) ?? sessions.filter { $0.prefix != prefix }
        } catch {
            self.error = NanoMuseCloud.describe(error)
        }
    }

    // MARK: - Timeline

    private var timelineSection: some View {
        Section {
            ForEach(events.prefix(40)) { e in
                HStack(alignment: .firstTextBaseline) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(Self.words(e.kind))
                        if !e.detail.isEmpty {
                            Text(e.detail).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    Spacer()
                    Text(e.at.formatted(date: .abbreviated, time: .shortened))
                        .font(.caption).foregroundStyle(.tertiary)
                }
            }
        } header: {
            Text(AppLocalized("Account activity"))
        }
    }

    /// An event in words; one this app does not know keeps the server's own.
    nonisolated static func words(_ kind: String) -> String {
        switch kind {
        case "account.created": return AppLocalized("Account created")
        case "sign_in.failed": return AppLocalized("A sign-in attempt failed")
        case "sign_out": return AppLocalized("Signed out")
        case "sign_out.all": return AppLocalized("Signed out everywhere")
        case "password.set": return AppLocalized("Password set")
        case "password.changed": return AppLocalized("Password changed")
        case "password.cleared": return AppLocalized("Password removed")
        case "profile.put": return AppLocalized("Agent's name and look saved")
        case "profile.clear": return AppLocalized("Agent's name and look cleared")
        case "sync.deleted": return AppLocalized("Synced chats deleted")
        case "upstream.error": return AppLocalized("The model provider returned an error")
        case "budget.refused": return AppLocalized("A request was refused: the usage limit is reached")
        case "pool.set", "credit.granted", "grant.tokens": return AppLocalized("Usage limit changed")
        case _ where kind.hasPrefix("sign_in."): return AppLocalized("Signed in")
        case _ where kind.hasPrefix("docs.put"): return AppLocalized("Notes, goals and routines synced")
        case _ where kind.hasPrefix("docs.delete"): return AppLocalized("Synced notes deleted")
        case _ where kind.hasPrefix("providers.") || kind.hasPrefix("connectors.") || kind == "profile.connectors":
            return AppLocalized("Sharing of providers or tool connections changed")
        case _ where kind.hasPrefix("sync."): return AppLocalized("Chat sync changed")
        default: return kind.replacingOccurrences(of: "_", with: " ").replacingOccurrences(of: ".", with: " ")
        }
    }

    // MARK: - Loading

    private func load() async {
        error = nil
        do {
            let next = try await NanoMuseCloud.sheet()
            sheet = next
            account = NanoMuseCloud.account
        } catch {
            self.error = NanoMuseCloud.describe(error)
        }
        sessions = (try? await NanoMuseCloud.sessions()) ?? []
        events = (try? await NanoMuseCloud.events()) ?? []
    }
}
