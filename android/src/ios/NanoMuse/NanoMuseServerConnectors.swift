//
//  NanoMuseServerConnectors.swift
//  nanoMuse
//
//  Connecting a service to the account's server from the phone (docs/hub.md, `connector.`).
//  The server does the work, so the connection, its key and its token are the server's; the phone
//  shows the catalogue, opens the vendor's sign-in page and hands over the address it comes back
//  to. What this phone connected itself in earlier versions is in PuckOldSecrets.swift.
//

import Network
import SafariServices
import SwiftUI
import UIKit

// MARK: - What the server offers

struct NanoMuseServerService: Identifiable, Equatable {
    /// How the server is let in.
    enum Way: Equatable {
        case nothing
        case key
        /// A service of the person's own: an address and a key.
        case home(example: String)
        case signIn
    }

    /// Creating the app of one's own that some vendors want.
    struct Setup: Equatable {
        let read: String
        let write: String
        let steps: [String]
        let secretRequired: Bool
        /// The vendor sends the code only to https, so not to this phone.
        let httpsOnly: Bool
    }

    /// The name to type before signing in, and a password made for one app in place of the page.
    struct Account: Equatable {
        let label: String
        let example: String
        let password: String?
    }

    let id: String
    let name: String
    let category: String
    let about: String
    let docs: String?
    let way: Way
    /// Where the key is found, for `key` and `home`, or what to type before signing in.
    let hint: String
    let setup: Setup?
    /// Who keeps the app of one's own: Google for Gmail and its other services.
    let vendor: String
    /// The vendor offers reading alone, so there is nothing to choose.
    let readsOnly: Bool
    let account: Account?
    /// The program the server installs and runs for it.
    let program: String?

    init?(_ json: [String: Any]) {
        guard let id = json["id"] as? String, let name = json["name"] as? String else { return nil }
        self.id = id
        self.name = name
        about = Self.local(json["about"])
        docs = json["docs"] as? String
        program = (json["npm"] as? [String: Any]).flatMap { npm in
            (npm["package"] as? String).map { "\($0) \(npm["version"] as? String ?? "")" }
        }
        guard let auth = json["auth"] as? [String: Any] else {
            category = "own"
            way = .home(example: json["example"] as? String ?? "")
            hint = Self.local(json["hint"])
            setup = nil
            vendor = name
            readsOnly = false
            account = nil
            return
        }
        category = json["category"] as? String ?? "misc"
        hint = json["hint"] == nil ? auth["where"] as? String ?? "" : Self.local(json["hint"])
        account = (auth["account"] as? [String: Any]).map { raw in
            Account(label: Self.local(raw["label"]), example: raw["example"] as? String ?? "",
                    password: (auth["password"] as? [String: Any]).map { Self.local($0["label"]) })
        }
        vendor = (auth["provider"] as? [String: Any])?["name"] as? String ?? name
        let scopes = auth["scopes"] as? [String: [String]] ?? [:]
        readsOnly = scopes["read"] != nil && scopes["read"] == scopes["write"]
        switch auth["kind"] as? String {
        case "key": way = .key
        case "oauth": way = .signIn
        default: way = .nothing
        }
        if auth["clientIdRequired"] as? Bool == true {
            let raw = auth["setup"] as? [String: Any] ?? [:]
            let link = raw["link"] as? [String: String] ?? [:]
            let developer = auth["developer"] as? String ?? ""
            setup = Setup(read: link["read"] ?? developer, write: link["write"] ?? developer, steps: Self.localList(raw["steps"]),
                          secretRequired: auth["clientSecretRequired"] as? Bool ?? false, httpsOnly: raw["httpsOnly"] as? Bool ?? false)
        } else {
            setup = nil
        }
    }

    private static var languages: [String] {
        NanoMuseLocale.isChinese ? ["zh", "en"] : NanoMuseLocale.isGerman ? ["de", "en"] : ["en"]
    }

    private static func local(_ value: Any?) -> String {
        let texts = value as? [String: String] ?? [:]
        return languages.compactMap { texts[$0] }.first ?? ""
    }

    private static func localList(_ value: Any?) -> [String] {
        let lists = value as? [String: [String]] ?? [:]
        return languages.compactMap { lists[$0] }.first ?? []
    }

