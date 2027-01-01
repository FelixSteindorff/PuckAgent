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
    }

    func testAVoiceOfTheIPhoneCanStillBeChosen() throws {
        let voice = VoiceProviderResolver.systemEntryId + "/com.apple.voice.compact.de-DE.Anna"
        voices.outputEntryId = voice
        XCTAssertEqual(PuckVoicePicker.current(.output), voice)
        XCTAssertEqual(VoiceProviderResolver.resolvedSystemOutputVoiceId(), "com.apple.voice.compact.de-DE.Anna")
    }

    func testThePickersShowApplesEntriesOnly() throws {
        XCTAssertEqual(PuckVoicePicker.entries(.input).count, 2)
        XCTAssertGreaterThan(PuckVoicePicker.entries(.output).count, 1)
        for direction in [VoiceDirection.input, .output] {
            XCTAssertTrue(PuckVoicePicker.entries(direction).allSatisfy { VoiceProviderResolver.isSystemEntry($0.id) })
        }
    }

    func testAPickHoldsAndTheAutomaticVoiceNamesNone() throws {
        let spoken = PuckVoicePicker.entries(.output)
        PuckVoicePicker.pick(try XCTUnwrap(spoken.last), .output)
        XCTAssertEqual(PuckVoicePicker.current(.output), spoken.last?.id)
        XCTAssertNotNil(VoiceProviderResolver.resolvedSystemOutputVoiceId())
        PuckVoicePicker.pick(try XCTUnwrap(spoken.first), .output)
        XCTAssertNil(VoiceProviderResolver.resolvedSystemOutputVoiceId())
        let offline = try XCTUnwrap(PuckVoicePicker.entries(.input).last)
        PuckVoicePicker.pick(offline, .input)
        XCTAssertEqual(PuckVoicePicker.current(.input), offline.id)
        XCTAssertEqual(VoiceProviderResolver.resolvedSystemInputMode(), .offline)
    }

    func testAPickStaysWhenTheAppIsStartedAgainAndOldGroupsStayAsTheyWere() throws {
        let store = ProviderConfigStore.shared
        let before = store.config
        defer { store.applyConfig(before) }
        let old = ModelGroup(name: "From before", memberEntryIds: ["some-provider/tts-1", VoiceProviderResolver.systemEntryId + "/com.apple.voice.compact.de-DE.Anna"])
        var config = before
        config.modelGroups.append(old)
        config.voiceInputGroupId = old.id
        config.voiceOutputGroupId = old.id
        store.applyConfig(config)
        voices.outputEntryId = nil

        let spoken = PuckVoicePicker.entries(.output)
        for (picked, direction) in [(spoken.last, VoiceDirection.output), (spoken.first, .output), (PuckVoicePicker.entries(.input).first, .input)] {
            let entry = try XCTUnwrap(picked)
            PuckVoicePicker.pick(entry, direction)
            let started = VoiceSelectionStore()
            XCTAssertEqual(started.inputEntryId, voices.inputEntryId)
            XCTAssertEqual(started.outputEntryId, voices.outputEntryId)
            XCTAssertEqual(direction == .input ? started.inputEntryId : started.outputEntryId,
                           entry.id == spoken.first?.id ? VoiceProviderResolver.systemEntryId : entry.id)
        }
        XCTAssertNil(VoiceProviderResolver.resolvedSystemOutputVoiceId(), "automatic is a pick too, the group's voice does not come back")
        XCTAssertEqual(store.group(for: old.id)?.memberEntryIds, old.memberEntryIds)
        XCTAssertEqual(store.voiceInputGroupId, old.id)
        XCTAssertEqual(store.voiceOutputGroupId, old.id)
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
    }
}
