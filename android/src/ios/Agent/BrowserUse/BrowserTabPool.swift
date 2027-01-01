import Combine
import Foundation
import UIKit
import WebKit

// nanoMuse: what is left of the phone agent's tab pool: the tabs a person opens in the browser of a chat.

private let logger = AppLogger(category: "BrowserTabPool")

/// Process-wide cap on live `WKWebView` tabs across all `BrowserTabPool`s: each
/// one keeps a WebContent process of its own, and several chats add up.
@MainActor
final class BrowserTabPoolRegistry {
    static let shared = BrowserTabPoolRegistry()

    static let globalTabCap = 8

    private struct WeakPool {
        weak var pool: BrowserTabPool?
    }
    private var pools: [ObjectIdentifier: WeakPool] = [:]
    private var memoryWarningObserver: NSObjectProtocol?

    private init() {
        memoryWarningObserver = NotificationCenter.default.addObserver(
            forName: UIApplication.didReceiveMemoryWarningNotification,
            object: nil,
            queue: .main
        ) { _ in
            Task { @MainActor in
                for weak in BrowserTabPoolRegistry.shared.pools.values { weak.pool?.evict { _ in true } }
            }
        }
    }

    func register(_ pool: BrowserTabPool) {
        pools[ObjectIdentifier(pool)] = WeakPool(pool: pool)
    }

    var totalLiveTabs: Int { pools.values.reduce(0) { $0 + ($1.pool?.tabs.count ?? 0) } }

    /// Make room for one more tab in `requester`: the tab of another chat that was
    /// used longest ago goes, its address is kept. False when there is none to take.
    func requestSlot(for requester: BrowserTabPool) -> Bool {
        pools = pools.filter { $0.value.pool != nil }
        let live = pools.values.compactMap(\.pool)
        if live.reduce(0, { $0 + $1.tabs.count }) < Self.globalTabCap { return true }
        let others = live.filter { $0 !== requester }
            .flatMap { pool in pool.tabs.map { (pool: pool, tab: $0) } }
        guard let oldest = others.min(by: { $0.tab.lastActivityDate < $1.tab.lastActivityDate }) else { return false }
        oldest.pool.evict { $0.id == oldest.tab.id }
        return true
    }
}

@MainActor
final class BrowserTabPool: ObservableObject {
    static let maxTabs = 3

    /// How long an idle tab survives before its WKWebView is destroyed (seconds).
    static let idleTimeout: TimeInterval = 15 * 60

    /// How often to check for idle tabs (seconds).
    private static let idleCheckInterval: TimeInterval = 60

    struct Tab: Identifiable {
        let id: Int
        let manager: BrowserUseManager
        var lastActivityDate: Date = Date()
    }

    /// URLs saved from evicted tabs, keyed by tab ID, for restoration on next use.
    private var savedURLs: [Int: String] = [:]

    @Published var tabs: [Tab] = []
    @Published var selectedTabId: Int = 0
    @Published var userAgentProfile: UserAgentProfile = .mobileSafari
    @Published var customUserAgentString: String = ""

    private static let uaProfileKey = "BrowserUserAgentProfile"
    private static let uaCustomStringKey = "BrowserCustomUserAgentString"

    /// Session ID for disk persistence. Set by AIChatViewModel.
    var sessionId: String? {
        didSet {
            if let sessionId, sessionId != oldValue {
                loadPersistedURLs()
            }
        }
    }

    /// Timer that periodically evicts idle tabs.
    private var idleTimer: Timer?

    /// The manager for the currently selected UI tab.
    var activeManager: BrowserUseManager? {
        tabs.first { $0.id == selectedTabId }?.manager
    }

    init() {
        if let raw = UserDefaults.standard.string(forKey: Self.uaProfileKey),
           let profile = UserAgentProfile(rawValue: raw) {
            userAgentProfile = profile
        }
        if let custom = UserDefaults.standard.string(forKey: Self.uaCustomStringKey) {
            customUserAgentString = custom
        }
        idleTimer = Timer.scheduledTimer(withTimeInterval: Self.idleCheckInterval, repeats: true) { [weak self] _ in
            Task { @MainActor [weak self] in
                self?.evict { Date().timeIntervalSince($0.lastActivityDate) >= Self.idleTimeout }
            }
        }
        BrowserTabPoolRegistry.shared.register(self)
    }

    deinit {
        idleTimer?.invalidate()
    }

    // MARK: - Tabs

    /// Ensure tab 0 exists for the browser sheet.
    func ensureTabForUI() {
        guard !tabs.contains(where: { $0.id == 0 }) else { return }
        guard BrowserTabPoolRegistry.shared.requestSlot(for: self) else { return }
        add(makeManager(), id: 0)
    }

    /// Open another tab, up to `maxTabs`.
    func newTab() {
        guard tabs.count < Self.maxTabs, BrowserTabPoolRegistry.shared.requestSlot(for: self) else { return }
        add(makeManager(), id: (tabs.map(\.id).max() ?? -1) + 1)
    }

    private func add(_ manager: BrowserUseManager, id: Int) {
        tabs.append(Tab(id: id, manager: manager))
        selectedTabId = id
        if let url = savedURLs.removeValue(forKey: id) {
            manager.loadURL(url)
            persistURLs()
        }
    }

