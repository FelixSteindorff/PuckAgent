//
//  PuckSettingsLinks.swift
//  Puck
//
//  Links into the settings (`minis://settings/<page>`, `nanomuse://settings/<page>` from outside)
//  and from inside. DeepLinkRouter reads them and leaves the page in DeepLinkCoordinator; the
//  shell takes it from there and opens it as a sheet, with the same views its own settings use. `minis://views/alarm`, the alarms set on this
//  iPhone, goes the same way.
//

import SwiftUI

/// A page of the settings a link can open over the shell.
enum PuckSettingsPage: Identifiable, Equatable {
    case target(SettingsDeepLinkTarget)
    /// The alarms and timers Puck set on this iPhone.
    case alarms

    var id: String { String(describing: self) }

    /// What a link left behind, taken once. `home` is the shell's own settings sheet and not one of these.
    @MainActor
    static func take(from links: DeepLinkCoordinator) -> PuckSettingsPage? {
        if links.showAlarmList {
            links.showAlarmList = false
            return .alarms
        }
        guard let target = links.pendingSettingsTarget else { return nil }
        links.pendingSettingsTarget = nil
        return .target(target)
    }
}

/// Opens the page a link asks for. `makeRoom` closes the shell's other sheets, of which only one can
/// be up, and says whether there was one; `onHome` opens the settings themselves.
struct PuckSettingsLinks: ViewModifier {
    var makeRoom: () -> Bool
    var onHome: () -> Void

    @ObservedObject private var links = DeepLinkCoordinator.shared
    @State private var page: PuckSettingsPage?

    func body(content: Content) -> some View {
        content
            .onAppear(perform: take)
            .nmOnChange(of: links.pendingSettingsTarget) { _ in take() }
            .nmOnChange(of: links.showAlarmList) { _ in take() }
            .sheet(item: $page) { PuckSettingsPageView(page: $0) }
    }

    private func take() {
        guard let next = PuckSettingsPage.take(from: links) else { return }
        let closing = makeRoom() || page != nil
        page = nil
        // A sheet that is still going away swallows the next one.
        DispatchQueue.main.asyncAfter(deadline: .now() + (closing ? 0.6 : 0)) {
            if next == .target(.home) { onHome() } else { page = next }
        }
    }
}

private struct PuckSettingsPageView: View {
    var page: PuckSettingsPage
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        if page == .alarms {
            AlarmListView() // brings its own bar with *Done*
        } else {
            settings
        }
    }

    private var settings: some View {
        NavigationStack {
            content.toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(AppLocalized("Done")) { dismiss() }
                }
            }
        }
    }

    @ViewBuilder private var content: some View {
        switch page {
        case .alarms: EmptyView()
        case .target(let target):
            switch target {
            case .home: EmptyView()
            case .models: NanoMuseModelsView()
            case .soul: SoulSettingsView()
            case .memory: MemoryManagementView()
            case .storage: StorageManagementView()
            case .mountedFolders: MountedFoldersSettingsView()
            case .sharedFolders: SharedFoldersSettingsView()
            case .logs: LogManagementView()
            case .appearance: NanoMuseAppearanceView()
            case .background: EnhancedBackgroundSettingsView()
            case .about: AboutView()
            case .permissions: OffloadPermissionSettingsView()
            case .oldSecrets: PuckOldSecretsView()
            }
        }
    }
}
