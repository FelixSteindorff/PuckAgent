import SwiftUI

/// Settings › Providers › nanoMuse Cloud. Signed out: a phone number or an e-mail address, a
/// code, done. Signed in: the account, a refresh, the way out.
/// Mirror of the Android `CloudSignInScreen` / `CloudAccountScreen`.
struct NanoMuseCloudView: View {
    @AppStorage(NanoMuseCloud.relayPreference) private var savedRelay = NanoMuseCloud.defaultBase
    @State private var pickingRelay = false

    var body: some View {
        // Keep the picker outside the form. Only an actual change starts a fresh
        // sign-in, with no code, countdown, password or messages from the last relay.
        let relay = NanoMuseCloud.normalizedRelay(savedRelay) ?? NanoMuseCloud.defaultBase
        NanoMuseCloudForm(relay: relay, pickingRelay: $pickingRelay)
            .id(relay)
            .sheet(isPresented: $pickingRelay) {
                NanoMuseRelayPickerSheet()
            }
            // Puck has no server of its own to fall back on: the address comes first.
            .onAppear { if !NanoMuseCloud.usesOwnRelay { pickingRelay = true } }
    }
}

private struct NanoMuseCloudForm: View {
    let relay: String
    @Binding var pickingRelay: Bool
    @ObservedObject private var store = ProviderConfigStore.shared
    @State private var account: NanoMuseCloudAccount?
    @State private var signInTask: Task<Void, Never>?
    @State private var identifier = ""
    @State private var code = ""
    @State private var codeSent = false
    @State private var resendSeconds = 0
    @State private var resendTask: Task<Void, Never>?
    /// The other way in: the account's password instead of a code.
    @State private var usePassword = false
    @State private var password = ""
    /// What the relay says before anyone signs in: whether a phone number can get a code.
    @State private var config = NanoMuseConfig()
    @State private var busy = false
    @State private var message: String?
    @State private var failed = false
    /// Which way out is being confirmed, if any.
    @State private var confirm: WayOut?
    /// One case for each field: two fields on one flag take the keyboard from each other.
    private enum Field { case address, password, code }
    @FocusState private var typing: Field?

    private enum WayOut: String, Identifiable {
        case here, everywhere, delete
        var id: String { rawValue }
    }

    private var signedIn: Bool {
        _ = store.instances  // re-evaluate when the provider is removed elsewhere
        return NanoMuseCloud.isSignedIn
    }

