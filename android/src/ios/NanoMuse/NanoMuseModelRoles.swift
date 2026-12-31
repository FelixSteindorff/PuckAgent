//
//  NanoMuseModelRoles.swift
//  nanoMuse
//
//  *Models for all devices* at the top of Settings › Models: one model for the chat, one for what
//  runs in the background, kept by the account's always-on runtime (`/v1/me/models/roles` on the
//  relay). Shown only when the server does not have the page `NanoMuseServerModels.swift` shows.
//

import SwiftUI

@MainActor
final class NanoMuseModelRoles: ObservableObject {
    enum Role: String, CaseIterable, Identifiable {
        case chat, background
        var id: String { rawValue }
        var title: String {
            self == .chat ? AppLocalized("Chat") : AppLocalized("Background: Feed, goals and routines")
        }
    }

    struct Slot: Equatable {
        var source = ""
        var model = ""
        var provider = ""
        var failed = ""
    }

    struct Choice: Identifiable, Equatable {
        let source: String
        let label: String
        let models: [String]
        var id: String { source }
    }

    @Published private(set) var on = false
    @Published private(set) var slots: [Role: Slot] = [:]
    @Published private(set) var choices: [Choice] = []
    @Published private(set) var standIn = ""
    @Published private(set) var busy = false
    @Published private(set) var error: String?

    var standInLine: String { String(format: AppLocalized("%@ (stand-in)"), standIn) }

    func value(_ role: Role) -> String {
        guard let slot = slots[role], !slot.source.isEmpty else { return standInLine }
        return "\(slot.model) (\(slot.provider))"
    }

    func warning(_ role: Role) -> String? {
        guard let slot = slots[role], !slot.failed.isEmpty else { return nil }
        return String(format: AppLocalized("%1$@ does not answer right now, %2$@ does. Reason: %3$@"), slot.model, standIn, slot.failed)
    }

    func load() async {
        guard NanoMuseCloud.isSignedIn else { on = false; return }
        do {
            apply(try await NanoMuseCloud.modelRoles())
            error = nil
        } catch let failure as NanoMuseCloudError where failure.status == 404 || failure.status == 405 {
            on = false
        } catch {
            self.error = error.localizedDescription
        }
    }

    func choose(_ role: Role, source: String, model: String) async -> Bool {
        guard !busy else { return false }
        busy = true
        defer { busy = false }
        do {
            apply(try await NanoMuseCloud.modelRoles(["role": role.rawValue, "source": source, "model": model]))
            error = nil
            return true
        } catch {
            self.error = error.localizedDescription
            return false
        }
    }

    private func apply(_ view: [String: Any]) {
        let roles = view["roles"] as? [String: [String: Any]] ?? [:]
        var next: [Role: Slot] = [:]
        for role in Role.allCases {
            guard let row = roles[role.rawValue] else { continue }
            next[role] = Slot(
                source: row["source"] as? String ?? "", model: row["model"] as? String ?? "",
                provider: row["provider"] as? String ?? "", failed: row["failed"] as? String ?? "")
        }
        slots = next
        choices = (view["choices"] as? [[String: Any]] ?? []).map {
            Choice(source: $0["source"] as? String ?? "", label: $0["label"] as? String ?? "", models: $0["models"] as? [String] ?? [])
        }
        let spare = view["standin"] as? [String: Any]
        standIn = spare?["name"] as? String ?? spare?["model"] as? String ?? ""
        on = (view["on"] as? Bool ?? false) && !next.isEmpty
    }
}

/// The two rows on the Models page.
struct NanoMuseModelRolesSection: View {
    @StateObject private var roles = NanoMuseModelRoles()

