//
//  PuckOwnPage.swift
//  nanoMuse
//
//  A web page among the phone's own files, mostly one the agent wrote. A picture in it is requested
//  as soon as the page opens, and its address goes out with the request, so a page the agent read
//  could have it write one that carries private things (PuckPictures). While such a page is shown,
//  nothing in it reaches another computer: no picture, style, font, script, frame, form or
//  connection. What lies beside it, and what it carries itself, loads as ever, its own scripts
//  included. A link to another site opens after a question that shows the whole address. The web
//  app's side of this is ARTIFACT_CSP in nanomuse/server/api.py.
//

import UIKit
import WebKit

@MainActor
final class PuckOwnPage: NSObject, WKNavigationDelegate {
    nonisolated static func isOwn(_ url: URL?) -> Bool { ["file", "minis"].contains(url?.scheme?.lowercased() ?? "") }

    /// Everything is held back but what cannot leave the phone, and of the files all but those in the
    /// folder of the page and below: its scripts may read files, or they could not read their own.
    nonisolated static func rules(_ page: URL) -> String {
        func rule(_ filter: String, _ action: String) -> [String: Any] { ["trigger": ["url-filter": filter, "url-filter-is-case-sensitive": true], "action": ["type": action]] }
        var own = ["minis:", "data:", "blob:", "about:"]
        if page.isFileURL {
            let folder = page.deletingLastPathComponent().absoluteString
            // the same folder has two names on an iPhone
            let other = folder.hasPrefix("file:///private/") ? "file:///" + folder.dropFirst("file:///private/".count) : "file:///private/" + folder.dropFirst("file:///".count)
            own += [folder, other].map(NSRegularExpression.escapedPattern(for:))
        }
        // the rules know no "or"; a slash in disguise would lead out of the folder again
        let all = [rule(".*", "block")] + own.map { rule("^" + $0, "ignore-previous-rules") } + [rule("^file:.*%2[fF]", "block")]
        return (try? JSONSerialization.data(withJSONObject: all)).map { String(decoding: $0, as: UTF8.self) } ?? ""
    }

    /// Two things the rules do not reach. A call between browsers, which connects by itself. And a
    /// link: WebKit connects to its site as soon as it is clicked, before anybody is asked, and a
    /// script can click, so a click by a script does nothing on a link that leads out.
    private static let page = """
    (() => {
      const fix = (on, name, value) => { try { Object.defineProperty(on, name, { value, configurable: false, writable: false }) } catch (e) {} };
      for (const name of ["RTCPeerConnection", "webkitRTCPeerConnection", "RTCDataChannel", "WebTransport"]) fix(window, name, undefined);
      \(out)
      const { click } = HTMLElement.prototype, { dispatchEvent } = EventTarget.prototype;
      fix(HTMLElement.prototype, "click", function () { if (!out(this)) return click.call(this) });
      fix(EventTarget.prototype, "dispatchEvent", function (event) { return this instanceof Node && event && event.type !== "message" && out(this) ? true : dispatchEvent.call(this, event) });
    })()
    """

    /// The tap on such a link is told to the app instead, which asks. In a world of its own, where
    /// the page's scripts reach neither it nor the app.
    private static let tap = """
    (() => {
      \(out)
      for (const kind of ["click", "auxclick"]) window.addEventListener(kind, event => {
        const to = event.composedPath().map(one => one instanceof Element ? out(one) : null).find(Boolean);
        if (!to) return;
        event.preventDefault();
        event.stopImmediatePropagation();
        window.webkit.messageHandlers.\(handler).postMessage(to);
      }, true);
    })()
    """

    /// Where the link around an element leads, when that is out of the phone's own files.
    private static let out = """
    const out = one => {
        for (; one; one = one.parentNode || one.host) {
          if (!["a", "area"].includes(String(one.localName))) continue;
          const href = one.getAttribute("href") ?? one.getAttribute("xlink:href");
          if (href === null) continue;
          try { const to = new URL(href, one.ownerDocument.baseURI); if (!["file:", "minis:", "data:", "blob:", "about:", "javascript:"].includes(to.protocol)) return to.href } catch (e) {}
        }
        return null;
      };
    """

    private static let handler = "puckLink"
    static let world = WKContentWorld.world(name: "puck")

    private final class Tap: NSObject, WKScriptMessageHandler {
        func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
            if let url = (message.body as? String).flatMap(URL.init(string:)) { PuckOwnPage.ask(url) }
        }
    }

    private static var made: (rules: String, list: WKContentRuleList)?

    /// Holds the web view back, then loads. A page is not shown without the rules.
    static func shut(_ webView: WKWebView, for url: URL, then load: @escaping @MainActor () -> Void, failed: @escaping @MainActor (Error) -> Void = { _ in }) {
        let controller = webView.configuration.userContentController
        func ready(_ list: WKContentRuleList) {
            controller.removeAllContentRuleLists() // the folder may be another one now
            controller.add(list)
            load()
        }
        if !controller.userScripts.contains(where: { $0.source == page }) {
            controller.addUserScript(WKUserScript(source: page, injectionTime: .atDocumentStart, forMainFrameOnly: false))
            controller.addUserScript(WKUserScript(source: tap, injectionTime: .atDocumentStart, forMainFrameOnly: false, in: world))
            controller.add(Tap(), contentWorld: world, name: handler)
            webView.allowsLinkPreview = false // a long press would fetch the site
        }
        let rules = rules(url)
        if let made, made.rules == rules { return ready(made.list) }
        WKContentRuleListStore.default().compileContentRuleList(forIdentifier: "puck.own-page", encodedContentRuleList: rules) { list, error in
            guard let list else { return failed(error ?? WKError(.contentRuleListStoreCompileFailed)) }
            made = (rules, list)
            ready(list)
        }
    }

    /// Where the page may go: nowhere outside. A page that sends itself somewhere, or a form, stays;
    /// a tapped link has been told to `Tap`.
    static func policy(_ action: WKNavigationAction) -> WKNavigationActionPolicy {
        guard let url = action.request.url, let scheme = url.scheme?.lowercased() else { return .cancel }
        let inside = action.targetFrame.map { !$0.isMainFrame } ?? false
        if ["file", "about", "blob"].contains(scheme) || (inside && ["data", "minis"].contains(scheme)) { return .allow }
        if scheme == "minis", action.navigationType == .linkActivated { UIApplication.shared.open(url) }
        return .cancel
    }

    private static weak var question: UIAlertController?

    static func ask(_ url: URL) {
        guard question == nil, let top = PuckPush.topController() else { return }
        let alert = UIAlertController(title: AppLocalized("Open this address?"), message: url.absoluteString, preferredStyle: .alert)
        alert.addAction(UIAlertAction(title: AppLocalized("Cancel"), style: .cancel))
        alert.addAction(UIAlertAction(title: AppLocalized("Open"), style: .default) { _ in UIApplication.shared.open(url) })
        question = alert
        top.present(alert, animated: true)
    }

    // MARK: For a web view without a delegate of its own

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping @MainActor @Sendable (WKNavigationActionPolicy) -> Void) {
        decisionHandler(Self.policy(action))
    }
}
