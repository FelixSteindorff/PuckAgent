//
//  NanoMuseAdaptive.swift
//  nanoMuse
//
//  Two small helpers the screens share: the size of the window the app is really in, and
//  Markdown as VoiceOver should say it.
//

import SwiftUI
import UIKit

enum NanoMuseWindow {
    /// The app's window, not the display: on an iPhone Duo the display changes when the phone
    /// is opened or closed, and in Split View the window is only a part of it.
    /// Text layout may ask from a background thread; it gets the display's size, as before.
    static var bounds: CGRect {
        guard Thread.isMainThread else { return UIScreen.main.bounds }
        return MainActor.assumeIsolated { current }
    }

    @MainActor private static var current: CGRect {
        let scenes = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }
        let scene = scenes.first { $0.activationState == .foregroundActive } ?? scenes.first
        guard let window = scene?.windows.first(where: \.isKeyWindow) ?? scene?.windows.first, !window.bounds.isEmpty else {
            return UIScreen.main.bounds
        }
        return window.bounds
    }
}

enum NanoMuseSpoken {
    /// "**Tip:** see [the page](https://…)" → "Tip: see the page".
    static func plain(_ markdown: String) -> String {
        let options = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        guard let parsed = try? AttributedString(markdown: markdown, options: options) else { return markdown }
        return String(parsed.characters)
    }
}
