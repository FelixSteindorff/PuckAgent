import WebKit
import XCTest
@testable import Minis

/// The browser a person opens in a chat: its tabs, and clearing what it keeps about websites.
@MainActor
final class PuckBrowserTests: XCTestCase {
    private let chat = "browser-test-\(UUID().uuidString)"

    override func tearDown() async throws {
        BrowserTabPool.deletePersistedData(for: chat)
    }

    func testTabsOpenUpToTheLimitAndClosingPicksOneThatIsThere() {
        let pool = BrowserTabPool()
        pool.sessionId = chat
        pool.ensureTabForUI()
        pool.ensureTabForUI()
        XCTAssertEqual(pool.tabs.map(\.id), [0])
        for _ in 0..<5 { pool.newTab() }
        XCTAssertEqual(pool.tabs.map(\.id), [0, 1, 2])
        XCTAssertEqual(pool.selectedTabId, 2)
        pool.closeTab(id: 2)
        XCTAssertEqual(pool.selectedTabId, 0)
        XCTAssertNotNil(pool.activeManager)
    }

    /// The addresses come back in a new pool, as after a restart; a closed tab does not.
    func testOpenAddressesComeBackAndClosedOnesDoNot() {
        let pool = BrowserTabPool()
        pool.sessionId = chat
        pool.ensureTabForUI()
        pool.newTab()
        pool.tabs[0].manager.currentURL = "https://kept.example/"
        pool.tabs[1].manager.currentURL = "https://closed.example/"
        pool.closeTab(id: 1)
        pool.evict { _ in true }
        XCTAssertTrue(pool.tabs.isEmpty)

        let later = BrowserTabPool()
        later.sessionId = chat
        later.ensureTabForUI()
        later.newTab()
        XCTAssertEqual(later.tabs[0].manager.webView.url?.host ?? later.tabs[0].manager.currentURL, "kept.example")
        XCTAssertNil(later.tabs[1].manager.webView.url)
        later.tabs.forEach { $0.manager.stopLoading() }
    }

    /// A file an earlier version wrote, with the width its agent had set, is still read.
    func testTheTabsOfAnEarlierVersionAreRead() throws {
        let dir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("MinisChat/browser_tabs")
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try Data(#"{"tabURLs":{"0":"https://old.example/"},"selectedTabId":0,"sessionViewportWidth":800,"sessionViewportHeight":600}"#.utf8)
            .write(to: dir.appendingPathComponent("\(chat).json"))
        let pool = BrowserTabPool()
        pool.sessionId = chat
        pool.ensureTabForUI()
        XCTAssertEqual(pool.activeManager?.webView.url?.host, "old.example")
        pool.activeManager?.stopLoading()
    }

    func testClearingTakesTheCookiesAndTheCopiesOfAnEarlierVersion() async throws {
        let store = WKWebsiteDataStore.default().httpCookieStore
        let cookie = try XCTUnwrap(HTTPCookie(properties: [.name: "session", .value: "invented", .domain: "shop.example", .path: "/", .expires: Date().addingTimeInterval(3600)]))
        await store.setCookie(cookie)
        try FileManager.default.createDirectory(at: PuckBrowserData.oldCopies, withIntermediateDirectories: true)
        try Data("invented".utf8).write(to: PuckBrowserData.oldCopies.appendingPathComponent("shop.example.txt"))

        await withCheckedContinuation { done in PuckBrowserData.clearAll { done.resume() } }

        let left = await store.allCookies()
        XCTAssertFalse(left.contains { $0.domain.contains("shop.example") })
        XCTAssertFalse(FileManager.default.fileExists(atPath: PuckBrowserData.oldCopies.path))
    }

    func testTheNameTowardsWebsitesReachesOpenTabs() {
        let before = (UserDefaults.standard.string(forKey: "BrowserUserAgentProfile"), UserDefaults.standard.string(forKey: "BrowserCustomUserAgentString"))
        defer {
            UserDefaults.standard.set(before.0, forKey: "BrowserUserAgentProfile")
            UserDefaults.standard.set(before.1, forKey: "BrowserCustomUserAgentString")
        }
        let pool = BrowserTabPool()
        pool.ensureTabForUI()
        pool.setUserAgentProfile(.desktopSafari)
        XCTAssertEqual(pool.activeManager?.webView.customUserAgent, UserAgentProfile.desktopSafari.userAgentString)
        pool.customUserAgentString = "Invented/1.0"
        pool.setUserAgentProfile(.custom)
        XCTAssertEqual(pool.activeManager?.webView.customUserAgent, "Invented/1.0")
        XCTAssertEqual(BrowserTabPool().userAgentProfile, .custom)
    }
}
