import XCTest
@testable import Minis

/// The one-time handover of the phone's providers, against a relay that keeps the same rules as
/// the real one (cloud/nanomuse_cloud/service.py, `put_provider`).
@MainActor
final class NanoMuseOldProvidersTests: XCTestCase {
    private final class Relay {
        var rows: [String: [String: Any]] = [:]
        var enabled = true, keeps = true, pageOn = true, loses = false
        var failure: Error?
        /// the call that fails, counted from now; the ones before it work
        var failsAt = Int.max
        var calls: [String] = []

        func step(_ name: String) throws {
            calls.append(name)
            failsAt -= 1
            if let failure, failsAt <= 0 { throw failure }
        }

        var writes: [String] { calls.filter { $0 != "list" && $0 != "page" } }

        func list() throws -> [String: Any] {
            try step("list")
            var out: [String: Any] = ["enabled": enabled, "rev": rows.count, "count": rows.count,
                                      "providers": enabled ? rows.map { $1.merging(["id": $0, "rev": 1]) { $1 } } : []]
            if keeps { out["keeps_keys"] = true }
            return out
        }

        func put(_ id: String, _ body: [String: Any]) throws -> [String: Any] {
            try step("put " + id)
            if loses { return ["id": id, "rev": 1, "changed": true] }
            var row = body
            if row["api_key"] as? String == "", let old = rows[id], old["base_url"] as? String == body["base_url"] as? String {
                row["api_key"] = old["api_key"]
            }
            rows[id] = row
            return ["id": id, "rev": 1, "changed": true]
        }

        func delete(_ id: String) throws -> [String: Any] {
            try step("delete " + id)
            rows[id] = ["deleted": true]
            return ["id": id, "rev": 2, "changed": true]
        }

        /// The server's page lists what the relay has and the server can use.
        func page() throws -> [String: Any] {
            try step("page")
            let used = rows.filter { $1["deleted"] as? Bool != true && $1["enabled"] as? Bool != false && $1["azure_mode"] as? Bool != true }
            return ["on": pageOn, "providers": used.keys.sorted().map {
                ["id": "ep-" + $0, "kind": "address", "label": $0, "address": "", "place": "internet", "key": "vault", "models": [],
                 "tasks": [], "keep": "", "record": $0] as [String: Any]
            }, "tasks": [], "vendors": [], "signin": ["pending": false, "url": "", "error": ""],
                    "recall": ["state": "idle", "done": 0, "total": 0, "indexed": 0, "memories": 0],
                    "scan": ["state": "idle", "range": "", "own": [], "container": false, "done": 0, "total": 0, "alive": 0, "found": []]]
        }
    }

    /// One iPhone. Two of them share `Cloud`: entries and keys through iCloud.
    private final class Cloud {
        var instances: [ProviderInstance] = []
        var keys: [String: String] = [:]
        var models: [String: [ModelEntry]] = [:]
    }

    private let relay = Relay()
    private let cloud = Cloud()
    private var suites: [String] = []
    private var account = "a"

    override func tearDown() async throws { suites.forEach { UserDefaults.standard.removePersistentDomain(forName: $0) } }

    private func phone(_ name: String = "new") -> NanoMuseProviderSync {
        let suite = "old-providers-" + name
        if !suites.contains(suite) {
            suites.append(suite)
            UserDefaults.standard.removePersistentDomain(forName: suite)
        }
        var way = NanoMuseProviderSync.Way()
        way.signedIn = { true }
        way.relay = { "puck" }
        way.relayAddresses = { ["https://puck.example.org"] }
        way.who = { [unowned self] in account }
        way.list = { [relay] _ in try relay.list() }
        way.put = { [relay] in try relay.put($0, $1) }
        way.delete = { [relay] in try relay.delete($0) }
        way.page = { [relay] in try relay.page() }
        way.instances = { [cloud] in cloud.instances }
        way.entries = { [cloud] in cloud.models[$0] ?? [] }
        way.key = { [cloud] in cloud.keys[$0] }
        way.remove = { [cloud] id in
            cloud.instances.removeAll { $0.id == id }
            cloud.keys[id] = nil
        }
        return NanoMuseProviderSync(way: way, defaults: UserDefaults(suiteName: suite)!)
    }

