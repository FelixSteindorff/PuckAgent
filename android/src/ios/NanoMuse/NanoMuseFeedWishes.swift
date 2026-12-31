//
//  NanoMuseFeedWishes.swift
//  nanoMuse
//
//  What the server's feed is to be about (`feed.wishes` of `/v1/me/rooms`, changed with
//  `feed_wishes` on `/v1/me/plan`): one text for every device, the same as in the web app.
//

import SwiftUI

@MainActor
final class NanoMuseFeedWishes: ObservableObject {
    static let longest = 2000

    @Published var text = ""
    /// The text of the server that `text` began with.
    @Published private(set) var base: String?
    @Published private(set) var busy = false
    /// What became of the last try, in words.
    @Published private(set) var said = ""

    private let send: @MainActor ([String: Any]) async -> Bool
    private let speak: @MainActor (String) -> Void

    init(send: @escaping @MainActor ([String: Any]) async -> Bool = { await NanoMuseServerRooms.shared.change($0) },
         speak: @escaping @MainActor (String) -> Void = { UIAccessibility.post(notification: .announcement, argument: $0) }) {
        self.send = send
        self.speak = speak
    }

    private var trimmed: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }
    var changed: Bool { base != nil && trimmed != base }
    var tooLong: Bool { trimmed.unicodeScalars.count > Self.longest }

    /// The server's text of this moment. What the person is writing stays.
    func take(_ wishes: String?) {
        guard let wishes, !busy, wishes != base else { return }
        let writing = changed
        base = wishes
        if !writing {
            text = wishes
        } else if changed {
            tell(AppLocalized("The text was changed on another device. Yours is still here; saving replaces the other one."))
        }
    }

    func save() async {
        guard let base, changed, !busy else { return }
        guard !tooLong else { return tell(AppLocalized("The text is too long. 2000 characters fit.")) }
        let new = trimmed
        busy = true
        let done = await send(["op": "feed_wishes", "text": new, "before": base])
        busy = false
        if done { self.base = new }
        tell(done ? AppLocalized("Saved for all devices") : AppLocalized("Not saved. Your text is still here; try again."))
    }

    private func tell(_ words: String) {
        said = words
        speak(words)
    }
}

struct NanoMuseFeedWishesView: View {
    @StateObject private var wishes = NanoMuseFeedWishes()
    @ObservedObject private var rooms = NanoMuseServerRooms.shared
    @AccessibilityFocusState private var onText: Bool
    /// From the time this phone wrote the feed.
    private var former: String? { wishes.base?.isEmpty == true && wishes.text.isEmpty ? NanoMuseFeedStore.shared.ownPreferences : nil }

    var body: some View {
        Form {
            Section {
                TextEditor(text: $wishes.text)
                    .frame(minHeight: 160)
                    .accessibilityLabel(AppLocalized("What the feed is about"))
                    .accessibilityFocused($onText)
                Button(AppLocalized("Save")) { Task { await wishes.save() } }
                    .disabled(!wishes.changed || wishes.busy)
            } footer: {
                VStack(alignment: .leading, spacing: 4) {
                    Text(AppLocalized("What you want to read about, what to leave out and in what tone. It counts for all your devices."))
                    if !wishes.said.isEmpty { Text(wishes.said) }
                }
            }
            if let former {
                Section {
                    Text(former).textSelection(.enabled)
                    Button(AppLocalized("Use this text")) {
                        wishes.text = former
                        onText = true // the button goes, VoiceOver stays with the text
                    }
                } header: {
                    Text(AppLocalized("Your text from before"))
                } footer: {
                    Text(AppLocalized("This iPhone used it while it wrote the feed itself. It counts only after you save it."))
                }
            }
        }
        .navigationTitle(AppLocalized("What the feed is about"))
        .navigationBarTitleDisplayMode(.inline)
        .onAppear {
            wishes.take(rooms.data?.feed?.wishes)
            rooms.refresh(force: true)
        }
        .nmOnChange(of: rooms.data?.feed?.wishes) { wishes.take($0) }
    }
}
