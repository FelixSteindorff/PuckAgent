import WebKit
import XCTest
@testable import Minis

/// A page from the phone's own files looks as it was made and reaches no other computer. A small
/// server in the test counts who comes.
@MainActor
final class PuckOwnPageTests: XCTestCase {
    private var site: Site!
    private var folder: URL!
    private var window: UIWindow?

    override func setUp() async throws {
        // an alert another test left open would be taken for the question, and nothing opens over it
        for _ in 0..<5 {
            guard let left = question() else { break }
            await withCheckedContinuation { done in (left.presentingViewController ?? left).dismiss(animated: false) { done.resume() } }
        }
        site = try await Site.open()
        folder = FileManager.default.temporaryDirectory.appendingPathComponent("own page (1)+ä." + UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
    }

    override func tearDown() async throws {
        window?.isHidden = true
        window = nil
        site.close()
        try? FileManager.default.removeItem(at: folder)
    }

    /// Everything a page can ask another computer for, one path each.
    private func outward(_ to: String) -> String {
        """
        <link rel="preconnect" href="\(to)"><link rel="prefetch" href="\(to)/prefetch"><link rel="preload" as="image" href="\(to)/preload.png">
        <link rel="icon" href="\(to)/icon.png"><link rel="stylesheet" href="\(to)/style.css"><script src="\(to)/script.js"></script>
        <style>@import url("\(to)/import.css"); @font-face { font-family: F; src: url("\(to)/font.woff2") } p { font-family: F; background: url("\(to)/back.png") }</style>
        <p>Text</p><img src="\(to)/picture.png"><img srcset="\(to)/set.png 1x"><svg><image href="\(to)/svg.png" width="9" height="9"/></svg>
        <video src="\(to)/video.mp4" poster="\(to)/poster.png" preload="auto"></video><audio src="\(to)/audio.mp3" preload="auto"></audio>
        <iframe src="\(to)/frame"></iframe><iframe srcdoc="<img src='\(to)/inner.png'>"></iframe><object data="\(to)/object.svg"></object><embed src="\(to)/embed.svg">
        <form id="form" action="\(to)/form" target="_self"><input name="a" value="b"></form>
        <script>
          const tries = [() => fetch("\(to)/fetch", { mode: "no-cors" }), () => navigator.sendBeacon("\(to)/beacon", "x"), () => new WebSocket("\(to)/socket".replace("http", "ws")),
            () => new EventSource("\(to)/events"), () => { const x = new XMLHttpRequest(); x.open("GET", "\(to)/xhr"); x.send() }, () => { new Image().src = "\(to)/late.png" },
            () => new Worker(URL.createObjectURL(new Blob(["fetch('\(to)/worker')"])))];
          for (const one of tries) try { const r = one(); if (r && r.catch) r.catch(() => {}) } catch (e) {}
        </script>
        """
    }

    private let own = """
    <link rel="stylesheet" href="own.css"><script src="own.js"></script><h1 id="title">Roof</h1>
    <img id="beside" src="pictures/roof.png"><img id="carried" src="DATA">
    <iframe id="frame" src="other.html"></iframe>
    """

    private func write(_ text: String) throws -> URL {
        let picture = UIGraphicsImageRenderer(size: CGSize(width: 30, height: 10)).pngData { $0.fill(CGRect(x: 0, y: 0, width: 30, height: 10)) }
        try FileManager.default.createDirectory(at: folder.appendingPathComponent("pictures"), withIntermediateDirectories: true)
        try picture.write(to: folder.appendingPathComponent("pictures/roof.png"))
        try "h1 { color: rgb(1, 2, 3) }".write(to: folder.appendingPathComponent("own.css"), atomically: true, encoding: .utf8)
        try "window.ran = true".write(to: folder.appendingPathComponent("own.js"), atomically: true, encoding: .utf8)
        try "<p>Other</p><script>parent.postMessage('other', '*')</script>".write(to: folder.appendingPathComponent("other.html"), atomically: true, encoding: .utf8)
        let page = folder.appendingPathComponent("page.html")
        try ("<!DOCTYPE html><meta charset='utf-8'><script>addEventListener('message', e => window.heard = e.data)</script>"
            + text.replacingOccurrences(of: "DATA", with: "data:image/png;base64," + picture.base64EncodedString())).write(to: page, atomically: true, encoding: .utf8)
        return page
    }

    private func show(_ webView: WKWebView) throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UIViewController()
        window.rootViewController?.view.addSubview(webView)
        webView.frame = CGRect(x: 0, y: 0, width: 300, height: 500)
        window.makeKeyAndVisible()
        self.window = window
    }