    @discardableResult
    private func keep(_ id: String, _ url: String?, key: String?, type: ProviderType = .openAI, label: String? = nil, on: Bool = true,
                      credential: ProviderCredential = .apiKey) -> ProviderInstance {
        let made = ProviderInstance(id: id, label: label ?? id, providerType: type, credentialType: credential, isEnabled: on, customBaseURL: url)
        cloud.instances.append(made)
        cloud.keys[id] = key
        return made
    }

    private func alive() -> [String: String] {
        relay.rows.filter { $1["deleted"] as? Bool != true }.mapValues { $0["api_key"] as? String ?? "" }
    }

    private let gate = "https://gate.example.com/v1"
    private let house = "https://house.example.com/v1"

    private func full(_ sync: NanoMuseProviderSync) throws -> (gate: String, house: String) {
        keep("gate", gate, key: "sk-gate")
        keep("house", house, key: "sk-house")
        return (try XCTUnwrap(sync.record(of: cloud.instances[0])), try XCTUnwrap(sync.record(of: cloud.instances[1])))
    }

    func testOnlyWhatIsMissingGoesOverAndNothingIsDeleted() async throws {
        let sync = phone()
        let id = try full(sync)
        relay.rows = [id.gate: ["base_url": gate, "api_key": "sk-server", "label": "Named there"], "other": ["api_key": "sk-other", "base_url": "https://o.example"]]
        let done = await sync.handOver()
        XCTAssertTrue(done)
        XCTAssertEqual(relay.writes, ["put " + id.house])
        XCTAssertEqual(alive(), [id.gate: "sk-server", id.house: "sk-house", "other": "sk-other"])
        XCTAssertEqual(relay.rows[id.gate]?["label"] as? String, "Named there")
        XCTAssertEqual(cloud.keys.count, 2, "the keys stay on the phone")
        XCTAssertTrue(phone().retired, "after a restart too")

        let calls = relay.calls.count
        sync.pull(); sync.changed("gate"); sync.removed("gate"); sync.onHubFrame(["type": "providers", "rev": 99])
        try await Task.sleep(nanoseconds: 1_000_000_000)
        XCTAssertEqual(relay.calls.count, calls, "the sync is over")

        let states = await sync.leftovers()
        XCTAssertEqual(states?.map(\.state), [.otherKey, .has])
    }

    func testWithoutTheServerEverythingStaysAndAnyBreakCanBeRepeated() async throws {
        let sync = phone()
        let id = try full(sync)
        for (broken, repaired) in [({ (r: Relay) in r.keeps = false }, { (r: Relay) in r.keeps = true }),
                                   ({ $0.pageOn = false }, { $0.pageOn = true }),
                                   ({ $0.loses = true }, { $0.loses = false })] {
            broken(relay)
            let done = await sync.handOver()
            XCTAssertFalse(done)
            XCTAssertFalse(sync.retired)
            repaired(relay)
        }
        relay.failure = URLError(.networkConnectionLost)
        // list, page, put, put, list: each of them breaks once
        for at in 1...5 {
            relay.rows = [:]
            relay.failsAt = at
            let done = await sync.handOver()
            XCTAssertFalse(done, "broken at call \(at)")
            XCTAssertFalse(sync.retired)
            XCTAssertEqual(cloud.keys.count, 2)
            let before = alive()
            relay.failsAt = .max
            let again = await phone("again-\(at)").handOver()
            XCTAssertTrue(again)
            XCTAssertEqual(alive(), [id.gate: "sk-gate", id.house: "sk-house"])
            XCTAssertTrue(before.allSatisfy { alive()[$0.key] == $0.value })
        }
        XCTAssertFalse(relay.calls.contains { $0.hasPrefix("delete") })
    }

