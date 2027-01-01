//
//  PuckAppSettings.swift
//  Puck
//
//  The cards on the Appearance page that came from upstream's settings list: how writing works in the
//  chat, the text sizes, the app's icon and its language. The values lie where they always did.
//

import SwiftUI
import UIKit

/// The Return key, and the keyboard after an answer.
struct PuckWritingCard: View {
    @AppStorage("returnKeyBehavior") private var returnKey = 0
    @AppStorage("chat.autoFocusAfterReply") private var keyboardAfterReply = true

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            NanoMuseCard {
                PuckPickerRow(title: AppLocalized("Return Key"), selection: $returnKey) {
                    Text(AppLocalized("Newline")).tag(0)
                    Text(AppLocalized("Send")).tag(1)
                }
                NanoMuseRowDivider()
                NanoMuseToggleRow(title: AppLocalized("Auto-Focus Input After Reply"), isOn: $keyboardAfterReply)
            }
            NanoMuseCaption(text: AppLocalized("Choose whether the Return key in the chat input inserts a newline or sends the message. Hardware Shift+Return always inserts a newline.") + " " + AppLocalized("When on, the keyboard pops up automatically after the model finishes replying so the input is ready for a follow-up. On by default; turn off if you prefer to read the response without an unexpected keyboard."))
        }
    }
}

struct PuckTextSizeCard: View {
    @ObservedObject private var fonts = FontSettings.shared

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            NanoMuseCard {
                row(AppLocalized("Chat Input"), $fonts.chatInputScale)
                NanoMuseRowDivider()
                row(AppLocalized("Message Text"), $fonts.messageBaseScale)
                NanoMuseRowDivider()
                row(AppLocalized("App Base"), $fonts.appBaseScale)
                if fonts.isModified {
                    NanoMuseRowDivider()
                    NanoMuseActionRow(title: AppLocalized("Reset to Defaults"), titleColor: NanoMuseTones.action, chevron: false) { fonts.resetToDefaults() }
                }
            }
            NanoMuseCaption(text: AppLocalized("Scale fonts for chat input, message content, and general app text. Changes apply immediately."))
        }
    }

    private func row(_ title: String, _ level: Binding<FontScaleLevel>) -> some View {
        PuckPickerRow(title: title, selection: level) {
            ForEach(FontScaleLevel.allCases) { Text($0.label).tag($0) }
        }
    }
}

struct PuckAppIconCard: View {
    @AppStorage("appIconMode") private var mode = 0

    private struct Icon: Identifiable {
        let id: Int
        let title: String
        let subtitle: String
        /// nil: the app's own icon, which follows the system.
        let name: String?
        let image: String
    }

    private var icons: [Icon] {
        [
            Icon(id: 0, title: AppLocalized("Automatic"), subtitle: AppLocalized("Follows system"), name: nil, image: "AlternateIcons/AppIcon-Puck"),
            Icon(id: 1, title: AppLocalized("Light"), subtitle: AppLocalized("Always light"), name: "AppIcon-Light", image: "AlternateIcons/AppIcon-Light"),
            Icon(id: 2, title: AppLocalized("Dark"), subtitle: AppLocalized("Always dark"), name: "AppIcon-Dark", image: "AlternateIcons/AppIcon-Dark"),
        ]
    }

    var body: some View {
        if UIApplication.shared.supportsAlternateIcons {
            VStack(alignment: .leading, spacing: 0) {
                NanoMuseCard {
                    Text(AppLocalized("App Icon"))
                        .font(.body)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 16)
                        .padding(.vertical, 11)
                        .accessibilityAddTraits(.isHeader)
                    ForEach(icons) { icon in
                        NanoMuseRowDivider()
                        Button { choose(icon) } label: { row(icon) }
                            .buttonStyle(.plain)
                            .accessibilityAddTraits(mode == icon.id ? .isSelected : [])
                    }
                }
                NanoMuseCaption(text: AppLocalized("\"Automatic\" uses the system icon which adapts to Dark Mode on iOS 18+."))
            }
        }
    }

    private func row(_ icon: Icon) -> some View {
        HStack(spacing: 14) {
            if let image = UIImage(named: icon.image) {
                Image(uiImage: image)
                    .resizable()
                    .frame(width: 48, height: 48)
                    .clipShape(RoundedRectangle(cornerRadius: 11, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: 11, style: .continuous).stroke(Color.primary.opacity(0.15), lineWidth: 0.5))
                    .accessibilityHidden(true)
            }
            VStack(alignment: .leading, spacing: 2) {
                Text(icon.title).font(.body)
                Text(icon.subtitle).font(.footnote).foregroundStyle(.secondary)
            }
            Spacer(minLength: 8)
            if mode == icon.id {
                Image(systemName: "checkmark").foregroundStyle(NanoMuseTones.action).accessibilityHidden(true)
            }
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 8)
        .contentShape(Rectangle())
    }

    private func choose(_ icon: Icon) {
        guard mode != icon.id else { return }
        let before = mode
        mode = icon.id
        UIApplication.shared.setAlternateIconName(icon.name) { error in
            if error != nil { Task { @MainActor in mode = before } }
        }
    }
}

struct PuckLanguageCard: View {
    @AppStorage("appLanguage") private var language = ""

    /// Every language by its own name, so that someone who cannot read the one shown still finds
    /// theirs. Each has a folder in the bundle, or `Bundle.setLanguage` falls back to the system's.
    static let languages: [(id: String, name: String)] = [
        ("en", "English"), ("de", "Deutsch"), ("es", "Español"), ("fr", "Français"), ("ja", "日本語"), ("ko", "한국어"),
        ("ru", "Русский"), ("zh-Hans", "简体中文"), ("zh-Hant", "繁體中文"),
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            NanoMuseCard {
                PuckPickerRow(title: AppLocalized("Language"), selection: Binding(get: { language }, set: choose)) {
                    Text(AppLocalized("System")).tag("")
                    ForEach(Self.languages, id: \.id) { Text(verbatim: $0.name).tag($0.id) }
                }
            }
            NanoMuseCaption(text: AppLocalized("Override the display language for this app. \"System\" follows your device language."))
        }
    }

    /// The whole app is built again in the new language, this page's sheet with it. The shell opens the
    /// page once more; before the setup is through there is no shell, and the welcome page is where one is.
    private func choose(_ id: String) {
        guard id != language else { return }
        ViewModelCache.shared.suspendAllForTreeRemount() // a chat may be writing underneath
        Bundle.setLanguage(id.isEmpty ? nil : id)
        language = id
        guard NanoMuseCloud.isSignedIn, NanoMuseFirstRun.isDone else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { DeepLinkCoordinator.shared.pendingSettingsTarget = .appearance }
    }
}

/// A row with a menu of choices.
struct PuckPickerRow<Value: Hashable, Choices: View>: View {
    var title: String
    @Binding var selection: Value
    @ViewBuilder var choices: () -> Choices

    var body: some View {
        HStack(spacing: 8) {
            Text(title).font(.body).accessibilityHidden(true) // the picker says it
            Spacer(minLength: 8)
            Picker(title, selection: $selection, content: choices)
                .pickerStyle(.menu)
                .labelsHidden()
                .tint(NanoMuseTones.action)
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 5)
    }
}
