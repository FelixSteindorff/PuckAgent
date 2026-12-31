//
//  PuckAskLevel.swift
//  nanoMuse
//
//  How often Puck asks: one setting for the server, the web, this phone and the computers. The
//  server keeps it (`safety_level` of the plan, docs/cloud.md) and holds to it; this phone shows
//  it and changes it there (`safety_level_set`), and has none of its own (docs/sentinel.md).
//

import SwiftUI

enum PuckAskLevel: String, CaseIterable, Identifiable {
    case cautious, balanced, independent

    var id: String { rawValue }

    private static let key = "nanomuse.server_safety_level"

    /// What the server last said; nil before it has, and from a server that does not know the setting.
    static func known(in defaults: UserDefaults = .standard) -> Self? {
        defaults.string(forKey: key).flatMap(Self.init(rawValue:))
    }

    static func remember(_ word: String?, in defaults: UserDefaults = .standard) {
        if let word, let level = Self(rawValue: word) { defaults.set(level.rawValue, forKey: key) }
        else { defaults.removeObject(forKey: key) }
    }

    var title: String {
        switch self {
        case .cautious: return AppLocalized("Cautious")
        case .balanced: return AppLocalized("Balanced")
        case .independent: return AppLocalized("Independent")
        }
    }

    var detail: String {
        switch self {
        case .cautious: return AppLocalized("Asks before it changes anything or gives something out. Reading and searching is free.")
        case .balanced: return AppLocalized("Reads and creates on its own. Asks before commands, before changing what was already there and before using a screen, at most once for each task and kind.")
        case .independent: return AppLocalized("Decides for itself and tells you briefly afterwards.")
        }
    }

    /// What a yes on a card covers, as the asking side says (`covers`); a side that does not say means the one step.
    static func words(covers: String?) -> String {
        covers == "task" ? AppLocalized("A yes holds for this task and this kind of step.") : AppLocalized("A yes counts for this one step.")
    }
}

/// The three levels, each with what it means; the chosen one is marked and read as selected.
struct PuckAskLevelSection: View {
    @ObservedObject private var server = NanoMuseServerPlan.shared
    /// The level on its way to the server.
    @State private var sending: PuckAskLevel?
    @State private var problem = ""

    private var chosen: PuckAskLevel? { sending ?? server.plan.safety_level.flatMap(PuckAskLevel.init(rawValue:)) }

    var body: some View {
        Section {
            if chosen == nil {
                Text(AppLocalized("Your server does not offer this setting to the phone yet. Update it, or set it in the web app."))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            } else {
                ForEach(PuckAskLevel.allCases) { level in row(level) }
            }
            if !problem.isEmpty { Text(problem).font(.footnote).foregroundStyle(.red) }
        } header: {
            Text(AppLocalized("How often should Puck ask?")).textCase(nil)
        } footer: {
            Text(AppLocalized("At every level Puck asks each time before it sends or publishes something in your name, buys or books, deletes for good or uses a login from your password vault. Before it passes private data on to a place you did not choose, it asks once in a task.")
                 + "\n" + AppLocalized("The setting holds for every device of yours. Only you can change it, Puck cannot."))
        }
    }

    private func row(_ level: PuckAskLevel) -> some View {
        Button { choose(level) } label: {
            HStack(spacing: 12) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(level.title).foregroundStyle(.primary)
                    Text(level.detail).font(.footnote).foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
                if chosen == level { Image(systemName: "checkmark").foregroundStyle(NanoMuseTones.action) }
            }
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(level.title))
        .accessibilityValue(Text(level.detail))
        .accessibilityAddTraits(chosen == level ? [.isButton, .isSelected] : .isButton)
        .accessibilityAction { choose(level) }
    }

    private func choose(_ level: PuckAskLevel) {
        guard sending == nil, chosen != level else { return }
        sending = level
        problem = ""
        Task { @MainActor in
            defer { sending = nil }
            do {
                try await server.change(["op": "safety_level_set", "level": level.rawValue])
                NanoMuseVoiceOver.say(String(format: AppLocalized("%@ is set."), level.title))
            } catch {
                problem = String(format: AppLocalized("The setting was not changed: %@"), NanoMuseServerRooms.words(error))
                NanoMuseVoiceOver.say(problem)
            }
        }
    }
}
