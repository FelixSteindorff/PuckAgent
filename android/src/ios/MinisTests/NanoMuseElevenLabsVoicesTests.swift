import XCTest
@testable import Minis

final class NanoMuseElevenLabsVoicesTests: XCTestCase {
    private let base = "https://api.elevenlabs.io"

    @MainActor
    func testSyncedIDsKeepExistingSelections() throws {
        let old = ModelEntry(
            providerInstanceId: "voice",
            model: LLMModel(id: "manual", displayName: "Narrator", provider: "openAI"),
            overrides: ModelOverrides(displayName: "My voice", modalityOverride: [.textInput, .textOutput]),
            isCustom: true
        )
        let fetched = ModelEntry(providerInstanceId: "voice",
                                 model: NanoMuseElevenLabsVoices.voice(id: "pinned", name: "Second"))
        let updated = NanoMuseElevenLabsVoices.reconcile(
            [old, fetched], instanceId: "voice", syncedIDs: ["manual", "pinned", "third", "third"], customModels: true
        )
        XCTAssertEqual(updated.map(\.baseModel.id), ["manual", "pinned", "third"])
        XCTAssertEqual(updated[0].uuid, old.uuid)
        XCTAssertEqual(updated[0].model.displayName, "My voice")
        XCTAssertEqual(updated[1].uuid, fetched.uuid)
        XCTAssertEqual(updated[1].model.displayName, "Second")
        XCTAssertTrue(updated.allSatisfy { $0.isCustom && $0.model.modalityOverride == [.textInput, .audioOutput] })
        XCTAssertEqual(NanoMuseElevenLabsVoices.reconcile(updated, instanceId: "voice"), updated)
    }

    func testKeyChangeDropsOnlyFetchedVoicesAndTheirPins() {
        let account = ProviderInstance(id: "voice", label: "ElevenLabs", providerType: .openAI,
                                       credentialType: .apiKey, customBaseURL: base)
        let fetched = ModelEntry(providerInstanceId: account.id,
                                 model: NanoMuseElevenLabsVoices.voice(id: "fetched", name: "Saved"))
        let manual = ModelEntry(providerInstanceId: account.id,
                                model: NanoMuseElevenLabsVoices.voice(id: "manual", name: "Mine"), isCustom: true)
        let other = ModelEntry(providerInstanceId: "other", model: fetched.baseModel)
        var config = ProviderConfig.empty
        config.instances = [account]
        config.modelEntries = [fetched, manual, other]
        config.modelGroups = [ModelGroup(name: "Speech", memberEntryIds: [fetched.id, manual.id, other.id])]
        config.agentLoopModelEntryIds = [manual.id, fetched.id]
        XCTAssertEqual(NanoMuseProviderSync.syncableEntries(for: account, entries: [manual, fetched]), [manual])
        var proxy = account
        proxy.customBaseURL = "https://api.elevenlabs.io.example"
        XCTAssertFalse(NanoMuseElevenLabsVoices.forgetCatalogue(&config, for: proxy))
        XCTAssertEqual(NanoMuseProviderSync.syncableEntries(for: proxy, entries: [manual, fetched]), [manual, fetched])
        XCTAssertTrue(NanoMuseElevenLabsVoices.forgetCatalogue(&config, for: account))
        XCTAssertEqual(config.modelEntries, [manual, other])
        XCTAssertEqual(config.modelGroups.first?.memberEntryIds, [manual.id, other.id])
        XCTAssertEqual(config.agentLoopModelEntryIds, [manual.id])
        XCTAssertFalse(NanoMuseElevenLabsVoices.forgetCatalogue(&config, for: account))
    }

    func testOlderCataloguesDoNotTurnRetiredPresetsIntoManualVoices() {
        let retired = "21m00Tcm4TlvDq8ikWAM"
        let refreshed = NanoMuseElevenLabsVoices.reconcile(
            [], instanceId: "voice", syncedIDs: [retired, "listed"], customModels: false
        )
        XCTAssertEqual(refreshed.map(\.baseModel.id), ["listed"])
        XCTAssertFalse(refreshed.contains(where: \.isCustom))
        let explicit = NanoMuseElevenLabsVoices.reconcile(
            refreshed, instanceId: "voice", syncedIDs: [retired], customModels: true
        )
        XCTAssertEqual(explicit.filter(\.isCustom).map(\.baseModel.id), [retired])
    }
}