    /// The vendor's page for a new app, filled in as far as it allows.
    static func link(_ template: String, name: String, callback: String = NanoMuseSignInReturn.callback, origin: String = NanoMuseSignInReturn.origin) -> URL? {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        var text = template
        for (key, value) in ["callback": callback, "origin": origin, "name": name] {
            text = text.replacingOccurrences(of: "{\(key)}", with: value.addingPercentEncoding(withAllowedCharacters: allowed) ?? value)
        }
        // URL(string:) refuses the brackets of `callback_urls[]` before iOS 17
        return URL(string: text.replacingOccurrences(of: "[]", with: "%5B%5D"))
    }
}

struct NanoMuseServerCatalogue: Equatable {
    var categories: [String] = []
    var services: [NanoMuseServerService] = []
    var added: Set<String> = []
    var readingOnly: Set<String> = []
    var registered: Set<String> = []
    /// Services whose sign-in has ended: only a new one helps.
    var ended: Set<String> = []

    static func parse(_ json: [String: Any]) -> NanoMuseServerCatalogue {
        let own = (json["selfHosted"] as? [[String: Any]] ?? []).compactMap(NanoMuseServerService.init)
        let others = ["builtIn", "connectors"].flatMap { json[$0] as? [[String: Any]] ?? [] }.compactMap(NanoMuseServerService.init)
        return NanoMuseServerCatalogue(
            categories: ["own"] + (json["categories"] as? [String] ?? []), services: own + others,
            added: Set(json["added"] as? [String] ?? []), readingOnly: Set(json["reading_only"] as? [String] ?? []),
            registered: Set(json["registered"] as? [String] ?? []), ended: Set(json["ended"] as? [String] ?? []))
    }

    func matching(_ query: String) -> [NanoMuseServerService] {
        let wanted = query.trimmingCharacters(in: .whitespaces).lowercased()
        return wanted.isEmpty ? services : services.filter { "\($0.name) \($0.about)".lowercased().contains(wanted) }
    }
}

@MainActor
final class NanoMuseServerServices: ObservableObject {
    @Published private(set) var catalogue: NanoMuseServerCatalogue?
    @Published private(set) var failure: String?
    @Published private(set) var loading = false

    static let action = "connector.list"

    private static func ask(_ action: String, _ args: [String: Any] = [:], timeout: TimeInterval = 30) async throws -> [String: Any] {
        guard let server = NanoMuseServerChat.shared.server else {
            throw HubError(code: "disconnected", message: "")
        }
        guard server.actions.contains(Self.action) else { throw HubError(code: "old_server", message: "") }
        return try await NanoMuseHub.shared.call(to: server.id, action: action, args: args, timeout: timeout)
    }

    func load() async {
        loading = true
        defer { loading = false }
        // right after the app opens the connection may still be on its way
        for _ in 0..<20 where NanoMuseServerChat.shared.server == nil && !Task.isCancelled {
            try? await Task.sleep(nanoseconds: 300_000_000)
        }
        do {
            catalogue = NanoMuseServerCatalogue.parse(try await Self.ask(Self.action))
            failure = nil
        } catch {
            failure = Self.words(error)
        }
    }

    struct Entry {
        var address = ""
        var key = ""
        var clientId = ""
        var clientSecret = ""
        var changes = false
    }

    /// Connects, through the vendor's page where it takes a sign-in.
    func connect(_ service: NanoMuseServerService, _ entry: Entry) async throws {
        var args: [String: Any] = ["id": service.id, "address": entry.address, "key": entry.key,
                                   "client_id": entry.clientId, "client_secret": entry.clientSecret]
        if case .signIn = service.way {
            args["access"] = entry.changes ? "write" : "read"
            args["origin"] = NanoMuseSignInReturn.origin
        }
        // the server may have to install a program first
        let answer = try await Self.ask("connector.start", args, timeout: service.program == nil ? 60 : 240)
        if let page = (answer["sign_in"] as? String).flatMap(URL.init(string:)) {
            let back = try await NanoMuseSignInReturn().open(page)
            _ = try await Self.ask("connector.finish", ["url": back], timeout: 90)
        }
        await load()
    }

    func disconnect(_ service: NanoMuseServerService) async throws {
        _ = try await Self.ask("connector.remove", ["id": service.id])
        await load()
    }

