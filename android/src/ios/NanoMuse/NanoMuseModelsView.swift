//
//  NanoMuseModelsView.swift
//  nanoMuse
//
//  Settings › Models: the page of the account's server (NanoMuseServerModels.swift). Nothing about
//  models is chosen for this phone alone: the server thinks. A server from before the page has the
//  two rows it had then (NanoMuseModelRoles.swift).
//

import SwiftUI

struct NanoMuseModelsView: View {
    @StateObject private var models = NanoMuseServerModels()
    @ObservedObject private var store = ProviderConfigStore.shared
    /// The server has no such page, or is not there; its answer for the two rows says which.
    @State private var older = false
    @State private var tries = 0

    private var signedIn: Bool {
        _ = store.instances // the sign-in is kept there
        return NanoMuseCloud.isSignedIn
    }

    var body: some View {
        Group {
            if !signedIn {
                NanoMusePage(title: AppLocalized("Models")) {
                    NanoMuseCaption(text: AppLocalized("Models and providers are kept on your server. Sign in to see and change them."))
                    NanoMuseCard {
                        NanoMuseLinkRow(title: NanoMuseCloud.label, value: AppLocalized("Sign in")) { NanoMuseCloudView() }
                    }
                }
            } else if older, models.page == nil {
                NanoMusePage(title: AppLocalized("Models")) {
                    NanoMuseModelRolesSection().id(tries)
                    NanoMuseCard {
                        NanoMuseActionRow(title: AppLocalized("Try again"), titleColor: NanoMuseTones.action, chevron: false) { tries += 1 }
                    }
                }
            } else {
                NanoMuseServerModelsView(models: models)
            }
        }
        .task(id: "\(signedIn) \(tries)") {
            guard signedIn else {
                models.forget()
                older = false
                return
            }
            let there = await models.load()
            if !Task.isCancelled { older = !there }
        }
    }
}