    private func holder(_ page: URL) async throws -> WebViewHolder {
        let holder = WebViewHolder(url: page, localFile: true)
        try show(holder.webView)
        holder.startIfNeeded()
        try await loaded(holder.webView)
        return holder
    }

    private func loaded(_ webView: WKWebView) async throws {
        for _ in 0..<200 {
            if (try? await webView.evaluateJavaScript("location.protocol + document.readyState")) as? String == "file:complete" { return }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        XCTFail("not loaded")
    }

    private func question() -> UIAlertController? {
        let windows = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.flatMap(\.windows)
        for window in windows {
            var top = window.rootViewController
            while let next = top?.presentedViewController { top = next }
            if let alert = top as? UIAlertController { return alert }
        }
        return nil
    }

    private func pause(_ seconds: Double) async throws { try await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000)) }

    // MARK: -

    /// The same page without the rules: so the next test counts something.
    func testTheTestSeesWhatAPageAsksFor() async throws {
        let webView = WKWebView()
        try show(webView)
        webView.loadFileURL(try write(outward(site.address)), allowingReadAccessTo: folder)
        try await pause(3)
        let asked = Set(site.asked)
        for path in ["/picture.png", "/set.png", "/svg.png", "/inner.png", "/style.css", "/script.js", "/import.css", "/back.png", "/poster.png", "/frame", "/late.png", "/fetch"] {
            XCTAssertTrue(asked.contains(path), "\(path) of \(asked)")
        }
    }

    func testAnOwnPageReachesNoOtherComputer() async throws {
        let holder = try await holder(write(outward(site.address)))
        try await pause(3)
        XCTAssertEqual(site.asked, [])
        XCTAssertEqual(site.visited, 0)
        let calls = try await holder.webView.evaluateJavaScript("typeof RTCPeerConnection + typeof document.querySelector('iframe[srcdoc]').contentWindow.RTCPeerConnection + typeof document.body.appendChild(document.createElement('iframe')).contentWindow.RTCPeerConnection") as? String
        XCTAssertEqual(calls, "undefinedundefinedundefined")
        // it is asked anew as well
        holder.reload()
        try await pause(2)
        XCTAssertEqual(site.visited, 0)
    }

    func testAnOwnPageLooksAsItWasMade() async throws {
        let holder = try await holder(write(own))
        try await pause(1)
        let seen = try await holder.webView.evaluateJavaScript("""
        [getComputedStyle(document.getElementById("title")).color, document.getElementById("beside").naturalWidth > 0,
         document.getElementById("carried").naturalWidth > 0, window.ran === true, window.heard].join("|")
        """) as? String
        XCTAssertEqual(seen, "rgb(1, 2, 3)|true|true|true|other")
        XCTAssertNil(holder.loadError)
    }

    /// Its scripts read what lies beside the page, as they always did, and nothing else on the phone.
    func testScriptsReadOnlyWhatLiesBesideThePage() async throws {
        let page = try write("<canvas id='c'></canvas><script type='module'>import { word } from './module.js'; window.module = word</script>")
        try "export const word = 'module'".write(to: folder.appendingPathComponent("module.js"), atomically: true, encoding: .utf8)
        try #"{"a": "beside"}"#.write(to: folder.appendingPathComponent("data.json"), atomically: true, encoding: .utf8)
        try "onmessage = () => postMessage('worker')".write(to: folder.appendingPathComponent("worker.js"), atomically: true, encoding: .utf8)
        let secret = folder.deletingLastPathComponent().appendingPathComponent(UUID().uuidString + ".txt")
        let shared = AIChatViewModel.minisSharedPersistentDir.appendingPathComponent(UUID().uuidString + ".txt")
        try FileManager.default.createDirectory(at: AIChatViewModel.minisSharedPersistentDir, withIntermediateDirectories: true)
        for one in [secret, shared] { try "secret".write(to: one, atomically: true, encoding: .utf8) }
        defer { for one in [secret, shared] { try? FileManager.default.removeItem(at: one) } }
        XCTAssertNotNil(AIChatViewModel.resolveMinisURL(try XCTUnwrap(URL(string: "minis://shared/" + shared.lastPathComponent))))
        let holder = try await holder(page)
        try await pause(0.5)
        let found = try await holder.webView.callAsyncJavaScript("""
        const text = async url => { try { return await (await fetch(url)).text() } catch (e) { return "no" } };
        const asked = url => new Promise(done => { const x = new XMLHttpRequest(); x.onload = () => done(x.responseText || "no"); x.onerror = () => done("no"); try { x.open("GET", url); x.send() } catch (e) { done("no") } });
        const drawn = () => new Promise(done => { const i = new Image(); i.onload = () => { try { const c = document.getElementById("c").getContext("2d"); c.drawImage(i, 0, 0); done("" + c.getImageData(0, 0, 1, 1).data[3]) } catch (e) { done("no") } }; i.onerror = () => done("no"); i.src = "pictures/roof.png" });
        const works = () => new Promise(done => { try { const w = new Worker("worker.js"); w.onmessage = e => done(e.data); w.onerror = () => done("no"); w.postMessage(1) } catch (e) { done("no") }; setTimeout(() => done("no"), 2000) });
        const framed = url => new Promise(done => { const f = document.createElement("iframe"); f.onload = () => { try { done(f.contentDocument.body.textContent || "no") } catch (e) { done("no") } }; f.src = url; document.body.append(f); setTimeout(() => done("no"), 1500) });
        return { fetch: await text("data.json"), xhr: await asked("data.json"), canvas: await drawn(), module: window.module || "no", worker: await works(),
                 file: await text(secret), fileXhr: await asked(secret), disguised: await text(".." + "%2F" + secret.split("/").pop()), fileFrame: await framed(secret),
                 minis: await text(shared), minisXhr: await asked(shared), minisFrame: await framed(shared) };
        """, arguments: ["secret": secret.absoluteString, "shared": "minis://shared/" + shared.lastPathComponent], contentWorld: .page) as? [String: String]
        XCTAssertEqual(found, ["fetch": #"{"a": "beside"}"#, "xhr": #"{"a": "beside"}"#, "canvas": "255", "module": "module", "worker": "worker",
                               "file": "no", "fileXhr": "no", "disguised": "no", "fileFrame": "no", "minis": "no", "minisXhr": "no", "minisFrame": "no"])
    }

    /// A page cannot send itself, or a form, to another site.
    func testAnOwnPageDoesNotGoElsewhereByItself() async throws {
        let holder = try await holder(write(outward(site.address) + "<a id='link' href='\(site.address)/link'>News</a>"))
        for step in ["location.href = '\(site.address)/gone?q=1'", "document.getElementById('form').submit()", "window.open('\(site.address)/window')",
                     // WebKit would connect at the click already
                     "document.getElementById('link').click()", "document.getElementById('link').dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))",
                     "(() => { const a = document.createElement('a'); a.href = '\(site.address)/loose'; a.click() })()",
                     "(() => { const f = document.createElement('iframe'); document.body.append(f); f.contentWindow.HTMLElement.prototype.click.call(document.getElementById('link')) })()",
                     "(() => { const f = document.createElement('iframe'); document.body.append(f); const a = document.createElement('a'); a.href = '\(site.address)/loose'; f.contentWindow.HTMLElement.prototype.click.call(a) })()"] {
            _ = try await holder.webView.evaluateJavaScript(step + "; 0")
            try await pause(0.5)
            XCTAssertEqual(holder.webView.url?.lastPathComponent, "page.html", step)
            XCTAssertEqual(site.visited, 0, step)
            XCTAssertNil(question(), step)
        }
    }

    /// The file browser's web view has no delegate but this one.
    func testAWebViewOfItsOwnIsHeldBackToo() async throws {
        let webView = WKWebView(), delegate = PuckOwnPage()
        try show(webView)
        webView.navigationDelegate = delegate
        let page = try write(outward(site.address))
        PuckOwnPage.shut(webView, for: page, then: { webView.loadFileURL(page, allowingReadAccessTo: page.deletingLastPathComponent()) })
        try await loaded(webView)
        _ = try await webView.evaluateJavaScript("location.href = '\(site.address)/gone'; 0")
        try await pause(1)
        XCTAssertEqual(webView.url?.lastPathComponent, "page.html")
        XCTAssertEqual(site.visited, 0)
    }

    /// A link asks first, with the whole address.
    func testALinkAsksWithItsWholeAddress() async throws {
        let holder = try await holder(write("<a href='\(site.address)/news?q=1'><b id='b'>News</b></a>"))
        // where the page's own scripts do not reach, a click goes the way of a tap
        _ = try await holder.webView.evaluateJavaScript("document.getElementById('b').click(); 0", in: nil, contentWorld: PuckOwnPage.world)
        try await pause(1)
        let alert = try XCTUnwrap(question())
        XCTAssertEqual(alert.message, site.address + "/news?q=1")
        XCTAssertEqual(alert.actions.count, 2)
        alert.dismiss(animated: false)
        XCTAssertEqual(site.visited, 0)
    }
}