    static func words(_ error: Error) -> String {
        guard let hub = error as? HubError else { return error.localizedDescription }
        switch hub.code {
        case "disconnected", "offline", "timeout":
            return AppLocalized("Puck Server cannot be reached right now. Please try again later.")
        case "old_server", "unknown_action":
            return AppLocalized("Your server is too old for this. Update it, then come back.")
        case "port":
            return AppLocalized("Another sign-in is still open on this phone. Close it and try again.")
        case "sign_in_cancelled":
            return AppLocalized("The sign-in was cancelled. Nothing was connected.")
        case "sign_in_expired", "sign_in_session":
            return AppLocalized("The sign-in took too long or was already used. Please start it again.")
        case "sign_in_address":
            return AppLocalized("The redirect address in your app at the service is a different one. Copy the address from here into the app's settings there and sign in again.")
        case "sign_in_credentials":
            return AppLocalized("The service does not accept the client ID or the client secret. Copy both again; if in doubt, create a new secret there.")
        case "sign_in_permission":
            return AppLocalized("The service does not grant your app these permissions. Check the permissions in the app's settings there.")
        case "sign_in_unavailable":
            return AppLocalized("The service cannot be reached right now. Please try again later.")
        case "sign_in_refused":
            return AppLocalized("The sign-in worked, but the service did not let Puck in afterwards. Check there whether your app is installed and allowed.")
        case "sign_in_account":
            return AppLocalized("No account or server was found under this name. Check the spelling. For Mastodon the name of your server is enough, such as mastodon.social.")
        case "sign_in_password":
            return AppLocalized("The service does not accept this name with this app password. Copy the app password again, or create a new one there. Your normal password does not belong here.")
        case "sign_in_public":
            return AppLocalized("Bluesky could not open your Puck from the internet, which it needs for this way of signing in. Use an app password, or sign in from the iPhone app.")
        case "sign_in_other":
            return AppLocalized("The sign-in did not work. Please try again.")
        case "connect_unreachable":
            return AppLocalized("Nothing answers at this address. Check the address and the port, and whether the service is running. Your Puck server must be able to reach it itself; names that end in .local often work only on your own devices, so use the number address then.")
        case "connect_certificate":
            return AppLocalized("Your Puck server does not trust the certificate of this address. In your own network you can use the address with http, otherwise the service needs a trusted certificate.")
        case "connect_key":
            return AppLocalized("The service does not accept this key. Copy it again completely, or create a new one there.")
        case "connect_missing":
            return AppLocalized("Something answers at this address, but not what Puck needs. Check the address, and whether access for assistants is switched on there.")
        case "connect_trouble":
            return AppLocalized("The service answers, but reports an error of its own. Please try again later.")
        case "connect_tools":
            return AppLocalized("The service accepts the key, but the connection did not come about. Please try again; if it stays that way, the server's log says more.")
        default:
            let said = hub.message
            return said.isEmpty || said.contains("could not connect to")
                ? AppLocalized("Puck could not reach the service. Check the address and the key.") : said
        }
    }
}

// MARK: - The way back from the vendor's page

/// Shows the vendor's page and waits for it to come back to this phone (RFC 8252): a listener
/// that only this phone can reach, open just as long as the page is. It returns the whole
/// address; what is in it means something to the server alone.
@MainActor
final class NanoMuseSignInReturn: NSObject, SFSafariViewControllerDelegate {
    nonisolated static let port: UInt16 = 54546
    nonisolated static let origin = "http://localhost:54546"
    /// The redirect address of an app registered by hand.
    nonisolated static let callback = origin + "/api/connectors/oauth/callback"

    private var listener: NWListener?
    private weak var page: SFSafariViewController?
    private var waiting: CheckedContinuation<String, Error>?

    func open(_ url: URL) async throws -> String {
        let parameters = NWParameters.tcp
        parameters.requiredInterfaceType = .loopback
        parameters.allowLocalEndpointReuse = true
        guard let port = NWEndpoint.Port(rawValue: Self.port), let listener = try? NWListener(using: parameters, on: port) else {
            throw HubError(code: "port", message: "")
        }
        self.listener = listener
        defer {
            listener.cancel()
            page?.dismiss(animated: true)
        }
        return try await withCheckedThrowingContinuation { continuation in
            waiting = continuation
            listener.stateUpdateHandler = { [weak self] state in
                if case .failed = state { Task { @MainActor in self?.end(.failure(HubError(code: "port", message: ""))) } }
            }
            listener.newConnectionHandler = { [weak self] connection in
                connection.start(queue: .main)
                connection.receive(minimumIncompleteLength: 1, maximumLength: 16_384) { [weak self] data, _, _, _ in
                    let target = data.flatMap { Self.target(of: $0) }
                    let text = AppLocalized("Done. You can go back to Puck.")
                    let html = "<!doctype html><meta charset=utf-8><meta name=viewport content=\"width=device-width\"><title>Puck</title><p>\(text)</p>"
                    let head = "HTTP/1.1 \(target == nil ? "404 Not Found" : "200 OK")\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: \(html.utf8.count)\r\nConnection: close\r\n\r\n"
                    connection.send(content: Data((head + html).utf8), completion: .contentProcessed { [weak self] _ in
                        connection.cancel()
                        guard let target else { return }
                        Task { @MainActor in self?.end(.success(Self.origin + target)) }
                    })
                }
            }
            listener.start(queue: .main)
            show(url)
        }
    }

