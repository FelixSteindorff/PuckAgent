//
//  NanoMuseBackgroundSettings.swift
//  nanoMuse
//
//  "Background & notifications": what the phone lets the agent do while the
//  app is away, with the way to the system switches, and whether the screen
//  stays on while it works. Android: ui/settings/BackgroundScreen.kt.
//

import SwiftUI
import UIKit
import UserNotifications

// MARK: - Background & notifications

struct NanoMuseBackgroundView: View {
    @AppStorage(KeepScreenAwakeController.userDefaultsKey) private var keepAwake = false
    @State private var notifications: UNAuthorizationStatus = .notDetermined
    @State private var refresh: UIBackgroundRefreshStatus = .available
    @Environment(\.openURL) private var openURL
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        NanoMusePage(title: AppLocalized("Background & notifications")) {
            notificationsCard
            // What the phone really posts (NanoMuseScheduler, NanoMuseHub.notify): a routine's
            // reminder, and a note another device sent; a routine never runs in the background.
            NanoMuseCaption(text: AppLocalized("A notification is how the agent gets your attention: a routine came due and waits for you to open the app, or another of your devices sent a note through the hub."))
            PuckPushCard(allowed: notifications == .authorized || notifications == .provisional) { await read() }
            backgroundCard
            NanoMuseCaption(text: AppLocalized("iOS pauses apps that are not on screen. With Background App Refresh on, iOS can wake the app for a moment around a routine's due time to post the reminder; the routine itself still waits for you to open the app."))
            NanoMuseCard { NanoMuseToggleRow(title: AppLocalized("Keep Screen Awake"), isOn: $keepAwake) }
            NanoMuseCaption(text: AppLocalized("Prevent the screen from sleeping while any session is running a task. May increase battery drain."))
            devicesCard
            NanoMuseCaption(text: AppLocalized("Long tasks are better placed on a computer that stays on. Your computers run them in full and send the result here."))
        }
        .task { await read() }
        .nmOnChange(of: scenePhase) { phase in
            // Back from the system Settings: the switches may have moved.
            if phase == .active { Task { @MainActor in await read() } }
        }
    }

    // MARK: Notifications

    private var notificationsCard: some View {
        NanoMuseCard {
            switch notifications {
            case .authorized, .provisional, .ephemeral:
                NanoMuseRowLabel(title: AppLocalized("Notifications"), value: AppLocalized("Allowed"), chevron: false)
            case .notDetermined:
                NanoMuseActionRow(title: AppLocalized("Notifications"), value: AppLocalized("Not asked yet")) {
                    requestNotifications()
                }
            case .denied:
                NanoMuseActionRow(title: AppLocalized("Notifications"), value: AppLocalized("Off")) {
                    openSystemSettings()
                }
            @unknown default:
                NanoMuseRowLabel(title: AppLocalized("Notifications"), value: "…", chevron: false)
            }
            if notifications == .denied {
                NanoMuseRowDivider()
                NanoMuseActionRow(title: AppLocalized("Open Settings"), titleColor: NanoMuseTones.action, chevron: false) {
                    openSystemSettings()
                }
            }
        }
    }

    // MARK: Background refresh

    private var backgroundCard: some View {
        NanoMuseCard {
            switch refresh {
            case .available:
                NanoMuseRowLabel(title: AppLocalized("Background App Refresh"), value: AppLocalized("On"), chevron: false)
            case .denied:
                NanoMuseActionRow(title: AppLocalized("Background App Refresh"), value: AppLocalized("Off")) {
                    openSystemSettings()
                }
            case .restricted:
                NanoMuseRowLabel(title: AppLocalized("Background App Refresh"), value: AppLocalized("Restricted"), chevron: false)
            @unknown default:
                NanoMuseRowLabel(title: AppLocalized("Background App Refresh"), value: "…", chevron: false)
            }
            if refresh == .denied {
                NanoMuseRowDivider()
                NanoMuseActionRow(title: AppLocalized("Open Settings"), titleColor: NanoMuseTones.action, chevron: false) {
                    openSystemSettings()
                }
            }
        }
    }

    private var devicesCard: some View {
        NanoMuseCard {
            NanoMuseLinkRow(title: AppLocalized("Computers")) { NanoMuseComputersView() }
        }
    }

    // MARK: State

    @MainActor
    private func read() async {
        refresh = UIApplication.shared.backgroundRefreshStatus
        notifications = await UNUserNotificationCenter.current().notificationSettings().authorizationStatus
    }

    private func requestNotifications() {
        Task { @MainActor in
            _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])
            await read()
        }
    }

    private func openSystemSettings() {
        guard let url = URL(string: UIApplication.openSettingsURLString) else { return }
        openURL(url)
    }
}
