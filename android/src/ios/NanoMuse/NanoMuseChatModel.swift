//
//  NanoMuseChatModel.swift
//  nanoMuse
//
//  The model of one chat, from the chat's ••• menu: kept with the chat on the server
//  (`nanomuse/server/chat_models.py`), so it counts on every device. Asked for and changed
//  through the page *Models*, `op: thread`, with the id the account's devices share.
//

import SwiftUI

/// The chat whose model is asked for.
struct NanoMuseModelChat: Identifiable, Equatable {
    /// "" while the server does not know the chat.
    let id: String

    @MainActor
    init(session: String) { id = NanoMuseSync.shared.cid(for: session) ?? "" }
}

extension NanoMuseModelsPage {
    /// The rows of the picker above the offered models: *As under Models*, and what is chosen now
    /// when no provider offers it.
    func fixedOffers(_ own: Own) -> [Offer] {
        var out = [Offer(id: "", text: Self.say("chatModelAuto"))]
        let now = Self.value(own.source, own.model)
        if !now.isEmpty, !offers(needs: "talk").contains(where: { $0.models.contains { $0.id == now } }) {
            out.append(Offer(id: now, text: Self.say("option", ["model": own.model, "provider": own.provider])))
        }
        return out
    }
}

struct NanoMuseChatModelSheet: View {
    let chat: NanoMuseModelChat
    @StateObject private var models = NanoMuseServerModels()
    @State private var own: NanoMuseModelsPage.Own?
    @State private var picked: String?
    @Environment(\.dismiss) private var dismiss

    private func say(_ word: String) -> String { NanoMuseModelsPage.say(word) }

    var body: some View {
        NavigationStack {
            Form {
                if let page = models.page, let own {
                    Section {
                        Picker(say("chatModel"), selection: Binding(
                            get: { picked ?? NanoMuseModelsPage.value(own.source, own.model) },
                            set: { value in Task { await pick(value) } }
                        )) {
                            ForEach(page.fixedOffers(own)) { Text($0.text).tag($0.id) }
                            ForEach(page.offers(needs: "talk")) { group in
                                Section(group.label) {
                                    ForEach(group.models) { Text($0.text).tag($0.id) }
                                }
                            }
                        }
                        .pickerStyle(.menu)
                    } footer: {
                        Text(say("chatModelWhy"))
                    }
                } else if models.said.isEmpty {
                    ProgressView(say("loading"))
                }
            }
            .navigationTitle(say("chatModel"))
            .navigationBarTitleDisplayMode(.inline)
            .modifier(NanoMuseModelsStatus(models: models, place: ""))
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { Button(AppLocalized("Done")) { dismiss() } }
            }
            .task { own = await models.run(["op": "thread", "chat": chat.id])?.thread }
        }
    }

    private func pick(_ value: String) async {
        picked = value
        let choice = NanoMuseModelsPage.choice(value)
        if let next = await models.run(["op": "thread", "chat": chat.id, "source": choice.source, "model": choice.model], note: say("saved"))?.thread {
            own = next
        }
        // a newer pick made meanwhile stays on screen
        if picked == value { picked = nil }
    }
}
