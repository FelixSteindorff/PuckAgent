import XCTest
@testable import Minis

/// Models are the server's: what is left on the iPhone is Apple's own recognition and voices.
@MainActor
final class PuckServerModelsOnlyTests: XCTestCase {
    private let voices = VoiceSelectionStore.shared

    override func tearDown() async throws {
        voices.inputEntryId = nil
        voices.outputEntryId = nil
        DeepLinkCoordinator.shared.pendingSettingsTarget = nil
    }

    func testAnEarlierPickOfAModelNoLongerSpeaksOrListens() {
        voices.inputEntryId = "some-provider/whisper-1"
        voices.outputEntryId = "some-provider/tts-1"
        XCTAssertTrue(VoiceProviderResolver.resolvedInputCandidates().isEmpty)
        XCTAssertTrue(VoiceProviderResolver.resolvedOutputCandidates().isEmpty)
        XCTAssertTrue(VoiceProviderResolver.inputProvider() is SystemVoiceProvider)
        XCTAssertTrue(VoiceProviderResolver.outputProvider() is SystemVoiceProvider)
    }

    func testAVoiceOfTheIPhoneCanStillBeChosen() throws {
        let voice = VoiceProviderResolver.systemEntryId + "/com.apple.voice.compact.de-DE.Anna"
        voices.outputEntryId = voice
        XCTAssertEqual(ModelPickerConfig.voiceOutput().currentEntryId?(), voice)
        XCTAssertEqual(VoiceProviderResolver.resolvedSystemOutputVoiceId(), "com.apple.voice.compact.de-DE.Anna")
    }

    func testThePickersShowApplesEntriesOnly() throws {
        let own = ModelEntry(providerInstanceId: "some-provider", model: .claudeHaiku45)
        for config in [ModelPickerConfig.voiceInput(), .voiceOutput()] {
            let shows = try XCTUnwrap(config.candidateFilter)
            XCTAssertTrue(shows(.systemTTS))
            XCTAssertFalse(shows(own))
            XCTAssertFalse(config.showGroups)
            XCTAssertFalse(config.showCreateGroup)
        }
    }

    func testTheOldLinksOpenModels() throws {
        for page in ["models", "providers", "providers/abc", "model-groups", "model_groups/abc"] {
            DeepLinkCoordinator.shared.pendingSettingsTarget = nil
            DeepLinkRouter.handle(url: try XCTUnwrap(URL(string: "minis://settings/\(page)")), shareCoordinator: ShareCoordinator())
            XCTAssertEqual(DeepLinkCoordinator.shared.pendingSettingsTarget, .models, page)
        }
    }

    func testNoCommandAndNoCollectionForModelsOfThisPhone() {
        let ids = AIChatViewModel.availableSlashCommands.map(\.id)
        XCTAssertFalse(ids.contains("thinking"))
        XCTAssertFalse(ids.contains("compact"))
        XCTAssertFalse(VoiceCorrectionCollectionConsent.collectionEnabled)
    }
}
