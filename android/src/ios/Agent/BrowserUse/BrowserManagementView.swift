import SwiftUI
import WebKit

/// What the browser of a chat keeps and how it calls itself towards websites.
/// nanoMuse: opened from the browser itself; the width for an agent's pictures of a page is gone.
struct BrowserManagementView: View {
    @ObservedObject var pool: BrowserTabPool

    @State private var cookies: [HTTPCookie] = []
    @State private var showClearConfirm = false
    @State private var searchText = ""
    @State private var customUA = ""

    /// Each domain that keeps cookies, with their number.
    private var domains: [(name: String, count: Int)] {
        let filtered = searchText.isEmpty ? cookies : cookies.filter { $0.domain.localizedCaseInsensitiveContains(searchText) }
        return Dictionary(grouping: filtered, by: \.domain)
            .map { (name: $0.key, count: $0.value.count) }
            .sorted { $0.name < $1.name }
    }

    var body: some View {
        List {
            userAgentSection
            cookiesSection
            domainListSection
        }
        .searchable(text: $searchText, prompt: "Filter by domain")
        .navigationTitle("Browser Settings")
        .navigationBarTitleDisplayMode(.inline)
        .confirmationDialog("Clear All Cookies?", isPresented: $showClearConfirm, titleVisibility: .visible) {
            Button("Clear All", role: .destructive) { clearAll() }
        } message: {
            Text("This will remove all cookies and website data from the Puck browser.")
        }
        .task { await loadCookies() }
    }

    // MARK: - User Agent Section

    private var userAgentSection: some View {
        Section {
            userAgentRow(.mobileSafari)
            userAgentRow(.desktopSafari)
            userAgentRow(.custom)
            TextField("Enter custom user agent...", text: $customUA, axis: .vertical)
                .font(.footnote.monospaced())
                .lineLimit(2...4)
                .autocorrectionDisabled()
                .textInputAutocapitalization(.never)
                .onAppear { customUA = pool.customUserAgentString }
        } header: {
            Text("User Agent")
        } footer: {
            Text(AppLocalized("How the browser introduces itself to websites. Open pages are loaded again."))
        }
    }

    private func userAgentRow(_ profile: UserAgentProfile) -> some View {
        Button {
            if profile == .custom { pool.customUserAgentString = customUA.trimmingCharacters(in: .whitespacesAndNewlines) }
            pool.setUserAgentProfile(profile)
        } label: {
            HStack {
                Label(profile.displayName, systemImage: profile.icon)
                    .foregroundStyle(Color(UIColor.label))
                Spacer()
                if pool.userAgentProfile == profile {
                    Image(systemName: "checkmark")
                        .foregroundStyle(Color.accentColor)
                        .accessibilityHidden(true)
                }
            }
        }
        .disabled(profile == .custom && customUA.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        .accessibilityAddTraits(pool.userAgentProfile == profile ? .isSelected : [])
    }

    // MARK: - Cookies

    private var cookiesSection: some View {
        Section {
            HStack {
                Text("Cookies")
                Spacer()
                Text("\(cookies.count)")
                    .foregroundStyle(.secondary)
            }
            .accessibilityElement(children: .combine)

            Button(role: .destructive) {
                showClearConfirm = true
            } label: {
                Label("Clear All Cookies", systemImage: "trash")
            }
        } header: {
            Text("Cookies & Data")
        } footer: {
            Text("Clearing cookies will sign you out of all websites in the Puck browser.")
        }
    }

    @ViewBuilder
    private var domainListSection: some View {
        if !domains.isEmpty {
            Section {
                ForEach(domains, id: \.name) { domain in
                    HStack {
                        Text(verbatim: domain.name)
                        Spacer()
                        Text("\(domain.count)")
                            .foregroundStyle(.secondary)
                    }
                    .accessibilityElement(children: .combine)
                    .swipeActions(edge: .trailing, allowsFullSwipe: true) {
                        Button(role: .destructive) {
                            clear(domain.name)
                        } label: {
                            Label("Delete", systemImage: "trash")
                        }
                    }
                }
            } header: {
                Text(searchText.isEmpty ? "Domains" : "Results")
            }
        }
    }

    // MARK: - Data

    /// All browser web views share `.default()`, so no open tab is needed.
    private func loadCookies() async {
        cookies = await WKWebsiteDataStore.default().httpCookieStore.allCookies()
    }

    private func clearAll() {
        PuckBrowserData.clearAll { cookies = [] }
    }

    private func clear(_ domain: String) {
        let going = cookies.filter { $0.domain == domain }
        cookies.removeAll { $0.domain == domain }
        PuckBrowserData.removeOldCopies()
        Task {
            for cookie in going { await WKWebsiteDataStore.default().httpCookieStore.deleteCookie(cookie) }
        }
    }
}

/// What the browser of this app keeps about websites.
@MainActor
enum PuckBrowserData {
    /// Copies of the cookies an earlier version kept for its own agent, one file for each domain.
    /// Nothing reads them any more, and someone who clears a sign-in means these too.
    static var oldCopies: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("BrowserCookieBackup", isDirectory: true)
    }

    static func removeOldCopies() {
        try? FileManager.default.removeItem(at: oldCopies)
    }

    static func clearAll(_ done: @escaping () -> Void = {}) {
        removeOldCopies()
        WKWebsiteDataStore.default().removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast, completionHandler: done)
    }
}
