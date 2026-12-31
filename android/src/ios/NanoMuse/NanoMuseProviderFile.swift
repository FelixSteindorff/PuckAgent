//
//  NanoMuseProviderFile.swift
//  nanoMuse
//
//  A file with a provider's settings, as an earlier version exported it, shared to Puck or opened
//  with it. It can hold a key. Providers live on the server, so the file is not taken over: it goes
//  neither into the chat nor anywhere else, and the person is told where providers are set up.
//

import SwiftUI

enum NanoMuseProviderFile {
    /// Whether this is such an export, whatever the file is called.
    static func holds(_ data: Data) -> Bool {
        guard let object = try? JSONSerialization.jsonObject(with: data) else { return false }
        let rows = (object as? [[String: Any]]) ?? (object as? [String: Any]).map { [$0] } ?? []
        return rows.contains { $0["providerType"] is String && $0["credentialType"] is String }
    }

    static func holds(_ url: URL) -> Bool {
        // an export is small, and nothing big is read for this
        guard let size = try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize, size < 4_000_000,
              let data = try? Data(contentsOf: url) else { return false }
        return holds(data)
    }

    /// iOS puts a copy in the app's own inbox for some ways of opening a file.
    static func forget(_ url: URL) {
        if url.deletingLastPathComponent().lastPathComponent == "Inbox" { try? FileManager.default.removeItem(at: url) }
    }
}

struct NanoMuseProviderFileNotice: ViewModifier {
    @Binding var shown: Bool

    func body(content: Content) -> some View {
        content.alert(AppLocalized("Providers are set up under Models"), isPresented: $shown) {
            Button(AppLocalized("Open Models")) { NanoMuseOwnScheme.open("minis://settings/models") }
            Button(AppLocalized("Not now"), role: .cancel) {}
        } message: {
            Text(AppLocalized("This file holds the settings of a provider. Puck does not take them from a file any more. It is not in the chat, and Puck has not kept it."))
        }
    }
}
