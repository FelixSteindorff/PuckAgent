import AVFoundation
import SwiftUI

/// Which of Apple's voices reads and which of Apple's recognitions listens. The pick stays,
/// the automatic voice too; a model that hears or speaks is chosen under Models, on the server.
struct PuckVoicePicker: View {
    let direction: VoiceDirection
    @Environment(\.dismiss) private var dismiss
    /// The rows are read again when a voice is downloaded or removed.
    @ObservedObject private var roster = SystemVoiceRoster.shared
    @State private var search = ""
    @State private var tested: ModelEntry?

    static func entries(_ direction: VoiceDirection) -> [ModelEntry] {
        let ids = direction == .input
            ? ["system-asr-online", "system-asr-offline"]
            : ["system-tts"] + SystemVoiceCatalog.filteredAndSortedVoices().map(\.identifier)
        return ids.compactMap { SystemVoiceCatalog.entry(forCompositeId: VoiceProviderResolver.systemEntryId + "/" + $0) }
    }

    static func current(_ direction: VoiceDirection) -> String {
        let store = VoiceSelectionStore.shared
        if let picked = direction == .input ? store.inputEntryId : store.outputEntryId,
           VoiceProviderResolver.isSystemEntry(picked) { return picked }
        return (direction == .input ? VoiceProviderResolver.resolvedInputEntry() : VoiceProviderResolver.resolvedOutputEntry())?.id
            ?? VoiceProviderResolver.systemEntryId
    }

    static func pick(_ entry: ModelEntry, _ direction: VoiceDirection) {
        switch direction {
        case .input:
            VoiceSelectionStore.shared.inputEntryId = entry.id
        case .output:
            // no voice of its own means the one for the language of the text
            VoiceSelectionStore.shared.outputEntryId = VoiceProviderResolver.selectedSystemVoiceId(entry.id) != nil
                ? entry.id : VoiceProviderResolver.systemEntryId
            VoiceOutputPlayer.shared.resetActiveModel()
        }
    }

    /// The part of an id that names a row; the automatic voice has none.
    private static func row(_ id: String) -> String {
        if let voice = VoiceProviderResolver.selectedSystemVoiceId(id) { return voice }
        return ["/system-asr-online", "/system-asr-offline"].first(where: id.hasSuffix) ?? ""
    }

    private var shown: [ModelEntry] {
        Self.entries(direction).filter { search.isEmpty || $0.model.displayName.localizedCaseInsensitiveContains(search) }
    }

    var body: some View {
        List {
            Section {
                ForEach(shown) { line($0) }
                if shown.isEmpty { Text("No results").foregroundStyle(.secondary) }
            } header: {
                Text("System", comment: "Built-in Apple speech engine provider name")
            }
        }
        .searchable(text: $search, placement: .navigationBarDrawer(displayMode: .always), prompt: "Search")
        .navigationTitle(direction == .input ? "Voice Input" : "Voice Output")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar { ToolbarItem(placement: .topBarTrailing) { Button("Done") { dismiss() } } }
        .onAppear { SystemVoiceCatalog.startObservingVoiceChanges() }
        .sheet(item: $tested) { entry in
            PuckVoiceTest(entry: entry, direction: direction)
                .id(entry.id)
                .presentationDetents([.medium, .large])
                .presentationDragIndicator(.visible)
        }
    }

    private func line(_ entry: ModelEntry) -> some View {
        let selected = Self.row(Self.current(direction)) == Self.row(entry.id)
        return HStack(spacing: 10) {
            Button {
                Self.pick(entry, direction)
                dismiss()
            } label: {
                HStack(spacing: 10) {
                    Image(systemName: selected ? "checkmark.circle.fill" : "circle")
                        .font(.system(size: 20))
                        .foregroundStyle(selected ? Color.accentColor : Color(UIColor.tertiaryLabel))
                    VStack(alignment: .leading, spacing: 1) {
                        Text(entry.model.displayName).font(.subheadline)
                        Text(entry.id.hasSuffix("/system-asr-online")
                             ? AppLocalized("iOS built-in, needs network", comment: "Cloud built-in ASR subtitle")
                             : AppLocalized("iOS built-in, works offline", comment: "Built-in engine subtitle"))
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(selected ? .isSelected : [])
            Button {
                tested = entry
            } label: {
                Image(systemName: "bolt.badge.checkmark")
                    .font(.system(size: 15, weight: .medium))
                    .foregroundStyle(.tint)
                    .frame(width: 32, height: 32)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.borderless)
            .accessibilityLabel(Text("Quick Test \(entry.model.displayName)"))
        }
    }
}

/// Lets one voice say a sentence, or one recognition hear one.
private struct PuckVoiceTest: View {
    let entry: ModelEntry
    let direction: VoiceDirection
    @Environment(\.dismiss) private var dismiss
    @State private var result: Result?
    @State private var player: AVAudioPlayer?

    private enum Result { case spoken(Data), heard(said: String, text: String), failed(String) }

    var body: some View {
        NavigationStack {
            List {
                Section {
                    switch result {
                    case nil:
                        HStack { Text("Testing…"); Spacer(); ProgressView() }
                    case .spoken(let sound):
                        Button { play(sound) } label: { Label("Play", systemImage: "play.circle.fill") }
                    case .heard(let said, let text):
                        LabeledContent("Spoken (test clip)", value: said)
                        LabeledContent("Transcribed", value: text)
                    case .failed(let why):
                        Text(why).textSelection(.enabled)
                    }
                } header: {
                    Text(entry.model.displayName)
                }
            }
            .navigationTitle("Quick Test")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { Button("Done") { dismiss() } }
                ToolbarItem(placement: .topBarTrailing) {
                    Button { Task { await run() } } label: { Label("Run again", systemImage: "arrow.clockwise") }
                        .disabled(result == nil)
                }
            }
        }
        .task { await run() }
        .onDisappear { player?.stop() }
    }

    private func run() async {
        result = nil
        do {
            switch direction {
            case .output:
                let voice = VoiceProviderResolver.selectedSystemVoiceId(entry.id)
                let text = SystemVoiceProvider.sampleText(forLanguage: voice.flatMap { AVSpeechSynthesisVoice(identifier: $0) }?.language)
                let sound = try await SystemVoiceProvider.shared.synthesize(VoiceOutputRequest(input: text, model: voice))
                result = .spoken(sound)
                play(sound)
            case .input:
                let said = "Hello from Puck, testing speech to text."
                let sound = try await SystemVoiceProvider.shared.synthesize(
                    VoiceOutputRequest(input: said, model: AVSpeechSynthesisVoice(language: "en-US")?.identifier))
                let heard = try await SystemVoiceProvider.shared.transcribe(
                    VoiceInputRequest(audioData: sound, language: "en", onDeviceRecognition: entry.id.hasSuffix("/system-asr-offline")))
                let text = heard.text.trimmingCharacters(in: .whitespacesAndNewlines)
                result = .heard(said: said, text: text.isEmpty ? VoiceInputFailure.noSpeechRecognized.message : text)
            }
        } catch {
            result = .failed(error.localizedDescription)
        }
    }

    private func play(_ sound: Data) {
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .spokenAudio, options: [.duckOthers])
        try? AVAudioSession.sharedInstance().setActive(true)
        player = try? AVAudioPlayer(data: sound)
        player?.play()
    }
}
