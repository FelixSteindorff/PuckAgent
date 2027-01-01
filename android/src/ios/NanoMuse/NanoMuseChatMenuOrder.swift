//
//  NanoMuseChatMenuOrder.swift
//  nanoMuse
//
//  User-customizable order for the chat overflow ("•••") menu on iOS.
//

import SwiftUI

enum NanoMuseChatMenuItem: String, CaseIterable, Identifiable {
    case newChat
    case rename
    case export
    case model
    case readReplies
    case clearChat
    case browser
    case files
    case coding
    case routines
    case systemFiles
    case settings

    var id: String { rawValue }

    var label: String {
        switch self {
        case .newChat: return AppLocalized("New Chat")
        case .rename: return AppLocalized("Rename chat")
        case .export: return AppLocalized("Export as text")
        case .model: return NanoMuseModelsPage.say("chatModel")
        case .readReplies: return AppLocalized("Read replies")
        case .clearChat: return AppLocalized("Clear Chat")
        case .browser: return AppLocalized("Open Browser")
        case .files: return AppLocalized("Browse Chat Files")
        case .coding: return AppLocalized("Coding agents")
        case .routines: return AppLocalized("All routines")
        case .systemFiles: return AppLocalized("System files")
        case .settings: return AppLocalized("Settings")
        }
    }

    var systemImage: String {
        switch self {
        case .newChat: return "square.and.pencil"
        case .rename: return "pencil"
        case .export: return "square.and.arrow.up"
        case .model: return "cpu"
        case .readReplies: return "speaker.wave.2"
        case .clearChat: return "trash"
        case .browser: return "safari"
        case .files: return "folder"
        case .coding: return "chevron.left.forwardslash.chevron.right"
        case .routines: return "clock"
        case .systemFiles: return "doc.text"
        case .settings: return "gearshape"
        }
    }
}

@MainActor
final class NanoMuseChatMenuOrderStore: ObservableObject {
    static let shared = NanoMuseChatMenuOrderStore()
    static let storageKey = "nanomuse.chat_menu_order"

    @Published private(set) var items: [NanoMuseChatMenuItem]

    private init() {
        self.items = Self.parse(UserDefaults.standard.string(forKey: Self.storageKey))
    }

    static func parse(_ raw: String?) -> [NanoMuseChatMenuItem] {
        guard let raw, !raw.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else {
            return NanoMuseChatMenuItem.allCases
        }
        var seen = Set<NanoMuseChatMenuItem>()
        var result: [NanoMuseChatMenuItem] = []
        for token in raw.split(separator: ",") {
            let trimmed = token.trimmingCharacters(in: .whitespacesAndNewlines)
            if let item = NanoMuseChatMenuItem(rawValue: trimmed), seen.insert(item).inserted {
                result.append(item)
            }
        }
        for item in NanoMuseChatMenuItem.allCases where seen.insert(item).inserted {
            result.append(item)
        }
        return result
    }

    func move(from source: IndexSet, to destination: Int) {
        var next = items
        next.move(fromOffsets: source, toOffset: destination)
        items = next
        persist(next)
    }

    func reset() {
        items = NanoMuseChatMenuItem.allCases
        UserDefaults.standard.removeObject(forKey: Self.storageKey)
    }

    private func persist(_ order: [NanoMuseChatMenuItem]) {
        let raw = order.map(\.rawValue).joined(separator: ",")
        UserDefaults.standard.set(raw, forKey: Self.storageKey)
    }
}

struct NanoMuseChatMenuOrderSheet: View {
    @ObservedObject private var store = NanoMuseChatMenuOrderStore.shared
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                Section {
                    ForEach(store.items) { item in
                        Label(item.label, systemImage: item.systemImage)
                    }
                    .onMove { source, destination in
                        store.move(from: source, to: destination)
                    }
                } footer: {
                    Text(AppLocalized("Drag handles to customize the order of items in the chat menu."))
                }
            }
            .environment(\.editMode, .constant(.active))
            .navigationTitle(AppLocalized("Customize menu order"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(AppLocalized("Reset")) {
                        store.reset()
                    }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(AppLocalized("Done")) {
                        dismiss()
                    }
                }
            }
        }
    }
}