    var body: some View {
        Form {
            if signedIn {
                // nanoMuse: the blocks and their order follow the Android account screen —
                // identity, password, sessions, limit, usage, activity,
                // devices, links, the ways out, the notice.
                identitySection
                NanoMuseAccountSections(account: $account)
                NanoMuseDevicesSection()
                linksSection
                NanoMuseReachSection()
                waysOutSection
                noticeSection
            } else {
                signInSections
            }
        }
        // Not on the section: what hangs on one is attached to each of its rows, so the sheet opened
        // several times at once and took the settings with it.
        // Delete: one confirmation. A sign-out: the sheet with its one question (C12).
        .confirmationDialog(
            confirmTitle,
            isPresented: Binding(get: { confirm == .delete }, set: { if !$0 { confirm = nil } }),
            titleVisibility: .visible
        ) {
            Button(AppLocalized("Delete the account"), role: .destructive) {
                Task { await leave(.delete, keep: false) }
            }
        } message: {
            Text(confirmMessage)
        }
        .sheet(item: Binding(get: { confirm.flatMap { $0 == .delete ? nil : $0 } }, set: { if $0 == nil { confirm = nil } })) { way in
            NanoMuseSignOutSheet(title: confirmTitle, message: confirmMessage, action: AppLocalized("Sign out")) { keep in
                Task { await leave(way, keep: keep) }
            }
        }
        .navigationTitle(NanoMuseCloud.label)
        .navigationBarTitleDisplayMode(.inline)
        // The keyboard covers the page's own button, and the number pad has no return key.
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                if !signedIn {
                    // A picture: as a word, large text pushes the next step into the overflow menu.
                    Button { typing = nil } label: {
                        Image(systemName: "keyboard.chevron.compact.down")
                    }
                    .accessibilityLabel(AppLocalized("Hide keyboard"))
                    Spacer()
                    Button(nextStep.title, action: goOn)
                        .fontWeight(.semibold)
                        .disabled(!nextStep.ready)
                }
            }
        }
        .task {
            account = NanoMuseCloud.account
            resumePendingCode()
            if signedIn { await refresh(quiet: true) }
        }
        .task(id: signedIn) {
            guard !signedIn, let current = await NanoMuseCloud.config(),
                  !Task.isCancelled, relay == NanoMuseCloud.baseURL else { return }
            config = current
        }
        .onDisappear {
            // The first run dismisses this sheet as soon as the provider is created.
            // Let that sign-in finish setting up the account.
            if !signedIn { signInTask?.cancel() }
            stopResendCooldown()
        }
    }

    // MARK: - Signed in

    /// Who is signed in: the hint, the channel it came through, a refresh.
    private var identitySection: some View {
        Section {
            if let account {
                VStack(alignment: .leading, spacing: 2) {
                    Text(account.hint)
                    let channel = account.channel == "phone" ? AppLocalized("Phone number") : account.channel == "email" ? AppLocalized("E-mail") : ""
                    if !channel.isEmpty {
                        Text(channel).font(.caption).foregroundStyle(.secondary)
                    }
                }
            } else {
                Text(AppLocalized("Signed in."))
                    .foregroundStyle(.secondary)
            }
            Button {
                Task { await refresh(quiet: false) }
            } label: {
                Label(AppLocalized("Refresh"), systemImage: "arrow.clockwise")
            }
            .disabled(busy)
            // The relay this sign-in belongs to; changing it signs out first.
            NanoMuseRelayRow(busy: busy) { keep in
                Task { await changeRelay(keep: keep) }
            }
        } footer: {
            if let message {
                Text(message).foregroundStyle(failed ? Color.red : Color.secondary)
            }
        }
    }

    /// Where the account's pieces live in the rest of the app.
    @ViewBuilder
    private var linksSection: some View {
        if NanoMuseCloud.instance != nil {
            Section {
                NavigationLink {
                    NanoMuseAvatarStudioView(embedded: true)
                } label: {
                    Label(AppLocalized("Avatar"), systemImage: "face.smiling")
                }
                NavigationLink {
                    NanoMuseDataControlsView()
                } label: {
                    Label(AppLocalized("Data controls"), systemImage: "hand.raised")
                }
            }
        }
    }

    /// Sign out here, sign out everywhere, delete — each behind one confirmation.
    private var waysOutSection: some View {
        Section {
            Button {
                confirm = .here
            } label: {
                Label(AppLocalized("Sign out on this phone"), systemImage: "rectangle.portrait.and.arrow.right")
            }
            Button {
                confirm = .everywhere
            } label: {
                Label(AppLocalized("Sign out everywhere"), systemImage: "rectangle.portrait.and.arrow.right")
            }
            Button(role: .destructive) {
                confirm = .delete
            } label: {
                Label(AppLocalized("Delete the account"), systemImage: "trash")
            }
        } footer: {
            Text(AppLocalized("Signing out revokes this phone's key and removes that server's models here; your account stays."))
        }
        .disabled(busy)
    }

    private var confirmTitle: String {
        switch confirm {
        case .everywhere: return AppLocalized("Sign out everywhere")
        case .delete: return AppLocalized("Delete the account")
        case .here, .none: return AppLocalized("Sign out on this phone")
        }
    }

    private var confirmMessage: String {
        switch confirm {
        case .everywhere: return AppLocalized("Every device signed in to this account loses its key, this phone included. The account stays; sign in again any time.")
        case .delete: return AppLocalized("Your account on the relay is deleted, with its sign-ins, usage and synced chats. This account's chats, memory, feed, goals and face are removed from this phone. This cannot be undone.\n\nYour own server keeps what it has: chats, memory, goals, tasks, files and connections. You delete those in its web app, which stays open with its access key: each chat in the list of chats, the rest under Memory, Goals, Library and Connections.")
        case .here, .none: return AppLocalized("The Puck Server provider and its models will be removed from this phone.")
        }
    }

    /// What nanoMuse is, in a few lines, and where to bring a bug or a patch.
    private var noticeSection: some View {
        Section {
            VStack(alignment: .leading, spacing: 6) {
                Text(AppLocalized("Puck is free software under the GPL-3.0 and built on nanoMuse. It has no central service: the server is your own, or that of somebody you trust."))
                    .font(.caption).foregroundStyle(.secondary)
                Text(AppLocalized("Found a bug, want a feature, have a patch? The GitHub repository is the place."))
                    .font(.caption).foregroundStyle(.secondary)
                Link(AppLocalized("Open on GitHub"), destination: NanoMuseLinks.repo)
                    .font(.caption.weight(.medium))
            }
            .padding(.vertical, 4)
        } footer: {
            privacyFooter
        }
    }

    // MARK: - Signed out

    @ViewBuilder
    private var signInSections: some View {
        Section {
            if NanoMuseCloud.signInEnded {
                // the relay refused the phone's key: the account's chats wait here for the
                // same account to sign in again (C12)
                Label(AppLocalized("Your sign-in on this phone was ended. Sign in again to continue; your chats are kept on this device until then."), systemImage: "person.crop.circle.badge.clock")
                    .font(.subheadline)
            }
            Text(AppLocalized("The account is what lets your phone and computers work as one. It lives on your own Puck Server, or on one somebody lets you use."))
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }

        Section {
            // The app's mark above the field (docs/brand.md: the sign-in stands for the app), as on Android.
            HStack {
                Spacer()
                NanoMuseBrandMark(size: 64)
                    .accessibilityHidden(true)
                Spacer()
            }
            .padding(.vertical, 8)
            .listRowBackground(Color.clear)
            // A phone number is spoken of only on a server that sends SMS. Those reach
            // mainland-China numbers only: the placeholder says so, and a number from elsewhere
            // gets the e-mail sentence while it is being typed, before any tap.
            TextField(addressLabel, text: $identifier)
                .keyboardType(.emailAddress)
                .textContentType(.username)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .focused($typing, equals: .address)
                .submitLabel(usePassword ? .next : .send)
                .onSubmit(goOn)
                .disabled(busy || codeSent)
            if !codeSent, config.takesPhone, NanoMuseCloud.needsEmailInstead(identifier: identifier) {
                Text(NanoMuseCloud.phoneRegionSentence)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            if usePassword {
                SecureField(AppLocalized("Password"), text: $password)
                    .textContentType(.password)
                    .focused($typing, equals: .password)
                    .submitLabel(.go)
                    .onSubmit(goOn)
                    .disabled(busy)
            } else if codeSent {
                TextField(AppLocalized("Verification code"), text: $code)
                    .keyboardType(.numberPad)
                    .textContentType(.oneTimeCode)
                    .focused($typing, equals: .code)
                    .disabled(busy)
            }
        } footer: {
            if let message {
                Text(message).foregroundStyle(failed ? Color.red : Color.secondary)
            }
        }

        Section {
            if usePassword {
                Button {
                    startSignIn(signInWithPassword)
                } label: {
                    HStack {
                        Text(AppLocalized("Sign in"))
                        if busy { Spacer(); ProgressView() }
                    }
                }
                .disabled(busy || password.isEmpty || identifier.trimmingCharacters(in: .whitespaces).isEmpty)
                Button(AppLocalized("Use a code instead")) {
                    usePassword = false
                    password = ""
                    message = nil
                }
                .disabled(busy)
            } else if codeSent {
                Button {
                    startSignIn(signIn)
                } label: {
                    HStack {
                        Text(AppLocalized("Sign in"))
                        if busy { Spacer(); ProgressView() }
                    }
                }
                .disabled(busy || NanoMuseCloud.sanitizeCode(code).isEmpty)
                Button {
                    startSignIn(sendCode)
                } label: {
                    Text(resendSeconds > 0
                         ? String(format: AppLocalized("Send again in %ds"), resendSeconds)
                         : AppLocalized("Send again"))
                }
                .disabled(busy || resendSeconds > 0)
                Button(AppLocalized("Use a password instead")) {
                    usePassword = true
                    message = nil
                }
                .disabled(busy)
                Button(AppLocalized("Use another address")) {
                    NanoMusePendingCode.forget()
                    stopResendCooldown()
                    codeSent = false
                    code = ""
                    message = nil
                }
                .disabled(busy)
            } else {
                Button {
                    startSignIn(sendCode)
                } label: {
                    HStack {
                        Text(AppLocalized("Send code"))
                        if busy { Spacer(); ProgressView() }
                    }
                }
                .disabled(busy || identifier.trimmingCharacters(in: .whitespaces).isEmpty)
                Button(AppLocalized("Sign in with a password")) {
                    usePassword = true
                    message = nil
                }
                .disabled(busy || identifier.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        } footer: {
            privacyFooter
        }

        // Anyone can run the relay; the sign-in can go to one's own.
        Section {
            Button(AppLocalized("Use a different server")) { pickingRelay = true }
                .disabled(busy)
        } footer: {
            if NanoMuseCloud.usesOwnRelay {
                Text(String(format: AppLocalized("Server: %@"), NanoMuseCloud.relayHost))
            }
        }
    }

    /// Android's `nm_cloud_fine_print`: what the relay keeps, and where the rest is written.
    private var privacyFooter: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(AppLocalized("The relay keeps an account id, a masked identifier, usage counts and your agent's name and look; what else, and what is yours to switch off, is in the privacy policy."))
            Link(AppLocalized("Privacy policy"), destination: NanoMuseLinks.privacy)
        }
    }

    // MARK: - Actions

    /// Settings → Account → Change: sign out on this phone (a sign-out like any other, C12), then the picker.
    private func changeRelay(keep: Bool) async {
        busy = true
        defer { busy = false }
        await NanoMuseCloud.signOut(keep: keep)
        account = nil
        message = nil
        failed = false
        pickingRelay = true
    }

    /// The app was started anew between the request and the code: the field is still there.
    private func resumePendingCode() {
        guard !signedIn, !codeSent, identifier.isEmpty,
              let pending = NanoMusePendingCode.current(relay: relay) else { return }
        identifier = pending.identifier
        codeSent = true
        startResendCooldown(pending.wait())
        message = codeSentSentence
    }

    private var codeSentSentence: String {
        identifier.contains("@")
            ? AppLocalized("Code sent. If it does not arrive within a minute, check your spam or junk folder.")
            : AppLocalized("Code sent. Enter it below.")
    }

    private func startResendCooldown(_ seconds: Int = Int(NanoMusePendingCode.pause)) {
        resendTask?.cancel()
        resendSeconds = seconds
        resendTask = Task { @MainActor in
            while resendSeconds > 0 {
                try? await Task.sleep(nanoseconds: 1_000_000_000)
                if Task.isCancelled { return }
                resendSeconds -= 1
            }
        }
    }

    private func stopResendCooldown() {
        resendTask?.cancel()
        resendTask = nil
        resendSeconds = 0
    }

    /// What the page's first button does now, for the bar over the keyboard and the return key.
    private var nextStep: (title: String, ready: Bool) {
        let named = !identifier.trimmingCharacters(in: .whitespaces).isEmpty
        if usePassword { return (AppLocalized("Sign in"), !busy && named && !password.isEmpty) }
        if codeSent { return (AppLocalized("Sign in"), !busy && !NanoMuseCloud.sanitizeCode(code).isEmpty) }
        return (AppLocalized("Send code"), !busy && named)
    }

    private func goOn() {
        guard nextStep.ready else { return }
        typing = nil
        startSignIn(usePassword ? signInWithPassword : codeSent ? signIn : sendCode)
    }

    private func startSignIn(_ action: @escaping @MainActor () async throws -> Void) {
        guard !busy else { return }
        guard NanoMuseCloud.usesOwnRelay else {
            // Nothing was asked yet: there is no server to ask.
            failed = true
            message = AppLocalized("Choose your server first. You need its address.")
            pickingRelay = true
            return
        }
        busy = true
        failed = false
        signInTask = Task { @MainActor in
            defer {
                busy = false
                signInTask = nil
            }
            guard !Task.isCancelled, relay == NanoMuseCloud.baseURL else { return }
            do {
                try await action()
            } catch {
                guard !Task.isCancelled, relay == NanoMuseCloud.baseURL else { return }
                failed = true
                message = NanoMuseCloud.describe(error)
            }
        }
    }

    /// The field's name: what the server can send a code to.
    private var addressLabel: String {
        if !config.takesPhone { return AppLocalized("E-mail address") }
        return config.takesEmail
            ? AppLocalized("E-mail or mainland China phone number")
            : AppLocalized("Mainland China phone number")
    }

    private func sendCode() async throws {
        // A number outside mainland China gets no text message; say so before asking the relay
        // (whose `phone_region` answer is the same sentence).
        if config.takesPhone, NanoMuseCloud.needsEmailInstead(identifier: identifier) {
            failed = true
            message = NanoMuseCloud.phoneRegionSentence
            return
        }
        try await NanoMuseCloud.requestCode(identifier: identifier)
        guard !Task.isCancelled, relay == NanoMuseCloud.baseURL else { return }
        codeSent = true
        NanoMusePendingCode(relay: relay, identifier: identifier, sentAt: Date()).save()
        startResendCooldown()
        message = codeSentSentence
    }

    private func signIn() async throws {
        account = try await NanoMuseCloud.verify(identifier: identifier, code: code)
        NanoMusePendingCode.forget()
        stopResendCooldown()
        message = nil
        code = ""
        codeSent = false
    }

    private func signInWithPassword() async throws {
        account = try await NanoMuseCloud.login(identifier: identifier, password: password)
        NanoMusePendingCode.forget()
        stopResendCooldown()
        message = nil
        password = ""
        usePassword = false
        codeSent = false
    }

    private func refresh(quiet: Bool) async {
        busy = true
        defer { busy = false }
        do {
            account = try await NanoMuseCloud.refresh()
            if !quiet {
                failed = false
                message = nil
            }
        } catch {
            if !quiet {
                failed = true
                message = NanoMuseCloud.describe(error)
            }
        }
    }

    /// One of the ways out; the sign-in form comes back when it worked. `keep` is the sheet's
    /// answer (C12) — the account's data stays on the phone only when asked.
    private func leave(_ way: WayOut, keep: Bool) async {
        busy = true
        defer { busy = false }
        do {
            switch way {
            case .here: await NanoMuseCloud.signOut(keep: keep)
            case .everywhere: try await NanoMuseCloud.signOutEverywhere(keep: keep)
            case .delete: try await NanoMuseCloud.deleteAccount()
            }
            account = nil
            message = nil
            failed = false
        } catch {
            failed = true
            message = NanoMuseCloud.describe(error)
        }
        confirm = nil
    }
}

/// The row in the providers list that leads to `NanoMuseCloudView`.
struct NanoMuseCloudRow: View {
    @ObservedObject private var store = ProviderConfigStore.shared

    var body: some View {
        _ = store.instances
        let account = NanoMuseCloud.isSignedIn ? NanoMuseCloud.account : nil
        return HStack(spacing: 12) {
            Image(systemName: "cloud.fill")
                .font(.title3)
                .foregroundStyle(Color.accentColor)
                .frame(width: 28)
            VStack(alignment: .leading, spacing: 2) {
                Text(NanoMuseCloud.label)
                if let account {
                    // Who is signed in, and the limit by the same rule as the Settings card:
                    // nothing on a server without one.
                    Text(account.leftLine.map { "\(account.hint) · \($0)" } ?? account.hint)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else if NanoMuseCloud.isSignedIn {
                    Text(AppLocalized("Signed in"))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else {
                    Text(AppLocalized("Not signed in"))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
        }
    }
}