    /// The app reads no model list of a provider any more: what it knew goes along, and a provider
    /// without any models arrives with its key all the same.
    func testItNeedsNoModelList() async throws {
        let sync = phone()
        let id = try full(sync)
        let known = LLMModel(id: "m-1", displayName: "m-1", provider: "openai")
        cloud.models["gate"] = [ModelEntry(providerInstanceId: "gate", model: known, isCustom: true)]
        let done = await sync.handOver()
        XCTAssertTrue(done)
        XCTAssertEqual(alive(), [id.gate: "sk-gate", id.house: "sk-house"])
        XCTAssertEqual(relay.rows[id.gate]?["models"] as? [String], ["m-1"])
        XCTAssertEqual(relay.rows[id.house]?["models"] as? [String], [])
    }

    private func settle(until done: () -> Bool) async throws {
        for _ in 0..<40 where !done() { try await Task.sleep(nanoseconds: 50_000_000) }
    }

    func testProvidersFromABackupAreHandedOverLikeTheFirst() async throws {
        let sync = phone()
        let id = try full(sync)
        let first = await sync.handOver()
        XCTAssertTrue(first)
        // the server has one with another key now, and one was removed there
        relay.rows[id.gate]?["api_key"] = "sk-newer"
        relay.rows[id.house] = ["deleted": true]
        keep("restored", "https://restored.example.com/v1", key: "sk-restored")
        let puts = relay.writes.count

        relay.failure = URLError(.notConnectedToInternet)
        relay.failsAt = 0
        sync.restored()
        try await settle { relay.calls.count > puts + 3 }
        try await Task.sleep(nanoseconds: 200_000_000)
        XCTAssertEqual(relay.writes.count, puts, "the server could not be reached")
        XCTAssertTrue(sync.retired)
        relay.failure = nil
        // after a restart, without anybody asking for it again
        let later = NanoMuseProviderSync(way: sync.way, defaults: sync.defaults)
        later.pull()
        try await settle { alive().count == 2 }
        XCTAssertEqual(alive().values.sorted(), ["sk-newer", "sk-restored"])
        XCTAssertEqual(relay.writes.count, puts + 1)
        XCTAssertEqual(cloud.instances.count, 3, "nothing is deleted on the phone")
        let states = await later.leftovers()
        XCTAssertEqual(states?.map(\.state), [.otherKey, .removed, .has])

        try await Task.sleep(nanoseconds: 200_000_000)
        let calls = relay.calls.count
        later.pull()
        try await Task.sleep(nanoseconds: 300_000_000)
        XCTAssertEqual(relay.calls.count, calls, "once is enough")
    }

    func testARemovedProviderDoesNotComeBack() async throws {
        let sync = phone()
        let id = try full(sync)
        relay.rows = [id.gate: ["deleted": true]]
        let done = await sync.handOver()
        XCTAssertTrue(done)
        XCTAssertEqual(alive(), [id.house: "sk-house"])
        let states = await sync.leftovers()
        XCTAssertEqual(states?.map(\.state), [.removed, .has])
    }

    func testWithTheSyncSwitchedOffNoKeyLeavesThePhone() async throws {
        let sync = phone()
        _ = try full(sync)
        relay.enabled = false
        let done = await sync.handOver()
        XCTAssertTrue(done)
        XCTAssertTrue(relay.writes.isEmpty)
        let states = await sync.leftovers()
        XCTAssertEqual(states?.map(\.state), [.missing, .missing])
    }

    func testAnotherAccountMeanwhileGetsNothing() async throws {
        let sync = phone()
        _ = try full(sync)
        var way = sync.way
        way.page = { [self] in
            account = "b"
            return try relay.page()
        }
        let other = NanoMuseProviderSync(way: way, defaults: sync.defaults)
        let done = await other.handOver()
        XCTAssertFalse(done)
        XCTAssertTrue(relay.rows.isEmpty)
        XCTAssertFalse(other.retired)
    }

