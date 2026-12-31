import WebKit
import XCTest
@testable import Minis

/// A formula in an answer asks no other computer for anything. A small server in the test counts.
@MainActor
final class PuckFormulaTests: XCTestCase {
    private var site: Site!
    private var folder: URL!
    private var window: UIWindow?

    override func setUp() async throws {
        site = try await Site.open()
        folder = FileManager.default.temporaryDirectory.appendingPathComponent("formula." + UUID().uuidString)
        let page = try XCTUnwrap(Bundle.main.url(forResource: "katex-render", withExtension: "html", subdirectory: "KaTeX"))
        try FileManager.default.copyItem(at: page.deletingLastPathComponent(), to: folder)
    }

    override func tearDown() async throws {
        window?.isHidden = true
        window = nil
        site.close()
        try? FileManager.default.removeItem(at: folder)
    }

    private final class Ear: NSObject, WKScriptMessageHandler {
        var html: String?
        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            html = (message.body as? [String: Any])?["html"] as? String ?? ""
        }
    }

    private var outward: [String] {
        let to = site.address
        return [#"\includegraphics[height=1em]{\#(to)/graphic.png}"#, #"\href{\#(to)/link}{x}"#, #"\url{\#(to)/url}"#,
                #"\htmlStyle{background: url(\#(to)/style.png)}{x}"#]
    }

    /// Sets each formula in the app's own page and says what the page made.
    private func set(_ formulas: [String], trusting: Bool, shut: Bool) async throws -> [String] {
        let page = folder.appendingPathComponent("katex-render.html")
        let text = try String(contentsOf: page, encoding: .utf8)
        XCTAssertTrue(text.contains("trust: "))
        try text.replacingOccurrences(of: "trust: \(!trusting)", with: "trust: \(trusting)").write(to: page, atomically: true, encoding: .utf8)
        let ear = Ear(), configuration = WKWebViewConfiguration()
        configuration.userContentController.add(ear, name: "mathRendered")
        configuration.preferences.setValue(true, forKey: "allowFileAccessFromFileURLs")
        let webView = WKWebView(frame: CGRect(x: 0, y: 0, width: 300, height: 300), configuration: configuration)
        let window = UIWindow(windowScene: try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first))
        window.rootViewController = UIViewController()
        window.rootViewController?.view.addSubview(webView)
        window.isHidden = false
        self.window = window
        let load = { _ = webView.loadFileURL(page, allowingReadAccessTo: self.folder) }
        if shut { PuckOwnPage.shut(webView, for: page, then: load) } else { load() }
        try await until { (try? await webView.evaluateJavaScript("typeof renderMath === 'function' && typeof katex === 'object'")) as? Bool == true }
        var made: [String] = []
        for formula in formulas {
            ear.html = nil
            _ = try await webView.callAsyncJavaScript("renderMath(formula, false, 17)", arguments: ["formula": formula], contentWorld: .page)
            try await until { ear.html != nil }
            made.append(ear.html ?? "")
            try await Task.sleep(nanoseconds: 300_000_000)
        }
        return made
    }

    private func until(_ done: () async -> Bool) async throws {
        for _ in 0..<250 { if await done() { return }; try await Task.sleep(nanoseconds: 20_000_000) }
        XCTFail("waited in vain")
    }

    /// Without either protection the picture is asked for, so the server does count.
    func testTheServerCounts() async throws {
        let made = try await set(outward, trusting: true, shut: false)
        XCTAssertTrue(site.asked.contains("/graphic.png"))
        XCTAssertTrue(site.asked.contains("/style.png"))
        XCTAssertTrue(made[1].contains("<a "))
    }

    func testAFormulaCarriesNoPictureAndNoLink() async throws {
        for html in try await set(outward, trusting: false, shut: false) {
            for part in ["<img", "<a ", "href=", "src=", "url("] { XCTAssertFalse(html.contains(part), html) }
        }
        XCTAssertEqual(site.visited, 0)
    }

    func testThePageItselfReachesNobody() async throws {
        let made = try await set(outward, trusting: true, shut: true)
        XCTAssertTrue(made[0].contains("<img"))
        XCTAssertEqual(site.visited, 0)
    }

    /// The renderer the app uses, from the formula to the picture of it.
    func testTheRendererSetsFormulasAndAsksNobody() async throws {
        for formula in outward + [#"\frac{a}{b}"#, #"\ce{H2O}"#, #"\sum_{i=1}^n x_i"#] {
            let size: CGSize = await withCheckedContinuation { done in
                KaTeXRenderer.shared.render(latex: formula, displayMode: true) { image, size in done.resume(returning: image == nil ? .zero : size) }
            }
            XCTAssertGreaterThan(size.width, 5, formula)
        }
        try await Task.sleep(nanoseconds: 500_000_000)
        XCTAssertEqual(site.visited, 0)
    }

    /// The letters are KaTeX's own, which lie beside the page.
    func testTheLettersStillLoad() async throws {
        _ = try await set([#"\frac{a}{b}"#], trusting: false, shut: true)
        let webView = try XCTUnwrap(window?.rootViewController?.view.subviews.compactMap { $0 as? WKWebView }.first)
        let loaded = try await webView.evaluateJavaScript("[...document.fonts].filter(f => f.status === 'loaded').map(f => f.family).join()") as? String ?? ""
        XCTAssertTrue(loaded.contains("KaTeX_Math"), loaded)
    }
}
