//
//  NanoMuseFirstConversation.swift
//  nanoMuse
//
//  The first conversation as this iPhone shows it. The server owns it (nanomuse/server/firstrun.py):
//  it knows which names are missing, reads them out of the answers and ends it. Here are the
//  opening, in the app's own languages and never sent to a model, and the names to pick from.
//  A server that does not send `firstrun` with its rooms has neither.
//

import SwiftUI
import UIKit

struct NanoMuseFirstConversation: Decodable, Equatable {
    /// The fence of what the model learnt; the chat leaves it out.
    static let block = "naming"

    /// none, ask_user_name, ask_agent_name, named, done
    var phase: String?
    /// What the opening asks for: user, agent or none.
    var opening: String?
    var chips: [String]?

    /// *Start* was tapped in the setup.
    @MainActor
    static func begin() {
        Task { @MainActor in
            let language = Bundle.main.preferredLocalizations.first ?? "en"
            _ = await NanoMuseServerRooms.shared.change(["op": "firstrun_start", "lang": language])
        }
    }

    /// The lines over the empty main chat; none when the first conversation is not under way.
    func lines(name: String) -> [String] {
        guard ["ask_user_name", "ask_agent_name", "named"].contains(phase ?? "") else { return [] }
        let last: String
        switch opening ?? "" {
        case "user": last = AppLocalized("Before we start, what should I call you?")
        case "agent": last = AppLocalized("Before we start, what would you like to call me?")
        default: last = AppLocalized("What can I do for you first?")
        }
        return [String(format: AppLocalized("Hi, I'm %@. I work on your server and can take a few things off your hands."), name), last]
    }

    var names: [String] { phase == "ask_agent_name" ? chips ?? [] : [] }
}

/// The opening in the empty main chat.
struct NanoMuseOpening: View {
    let chat: String
    @ObservedObject private var rooms = NanoMuseServerRooms.shared
    @State private var said = false

    private var lines: [String] {
        guard NanoMuseMainChat.isMain(chat) else { return [] }
        return rooms.data?.firstrun?.lines(name: SoulStore.cachedMetadata.name) ?? []
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(lines, id: \.self) { line in
                Text(line)
                    .font(.body)
                    .fixedSize(horizontal: false, vertical: true)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .background(NanoMuseTones.agentPill, in: RoundedRectangle(cornerRadius: 20, style: .continuous))
            }
        }
        .frame(maxWidth: 520, alignment: .leading)
        .onAppear { say(lines) }
        .nmOnChange(of: lines) { say($0) }
    }

    /// Once, after what VoiceOver is reading: it is in an empty chat and would hear nothing of it.
    private func say(_ lines: [String]) {
        guard !said, !lines.isEmpty else { return }
        said = true
        NanoMuseQuietly.say(lines.joined(separator: " "))
    }
}

/// The names to pick from, over the message field, where one can also be written.
struct NanoMuseNamePicker: View {
    let chat: String
    let send: (String) -> Void
    @ObservedObject private var rooms = NanoMuseServerRooms.shared
    @State private var busy = false
    @State private var failure: String?

    private var names: [String] { NanoMuseMainChat.isMain(chat) ? rooms.data?.firstrun?.names ?? [] : [] }

    var body: some View {
        if !names.isEmpty {
            VStack(alignment: .leading, spacing: 8) {
                Text(AppLocalized("Pick a name for me, or write one"))
                    .font(.footnote.weight(.semibold))
                    .foregroundStyle(.secondary)
                    .accessibilityAddTraits(.isHeader)
                HStack(spacing: 10) {
                    ForEach(names, id: \.self) { name in
                        Button { pick(name) } label: {
                            Text(name)
                                .font(.subheadline.weight(.medium))
                                .padding(.horizontal, 16)
                                .frame(minHeight: 44)
                                .background(NanoMuseTones.surface, in: Capsule())
                        }
                        .buttonStyle(.plain)
                    }
                }
                .disabled(busy)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .modifier(NanoMuseFailureAlert(failure: $failure))
        }
    }

    /// The server saves the name first; the message then says it, and the answer comes under it.
    private func pick(_ name: String) {
        guard !busy else { return }
        busy = true
        Task { @MainActor in
            defer { busy = false }
            do {
                try await NanoMuseServerPlan.shared.change(["op": "firstrun_pick", "name": name])
                send(name)
            } catch {
                NanoMuseServerRooms.shared.refresh(force: true)
                failure = NanoMuseServerRooms.words(error)
            }
        }
    }
}