    func testTheSignInOnThePuckServerIsNeverInTheList() async throws {
        let sync = phone()
        keep("puck", "https://puck.example.org", key: "nm_1", label: "Mine")
        keep("second", "https://PUCK.example.org/v1", key: nil, label: "x") // another iPhone's, its key stays there
        keep("away", "https://away.example.net", key: nil, label: "Puck Server") // the same by another address
        keep("former", "https://former.example.net", key: nil, label: "nanoMuse Cloud") // puck-brand: keep
        keep("third", "https://elsewhere.example.net", key: "nm_2", label: "y")
        keep("gate", gate, key: "sk-gate")
        let done = await sync.handOver()
        XCTAssertTrue(done)
        XCTAssertEqual(alive().values.sorted(), ["sk-gate"])
        let listed = await sync.leftovers()
        XCTAssertEqual(listed?.map(\.id), ["gate"])

        let all = cloud.instances.map { NanoMuseOldProvider(id: $0.id, label: "", address: "", state: .has) }
        let deleted = await sync.deleteOld(all)
        XCTAssertTrue(deleted)
        XCTAssertEqual(cloud.instances.map(\.id), ["puck", "second", "away", "former", "third"], "even when asked for")
        XCTAssertEqual(alive().values.sorted(), ["sk-gate"])
        let rest = await sync.leftovers()
        XCTAssertEqual(rest, [])
    }

    func testWhatCannotBeHandedOverSaysWhy() async throws {
        let sync = phone()
        keep("local", "http://localhost:11434", key: nil)
        keep("vendor", nil, key: nil)
        keep("signin", nil, key: nil, type: .anthropic, credential: .oauth)
        keep("off", gate, key: "sk", on: false)
        var azure = ProviderInstance(id: "azure", label: "azure", providerType: .openAI, credentialType: .apiKey, customBaseURL: house)
        azure.azureMode = true
        cloud.instances.append(azure)
        cloud.keys["azure"] = "sk-azure"
        let done = await sync.handOver()
        XCTAssertTrue(done)
        let states = await sync.leftovers()
        XCTAssertEqual(states?.map(\.state), [.thisDevice, .noKey, .signIn, .off, .unused])
        XCTAssertEqual(alive().values.sorted(), ["sk-azure"])
    }

    /// An iPhone with the new version clears up, one with the old version still syncs.
    func testAnOldAndANewIPhone() async throws {
        let new = phone("new"), old = phone("old")
        let id = try full(new)
        let done = await new.handOver()
        XCTAssertTrue(done)
        let before = alive()
        XCTAssertEqual(before, [id.gate: "sk-gate", id.house: "sk-house"])

        // First the keys go (iCloud Keychain), then the entries: the old one looks in between.
        cloud.keys = [:]
        old.changed("gate"); old.changed("house")
        try await Task.sleep(nanoseconds: 1_500_000_000)
        XCTAssertFalse(old.retired)
        XCTAssertTrue(relay.writes.filter { $0.hasPrefix("put") }.count > 2, "the old one did send its entries without keys")
        XCTAssertEqual(alive(), before, "and the server keeps its keys")

        let rows = await new.leftovers() ?? []
        let deleted = await new.deleteOld(rows)
        XCTAssertTrue(deleted)
        XCTAssertTrue(cloud.instances.isEmpty)
        old.changed("gate")
        new.removed("gate")
        try await Task.sleep(nanoseconds: 1_000_000_000)
        XCTAssertEqual(alive(), before)
        XCTAssertFalse(relay.calls.contains { $0.hasPrefix("delete") })
    }

    /// On an older relay the button must not work: there an old iPhone would take the keys along.
    func testNothingIsDeletedWhileTheRelayCouldLoseKeys() async throws {
        let sync = phone()
        _ = try full(sync)
        _ = await sync.handOver()
        relay.keeps = false
        let rows = await sync.leftovers()
        XCTAssertNil(rows)
        let done = await sync.deleteOld([NanoMuseOldProvider(id: "gate", label: "", address: "", state: .has)])
        XCTAssertFalse(done)
        XCTAssertEqual(cloud.instances.count, 2)
    }
}
