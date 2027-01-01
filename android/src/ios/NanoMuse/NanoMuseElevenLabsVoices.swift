import Foundation

/// Account voices for the ElevenLabs template. Do not offer the public library as defaults.
enum NanoMuseElevenLabsVoices {
    private static let hosts = [
        "api.elevenlabs.io", "api.us.elevenlabs.io", "api.eu.residency.elevenlabs.io",
        "api.in.residency.elevenlabs.io", "api.sg.residency.elevenlabs.io",
    ]
    private static let retired: Set<String> = [
        "21m00Tcm4TlvDq8ikWAM", "pNInz6obpgDQGcFmaJgB", "EXAVITQu4vr4xnSDxMaL", "ErXwobaYiN019PkySvjV",
    ]

    static func voice(id: String, name: String) -> LLMModel {
        LLMModel(id: id, displayName: name.isEmpty ? id : name, provider: "elevenlabs",
                 modalityOverride: [.textInput, .audioOutput])
    }

    static func isAccount(_ instance: ProviderInstance?) -> Bool {
        guard let instance, instance.credentialType == .apiKey,
              instance.providerType == .openAI || instance.providerType == .openAIResponses else { return false }
        return endpoint(instance.effectiveCustomBaseURL) != nil
    }

    /// Older phones imported IDs as chat models. Repair both the base and any chat
    /// modality override without losing the local name or breaking a group selection.
    static func repaired(_ entry: ModelEntry) -> ModelEntry {
        var overrides = entry.overrides
        overrides.modalityOverride = nil
        return ModelEntry(
            uuid: entry.uuid, providerInstanceId: entry.providerInstanceId,
            model: voice(id: entry.baseModel.id, name: entry.baseModel.displayName),
            overrides: overrides, isCustom: entry.isCustom, isHidden: entry.isHidden,
            userModifiedAt: entry.userModifiedAt
        )
    }

    /// Older clients also synced automatic presets. Keep those distinct from manual IDs.
    static func reconcile(_ entries: [ModelEntry], instanceId: String,
                          syncedIDs: [String] = [], customModels: Bool = false) -> [ModelEntry] {
        var pending = Set(syncedIDs)
        var result = entries.compactMap { entry -> ModelEntry? in
            guard entry.providerInstanceId == instanceId else { return entry }
            var voiceEntry = entry
            if pending.remove(entry.baseModel.id) != nil && customModels { voiceEntry.isCustom = true }
            if !voiceEntry.isCustom && retired.contains(entry.baseModel.id) { return nil }
            return repaired(voiceEntry)
        }
        for id in syncedIDs where !id.isEmpty && pending.remove(id) != nil {
            if !customModels && retired.contains(id) { continue }
            result.append(ModelEntry(providerInstanceId: instanceId, model: voice(id: id, name: id), isCustom: customModels))
        }
        return result
    }

    /// The fetched catalogue and its group selections belong to one key and region.
    @discardableResult
    static func forgetCatalogue(_ config: inout ProviderConfig, for instance: ProviderInstance) -> Bool {
        guard isAccount(instance) else { return false }
        let removed = Set(config.modelEntries.filter {
            $0.providerInstanceId == instance.id && !$0.isCustom && $0.baseModel.provider == "elevenlabs"
        }.map(\.id))
        guard !removed.isEmpty else { return false }
        config.modelEntries.removeAll { removed.contains($0.id) }
        for index in config.modelGroups.indices {
            config.modelGroups[index].memberEntryIds.removeAll { removed.contains($0) }
        }
        config.agentLoopModelEntryIds.removeAll { removed.contains($0) }
        return true
    }

    static func endpoint(_ baseURL: String?) -> URL? {
        guard var base = baseURL?.trimmingCharacters(in: .whitespacesAndNewlines) else { return nil }
        while base.hasSuffix("/") { base.removeLast() }
        if base.hasSuffix("/v1") { base.removeLast(3) }
        base = base.lowercased()
        guard hosts.contains(where: { base == "https://\($0)" }) else { return nil }
        return URL(string: "\(base)/v2/voices?voice_type=non-default&include_custom_rates=false&include_total_count=false&page_size=100")
    }
}