    /// Path and query of a GET to the redirect address; nil for a favicon and the like.
    nonisolated static func target(of request: Data) -> String? {
        let line = String(decoding: request.prefix(16_384), as: UTF8.self).split(separator: "\r\n").first ?? ""
        let parts = line.split(separator: " ")
        guard parts.count >= 2, parts[0] == "GET" else { return nil }
        let target = String(parts[1])
        let path = target.split(separator: "?").first.map(String.init) ?? ""
        return path.hasPrefix("/api/connectors/oauth/") && path.hasSuffix("callback") && target.contains("?") ? target : nil
    }

    private func end(_ result: Result<String, Error>) {
        waiting?.resume(with: result)
        waiting = nil
    }

    private func show(_ url: URL) {
        let scene = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first { $0.activationState == .foregroundActive }
        guard var top = scene?.windows.first(where: \.isKeyWindow)?.rootViewController else {
            end(.failure(HubError(code: "sign_in_other", message: "")))
            return
        }
        while let next = top.presentedViewController { top = next }
        let page = SFSafariViewController(url: url)
        page.delegate = self
        self.page = page
        top.present(page, animated: true)
    }

    nonisolated func safariViewControllerDidFinish(_ controller: SFSafariViewController) {
        // the answer may be a moment behind the closed page
        Task { @MainActor in
            try? await Task.sleep(nanoseconds: 400_000_000)
            end(.failure(HubError(code: "sign_in_cancelled", message: "")))
        }
    }
}

// MARK: - UI

struct NanoMuseServerConnectorsView: View {
    @StateObject private var services = NanoMuseServerServices()
    @State private var selected: NanoMuseServerService?
    @State private var query = ""
    @ObservedObject private var hub = NanoMuseHub.shared

    private static func categoryName(_ id: String) -> String {
        switch id {
        case "work": return AppLocalized("Work")
        case "talk": return AppLocalized("Messaging")
        case "files": return AppLocalized("Files")
        case "dev": return AppLocalized("Development")
        case "data": return AppLocalized("Data")
        case "design": return AppLocalized("Design")
        case "money": return AppLocalized("Money")
        case "search": return AppLocalized("Search & web")
        case "infra": return AppLocalized("Infrastructure")
        default: return AppLocalized("More")
        }
    }

    var body: some View {
        List {
            if PuckTresor.shared.server != nil {
                Section {
                    NavigationLink(AppLocalized("Passwords")) { PuckTresorPage() }
                } footer: {
                    Text(AppLocalized("Puck signs in to websites with logins from your password manager, each time only after your yes."))
                }
            }
            Section {
                Text(AppLocalized("Services your server may use for you. What you connect here works in every chat, also on your other devices."))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                if let failure = services.failure {
                    Text(failure)
                    Button(AppLocalized("Try again")) { Task { await services.load() } }
                        .disabled(services.loading)
                } else if services.catalogue == nil {
                    ProgressView(AppLocalized("Loading…"))
                }
            }
            if let catalogue = services.catalogue {
                let found = catalogue.matching(query)
                let connected = found.filter { catalogue.added.contains($0.id) }
                section(AppLocalized("Connected"), connected, catalogue)
                ForEach(catalogue.categories, id: \.self) { category in
                    section(category == "own" ? AppLocalized("Running at home") : Self.categoryName(category),
                            found.filter { $0.category == category && !catalogue.added.contains($0.id) }, catalogue)
                }
                if found.isEmpty {
                    Section { Text(AppLocalized("No service found.")).foregroundStyle(.secondary) }
                }
            }
        }
        .searchable(text: $query, prompt: Text(AppLocalized("Search connectors")))
        .navigationTitle(AppLocalized("Connectors"))
        .navigationBarTitleDisplayMode(.inline)
        .task { await services.load() }
        .refreshable { await services.load() }
        .sheet(item: $selected) { NanoMuseServerConnectorSheet(service: $0, services: services) }
    }

