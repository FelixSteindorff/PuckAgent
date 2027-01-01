import XCTest
@testable import Minis

/// What the app before 1.2.0 wrote, taken from a simulator that ran it: a backup and the
/// database of the providers. Names, addresses and keys are invented. They have to be read,
/// handed over, shown and deleted as before, although the phone uses no provider itself any more.
@MainActor
final class PuckOldSetupTests: XCTestCase {
    private static let pass = "erfunden-1234"
    private nonisolated static func id(_ n: Int) -> String { "00000000-0000-4000-8000-0000000000" + String(format: "%02d", n) }
    private static let all = (1...7).map(id)
    private static let keys = [id(1): "sk-test-gate", id(2): "sk-test-house", id(3): "sk-ant-test-claude",
                               id(4): "test-gemini", id(6): "none", id(7): "test-azure"]
    private let suite = "old-setup"
    private var stored: [String: [String: Any]] = [:]

    private func file(_ name: String) -> URL {
        URL(fileURLWithPath: #filePath).deletingLastPathComponent().appendingPathComponent("Fixtures/" + name)
    }

    private func clear() {
        for id in Self.all where ProviderConfigStore.shared.instance(for: id) != nil { ProviderConfigStore.shared.removeInstance(id) }
        for entry in EnvVarStore.shared.entries where entry.key == "HOUSE_TOKEN" { EnvVarStore.shared.delete(id: entry.id) }
        UserDefaults.standard.removePersistentDomain(forName: suite)
    }

    override func setUp() async throws { clear() }
    override func tearDown() async throws { clear() }

    private func restore() async throws -> BackupImporter.Report {
        try await BackupImporter().import(from: file("before-1.2.0.minisbak"), options: .init(categories: [.providers, .environmentVariables], passphrase: Self.pass))
    }

    /// The real store and the real keychain, and a relay that keeps what it is given.
    private func sync() -> NanoMuseProviderSync {
        var way = NanoMuseProviderSync.Way()
        way.signedIn = { true }
        way.relay = { "puck" }
        way.relayAddresses = { ["https://puck.example.org"] }
        way.who = { "a" }
        way.list = { [unowned self] _ in
            ["enabled": true, "rev": 1, "count": stored.count, "keeps_keys": true, "providers": stored.map { $1.merging(["id": $0, "rev": 1]) { $1 } }]
        }
        way.put = { [unowned self] in stored[$0] = $1; return ["id": $0, "rev": 1, "changed": true] }
        way.delete = { id in XCTFail("nothing is deleted on the server: " + id); return [:] }
        way.page = { [unowned self] in
            ["on": true, "providers": stored.keys.sorted().map {
                ["id": "ep-" + $0, "kind": "address", "label": $0, "address": "", "place": "internet", "key": "vault", "models": [],
                 "tasks": [], "keep": "", "record": $0] as [String: Any]
            }, "tasks": [], "vendors": [], "signin": ["pending": false, "url": "", "error": ""],
             "recall": ["state": "idle", "done": 0, "total": 0, "indexed": 0, "memories": 0],
             "scan": ["state": "idle", "range": "", "own": [], "container": false, "done": 0, "total": 0, "alive": 0, "found": []]]
        }
        let mine = Set(Self.all)
        way.instances = { ProviderConfigStore.shared.config.instances.filter { mine.contains($0.id) } }
        return NanoMuseProviderSync(way: way, defaults: UserDefaults(suiteName: suite)!)
    }

    private func keysHere() -> [String: String] {
        Dictionary(uniqueKeysWithValues: Self.all.compactMap { id in ProviderKeychainHelper.loadAPIKey(instanceId: id).map { (id, $0) } })
    }

    func testABackupFromBeforeIsReadHandedOverShownAndDeleted() async throws {
        let report = try await restore()
        XCTAssertTrue(report.integrityFailed.isEmpty)
        XCTAssertEqual(report.categories.compactMap(\.failed), [])
        let store = ProviderConfigStore.shared
        // soon after the app came to the front, the store waits for a quiet moment
        for _ in 0..<100 where store.instance(for: Self.id(1)) == nil { try await Task.sleep(nanoseconds: 100_000_000) }
        XCTAssertEqual(Set(store.config.instances.map(\.id)).intersection(Self.all).count, 7)
        XCTAssertEqual(keysHere(), Self.keys)
        XCTAssertEqual(ProviderKeychainHelper.loadOAuthToken(instanceId: Self.id(5), as: CodexTokenStorage.self)?.refreshToken, "test-refresh")
        XCTAssertTrue(store.entries(for: Self.id(1)).contains { $0.model.id == "house-model" && $0.isCustom })
        XCTAssertEqual(EnvVarStore.loadValueSync(forKey: "HOUSE_TOKEN"), "test-env")
        let rules = try await XCTUnwrap(store.db).labels(of: Self.id(1))
        XCTAssertEqual(rules, ["House rule"])

        let sync = sync()
        let done = await sync.handOver()
        XCTAssertTrue(done)
        XCTAssertEqual(Set(stored.values.compactMap { $0["api_key"] as? String }), ["sk-test-gate", "sk-test-house", "sk-ant-test-claude", "test-azure"])
        XCTAssertEqual(keysHere(), Self.keys, "no key goes by itself")
        var sent = try JSONSerialization.data(withJSONObject: stored, options: [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes])
        sent.append(contentsOf: "\n".utf8)
        XCTAssertEqual(String(decoding: sent, as: UTF8.self), try String(contentsOf: file("before-1.2.0-handed-over.json"), encoding: .utf8), "the server gets what it got before")

        let asked = await sync.leftovers()
        let rows = try XCTUnwrap(asked)
        XCTAssertEqual(Dictionary(uniqueKeysWithValues: rows.map { ($0.label, $0.state) }),
                       ["Gate": .has, "House": .has, "Claude": .has, "Azure": .has, "Gemini off": .off, "ChatGPT": .signIn, "Local": .thisDevice])

        let gone = await sync.deleteOld(rows.filter { $0.label == "Gate" })
        XCTAssertTrue(gone)
        XCTAssertNil(store.instance(for: Self.id(1)))
        XCTAssertEqual(keysHere(), Self.keys.filter { $0.key != Self.id(1) }, "only the key of what was deleted")
    }

    func testAGoogleClientOfOnesOwnGoesWithTheLastGeminiProvider() async throws {
        _ = try await restore()
        let store = ProviderConfigStore.shared
        for _ in 0..<100 where store.instance(for: Self.id(4)) == nil { try await Task.sleep(nanoseconds: 100_000_000) }
        let accounts = ["gemini-oauth-client-id", "gemini-oauth-client-secret"]
        func kept() -> [String?] { accounts.map { ProviderKeychainHelper.loadOAuthString(instanceId: ProviderConfigStore.geminiClient, account: $0) } }
        for account in accounts { ProviderKeychainHelper.saveOAuthString("test-client", instanceId: ProviderConfigStore.geminiClient, account: account) }
        store.addInstance(ProviderInstance(id: Self.id(8), label: "Second", providerType: .gemini, credentialType: .oauth))
        store.removeInstance(Self.id(1))
        store.removeInstance(Self.id(4))
        XCTAssertEqual(kept(), ["test-client", "test-client"], "another Gemini provider is left")
        store.removeInstance(Self.id(8))
        XCTAssertEqual(kept(), [nil, nil])
    }

    func testTheDatabaseFromBeforeIsRead() async throws {
        let copy = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".db")
        try FileManager.default.copyItem(at: file("before-1.2.0-providers.sqlite"), to: copy)
        defer { for end in ["", "-wal", "-shm"] { try? FileManager.default.removeItem(atPath: copy.path + end) } }
        let db = try ProviderConfigDB(url: copy)
        let config = await db.dumpProviderConfig()
        XCTAssertEqual(config.instances.map(\.id).sorted(), Self.all)
        XCTAssertEqual(config.instances.first { $0.id == Self.id(7) }?.azureMode, true)
        XCTAssertEqual(config.instances.first { $0.id == Self.id(4) }?.isEnabled, false)
        XCTAssertTrue(config.modelEntries.contains { $0.model.id == "house-model" })
        XCTAssertEqual(config.modelGroups.map(\.name), ["My group"])
        let rules = await db.labels(of: Self.id(1))
        XCTAssertEqual(rules, ["House rule"])
    }
}

private extension ProviderConfigDB {
    /// The names of the thinking rules stored for one provider.
    func labels(of instance: String) -> [String] {
        allCustomThinkingRuleIds().compactMap { thinkingRuleRow(id: $0) }
            .filter { $0["instance_id"] as? String == instance }.compactMap { $0["label"] as? String }
    }
}
