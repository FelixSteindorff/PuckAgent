import SwiftUI

struct OffloadPermissionSettingsView: View {
    @ObservedObject private var configGate = MinisConfigPermissionStore.shared
    @State private var showClearCorrectionConfirm = false
    @State private var correctionDataCleared = false
    // nanoMuse: fixed while the page is open, so a row does not leave under the finger.
    @State private var limited = Set(OffloadPermissionManager.allCommands.map(\.name)
        .filter { OffloadPermissionManager.shared.permissionLevel(for: $0) != .bypass })
    var body: some View {
        List {
            // nanoMuse: how often Puck asks is the server's setting, for every device.
            PuckAskLevelSection()
            Section {
                Button(AppLocalized("Clear saved decline reasons")) { NanoMuseDeclineNotes.clear() }
            }
            Section("Background") {
                NavigationLink {
                    EnhancedBackgroundSettingsView()
                } label: {
                    Label("Background", systemImage: "location.circle.fill")
                }
            }

            Section {
                Toggle("Allow minis-config", isOn: $configGate.enabled)
            } header: {
                Text("Configuration Tool")
            } footer: {
                Text("When disabled, the agent cannot read or modify any settings via minis-config. The change history at Logs → Config Changes remains accessible. The agent will receive a permission_denied error and can guide you via deep links instead.")
            }

            // nanoMuse: no list per kind of data any more; what was limited here stays limited until taken back.
            if !settingsCommands.isEmpty {
                Section {
                    ForEach(settingsCommands, id: \.name) { cmd in
                        CommandPermissionRow(command: cmd)
                    }
                } header: {
                    Text(AppLocalized("Limited by you earlier"))
                } footer: {
                    Text(AppLocalized("What Puck may see on this iPhone is otherwise decided in the iOS settings, under Puck."))
                }
            }

            Section {
                // nanoMuse: nothing is collected any more; what is there can still be cleared
                Button(role: .destructive) {
                    showClearCorrectionConfirm = true
                } label: {
                    Label(AppLocalized("Clear Collected Data",
                                 comment: "Permissions: wipe voice-correction learning data"),
                          systemImage: "trash")
                }
            } header: {
                Text("Voice Correction Learning")
            } footer: {
                Text(AppLocalized("Puck no longer collects corrections to your dictation. What was collected earlier stays on this iPhone until you clear it."))
            }
            .confirmationDialog(
                AppLocalized("Clear all collected voice correction data?",
                       comment: "Permissions: confirm wipe of correction learning data"),
                isPresented: $showClearCorrectionConfirm,
                titleVisibility: .visible
            ) {
                Button(AppLocalized("Clear All", comment: "Confirm clearing correction data"),
                       role: .destructive) {
                    Task {
                        if let db = VoiceCorrectionDB.shared {
                            await db.clearTable("confusion_dictionary")
                            await db.clearTable("typed_vocabulary")
                            await db.clearTable("correction_events")
                        }
                        correctionDataCleared = true
                    }
                }
                Button(AppLocalized("Cancel", comment: "Cancel"), role: .cancel) {}
            }
            .alert(AppLocalized("Voice correction data cleared",
                          comment: "Permissions: wipe done confirmation"),
                   isPresented: $correctionDataCleared) {
                Button("OK") {}
            }
        }
        .navigationTitle("Permissions")
        .navigationBarTitleDisplayMode(.inline)
    }

    private var settingsCommands: [OffloadCommandInfo] {
        OffloadPermissionManager.allCommands.filter { $0.showInSettings && limited.contains($0.name) } // nanoMuse
    }
}

private struct CommandPermissionRow: View {
    let command: OffloadCommandInfo
    @ObservedObject private var manager = OffloadPermissionManager.shared

    @State private var level: OffloadPermissionLevel

    init(command: OffloadCommandInfo) {
        self.command = command
        _level = State(initialValue: OffloadPermissionManager.shared.permissionLevel(for: command.name))
    }

    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(command.displayLabel)
                Text(command.description)
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
            Spacer()
            Picker("", selection: $level) {
                ForEach(OffloadPermissionLevel.allCases, id: \.self) { lvl in
                    Text(lvl.displayName).tag(lvl)
                }
            }
            .pickerStyle(.menu)
            .onChange(of: level) { newValue in
                manager.setPermissionLevel(newValue, for: command.name)
            }
        }
    }
}