    /// Create a new tab using a pre-built WKWebViewConfiguration (for window.open / OAuth popups).
    /// Returns the new tab's WKWebView so the opener retains a window.opener reference.
    /// WebKit will automatically load the navigation into the returned WKWebView.
    private func openWithConfiguration(_ configuration: WKWebViewConfiguration, url: URL?) -> WKWebView? {
        guard tabs.count < Self.maxTabs, BrowserTabPoolRegistry.shared.requestSlot(for: self) else {
            // No room: load in the current tab instead
            if let url {
                activeManager?.loadURL(url.absoluteString)
            }
            return nil
        }
        let manager = BrowserUseManager(profile: userAgentProfile, customString: resolvedUserAgentString(),
                                        configuration: configuration)
        wireManager(manager)
        let id = (tabs.map(\.id).max() ?? -1) + 1
        tabs.append(Tab(id: id, manager: manager))
        selectedTabId = id
        return manager.webView
    }

    /// Close a tab. Its address is not kept: the person closed it.
    func closeTab(id: Int) {
        savedURLs.removeValue(forKey: id)
        tabs.removeAll { $0.id == id }
        selectATabThatExists()
        persistURLs()
    }

    /// Touch the activity timestamp for the selected tab (called by UI interactions).
    func touchActivity() {
        if let idx = tabs.firstIndex(where: { $0.id == selectedTabId }) {
            tabs[idx].lastActivityDate = Date()
        }
    }

    /// Keep the open addresses and start the idle clock: the browser sheet was closed.
    func sheetClosed() {
        for i in tabs.indices {
            tabs[i].manager.releaseWebViewKeyboard()
            tabs[i].lastActivityDate = Date()
        }
        persistURLs()
    }

    /// Drop the matching tabs and keep their addresses, so that they come back on next use.
    func evict(where matches: (Tab) -> Bool) {
        let going = tabs.filter(matches)
        guard !going.isEmpty else { return }
        for tab in going where !tab.manager.currentURL.isEmpty {
            savedURLs[tab.id] = tab.manager.currentURL
        }
        tabs.removeAll { tab in going.contains { $0.id == tab.id } }
        selectATabThatExists()
        persistURLs()
        logger.info("Evicted \(going.count) tab(s), \(self.tabs.count) remaining")
    }

    private func selectATabThatExists() {
        if !tabs.contains(where: { $0.id == selectedTabId }) {
            selectedTabId = tabs.first?.id ?? 0
        }
    }

    // MARK: - Managers and the browser's name

    private func makeManager() -> BrowserUseManager {
        let manager = BrowserUseManager(profile: userAgentProfile, customString: resolvedUserAgentString())
        wireManager(manager)
        return manager
    }

    private func wireManager(_ manager: BrowserUseManager) {
        manager.newWindowHandler = { [weak self] configuration, url in
            self?.openWithConfiguration(configuration, url: url)
        }
        manager.closeHandler = { [weak self] webView in
            guard let self, let tab = self.tabs.first(where: { $0.manager.webView === webView }) else { return }
            self.closeTab(id: tab.id)
        }
        // Downloads land among this chat's files.
        manager.sessionIdProvider = { [weak self] in self?.sessionId }
    }

    /// The effective UA string for the current profile.
    private func resolvedUserAgentString() -> String? {
        if userAgentProfile == .custom {
            return customUserAgentString.isEmpty ? nil : customUserAgentString
        }
        return userAgentProfile.userAgentString
    }

    func setUserAgentProfile(_ profile: UserAgentProfile) {
        userAgentProfile = profile
        UserDefaults.standard.set(profile.rawValue, forKey: Self.uaProfileKey)
        UserDefaults.standard.set(customUserAgentString, forKey: Self.uaCustomStringKey)
        for tab in tabs {
            tab.manager.setUserAgent(profile: profile, customString: resolvedUserAgentString())
        }
        objectWillChange.send() // each tab has a new web view now
    }

    // MARK: - Disk Persistence

    /// On-disk model for saved tab URLs.
    private struct PersistedTabs: Codable {
        var tabURLs: [Int: String]    // tab ID → URL (live + evicted)
        var selectedTabId: Int
    }

    private static func storeURL(for sessionId: String) -> URL {
        let dir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
            .appendingPathComponent("MinisChat/browser_tabs", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir.appendingPathComponent("\(sessionId).json")
    }

    /// Collect all known URLs (live tabs + savedURLs) and write to disk.
    private func persistURLs() {
        guard let sessionId else { return }
        var allURLs = savedURLs
        for tab in tabs where !tab.manager.currentURL.isEmpty {
            allURLs[tab.id] = tab.manager.currentURL
        }
        guard !allURLs.isEmpty else {
            Self.deletePersistedData(for: sessionId)
            return
        }
        do {
            let encoded = try JSONEncoder().encode(PersistedTabs(tabURLs: allURLs, selectedTabId: selectedTabId))
            try encoded.write(to: Self.storeURL(for: sessionId), options: .atomic)
        } catch {
            logger.error("Failed to persist tab URLs: \(error.localizedDescription)")
        }
    }

    /// Load persisted tab URLs into savedURLs for lazy restoration.
    private func loadPersistedURLs() {
        guard let sessionId, let data = try? Data(contentsOf: Self.storeURL(for: sessionId)) else { return }
        do {
            let persisted = try JSONDecoder().decode(PersistedTabs.self, from: data)
            let liveIds = Set(tabs.map(\.id))
            savedURLs.merge(persisted.tabURLs.filter { !liveIds.contains($0.key) }) { _, new in new }
        } catch {
            logger.error("Failed to load persisted tab URLs: \(error.localizedDescription)")
        }
    }

    /// Delete persisted tab data for a session (called on session delete).
    static func deletePersistedData(for sessionId: String) {
        try? FileManager.default.removeItem(at: storeURL(for: sessionId))
    }
}