    var body: some View {
        // The empty line keeps the load task alive while there is nothing to show.
        VStack(alignment: .leading, spacing: 8) {
            if roles.on {
                Text(AppLocalized("Models for all devices"))
                    .font(.headline)
                    .padding(.horizontal, 32)
                    .accessibilityAddTraits(.isHeader)
                NanoMuseCard {
                    ForEach(NanoMuseModelRoles.Role.allCases) { role in
                        if role != .chat { NanoMuseRowDivider() }
                        NavigationLink {
                            NanoMuseModelRolePicker(roles: roles, role: role)
                        } label: {
                            HStack(spacing: 12) {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(role.title).font(.body).foregroundStyle(.primary)
                                    Text(roles.value(role)).font(.footnote).foregroundStyle(.secondary)
                                    if let warning = roles.warning(role) {
                                        Text(warning).font(.footnote).foregroundStyle(.secondary)
                                    }
                                }
                                .multilineTextAlignment(.leading)
                                Spacer(minLength: 8)
                                Image(systemName: "chevron.right")
                                    .font(.system(size: 13, weight: .semibold))
                                    .foregroundStyle(.tertiary)
                                    .accessibilityHidden(true)
                            }
                            .padding(.horizontal, 16)
                            .padding(.vertical, 13)
                            .contentShape(Rectangle())
                            .accessibilityElement(children: .combine)
                        }
                        .buttonStyle(.plain)
                    }
                }
                NanoMuseCaption(text: AppLocalized("One choice for every device, from the next message on. A chat where you picked another model yourself keeps it."))
            } else if let error = roles.error {
                NanoMuseCaption(text: AppLocalized("Models for all devices") + ": " + error)
            } else {
                Color.clear.frame(height: 0).accessibilityHidden(true)
            }
        }
        .task { await roles.load() }
    }
}

/// Every model the server can use, by provider; the stand-in first.
private struct NanoMuseModelRolePicker: View {
    @ObservedObject var roles: NanoMuseModelRoles
    let role: NanoMuseModelRoles.Role
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NanoMusePage(title: role.title) {
            if let warning = roles.warning(role) { NanoMuseCaption(text: warning) }
            NanoMuseCard { row(title: roles.standInLine, source: "", model: "") }
            ForEach(roles.choices) { choice in
                VStack(alignment: .leading, spacing: 6) {
                    Text(choice.label)
                        .font(.footnote.weight(.semibold))
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 32)
                        .accessibilityAddTraits(.isHeader)
                    NanoMuseCard {
                        ForEach(Array(choice.models.enumerated()), id: \.element) { index, model in
                            if index > 0 { NanoMuseRowDivider() }
                            row(title: model, source: choice.source, model: model)
                        }
                    }
                }
            }
            if let error = roles.error {
                Text(error).font(.footnote).foregroundStyle(.red).padding(.horizontal, 32)
            }
        }
        .disabled(roles.busy)
    }

    private func row(title: String, source: String, model: String) -> some View {
        let slot = roles.slots[role] ?? .init()
        let selected = slot.source == source && (source.isEmpty || slot.model == model)
        return NanoMuseChoiceRow(title: title, subtitle: nil, selected: selected) {
            Task {
                if await roles.choose(role, source: source, model: model) {
                    UIAccessibility.post(notification: .announcement, argument: AppLocalized("Saved for all devices"))
                    dismiss()
                } else if let error = roles.error {
                    UIAccessibility.post(notification: .announcement, argument: error)
                }
            }
        }
    }
}

/// A row of a picker that is not a model: a title, what it means right now, a tick when selected.
struct NanoMuseChoiceRow: View {
    let title: String
    let subtitle: String?
    let selected: Bool
    let onPick: () -> Void

    var body: some View {
        Button(action: onPick) {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title)
                        .font(.body)
                        .foregroundStyle(.primary)
                    if let subtitle, !subtitle.isEmpty {
                        Text(subtitle)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .lineLimit(3)
                    }
                }
                Spacer(minLength: 8)
                if selected {
                    Image(systemName: "checkmark")
                        .font(.system(size: 14, weight: .semibold))
                        .foregroundStyle(NanoMuseTones.action)
                        .accessibilityHidden(true)
                }
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 13)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        // VoiceOver says "selected" for the chosen row instead of reading the tick's symbol name
        .accessibilityAddTraits(selected ? [.isSelected] : [])
    }
}