    @ViewBuilder
    private func section(_ title: String, _ rows: [NanoMuseServerService], _ catalogue: NanoMuseServerCatalogue) -> some View {
        if !rows.isEmpty {
            Section(title) {
                ForEach(rows) { service in
                    Button { selected = service } label: { row(service, catalogue) }
                        .buttonStyle(.plain)
                }
            }
        }
    }

    private func row(_ service: NanoMuseServerService, _ catalogue: NanoMuseServerCatalogue) -> some View {
        HStack(spacing: 12) {
            VStack(alignment: .leading, spacing: 2) {
                Text(service.name).foregroundStyle(.primary)
                if catalogue.ended.contains(service.id) {
                    Text(AppLocalized("The sign-in has ended. Connect the service again.")).font(.footnote).foregroundStyle(.primary)
                }
                if catalogue.readingOnly.contains(service.id) {
                    Text(AppLocalized("Connected for reading only")).font(.footnote).foregroundStyle(.secondary)
                }
                Text(service.about).font(.footnote).foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            Image(systemName: catalogue.ended.contains(service.id) ? "exclamationmark.circle" : catalogue.added.contains(service.id) ? "checkmark.circle.fill" : "chevron.right")
                .font(.footnote)
                .foregroundStyle(.secondary)
                .accessibilityHidden(true)
        }
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

private struct NanoMuseServerConnectorSheet: View {
    let service: NanoMuseServerService
    @ObservedObject var services: NanoMuseServerServices

    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var entry = NanoMuseServerServices.Entry()
    @State private var newApp = false
    @State private var busy = false
    @State private var message: String?
    @State private var confirmDisconnect = false
    @State private var appName = "Puck " + String(UUID().uuidString.prefix(6)).lowercased()
    @AccessibilityFocusState private var messageFocused: Bool

    private var added: Bool { services.catalogue?.added.contains(service.id) ?? false }
    private var readingOnly: Bool { services.catalogue?.readingOnly.contains(service.id) ?? false }
    private var registered: Bool { services.catalogue?.registered.contains(service.id) ?? false }
    private var needsApp: Bool { service.setup != nil && (!registered || newApp) }
    private var signsIn: Bool { service.way == .signIn }

    private var ready: Bool {
        func filled(_ text: String) -> Bool { !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }
        switch service.way {
        case .nothing: return true
        case .key: return filled(entry.key)
        case .home: return filled(entry.address) && filled(entry.key)
        case .signIn where service.account != nil: return filled(entry.address)
        case .signIn: return !needsApp || (filled(entry.clientId) && (service.setup?.secretRequired != true || filled(entry.clientSecret)))
        }
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Text(service.about)
                    if added {
                        Label(readingOnly ? AppLocalized("Connected for reading only") : AppLocalized("Connected"), systemImage: "checkmark.circle")
                    }
                    if let message {
                        Text(message).accessibilityFocused($messageFocused)
                    }
                    if let docs = service.docs.flatMap(URL.init(string:)) {
                        Button { openURL(docs) } label: { Label(AppLocalized("About this connector"), systemImage: "safari") }
                    }
                }
                if service.setup?.httpsOnly == true {
                    Section {
                        Text(String(format: AppLocalized("%@ only signs in at addresses with https. Connect it in the web app of your server."), service.name))
                    }
                } else {
                    fields
                    Section {
                        Button(action: connect) {
                            HStack {
                                Text(busy ? AppLocalized("Connecting…") : signsIn ? AppLocalized("Sign in") : AppLocalized("Connect"))
                                if busy {
                                    Spacer()
                                    ProgressView().accessibilityHidden(true)
                                }
                            }
                        }
                        .disabled(busy || !ready)
                    } footer: {
                        if let program = service.program {
                            Text(String(format: AppLocalized("Your server installs the open program %@ for this and runs it itself."), program))
                        }
                    }
                }
                if added {
                    Section {
                        Button(AppLocalized("Disconnect"), role: .destructive) { confirmDisconnect = true }
                            .disabled(busy)
                    }
                }
            }
            .navigationTitle(service.name)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) { Button(AppLocalized("Done")) { dismiss() } }
            }
            .confirmationDialog(String(format: AppLocalized("Disconnect %@?"), service.name), isPresented: $confirmDisconnect, titleVisibility: .visible) {
                Button(AppLocalized("Disconnect"), role: .destructive) {
                    run(said: AppLocalized("Disconnected")) { try await services.disconnect(service) }
                }
                Button(AppLocalized("Cancel"), role: .cancel) {}
            }
            .onAppear { entry.changes = added && !readingOnly }
        }
    }

    @ViewBuilder
    private var fields: some View {
        if let account = service.account {
            Section {
                plain(TextField(account.label, text: $entry.address, prompt: Text(account.example)))
                    .accessibilityLabel(account.label)
                if let password = account.password {
                    SecureField(password, text: $entry.key)
                }
            } header: {
                Text(account.label)
            } footer: {
                Text(service.hint)
            }
        }
        if signsIn, !service.readsOnly {
            Section {
                Picker(AppLocalized("What may Puck do there?"), selection: $entry.changes) {
                    Text(AppLocalized("Only read")).tag(false)
                    Text(AppLocalized("Also change and send")).tag(true)
                }
                .pickerStyle(.inline)
                .labelsHidden()
            } header: {
                Text(AppLocalized("What may Puck do there?"))
            } footer: {
                Text(AppLocalized("Puck asks you before each step that changes or sends something there."))
            }
        }
        if service.setup != nil, registered, !newApp {
            Section {
                Text(String(format: AppLocalized("Your own app at %@ is already entered."), service.vendor))
                Button(AppLocalized("Set the app up again")) { newApp = true }
                redirectAddress
            } footer: {
                Text(AppLocalized("Did you set it up on another device or at another address? Then add this redirect address to the app there as well."))
            }
        }
        if needsApp, let setup = service.setup {
            Section {
                Text(String(format: AppLocalized("%@ wants an app of your own for this. You create it there once, it belongs to you alone."), service.vendor))
                ForEach(Array(setup.steps.enumerated()), id: \.offset) { index, step in
                    Text("\(index + 1). \(step)")
                }
                redirectAddress
                if let link = NanoMuseServerService.link(entry.changes ? setup.write : setup.read, name: appName) {
                    Button(String(format: AppLocalized("Open the page at %@"), service.vendor)) { openURL(link) }
                }
                plain(TextField(AppLocalized("Client ID"), text: $entry.clientId))
                SecureField(setup.secretRequired ? AppLocalized("Client secret") : AppLocalized("Client secret, if there is one"), text: $entry.clientSecret)
            } header: {
                Text(String(format: AppLocalized("Set up %@ once"), service.vendor))
            }
        }
        if case .home(let example) = service.way {
            Section {
                plain(TextField(AppLocalized("Address"), text: $entry.address, prompt: Text(example)))
                    .keyboardType(.URL)
                SecureField(AppLocalized("Key"), text: $entry.key)
            } footer: {
                Text(service.hint)
            }
        }
        if service.way == .key {
            Section {
                SecureField(AppLocalized("Key"), text: $entry.key)
            } footer: {
                Text(String(format: AppLocalized("Where to find it: %@"), service.hint))
            }
        }
    }

    @ViewBuilder
    private var redirectAddress: some View {
        LabeledContent(AppLocalized("Redirect address"), value: NanoMuseSignInReturn.callback)
            .accessibilityElement(children: .combine)
        Button(AppLocalized("Copy redirect address")) {
            UIPasteboard.general.string = NanoMuseSignInReturn.callback
            UIAccessibility.post(notification: .announcement, argument: AppLocalized("Redirect address copied"))
        }
    }

    private func plain(_ field: some View) -> some View {
        field.textInputAutocapitalization(.never).autocorrectionDisabled()
    }

    private func connect() {
        let entered = entry
        run(said: String(format: AppLocalized("%@ is connected"), service.name)) {
            try await services.connect(service, entered)
            entry = .init(changes: entered.changes)
            newApp = false
        }
    }

    private func run(said: String, _ work: @escaping @MainActor () async throws -> Void) {
        busy = true
        message = nil
        Task { @MainActor in
            do {
                try await work()
                message = said
            } catch {
                message = NanoMuseServerServices.words(error)
            }
            busy = false
            // the page of the vendor has just closed; VoiceOver lands on what came of it
            try? await Task.sleep(nanoseconds: 700_000_000)
            messageFocused = true
        }
    }
}
