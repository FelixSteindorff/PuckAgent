import Foundation
import Security
import UIKit
import os.log

private let logger = AppLogger(category: "ProviderConfigStore")

// MARK: - Persisted Config

/// One soft-delete record. Persisted in `ProviderConfig` so the deletion
/// can travel through iCloud sync as positive data, and so `mergeProviderConfig`'s
/// set-union semantics can be told "this id is intentionally gone, don't
/// resurrect it from the other side's snapshot".
struct ProviderConfigTombstone: Codable, Hashable {
    let id: String
    let deletedAt: Date
}

/// Top-level JSON structure for provider-config.json.
struct ProviderConfig: Codable, Equatable {
    var instances: [ProviderInstance]
    var modelEntries: [ModelEntry]
    var modelGroups: [ModelGroup]
    var defaultPrimaryGroupId: String?
    var defaultSubGroupId: String?
    /// Stores per-session model bindings keyed by sessionId.
    var sessionBindings: [String: SessionModelBinding]
    /// ModelEntry IDs for individual models available in agent loop (minis-model-use).
    var agentLoopModelEntryIds: [String]
    /// ModelGroup IDs whose members are available in agent loop (minis-model-use).
    var agentLoopGroupIds: [String]
    /// Model group used for voice INPUT (speech-to-text), parallel to the
    /// Default Primary/Sub group selectors. Per-device (local-only, not synced).
    /// nil = offline System voice. The resolver picks the first audio-capable
    /// member of this group, else falls back to System.
    var voiceInputGroupId: String?
    /// Model group used for voice OUTPUT (text-to-speech). Same semantics.
    var voiceOutputGroupId: String?
    /// Read and written on, so a setup from before 1.2.0 keeps what it said.
    var visionGroupId: String?
    /// Per-session inference settings (thinking toggle, etc.).
    var sessionInferenceConfigs: [String: SessionInferenceConfig]
    /// Soft-delete tombstones. Required to make deletes survive
    /// `mergeProviderConfig`'s union-by-id merge — without them a peer's
    /// older snapshot of the same id resurrects an instance/group/entry
    /// the user already deleted on this device.
    var deletedInstances: [ProviderConfigTombstone]
    var deletedModelEntries: [ProviderConfigTombstone]
    var deletedModelGroups: [ProviderConfigTombstone]

    init(instances: [ProviderInstance], modelEntries: [ModelEntry], modelGroups: [ModelGroup],
         defaultPrimaryGroupId: String?, defaultSubGroupId: String?,
         sessionBindings: [String: SessionModelBinding],
         agentLoopModelEntryIds: [String] = [], agentLoopGroupIds: [String] = [],
         voiceInputGroupId: String? = nil, voiceOutputGroupId: String? = nil,
         visionGroupId: String? = nil,
         sessionInferenceConfigs: [String: SessionInferenceConfig] = [:],
         deletedInstances: [ProviderConfigTombstone] = [],
         deletedModelEntries: [ProviderConfigTombstone] = [],
         deletedModelGroups: [ProviderConfigTombstone] = []) {
        self.instances = instances
        self.modelEntries = modelEntries
        self.modelGroups = modelGroups
        self.defaultPrimaryGroupId = defaultPrimaryGroupId
        self.defaultSubGroupId = defaultSubGroupId
        self.sessionBindings = sessionBindings
        self.agentLoopModelEntryIds = agentLoopModelEntryIds
        self.agentLoopGroupIds = agentLoopGroupIds
        self.voiceInputGroupId = voiceInputGroupId
        self.voiceOutputGroupId = voiceOutputGroupId
        self.visionGroupId = visionGroupId
        self.sessionInferenceConfigs = sessionInferenceConfigs
        self.deletedInstances = deletedInstances
        self.deletedModelEntries = deletedModelEntries
        self.deletedModelGroups = deletedModelGroups
    }

    // Backwards-compatible decode: newer fields may be absent in old data.
    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        instances = try container.decode([ProviderInstance].self, forKey: .instances)
        modelEntries = try container.decode([ModelEntry].self, forKey: .modelEntries)
        if let groups = try? container.decode([ModelGroup].self, forKey: .modelGroups) {
            modelGroups = groups
        } else {
            modelGroups = Self.decodeModelGroupsLeniently(container: container, key: .modelGroups)
        }
        defaultPrimaryGroupId = try container.decodeIfPresent(String.self, forKey: .defaultPrimaryGroupId)
        defaultSubGroupId = try container.decodeIfPresent(String.self, forKey: .defaultSubGroupId)
        sessionBindings = try container.decode([String: SessionModelBinding].self, forKey: .sessionBindings)
        agentLoopModelEntryIds = try container.decodeIfPresent([String].self, forKey: .agentLoopModelEntryIds) ?? []
        agentLoopGroupIds = try container.decodeIfPresent([String].self, forKey: .agentLoopGroupIds) ?? []
        voiceInputGroupId = try container.decodeIfPresent(String.self, forKey: .voiceInputGroupId)
        voiceOutputGroupId = try container.decodeIfPresent(String.self, forKey: .voiceOutputGroupId)
        visionGroupId = try container.decodeIfPresent(String.self, forKey: .visionGroupId)
        sessionInferenceConfigs = try container.decodeIfPresent([String: SessionInferenceConfig].self, forKey: .sessionInferenceConfigs) ?? [:]
        deletedInstances = try container.decodeIfPresent([ProviderConfigTombstone].self, forKey: .deletedInstances) ?? []
        deletedModelEntries = try container.decodeIfPresent([ProviderConfigTombstone].self, forKey: .deletedModelEntries) ?? []
        deletedModelGroups = try container.decodeIfPresent([ProviderConfigTombstone].self, forKey: .deletedModelGroups) ?? []
    }

    private enum CodingKeys: String, CodingKey {
        case instances, modelEntries, modelGroups, defaultPrimaryGroupId, defaultSubGroupId
        case sessionBindings, agentLoopModelEntryIds, agentLoopGroupIds, sessionInferenceConfigs
        case voiceInputGroupId, voiceOutputGroupId, visionGroupId
        case deletedInstances, deletedModelEntries, deletedModelGroups
    }

    private static func decodeModelGroupsLeniently(
        container: KeyedDecodingContainer<CodingKeys>, key: CodingKeys
    ) -> [ModelGroup] {
        struct Failable<T: Decodable>: Decodable {
            let value: T?
            init(from decoder: Decoder) throws {
                value = try? T(from: decoder)
            }
        }
        guard let wrappers = try? container.decode([Failable<ModelGroup>].self, forKey: key) else {
            return []
        }
        return wrappers.compactMap(\.value)
    }

    static let empty = ProviderConfig(
        instances: [],
        modelEntries: [],
        modelGroups: [],
        defaultPrimaryGroupId: nil,
        defaultSubGroupId: nil,
        sessionBindings: [:],
        agentLoopModelEntryIds: [],
        agentLoopGroupIds: []
    )
}

// MARK: - ProviderConfigStore

/// Single source of truth for provider instances, model entries, groups, and bindings.
/// Replaces scattered APIKeyStore, ActiveProviderStore, LastModelStore, AgentModelSettingsStore.
@MainActor
final class ProviderConfigStore: ObservableObject {
    static let shared = ProviderConfigStore()

    @Published private(set) var config: ProviderConfig

    /// Bumped whenever an OAuth token or string is saved/deleted in the Keychain,
    /// so views observing the store re-evaluate auth state. Also an L1 cache key
    /// component (T-new-session-hang-credential-cache): any credential change
    /// invalidates cached resolveCurrentEntry results.
    @Published var authRevision: UInt = 0

    /// Bumped in `save()` — i.e. on ANY provider/group/member add/update/remove.
    /// An L1 cache key component: any config mutation invalidates cached
    /// resolveCurrentEntry results. [T-new-session-hang-credential-cache]
    private(set) var configRevision: UInt = 0

    private let fileURL: URL

    /// [review B3] The on-disk config path, exposed so the backup importer can
    /// snapshot it before a restore. Read-only accessor — the file itself is
    /// still written exclusively through `save()`.
    nonisolated static var configFileURLForBackup: URL {
        let library = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask)[0]
        return library.appendingPathComponent("MinisChat/provider-config.json")
    }

    /// v3 SQLite store. Populated on first launch from `provider-config.json`
    /// (migration); then becomes the source of truth for sync record
    /// emission and inbound merge. The JSON file is kept as a downgrade
    /// safety mirror — every mutate rewrites both.
    /// Held as Optional so init can short-circuit if DB open fails (rare,
    /// but we'd rather degrade to JSON-only than crash).
    private(set) var db: ProviderConfigDB?

    /// Snapshot of the config the last time `save()` ran, used to diff
    /// against the current `config` for per-record v3 markDirty emission.
    /// `nil` until the first save() runs after init.
    private var lastSavedSnapshot: ProviderConfig?

    /// [T-provider-entry-composite-key] legacyUuid → compositeKey map.
    /// Populated by migration (every old entry's uuid → its composite key) and
    /// by inbound sync (a peer's entry record's uuid / legacyUuid → composite
    /// key, computed from the record's instanceId+modelId). `entry(for:)` uses
    /// it to resolve a still-uuid reference; `normalizeReferences(using:)`
    /// rewrites group/binding/agent-loop references that match a known
    /// legacyUuid to the composite key. Persisted in provider_local_kv so it
    /// survives restarts and deferred (out-of-order) record arrival.
    private(set) var legacyUuidToCompositeKey: [String: String] = [:]

    /// True while the one-shot composite-key migration is running. Resolve /
    /// save use the pre-migration snapshot during this window; the migrated
    /// config is swapped in atomically when it flips back to false. Prevents a
    /// half-migrated state from being read or pushed.
    private(set) var compositeKeyMigrationInFlight = false

    init() {
        let libraryURL = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask).first!
        let baseURL = libraryURL.appendingPathComponent("MinisChat", isDirectory: true)
        try? FileManager.default.createDirectory(at: baseURL, withIntermediateDirectories: true)
        self.fileURL = baseURL.appendingPathComponent("provider-config.json")
        // First-frame value comes from the V2 JSON so the UI has something to
        // render before the SQLite DB finishes opening. Once the DB is ready
        // and V3 is the authoritative store (migration done), we overwrite
        // `config` from `dumpProviderConfig()` — the V3 path that preserves
        // group members verbatim — so the JSON's (potentially member-truncated
        // from an older build) snapshot never becomes the persisted/pushed
        // source of truth. [T-icloud-modelgroup-member-loss]
        // [T-ios-reboot-config-loss] Load with missing-vs-unreadable
        // discrimination. After a device reboot iOS can relaunch the app in
        // the background BEFORE first unlock (BGTask / CloudKit push /
        // location session); the default file-protection class
        // (completeUntilFirstUserAuthentication) makes provider-config.json
        // unreadable then, and the old silent `.empty` fallback plus any
        // later save() overwrote the real JSON, bulk-replaced the V3 DB from
        // the empty snapshot, and pushed the wipe to iCloud — the "blank app
        // after reboot" field report.
        let loaded = Self.loadGuarded(from: fileURL)
        self.config = loaded.config
        self.loadDegradation = loaded.degradation
        self.lastSavedSnapshot = self.config
        if loaded.degradation != .none { // nanoMuse: no voice templates to bring up to date any more
            registerDegradedRecovery()
        }
        Self.setupDBAndMigrate(jsonURL: fileURL) { [weak self] db in
            Task { @MainActor in
                await self?.adoptDB(db)
            }
        }
        // [T-provider-sync-apply-interaction-defer] Timestamp foreground
        // activations so applyMergedConfigFromSync can hold its whole-store
        // publish out of the fragile post-foreground rebuild window.
        syncApplyForegroundObserver = NotificationCenter.default.addObserver(
            forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main
        ) { [weak self] _ in
            MainActor.assumeIsolated { self?.lastDidBecomeActiveAt = Date() }
        }
    }

    /// [T-ios-reboot-config-loss] Adopt the opened V3 DB and, when it is
    /// authoritative, replace the JSON-seeded config with its dump. Extracted
    /// verbatim from init's completion closure so degraded-load recovery can
    /// re-run the same adoption after protected data becomes available.
    private func adoptDB(_ db: ProviderConfigDB?) async {
                self.db = db
                guard let db else { return }
                // [T-provider-entry-composite-key] Load the persisted
                // legacyUuid→compositeKey map (normalization runs AFTER the
                // authoritative config is loaded below, so it operates on the
                // real config, not the JSON seed).
                await self.loadLegacyUuidMap()
                // V3 authoritative-load: replace the JSON-seeded config with
                // the DB dump when V3 is enabled. dumpProviderConfig() never
                // truncates group memberEntryIds.
                //
                // [T-icloud-fresh-restore-provider-groups] Previously this also
                // required the `migrationCompleted` flag — but that flag is ONLY
                // set when a local `provider-config.json` was migrated at first
                // launch. A fresh device restored from iCloud has no JSON, so the
                // flag stayed false forever, and providers/model-groups that
                // arrived via inbound sync (written into the V3 DB) were never
                // loaded authoritatively — they vanished on every relaunch even
                // though the rows were in the DB. Treat the DB as authoritative
                // whenever V3 is on AND the DB is non-empty (or migration ran),
                // and stamp the flag so the rest of the store stays consistent.
                let migratedFlag = UserDefaults.standard.bool(forKey: "cloudSync.providerV3.migrationCompleted")
                let dbNonEmpty = !(await db.isEmpty())
                guard ProviderV3Bootstrap.isEnabled, (migratedFlag || dbNonEmpty) else {
                    logger.info("[GroupLoad] init: staying on V2 JSON config (v3Enabled=\(ProviderV3Bootstrap.isEnabled) migrated=\(migratedFlag) dbNonEmpty=\(dbNonEmpty))")
                    return
                }
                if !migratedFlag && dbNonEmpty {
                    UserDefaults.standard.set(true, forKey: "cloudSync.providerV3.migrationCompleted")
                    logger.info("[GroupLoad] init: V3 DB is authoritative via inbound sync (no local JSON migration) — stamping migrationCompleted")
                }
                let fresh = await db.dumpProviderConfig()
                let jsonGroupMembers = self.config.modelGroups.reduce(0) { $0 + $1.memberEntryIds.count }
                let dbGroupMembers = fresh.modelGroups.reduce(0) { $0 + $1.memberEntryIds.count }
                // [T-icloud-provider-sync-consistency] Heal any cross-device
                // duplicate entries already on disk at load time (e.g. a DB
                // that accumulated dup rows before this fix shipped). The fold
                // is deterministic so it converges with peers; pruned rows are
                // deleted + tombstoned so they don't resurrect.
                let (deduped, prunedAtLoad) = Self.dedupeEntriesByModel(fresh)
                self.config = deduped
                self.lastSavedSnapshot = deduped
                // [T-provider-entry-composite-key] Build the legacyUuid map from
                // the local entries (each entry's random uuid → its composite
                // key), then normalize any group/binding/agent-loop reference
                // still pointing at a uuid to the composite key. This is what
                // heals group memberEntryIds that were written as uuids before
                // the entry id became a composite key. Detailed logging so the
                // migration/normalization is auditable in the field.
                var localPairs: [String: String] = [:]
                for e in deduped.modelEntries where e.uuid != e.compositeKey {
                    localPairs[e.uuid] = e.compositeKey
                }
                let danglingBefore = deduped.modelGroups.reduce(0) { acc, g in
                    acc + g.memberEntryIds.filter { ref in !deduped.modelEntries.contains { $0.id == ref || $0.uuid == ref } }.count
                }
                logger.info("[CompositeKeyMigrate] init: entries=\(deduped.modelEntries.count) localUuid→ckPairs=\(localPairs.count) danglingGroupRefs(before)=\(danglingBefore) lmapSize(persisted)=\(self.legacyUuidToCompositeKey.count)")
                for (u, ck) in localPairs where self.legacyUuidToCompositeKey[u] != ck {
                    self.legacyUuidToCompositeKey[u] = ck
                }
                if self.normalizeReferences() {
                    self.lastSavedSnapshot = self.config
                    self.save()
                    let danglingAfter = self.config.modelGroups.reduce(0) { acc, g in
                        acc + g.memberEntryIds.filter { ref in !self.config.modelEntries.contains { $0.id == ref || $0.uuid == ref } }.count
                    }
                    logger.info("[CompositeKeyMigrate] init: normalizeReferences rewrote refs → danglingGroupRefs(after)=\(danglingAfter); persisted+saved")
                } else {
                    logger.info("[CompositeKeyMigrate] init: normalizeReferences no-op (no uuid refs matched lmap; \(danglingBefore) dangling refs need a cloud entry record to normalize)")
                }
                logger.info("[GroupLoad] init: loaded authoritative config from V3 DB — groups=\(deduped.modelGroups.count) entries=\(deduped.modelEntries.count) groupMembers(json=\(jsonGroupMembers)→db=\(dbGroupMembers)) prunedDuplicates=\(prunedAtLoad.count)")
                self.objectWillChange.send()
                if !prunedAtLoad.isEmpty {
                    let snapshot = deduped
                    let toDelete = prunedAtLoad
                    Task.detached {
                        await db.bulkReplace(from: snapshot)
                        for eid in toDelete { await db.deleteEntryRow(id: eid) }
                    }
                    for eid in prunedAtLoad {
                        Task { await ChatStore.shared.markDirty(recordType: "ProviderModelEntryV3", recordId: eid, operation: "delete") }
                    }
                }
    }

    // MARK: - [T-ios-reboot-config-loss] Degraded-load guard

    /// Why the load was degraded. `.unreadable` = the file exists but Data(contentsOf:)
    /// failed — the classic pre-first-unlock file-protection state after a device
    /// reboot (or a transient I/O error). `.undecodable` = bytes were readable but
    /// JSON decoding failed (corrupt file). In both cases the on-disk state must
    /// not be overwritten by the empty in-memory seed.
    private enum ConfigLoadDegradation { case none, unreadable, undecodable }
    private var loadDegradation: ConfigLoadDegradation = .none
    private var degradedRecoveryObservers: [NSObjectProtocol] = []

    /// Load wrapper distinguishing "no file" (fresh install → empty is correct)
    /// from "file present but unreadable/undecodable" (must NOT clobber disk).
    private static func loadGuarded(from url: URL) -> (config: ProviderConfig, degradation: ConfigLoadDegradation) {
        guard FileManager.default.fileExists(atPath: url.path) else { return (.empty, .none) }
        guard let data = try? Data(contentsOf: url) else {
            logger.error("[RebootGuard] provider-config.json exists but is UNREADABLE (protected data locked before first unlock, or I/O error) — degraded mode, save() suppressed")
            return (.empty, .unreadable)
        }
        guard (try? JSONDecoder().decode(ProviderConfig.self, from: data)) != nil else {
            logger.error("[RebootGuard] provider-config.json exists but FAILED TO DECODE — degraded mode, not overwriting the on-disk bytes")
            return (.empty, .undecodable)
        }
        return (load(from: url), .none)
    }

    /// Arm one-shot recovery: retry the load when protected data becomes
    /// available (post-unlock) and again on every foreground activation
    /// (covers the race where unlock happened between load and registration).
    private func registerDegradedRecovery() {
        let names: [Notification.Name] = [
            UIApplication.protectedDataDidBecomeAvailableNotification,
            UIApplication.didBecomeActiveNotification,
        ]
        for name in names {
            degradedRecoveryObservers.append(NotificationCenter.default.addObserver(
                forName: name, object: nil, queue: .main
            ) { [weak self] _ in
                Task { @MainActor in self?.recoverFromDegradedLoad() }
            })
        }
    }

    private func recoverFromDegradedLoad() {
        guard loadDegradation != .none else { return }
        let reloaded = Self.loadGuarded(from: fileURL)
        switch reloaded.degradation {
        case .none:
            loadDegradation = .none
            config = reloaded.config
            lastSavedSnapshot = reloaded.config
            objectWillChange.send()
            logger.info("[RebootGuard] recovered provider config after unlock — instances=\(reloaded.config.instances.count) entries=\(reloaded.config.modelEntries.count) groups=\(reloaded.config.modelGroups.count)")
        case .unreadable:
            // Still locked (e.g. didBecomeActive raced the unlock) — keep waiting.
            return
        case .undecodable:
            // Bytes readable but corrupt while the device is unlocked: the JSON
            // itself is unrecoverable. Exit degraded mode so the app is usable
            // again and rely on the V3 DB's authoritative dump (adoptDB below)
            // to restore the real config; the corrupt JSON gets rewritten by
            // the next legitimate save().
            guard UIApplication.shared.isProtectedDataAvailable else { return }
            loadDegradation = .none
            logger.error("[RebootGuard] provider-config.json is corrupt (readable but undecodable while unlocked) — exiting degraded mode; V3 DB dump will restore state if present")
        }
        for o in degradedRecoveryObservers { NotificationCenter.default.removeObserver(o) }
        degradedRecoveryObservers.removeAll()
        // Re-run DB adoption: if the DB never opened (pre-unlock open failure)
        // this establishes it now; if it is open and non-empty, its dump
        // becomes authoritative again on top of the reloaded JSON seed.
        if self.db == nil {
            Self.setupDBAndMigrate(jsonURL: fileURL) { [weak self] db in
                Task { @MainActor in await self?.adoptDB(db) }
            }
        } else {
            let existing = self.db
            Task { @MainActor in await self.adoptDB(existing) }
        }
    }

    /// Test-only initializer.
    init(fileURL: URL) {
        self.fileURL = fileURL
        self.config = Self.load(from: fileURL)
        self.lastSavedSnapshot = self.config
        // Tests don't open the DB by default.
    }

    /// Async DB open + one-shot migration from provider-config.json.
    /// Runs off the main thread so a slow open doesn't block UI launch.
    private static func setupDBAndMigrate(jsonURL: URL, completion: @escaping (ProviderConfigDB?) -> Void) {
        Task.detached {
            do {
                let db = try ProviderConfigDB()
                // Migration: if DB is empty (fresh install or first v3
                // launch) and JSON exists, ingest the JSON. The
                // UserDefaults flag prevents re-running migration even
                // if the DB is later emptied (rare; usually a sync
                // bulk-replace would re-populate it).
                let migratedKey = "cloudSync.providerV3.migrationCompleted"
                let alreadyMigrated = UserDefaults.standard.bool(forKey: migratedKey)
                if await db.isEmpty(), !alreadyMigrated,
                   FileManager.default.fileExists(atPath: jsonURL.path) {
                    let ok = await db.migrateFromLegacyJSON(at: jsonURL)
                    if ok {
                        UserDefaults.standard.set(true, forKey: migratedKey)
                        logger.info("[v3] ProviderConfig migration to SQLite complete")
                    }
                }
                completion(db)
            } catch {
                logger.error("[v3] ProviderConfigDB open failed: \(error) — staying on JSON-only mode")
                completion(nil)
            }
        }
    }

    // MARK: - Persistence

    private static func load(from url: URL) -> ProviderConfig {
        guard let data = try? Data(contentsOf: url),
              var config = try? JSONDecoder().decode(ProviderConfig.self, from: data) else {
            return .empty
        }
        // Migrate group memberEntryIds from legacy composite keys to stable UUIDs.
        //
        // [T-icloud-modelgroup-member-loss] CRITICAL: this path must NOT drop a
        // member just because the referenced entry isn't in `modelEntries`
        // right now. The entry can be legitimately absent for a transient
        // reason (its own ProviderModelEntryV3 record hasn't merged in yet,
        // or a per-instance model refresh is still in flight) — dropping it
        // here would truncate the fully-synced member list, then `save()`
        // would write the truncated list back to the V2 JSON *and* re-push a
        // truncated V3
        // group record, propagating the deletion to every device. A member
        // that is a syntactically valid UUID but currently unresolved is NOT ours to
        // delete from the persisted group. We only rewrite legacy composite
        // keys → UUID; anything that already looks like a UUID is preserved
        // verbatim even when unresolved.
        let compositeToUUID = Dictionary(
            config.modelEntries.map { ($0.compositeKey, $0.id) },
            uniquingKeysWith: { first, _ in first }
        )
        let validEntryIds = Set(config.modelEntries.map(\.id))
        func looksLikeUUID(_ s: String) -> Bool { UUID(uuidString: s) != nil }
        for i in config.modelGroups.indices {
            let before = config.modelGroups[i].memberEntryIds
            var unresolvedPreserved = 0
            config.modelGroups[i].memberEntryIds = before.compactMap { entryId in
                // 1. Already valid UUID resolvable in the current store → keep.
                if validEntryIds.contains(entryId) { return entryId }
                // 2. Legacy composite key → map to UUID.
                if let mapped = compositeToUUID[entryId] { return mapped }
                // 3. Looks like a UUID but isn't in the store yet → PRESERVE.
                //    Do not treat a transient sync gap as a permanent stale id.
                if looksLikeUUID(entryId) {
                    unresolvedPreserved += 1
                    return entryId
                }
                // 3.5. Built-in System engine member (sentinel-prefixed) → PRESERVE.
                //    These never live in the store (synthetic, local-only) and are
                //    resolved by id-prefix at route time, so they'd otherwise be
                //    wrongly dropped as "unrecognisable" on a V2 JSON load.
                if entryId == SystemVoiceProvider.builtinProviderId
                    || entryId.hasPrefix(SystemVoiceProvider.builtinProviderId + "/") {
                    return entryId
                }
                // 4. Neither a known composite key nor a UUID → genuinely
                //    unrecognisable; drop (this is the only safe drop).
                logger.warning("[GroupLoad] group \(config.modelGroups[i].id.prefix(8)) dropping unrecognisable member token '\(entryId.prefix(12))' (not a UUID, not a known composite key)")
                return nil
            }
            if unresolvedPreserved > 0 {
                logger.info("[GroupLoad] group \(config.modelGroups[i].id.prefix(8)) (\(config.modelGroups[i].name)) preserved \(unresolvedPreserved) unresolved UUID member(s) across load — entries may still be syncing; members=\(before.count)→\(config.modelGroups[i].memberEntryIds.count)")
            }
        }
        // Remove groups that became empty after cleanup and fix up default
        // pointers. With step 3 above preserving unresolved UUIDs, a group
        // only becomes empty here if it genuinely had zero members or only
        // unrecognisable (non-UUID, non-composite) tokens — never from a
        // transient sync gap.
        let emptyGroupIds = Set(config.modelGroups.filter { $0.memberEntryIds.isEmpty }.map(\.id))
        if !emptyGroupIds.isEmpty {
            logger.warning("[GroupLoad] removing \(emptyGroupIds.count) group(s) that are empty after member normalisation: \(emptyGroupIds.map { $0.prefix(8) }.joined(separator: ","))")
            config.modelGroups.removeAll { emptyGroupIds.contains($0.id) }
            if let def = config.defaultPrimaryGroupId, emptyGroupIds.contains(def) {
                config.defaultPrimaryGroupId = config.modelGroups.first?.id
            }
            if let def = config.defaultSubGroupId, emptyGroupIds.contains(def) {
                config.defaultSubGroupId = nil
            }
        }
        // Restore default group pointer if lost (e.g. missing key in JSON) but groups exist.
        if config.defaultPrimaryGroupId == nil, let firstGroup = config.modelGroups.first {
            config.defaultPrimaryGroupId = firstGroup.id
        }
        return config
    }

    private func save() {
        // [T-ios-reboot-config-loss] HARD STOP while the on-disk config could
        // not be read (pre-first-unlock launch after a device reboot, or a
        // corrupt file pending DB restore). Persisting now would overwrite
        // the real provider-config.json with the empty in-memory seed,
        // bulk-replace the V3 SQLite store from it, AND markDirty-push the
        // wipe to iCloud — propagating the loss to every synced device.
        guard loadDegradation == .none else {
            logger.error("[RebootGuard] save() suppressed — config load was degraded (\(String(describing: self.loadDegradation))); awaiting post-unlock recovery")
            return
        }
        // Any config mutation funnels through here — bump the L1 cache epoch so
        // resolveCurrentEntry re-resolves. [T-new-session-hang-credential-cache]
        configRevision &+= 1

        // 1. Downgrade-safety mirror: keep provider-config.json fully
        //    current so a user reverting to a v2 build sees a complete
        //    snapshot. v2 builds ignore unknown SQLite files; the JSON
        //    remains the cross-version source.
        do {
            let data = try JSONEncoder().encode(config)
            try data.write(to: fileURL, options: .atomic)
        } catch {
            logger.error("Failed to save provider config: \(error)")
        }

        // 2. v3 SQLite mirror — bulk-replace the whole DB from the
        //    current ProviderConfig. At single-instance-per-row sizes
        //    (< 1MB total) full-replace per mutate is < 1ms inside a
        //    single transaction; not a hot path.
        let snapshot = config
        let prior = lastSavedSnapshot
        lastSavedSnapshot = snapshot
        if let db {
            Task.detached {
                await db.bulkReplace(from: snapshot)
                await Self.emitV3MarkDirty(prior: prior, current: snapshot)
            }
        }

        // 3. v2 compatibility: keep marking the legacy whole-file dirty
        //    so old peer devices that haven't upgraded to v3 still
        //    receive a current snapshot via the legacy
        //    ProviderConfigV2 record. New peer devices ignore inbound
        //    V2 records once their v3 flag is on (S7).
        Task { await ChatStore.shared.markDirty(recordType: "ProviderConfig", recordId: "provider-config") }
    }

    /// Diff `prior` vs `current` and emit per-record V3 markDirty calls
    /// for what changed. Insertions and updates both go as op="upsert";
    /// removals go as op="delete" so CloudKit propagates a real
    /// deletion tombstone (the v3 fix for "deleted provider resurrects").
    private static func emitV3MarkDirty(
        prior: ProviderConfig?,
        current: ProviderConfig
    ) async {
        // Without a prior snapshot, treat everything as an upsert. This
        // happens on first save() after a fresh launch when the
        // lastSavedSnapshot is the initial JSON-loaded state — we
        // still want all of it in the dirty queue so the v3 sync
        // engine's first batch carries the full picture to cloud.
        guard let prior else {
            for inst in current.instances {
                await ChatStore.shared.markDirty(recordType: "ProviderInstanceV3", recordId: inst.id, operation: "upsert")
            }
            for entry in current.modelEntries {
                // Plan-X: V3 entry record is keyed by uuid (= DB primary key).
                await ChatStore.shared.markDirty(recordType: "ProviderModelEntryV3", recordId: entry.uuid, operation: "upsert")
            }
            for group in current.modelGroups {
                await ChatStore.shared.markDirty(recordType: "ProviderModelGroupV3", recordId: group.id, operation: "upsert")
            }
            return
        }

        // Instances
        let priorInst = Self.dictByIdLastWins(prior.instances.map { ($0.id, $0) })
        let curInst = Self.dictByIdLastWins(current.instances.map { ($0.id, $0) })
        for (id, inst) in curInst {
            if priorInst[id] != inst {
                await ChatStore.shared.markDirty(recordType: "ProviderInstanceV3", recordId: id, operation: "upsert")
            }
        }
        // [T-ios-provider-reorder] A pure reorder changes no instance STRUCT
        // (order is positional in config.instances), so the per-record diff
        // above emits nothing — the new sort_order values written by
        // bulkReplace never uploaded and peers pulled devices back to the old
        // order. Detect an order change explicitly and mark every instance
        // dirty so records carry the fresh sortOrder (+ updated_at bumped by
        // bulkReplace, so LWW protects the new order against stale echoes).
        if prior.instances.map(\.id) != current.instances.map(\.id) {
            for inst in current.instances {
                await ChatStore.shared.markDirty(recordType: "ProviderInstanceV3", recordId: inst.id, operation: "upsert")
            }
        }
        // [T-icloud-provider-sync-consistency] Do NOT diff-infer instance
        // deletions — same reasoning as entries/groups below. A "prior had it,
        // current doesn't" gap is also produced when dumpProviderConfig drops
        // an instance it couldn't parse (e.g. a providerType from a newer build)
        // or when the in-memory config is transiently incomplete; inferring a
        // delete from that wipes the instance on every device. removeInstance
        // emits its own explicit ProviderInstanceV3 delete record.
        for id in priorInst.keys where curInst[id] == nil {
            logger.info("[v3] emitV3MarkDirty: instance \(id.prefix(8)) absent in current snapshot — NOT auto-deleting (explicit removal emits its own tombstone)")
        }

        // Model entries — Plan-X: key the diff + V3 record by uuid (DB primary
        // key), not the composite key, so markDirty targets the right record.
        let priorEntries = Self.dictByIdLastWins(prior.modelEntries.map { ($0.uuid, $0) })
        let curEntries = Self.dictByIdLastWins(current.modelEntries.map { ($0.uuid, $0) })
        for (uuid, entry) in curEntries {
            if priorEntries[uuid] != entry {
                await ChatStore.shared.markDirty(recordType: "ProviderModelEntryV3", recordId: uuid, operation: "upsert")
            }
        }
        // [T-icloud-provider-sync-consistency] Do NOT diff-infer entry/group
        // deletions here. A "prior had it, current doesn't" gap is NOT proof of
        // a user deletion — it also happens when the in-memory config is
        // transiently incomplete (a peer's entry record hasn't merged in yet, a
        // refresh is mid-flight, a reload raced). Diff-inferred deletes were the
        // amplifier that propagated member/entry loss to every device. Real
        // deletions are emitted explicitly by removeEntry/removeGroup/
        // removeInstance via markDirtyDelete(...) at the moment the user acts.
        for id in priorEntries.keys where curEntries[id] == nil {
            logger.info("[v3] emitV3MarkDirty: entry \(id.prefix(8)) absent in current snapshot — NOT auto-deleting (explicit removal emits its own tombstone)")
        }

        // Groups
        let priorGroups = Self.dictByIdLastWins(prior.modelGroups.map { ($0.id, $0) })
        let curGroups = Self.dictByIdLastWins(current.modelGroups.map { ($0.id, $0) })
        for (id, group) in curGroups {
            if priorGroups[id] != group {
                await ChatStore.shared.markDirty(recordType: "ProviderModelGroupV3", recordId: id, operation: "upsert")
            }
        }
        for id in priorGroups.keys where curGroups[id] == nil {
            logger.info("[v3] emitV3MarkDirty: group \(id.prefix(8)) absent in current snapshot — NOT auto-deleting (explicit removal emits its own tombstone)")
        }
    }

    /// Build `[String: T]` from a sequence of `(id, value)` pairs where
    /// later occurrences win on duplicates. Safe replacement for
    /// `Dictionary(uniqueKeysWithValues:)` — that initializer traps on
    /// duplicate keys (Swift stdlib precondition), which has crashed
    /// the app when sync-merge paths or external Share Extension flows
    /// produce arrays containing the same provider/entry/group id more
    /// than once.
    private static func dictByIdLastWins<T>(_ pairs: [(String, T)]) -> [String: T] {
        var out: [String: T] = [:]
        out.reserveCapacity(pairs.count)
        for (k, v) in pairs { out[k] = v }
        return out
    }

    /// Reload config from disk (e.g. after iCloud sync overwrites the file).
    ///
    /// [T-icloud-modelgroup-member-loss] When V3 is the authoritative store,
    /// reload from the SQLite DB (dumpProviderConfig — preserves group members
    /// verbatim) instead of the V2 JSON. The legacy whole-file V2 sync path
    /// (CloudSyncEngine) calls this after merging; routing it through the
    /// member-truncating `load(from:)` is exactly what propagated group-member
    /// deletions. The JSON branch remains for pre-migration / kill-switched
    /// devices.
    func reloadFromDisk() async {
        // [T-icloud-fresh-restore-provider-groups] Mirror the init gate: the V3
        // DB is authoritative when V3 is on AND (migration ran OR the DB is
        // non-empty). On a fresh iCloud-restore device the migrationCompleted
        // flag is never set (no local JSON to migrate), so without the
        // dbNonEmpty clause a reload here would fall back to the truncating
        // V2 JSON path and drop inbound-synced group members.
        let migratedFlag = UserDefaults.standard.bool(forKey: "cloudSync.providerV3.migrationCompleted")
        var dbAuthoritative = false
        if let db, ProviderV3Bootstrap.isEnabled {
            if migratedFlag {
                dbAuthoritative = true
            } else {
                dbAuthoritative = !(await db.isEmpty())
            }
        }
        if let db, dbAuthoritative {
            let priorMembers = config.modelGroups.reduce(0) { $0 + $1.memberEntryIds.count }
            let fresh = await db.dumpProviderConfig()
            let freshMembers = fresh.modelGroups.reduce(0) { $0 + $1.memberEntryIds.count }
            config = fresh
            lastSavedSnapshot = fresh
            logger.info("[GroupLoad] reloadFromDisk: V3 DB dump — groups=\(fresh.modelGroups.count) groupMembers(\(priorMembers)→\(freshMembers))")
            objectWillChange.send()
            return
        }
        logger.info("[GroupLoad] reloadFromDisk: V2 JSON path (no DB / v3 disabled / not migrated)")
        config = Self.load(from: fileURL)
        objectWillChange.send()
    }

    // MARK: - Tombstones

    /// Append (or refresh `deletedAt` on) tombstones for the given ids.
    /// `mergeProviderConfig` reads these to suppress resurrection from a
    /// peer's older snapshot.
    static func recordTombstone(in list: inout [ProviderConfigTombstone], ids: [String]) {
        guard !ids.isEmpty else { return }
        let now = Date()
        var byId = Self.dictByIdLastWins(list.map { ($0.id, $0) })
        for id in ids {
            byId[id] = ProviderConfigTombstone(id: id, deletedAt: now)
        }
        list = Array(byId.values)
    }

    // MARK: - Provider Instances

    var instances: [ProviderInstance] { config.instances }

    // nanoMuse: no model list is asked for any more, neither from the provider nor from a catalogue
    func addInstance(_ instance: ProviderInstance) {
        config.instances.append(instance)
        save()
        NanoMuseProviderSync.shared.changed(instance.id) // nanoMuse: sync own-key API providers across devices
    }

    // nanoMuse: import synced IDs together, including on accounts without voice list access.
    func applySyncedVoices(for target: ProviderInstance, apiKey: String, ids: [String], customModels: Bool) {
        guard let current = instance(for: target.id), NanoMuseElevenLabsVoices.isAccount(current),
              current.effectiveCustomBaseURL == target.effectiveCustomBaseURL,
              (ProviderKeychainHelper.loadAPIKey(instanceId: target.id) ?? "") == apiKey else { return }
        let restored = NanoMuseElevenLabsVoices.reconcile(
            config.modelEntries, instanceId: target.id, syncedIDs: ids, customModels: customModels
        )
        guard restored != config.modelEntries else { return }
        config.modelEntries = restored
        save()
    }

    // nanoMuse: key rotation drops the account list, never a user's explicit voice IDs.
    fileprivate func forgetElevenLabsCatalogue(for instanceId: String) {
        guard let instance = instance(for: instanceId) else { return }
        var updated = config
        guard NanoMuseElevenLabsVoices.forgetCatalogue(&updated, for: instance) else { return }
        config = updated
        save()
    }

    func updateInstance(_ instance: ProviderInstance) {
        guard let idx = config.instances.firstIndex(where: { $0.id == instance.id }) else { return }
        // If the user changed the base URL or v1 suffix, the previously probed image
        // endpoint may no longer be valid (different upstream). Drop the cached
        // resolution so the next image-gen request re-probes.
        var updated = instance
        let old = config.instances[idx]
        if old.customBaseURL != updated.customBaseURL || old.appendV1Suffix != updated.appendV1Suffix {
            updated.imageEndpointResolved = nil
        }
        // nanoMuse: an account's fetched voices are specific to its region.
        if NanoMuseElevenLabsVoices.isAccount(old),
           NanoMuseElevenLabsVoices.endpoint(old.effectiveCustomBaseURL) != NanoMuseElevenLabsVoices.endpoint(updated.effectiveCustomBaseURL) {
            NanoMuseElevenLabsVoices.forgetCatalogue(&config, for: old)
        }
        config.instances[idx] = updated
        save()
        NanoMuseProviderSync.shared.changed(updated.id) // nanoMuse: sync own-key API providers across devices
    }

    static let geminiClient = "__nanomuse_gemini_oauth_client__" // nanoMuse: where that client is in the keychain

    func removeInstance(_ instanceId: String) {
        let removedInstance = config.instances.first { $0.id == instanceId } // nanoMuse: capture before removal for sync tombstone
        // Collect entry UUIDs to remove from groups before deleting entries
        let removedEntryIds = Set(config.modelEntries.filter { $0.providerInstanceId == instanceId }.map(\.id))
        // Capture groups that go empty as a side effect of this removal so we
        // can tombstone them too — otherwise the other device's snapshot of
        // those groups would resurrect them post-merge with no members.
        let removedGroupIds = Set(config.modelGroups.filter { g in
            // group will be empty after removing the entries we're about to drop
            !g.memberEntryIds.isEmpty &&
            g.memberEntryIds.allSatisfy { removedEntryIds.contains($0) }
        }.map(\.id))
        config.instances.removeAll { $0.id == instanceId }
        // Remove associated model entries
        config.modelEntries.removeAll { $0.providerInstanceId == instanceId }
        // Remove from groups — stamp member-removal tombstones so the removal
        // survives the inbound union-merge on peers.
        let nowTs = Date()
        for i in config.modelGroups.indices {
            let hit = config.modelGroups[i].memberEntryIds.filter { removedEntryIds.contains($0) }
            guard !hit.isEmpty else { continue }
            config.modelGroups[i].memberEntryIds.removeAll { removedEntryIds.contains($0) }
            for e in hit {
                config.modelGroups[i].removedMembers[e] = nowTs
                config.modelGroups[i].addedMembers[e] = nil
            }
        }
        // [T-icloud-provider-sync-consistency] Remove ONLY the groups that
        // became empty as a direct result of THIS instance removal (computed
        // above as removedGroupIds). The old code removed EVERY empty group —
        // which also deleted a user's intentionally-empty group (newly created,
        // or temporarily cleared) and propagated that deletion via tombstone.
        config.modelGroups.removeAll { removedGroupIds.contains($0.id) }
        // Remove from agent loop list
        config.agentLoopModelEntryIds.removeAll { removedEntryIds.contains($0) }
        // Stamp tombstones so iCloud sync can propagate the delete instead
        // of resurrecting these ids from the peer's snapshot.
        Self.recordTombstone(in: &config.deletedInstances, ids: [instanceId])
        Self.recordTombstone(in: &config.deletedModelEntries, ids: Array(removedEntryIds))
        if !removedGroupIds.isEmpty {
            Self.recordTombstone(in: &config.deletedModelGroups, ids: Array(removedGroupIds))
        }
        // Clean up credentials from Keychain
        ProviderKeychainHelper.deleteAPIKey(instanceId: instanceId)
        ProviderKeychainHelper.deleteOAuthToken(instanceId: instanceId)
        ProviderKeychainHelper.deleteOAuthString(instanceId: instanceId, account: "oauth-email")
        ProviderKeychainHelper.deleteOAuthString(instanceId: instanceId, account: "oauth-gcp-project")
        ProviderKeychainHelper.deleteOAuthString(instanceId: instanceId, account: "manual-oauth-token")
        // nanoMuse: a Google client of one's own was kept once for all Gemini sign-ins; it goes with the last of them
        if removedInstance?.providerType == .gemini, !config.instances.contains(where: { $0.providerType == .gemini }) {
            for account in ["gemini-oauth-client-id", "gemini-oauth-client-secret"] {
                ProviderKeychainHelper.deleteOAuthString(instanceId: Self.geminiClient, account: account)
            }
        }
        save()
        NanoMuseProviderSync.shared.removed(instanceId, snapshot: removedInstance) // nanoMuse: tombstone synced API provider
        // [T-icloud-provider-sync-consistency] Explicit V3 delete tombstones —
        // emitV3MarkDirty no longer diff-infers deletions, so the instance, its
        // cascaded entries, and any groups emptied by the removal must each
        // emit their own delete record here.
        let entryIds = removedEntryIds
        let groupIds = removedGroupIds
        Task {
            await ChatStore.shared.markDirty(recordType: "ProviderInstanceV3", recordId: instanceId, operation: "delete")
            for eid in entryIds {
                await ChatStore.shared.markDirty(recordType: "ProviderModelEntryV3", recordId: eid, operation: "delete")
            }
            for gid in groupIds {
                await ChatStore.shared.markDirty(recordType: "ProviderModelGroupV3", recordId: gid, operation: "delete")
            }
        }
    }

    func instance(for id: String) -> ProviderInstance? {
        // The built-in System engine is a synthetic, local-only instance (never in
        // config.instances → never synced). Return it for the sentinel id and for
        // any System composite id ("<sentinel>/<voice|asr>") so the factory /
        // resolver / picker can treat it like a real provider instance.
        if id == SystemVoiceProvider.builtinProviderId
            || id.hasPrefix(SystemVoiceProvider.builtinProviderId + "/") {
            return SystemVoiceProvider.providerInstance
        }
        return config.instances.first { $0.id == id }
    }

    // MARK: - Model Entries

    // MARK: - Entry access (stable sort)

    /// All entries for one instance (hidden included), by id.
    func entries(for instanceId: String) -> [ModelEntry] {
        config.modelEntries
            .filter { $0.providerInstanceId == instanceId }
            .sorted { $0.baseModel.id < $1.baseModel.id } // nanoMuse: no catalogue ranks them any more
    }

    func entry(for entryId: String) -> ModelEntry? {
        // Built-in System engine members are virtual (synthetic, never stored). They
        // must resolve here so a group with System members (e.g. a [Doubao, System]
        // fallback list) doesn't silently drop System at the entry-lookup guard.
        // Mirrors instance(for:)'s System branch.
        if entryId == SystemVoiceProvider.builtinProviderId
            || entryId.hasPrefix(SystemVoiceProvider.builtinProviderId + "/") {
            return SystemVoiceCatalog.entry(forCompositeId: entryId)
        }
        // [T-provider-entry-composite-key] `id` is now the compositeKey
        // ("{instanceId}/{modelId}"). Resolve by composite key first; then fall
        // back to the legacy random uuid and the old ":" composite key so a
        // reference written by an older build (or synced from a not-yet-migrated
        // peer) still resolves. The legacyUuid normalization map rewrites these
        // to composite keys over time, but this lookup keeps them working in the
        // meantime — never returns nil just because a reference is still in an
        // old form.
        if let hit = config.modelEntries.first(where: { $0.id == entryId }) { return hit }
        if let hit = config.modelEntries.first(where: { $0.uuid == entryId }) { return hit }
        if let mapped = legacyUuidToCompositeKey[entryId],
           let hit = config.modelEntries.first(where: { $0.id == mapped }) { return hit }
        if let hit = config.modelEntries.first(where: { $0.legacyColonCompositeKey == entryId }) { return hit }
        return nil
    }

    /// Add a model entry, deduplicating by providerInstanceId + baseModel.id across all entries.
    /// Returns `false` if a duplicate already exists.
    @discardableResult
    func addEntry(_ entry: ModelEntry) -> Bool {
        guard !config.modelEntries.contains(where: {
            $0.providerInstanceId == entry.providerInstanceId && $0.baseModel.id == entry.baseModel.id
        }) else { return false }
        // nanoMuse: neither an ElevenLabs ID nor its local nickname is a chat model name.
        let isVoice = NanoMuseElevenLabsVoices.isAccount(instance(for: entry.providerInstanceId))
        let inferredModel = isVoice ? NanoMuseElevenLabsVoices.voice(id: entry.baseModel.id, name: entry.baseModel.displayName)
                                    : entry.baseModel
        // Stamp userModifiedAt — addEntry is only called when the user explicitly
        // creates a custom entry (UI "Add Model" flow), so the entry carries user intent.
        // [T-provider-entry-composite-key] uuid param wants the random uuid,
        // not entry.id (which is now the composite key).
        let e = ModelEntry(uuid: entry.uuid, providerInstanceId: entry.providerInstanceId,
                           model: inferredModel, overrides: entry.overrides,
                           isCustom: entry.isCustom, isHidden: entry.isHidden,
                           userModifiedAt: Date())
        config.modelEntries.append(e)
        save()
        if entry.isCustom {
            NanoMuseProviderSync.shared.changed(entry.providerInstanceId) // nanoMuse: sync custom model list updates
        }
        return true
    }

    // MARK: - Model Groups

    var modelGroups: [ModelGroup] { config.modelGroups }

    func group(for id: String) -> ModelGroup? {
        config.modelGroups.first { $0.id == id }
    }

    // MARK: - Voice group selectors (ASR / TTS)
    //
    // Parallel to Default Primary/Sub: each points at a ModelGroup whose
    // audio-capable members serve voice. Local-only (per-device), not synced.

    var voiceInputGroupId: String? {
        get { config.voiceInputGroupId }
        set { config.voiceInputGroupId = newValue; save() }
    }

    var voiceOutputGroupId: String? {
        get { config.voiceOutputGroupId }
        set { config.voiceOutputGroupId = newValue; save() }
    }

    /// Ensure a default Voice INPUT group exists and is bound when the user hasn't
    /// configured one. Called on first entry into voice-input mode. Creates a
    /// "Voice Input" fallback group with the two built-in System ASR models —
    /// Online (cloud, accurate) first, then Offline (on-device, private) — and
    /// binds it. No-op if a group is already set. Members are the System sentinel
    /// composite ids, which resolve via SystemVoiceCatalog (never stored/synced).
    @discardableResult
    func ensureDefaultVoiceInputGroup() -> String? {
        if let gid = config.voiceInputGroupId, group(for: gid) != nil { return gid }
        let sentinel = SystemVoiceProvider.builtinProviderId
        let group = ModelGroup(
            name: AppLocalized("Voice Input", comment: "Default voice input group name"),
            memberEntryIds: ["\(sentinel)/system-asr-online", "\(sentinel)/system-asr-offline"])
        config.modelGroups.append(group)
        config.voiceInputGroupId = group.id
        save()
        logger.info("[Voice] auto-created default Voice Input group \(group.id.prefix(8)) [System ASR online+offline]")
        return group.id
    }

    /// Ensure a default Voice OUTPUT group exists and is bound when the user hasn't
    /// configured one. Creates a "Voice Output" group with "System Voice (Auto)" —
    /// which picks the best installed voice for each reply's language automatically
    /// (a Chinese sentence reads in a Chinese voice, English in an English one). The
    /// user can add/replace with specific voices later. No-op if already set.
    @discardableResult
    func ensureDefaultVoiceOutputGroup() -> String? {
        if let gid = config.voiceOutputGroupId, group(for: gid) != nil { return gid }
        let sentinel = SystemVoiceProvider.builtinProviderId
        let group = ModelGroup(
            name: AppLocalized("Voice Output", comment: "Default voice output group name"),
            memberEntryIds: ["\(sentinel)/system-tts"])
        config.modelGroups.append(group)
        config.voiceOutputGroupId = group.id
        save()
        logger.info("[Voice] auto-created default Voice Output group \(group.id.prefix(8)) [System Voice (Auto)]")
        return group.id
    }

    // MARK: - Defaults

    var defaultPrimaryGroupId: String? {
        get { config.defaultPrimaryGroupId }
        set {
            config.defaultPrimaryGroupId = newValue
            save()
        }
    }

    // MARK: - Session Bindings

    func setBinding(_ binding: SessionModelBinding, for sessionId: String) {
        config.sessionBindings[sessionId] = binding
        save()
    }

    // MARK: - Session Inference Config

    func inferenceConfig(for sessionId: String) -> SessionInferenceConfig? {
        config.sessionInferenceConfigs[sessionId]
    }

    // MARK: - Bulk Update (for migration)

    func applyConfig(_ newConfig: ProviderConfig) {
        config = newConfig
        save()
    }

    /// Apply a merged config from iCloud sync without triggering a markDirty upload.
    /// Used by `CloudSyncEngine.mergeProviderConfig` — it replaces the in-memory config,
    /// writes it to disk, and publishes the change, but does NOT schedule a re-upload.
    /// The caller decides separately whether the merge produced data that needs to be
    /// pushed back to iCloud (via the existing "localHasUnique" re-upload path).
    // [T-provider-sync-apply-interaction-defer] Deferral plumbing for
    // applyMergedConfigFromSync — see the gate comment inside it.
    private var pendingSyncApply: ProviderConfig?
    private var syncApplyRetryTimer: Timer?
    var syncApplyForegroundObserver: NSObjectProtocol?
    private var lastDidBecomeActiveAt: Date = .distantPast
    private static let postForegroundSettleSeconds: TimeInterval = 1.5

    private func shouldDeferSyncApply() -> Bool {
        // Backgrounded: apply immediately as before. Rendering is suspended
        // (no async-render race), and a long-running background agent must
        // keep reading fresh provider config for routing.
        guard UIApplication.shared.applicationState == .active else { return false }
        if Date().timeIntervalSince(lastDidBecomeActiveAt) < Self.postForegroundSettleSeconds {
            return true
        }
        // Any UIKit scroll drag/deceleration puts the main runloop into
        // tracking mode — a global signal that covers every scrollable
        // surface, including the provider instance and model picker lists.
        if RunLoop.main.currentMode == .tracking { return true }
        return false
    }

    private func armSyncApplyRetry() {
        guard syncApplyRetryTimer == nil else { return }
        logger.info("[v3sync] applyMergedConfigFromSync DEFERRED (settleWindow=\(Date().timeIntervalSince(self.lastDidBecomeActiveAt) < Self.postForegroundSettleSeconds) tracking=\(RunLoop.main.currentMode == .tracking)) — will retry on quiet")
        // .default runloop mode only: while a scroll keeps the runloop in
        // tracking mode the timer stays parked, and it fires on the first
        // idle frame after the interaction ends — exactly the quiet moment
        // the deferral is waiting for.
        let timer = Timer(timeInterval: 0.3, repeats: false) { [weak self] _ in
            Task { @MainActor in
                guard let self else { return }
                self.syncApplyRetryTimer = nil
                guard let pending = self.pendingSyncApply else { return }
                self.pendingSyncApply = nil
                self.applyMergedConfigFromSync(pending)
            }
        }
        syncApplyRetryTimer = timer
        RunLoop.main.add(timer, forMode: .default)
    }

    func applyMergedConfigFromSync(_ newConfig: ProviderConfig) {
        // [T-icloud-provider-sync-consistency] Collapse cross-device duplicate
        // entries. Each device assigns a RANDOM uuid to a freshly-refreshed
        // model, so two devices refreshing the same instance produce two
        // ProviderModelEntryV3 records for the same (instanceId, modelId) —
        // surfacing as the same model appearing 2-3× in the picker. Fold them
        // to one deterministic representative (lexicographically smallest uuid,
        // non-custom preferred) AND rewrite every group member reference from
        // the pruned uuids to the representative, so a group that pointed at a
        // now-removed duplicate doesn't become a dangling reference. Because
        // the representative is chosen deterministically, every device
        // converges to the SAME survivor and the SAME group references.
        // nanoMuse: iCloud can also restore pre-upgrade voice IDs with chat capabilities.
        let (merged, prunedEntryIds) = Self.dedupeEntriesByModel(newConfig)
        var deduped = merged
        for instance in deduped.instances where NanoMuseElevenLabsVoices.isAccount(instance) {
            deduped.modelEntries = NanoMuseElevenLabsVoices.reconcile(deduped.modelEntries, instanceId: instance.id)
        }

        // [T-ios-config-noop-publish-storm] No-op compensation short-circuit.
        // The periodic fetchRecent poll is purely a safety net — the common
        // case is "nothing changed since the last push", so `deduped` comes
        // back byte-identical to the in-memory `config`. Assigning it anyway
        // fired `@Published config`'s objectWillChange unconditionally, which
        // invalidated EVERY SwiftUI view observing ProviderConfigStore.shared —
        // including ContentView (whose body re-eval re-creates AIChatView, each
        // re-init wastefully constructing a throwaway CachedViewModel) and
        // AIChatView itself. During a scroll glide that landed on the main
        // thread as a deceleration-phase frame drop (see the MLTRACE decel
        // trace: AIChatView.init + updateUIViewController + applySubViewport-
        // Compensation firing mid-decel right before a ~100ms dropped frame).
        // When the merged result is identical AND there's nothing to prune /
        // refresh, skip the publish + disk + DB write entirely — the poll was
        // genuinely a no-op. Any real change (diff, prune, empty-picker
        // instance) still falls through to the full apply below.
        if deduped == config, prunedEntryIds.isEmpty {
            return
        }

        // [T-provider-sync-apply-interaction-defer] Hold the whole-store
        // publish out of the two windows where it has raced the async
        // renderer into an AttributeGraph SIGSEGV (field pair 2026-08-01,
        // 1.12(2) iOS 27: both crashes = foreground return + large inbound
        // provider merge, one mid-scroll — ViewGraph.updateOutputsAsync /
        // AGGraphWithMainThreadHandler, the FB13213926 async-render family):
        //   1. the first seconds after didBecomeActive, while SwiftUI is
        //      rebuilding the hosting graph for the returning scene — and
        //      exactly when the foreground sync fetch delivers its burst;
        //   2. any live scroll (RunLoop.main in UITracking mode — global,
        //      covers the provider/model pickers, not just the chat list).
        // Assigning `config` invalidates EVERY observer of the shared store
        // at once; deferring it a few hundred ms to the next quiet moment is
        // invisible to the user and keeps the giant graph update out of the
        // fragile frames. Latest snapshot wins while deferred; DB/disk
        // mirrors move with the apply, so state stays consistent.
        if shouldDeferSyncApply() {
            pendingSyncApply = newConfig
            armSyncApplyRetry()
            return
        }

        config = deduped
        // [T-icloud-fresh-restore-provider-groups] Summary of what this device
        // holds after an inbound merge — the single most useful triage line for
        // "fresh restore is missing providers/groups": shows instance / entry /
        // group counts plus total group members actually present.
        let groupMembers = deduped.modelGroups.reduce(0) { $0 + $1.memberEntryIds.count }
        logger.info("[v3sync] applyMergedConfigFromSync: instances=\(deduped.instances.count) entries=\(deduped.modelEntries.count) groups=\(deduped.modelGroups.count) groupMembers=\(groupMembers) prunedDup=\(prunedEntryIds.count)")
        // [T-icloud-provider-sync-apply-offmain] Persist to disk WITHOUT going
        // through `save()` (which would markDirty) — and do the encode + atomic
        // write OFF the main thread. Encoding the full provider config (hundreds
        // of model entries) + a synchronous file write was a measurable chunk of
        // the per-apply main-thread cost behind the scroll stalls. The in-memory
        // `config` (@Published) is already assigned above, so the disk mirror is
        // a fire-and-forget snapshot write with no ordering dependency; a later
        // apply simply overwrites it atomically. The SQLite mirror below is
        // likewise already off-main.
        let snapshotForDisk = config
        let diskURL = fileURL
        Task.detached(priority: .utility) {
            do {
                let data = try JSONEncoder().encode(snapshotForDisk)
                try data.write(to: diskURL, options: .atomic)
            } catch {
                AppLogger(category: "ProviderConfigStore").error("Failed to persist merged provider config: \(error)")
            }
        }
        // Mirror the merged config into SQLite too — but suppress v3
        // markDirty emission since this update originated INBOUND from
        // sync (re-emitting it would round-trip the same payload back
        // to cloud, exactly the v2 ping-pong we're trying to escape).
        // The lastSavedSnapshot is also updated so the next mutate's
        // diff is correctly anchored against the freshly-merged state.
        lastSavedSnapshot = config
        if let db {
            let snapshot = config
            let toDelete = prunedEntryIds
            Task.detached {
                // [T-icloud-agentloop-wipe] INBOUND path — turn on the
                // local-only preserve guard. agentLoopModelEntryIds is
                // per-device state that a peer's config knows nothing about, so
                // an inbound snapshot legitimately carries `[]` for it; without
                // this the replace below would erase the user's agent-loop
                // selection on every merge (OpenMinis#98 defect 2). The
                // user-initiated save() path deliberately does NOT set this —
                // there, an empty list really does mean "clear it".
                await db.bulkReplace(from: snapshot, preserveLocalOnlyStateIfEmpty: true)
                // Physically remove the pruned duplicate entry rows so they
                // don't reappear from the DB, and tombstone them so the
                // deletion propagates instead of resurrecting from a peer.
                for eid in toDelete { await db.deleteEntryRow(id: eid) }
            }
        }
        if !prunedEntryIds.isEmpty {
            logger.info("[ModelList] applyMergedConfigFromSync: collapsed \(prunedEntryIds.count) cross-device duplicate entry/entries; rewrote group refs to representatives")
            // Tombstone the pruned uuids so the fold propagates to peers.
            for eid in prunedEntryIds {
                Task { await ChatStore.shared.markDirty(recordType: "ProviderModelEntryV3", recordId: eid, operation: "delete") }
            }
        }

    }

    /// [T-icloud-provider-sync-consistency] Collapse duplicate model entries
    /// that share the same (providerInstanceId, baseModel.id) — the cross-device
    /// duplication caused by random per-device entry uuids — and rewrite all
    /// group member references onto the surviving representative.
    ///
    /// Determinism (so every device converges identically):
    ///   representative = among entries with the same composite key, prefer
    ///   isCustom==false; tie-break by lexicographically smallest uuid.
    ///
    /// Returns the deduped config and the list of pruned (non-representative)
    /// entry uuids so the caller can delete + tombstone them.
    static func dedupeEntriesByModel(_ input: ProviderConfig) -> (config: ProviderConfig, prunedEntryIds: [String]) {
        var config = input
        // Group entries by composite key.
        var byKey: [String: [ModelEntry]] = [:]
        for e in config.modelEntries {
            byKey[e.compositeKey, default: []].append(e)
        }
        guard byKey.values.contains(where: { $0.count > 1 }) else {
            return (config, [])  // no duplicates — fast path
        }
        // For each duplicated key pick a deterministic representative and map
        // every other uuid → representative uuid.
        var uuidRewrite: [String: String] = [:]  // prunedUuid → representativeUuid
        var pruned: [String] = []
        var survivors: [ModelEntry] = []
        for (_, entries) in byKey {
            if entries.count == 1 { survivors.append(entries[0]); continue }
            var rep = entries.sorted { a, b in
                if a.isCustom != b.isCustom { return !a.isCustom }  // non-custom first
                return a.uuid < b.uuid                              // then smallest uuid
            }.first!
            // [T-ios-hidden-models-restored] The representative choice is
            // deterministic by uuid, NOT by user intent — a duplicate that
            // carries the user's overlay (isHidden / overrides) could be the
            // one pruned, silently unhiding the model. Fold the overlay from
            // the duplicate with the newest userModifiedAt into the survivor.
            if let best = entries
                .compactMap({ e in e.userModifiedAt.map { (e, $0) } })
                .max(by: { $0.1 < $1.1 }),
               (rep.userModifiedAt ?? .distantPast) < best.1 {
                rep.isHidden = best.0.isHidden
                rep.overrides = best.0.overrides
                rep.userModifiedAt = best.1
            }
            survivors.append(rep)
            for e in entries where e.uuid != rep.uuid {
                uuidRewrite[e.uuid] = rep.uuid
                pruned.append(e.uuid)
            }
        }
        config.modelEntries = survivors
        if !uuidRewrite.isEmpty {
            // Rewrite group member references from pruned uuids → representative.
            for i in config.modelGroups.indices {
                var seen = Set<String>()
                config.modelGroups[i].memberEntryIds = config.modelGroups[i].memberEntryIds.compactMap { mid in
                    let mapped = uuidRewrite[mid] ?? mid
                    return seen.insert(mapped).inserted ? mapped : nil  // de-dup after rewrite
                }
                // Carry add/remove tombstones across the rewrite too.
                for (pruned, rep) in uuidRewrite {
                    if let t = config.modelGroups[i].addedMembers.removeValue(forKey: pruned) {
                        config.modelGroups[i].addedMembers[rep] = max(config.modelGroups[i].addedMembers[rep] ?? .distantPast, t)
                    }
                    if let t = config.modelGroups[i].removedMembers.removeValue(forKey: pruned) {
                        config.modelGroups[i].removedMembers[rep] = max(config.modelGroups[i].removedMembers[rep] ?? .distantPast, t)
                    }
                }
            }
            // Rewrite agent-loop entry references too.
            var seenAL = Set<String>()
            config.agentLoopModelEntryIds = config.agentLoopModelEntryIds.compactMap { id in
                let mapped = uuidRewrite[id] ?? id
                return seenAL.insert(mapped).inserted ? mapped : nil
            }
        }
        return (config, pruned)
    }

    // MARK: - [T-provider-entry-composite-key] legacyUuid normalization

    /// Rewrite every group / binding / agent-loop reference that matches a known
    /// legacyUuid to its composite key, using `legacyUuidToCompositeKey`.
    /// Idempotent. Returns true if anything changed (so caller can persist).
    /// References that don't match any known legacyUuid are LEFT AS-IS — never
    /// dropped — so an out-of-order arrival just normalizes later when the entry
    /// record (and thus its legacyUuid mapping) shows up.
    @discardableResult
    func normalizeReferences() -> Bool {
        guard !legacyUuidToCompositeKey.isEmpty else { return false }
        let map = legacyUuidToCompositeKey
        var changed = false

        func remap(_ ref: String) -> String { map[ref] ?? ref }

        // Groups: memberEntryIds + added/removed member keys.
        for i in config.modelGroups.indices {
            let before = config.modelGroups[i].memberEntryIds
            var seen = Set<String>()
            let after = before.compactMap { mid -> String? in
                let m = remap(mid)
                return seen.insert(m).inserted ? m : nil
            }
            if after != before { config.modelGroups[i].memberEntryIds = after; changed = true }

            for (oldKey, t) in config.modelGroups[i].addedMembers where map[oldKey] != nil {
                let nk = map[oldKey]!
                config.modelGroups[i].addedMembers.removeValue(forKey: oldKey)
                config.modelGroups[i].addedMembers[nk] = Swift.max(config.modelGroups[i].addedMembers[nk] ?? .distantPast, t)
                changed = true
            }
            for (oldKey, t) in config.modelGroups[i].removedMembers where map[oldKey] != nil {
                let nk = map[oldKey]!
                config.modelGroups[i].removedMembers.removeValue(forKey: oldKey)
                config.modelGroups[i].removedMembers[nk] = Swift.max(config.modelGroups[i].removedMembers[nk] ?? .distantPast, t)
                changed = true
            }
        }

        // Agent-loop entry ids.
        let alBefore = config.agentLoopModelEntryIds
        var seenAL = Set<String>()
        let alAfter = alBefore.compactMap { id -> String? in
            let m = remap(id); return seenAL.insert(m).inserted ? m : nil
        }
        if alAfter != alBefore { config.agentLoopModelEntryIds = alAfter; changed = true }

        // Session bindings: directEntry.compositeKey + group.resolvedEntryId.
        for (sid, var binding) in config.sessionBindings {
            var bChanged = false
            func fixSource(_ src: SessionModelSource) -> SessionModelSource {
                switch src {
                case .directEntry(let mid, let ck):
                    // Prefer composite key; if absent but mid is a known legacy
                    // uuid, fill composite key (keep mid for downgrade).
                    if ck == nil, let mapped = map[mid] {
                        bChanged = true
                        return .directEntry(modelEntryId: mid, compositeKey: mapped)
                    }
                    return src
                case .group(let gid, let rid):
                    let nr = remap(rid)
                    if nr != rid { bChanged = true; return .group(groupId: gid, resolvedEntryId: nr) }
                    return src
                }
            }
            binding.primarySource = fixSource(binding.primarySource)
            if let sub = binding.subModelSource { binding.subModelSource = fixSource(sub) }
            if bChanged { config.sessionBindings[sid] = binding; changed = true }
        }

        if changed {
            logger.info("[CompositeKeyMigrate] normalizeReferences: rewrote uuid→compositeKey references (lmap=\(map.count))")
        }
        return changed
    }

    /// Merge new legacyUuid→compositeKey entries into the map and persist.
    /// Triggers normalizeReferences when anything new was learned.
    func learnLegacyUuids(_ pairs: [String: String]) {
        var learnedNew = false
        var learnedKeys: [String] = []
        for (uuid, ck) in pairs where legacyUuidToCompositeKey[uuid] != ck {
            legacyUuidToCompositeKey[uuid] = ck
            learnedNew = true
            learnedKeys.append("\(uuid.prefix(8))→\(ck)")
        }
        guard learnedNew else {
            logger.info("[CompositeKeyMigrate] learnLegacyUuids: \(pairs.count) inbound pair(s), none new (lmap=\(self.legacyUuidToCompositeKey.count))")
            return
        }
        logger.info("[CompositeKeyMigrate] learnLegacyUuids: learned \(learnedKeys.count) new mapping(s) [\(learnedKeys.prefix(6).joined(separator: ","))] lmap=\(self.legacyUuidToCompositeKey.count)")
        persistLegacyUuidMap()
        if normalizeReferences() {
            save()
            logger.info("[CompositeKeyMigrate] learnLegacyUuids: normalizeReferences rewrote references after learning + saved")
        }
    }

    /// [T-provider-entry-id-canonicalize] Resolve a (possibly legacy random-uuid)
    /// entry id to its canonical composite key, if a mapping is known. Returns
    /// nil when the id is already composite (contains "/") or unknown — callers
    /// then fall back to the id as-is. Used by the inbound delete path so a
    /// raw-uuid `op=delete` from the cloud removes the locally composite-keyed
    /// row instead of silently no-op'ing.
    func canonicalEntryId(forLegacy id: String) -> String? {
        if id.contains("/") { return nil }
        return legacyUuidToCompositeKey[id]
    }

    private func persistLegacyUuidMap() {
        guard let db else { return }
        let snapshot = legacyUuidToCompositeKey
        let json = (try? JSONEncoder().encode(snapshot)).flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
        Task.detached { await db.setLegacyUuidMapKV(json) }
    }

    func loadLegacyUuidMap() async {
        guard let db else { return }
        if let s = await db.localKV("legacyUuidMap"),
           let data = s.data(using: .utf8),
           let map = try? JSONDecoder().decode([String: String].self, from: data) {
            self.legacyUuidToCompositeKey = map
        }
    }

}

// MARK: - Keychain Helper

enum ProviderKeychainHelper {
    private static let account = "api-key"

    /// UserDefaults key for the local "last saved at" timestamp of an API key.
    /// Used for iCloud sync LWW: when a newer device uploads a rotated key, receiving
    /// devices compare `remote.updatedAt` against this stamp to decide whether to
    /// overwrite the local Keychain entry.
    private static func apiKeySavedAtUDKey(instanceId: String) -> String {
        "providerKey.savedAt.\(instanceId)"
    }

    /// Timestamp of the last local save for this instance's API key, or
    /// `.distantPast` if never stamped (legacy entries written before this field existed).
    static func apiKeySavedAt(instanceId: String) -> Date {
        let ud = UserDefaults.standard
        if let ts = ud.object(forKey: apiKeySavedAtUDKey(instanceId: instanceId)) as? Date {
            return ts
        }
        return .distantPast
    }

    /// Stamp the "saved at" time for this instance's API key. Called automatically by
    /// `saveAPIKey`; exposed for the iCloud import path to record when a remote update
    /// won and was applied locally.
    static func stampAPIKeySavedAt(_ date: Date, instanceId: String) {
        UserDefaults.standard.set(date, forKey: apiKeySavedAtUDKey(instanceId: instanceId))
    }

    static func saveAPIKey(_ key: String, instanceId: String, caller: String = #function) {
        // nanoMuse: writing an unchanged key during sync must not discard its voice list.
        let keyChanged = loadAPIKey(instanceId: instanceId) != key
        let service = "\(AppIdentity.id).provider.\(instanceId)"
        // Delete both legacy (non-sync) and synchronizable entries
        let deleteQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(deleteQuery as CFDictionary)
        var syncDelete = deleteQuery
        syncDelete[kSecAttrSynchronizable as String] = true
        SecItemDelete(syncDelete as CFDictionary)
        // Save with iCloud Keychain sync enabled
        var addQuery = deleteQuery
        addQuery[kSecValueData as String] = Data(key.utf8)
        addQuery[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        addQuery[kSecAttrSynchronizable as String] = true
        let addStatus = SecItemAdd(addQuery as CFDictionary, nil)
        // Stamp the local save time for iCloud LWW conflict resolution.
        stampAPIKeySavedAt(Date(), instanceId: instanceId)
        AppLogger(category: "Keychain").info("write apiKey instanceId=\(instanceId.prefix(8)) keyLen=\(key.count) addStatus=\(addStatus) caller=\(caller)")
        // Refresh credential-derived UI (provider list "configured" dot, etc).
        notifyAuthChanged(instanceId: instanceId, discardAccountVoices: keyChanged || addStatus != errSecSuccess) // nanoMuse
        Task { @MainActor in NanoMuseProviderSync.shared.changed(instanceId) } // nanoMuse: sync API key changes across devices
    }

    static func loadAPIKey(instanceId: String, caller: String = #function) -> String? {
        let service = "\(AppIdentity.id).provider.\(instanceId)"
        // Try synchronizable first, then fallback to legacy
        let syncQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecAttrSynchronizable as String: true,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var result: AnyObject?
        let syncStatus = SecItemCopyMatching(syncQuery as CFDictionary, &result)
        if syncStatus == errSecSuccess, let data = result as? Data {
            let s = String(data: data, encoding: .utf8)
            AppLogger(category: "Keychain").info("read apiKey instanceId=\(instanceId.prefix(8)) src=sync hit=\(s != nil) keyLen=\(s?.count ?? 0) caller=\(caller)")
            return s
        }
        // Fallback to legacy non-sync entry
        let legacyQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        result = nil
        let legacyStatus = SecItemCopyMatching(legacyQuery as CFDictionary, &result)
        guard legacyStatus == errSecSuccess, let data = result as? Data else {
            AppLogger(category: "Keychain").info("read apiKey instanceId=\(instanceId.prefix(8)) hit=false syncStatus=\(syncStatus) legacyStatus=\(legacyStatus) caller=\(caller)")
            return nil
        }
        let s = String(data: data, encoding: .utf8)
        AppLogger(category: "Keychain").info("read apiKey instanceId=\(instanceId.prefix(8)) src=legacy hit=\(s != nil) keyLen=\(s?.count ?? 0) syncStatus=\(syncStatus) caller=\(caller)")
        return s
    }

    static func deleteAPIKey(instanceId: String, caller: String = #function) {
        let service = "\(AppIdentity.id).provider.\(instanceId)"
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        let s1 = SecItemDelete(query as CFDictionary)
        var syncQuery = query
        syncQuery[kSecAttrSynchronizable as String] = true
        let s2 = SecItemDelete(syncQuery as CFDictionary)
        // Clear the LWW stamp so any subsequent import (e.g. rebinding from another
        // device) isn't blocked by a stale "local is newer" comparison.
        UserDefaults.standard.removeObject(forKey: apiKeySavedAtUDKey(instanceId: instanceId))
        AppLogger(category: "Keychain").info("delete apiKey instanceId=\(instanceId.prefix(8)) legacyStatus=\(s1) syncStatus=\(s2) caller=\(caller)")
        notifyAuthChanged(instanceId: instanceId, discardAccountVoices: true) // nanoMuse: forget account-only voices too.
    }

    // MARK: - OAuth Token (per-instance)

    /// Called at the end of every credential write/delete. Bumps `authRevision`.
    // nanoMuse: keep manual voice IDs usable when a new key can synthesize but cannot list voices.
    private static func notifyAuthChanged(instanceId: String, discardAccountVoices: Bool = false) {
        Task { @MainActor in
            let store = ProviderConfigStore.shared
            if discardAccountVoices {
                store.forgetElevenLabsCatalogue(for: instanceId)
            }
            store.authRevision &+= 1
        }
    }

    /// [T-ios-backup-credential-restore] Raw-bytes accessors for the structured
    /// OAuth blob.
    ///
    /// The backup importer has the token as opaque JSON straight out of the
    /// package and must not have to switch on every provider type to re-type it
    /// (which would also silently drop any provider type added later). These
    /// read/write the exact same Keychain item as the typed
    /// `saveOAuthToken`/`loadOAuthToken` pair.
    static func saveRawOAuthToken(_ data: Data, instanceId: String) {
        let service = "\(AppIdentity.id).provider.\(instanceId)"
        let acct = "oauth-token"
        let deleteQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: acct,
        ]
        SecItemDelete(deleteQuery as CFDictionary)
        var syncDelete = deleteQuery
        syncDelete[kSecAttrSynchronizable as String] = true
        SecItemDelete(syncDelete as CFDictionary)
        var addQuery = deleteQuery
        addQuery[kSecValueData as String] = data
        addQuery[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        addQuery[kSecAttrSynchronizable as String] = true
        let status = SecItemAdd(addQuery as CFDictionary, nil)
        if status != errSecSuccess {
            AppLogger(category: "Keychain").warning("write rawOAuthToken instanceId=\(instanceId.prefix(8)) status=\(status)")
        }
    }

    static func loadRawOAuthToken(instanceId: String) -> Data? {
        let service = "\(AppIdentity.id).provider.\(instanceId)"
        var query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: "oauth-token",
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        query[kSecAttrSynchronizable as String] = kSecAttrSynchronizableAny
        var result: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess else { return nil }
        return result as? Data
    }

    static func loadOAuthToken<T: Codable>(instanceId: String, as type: T.Type, caller: String = #function) -> T? {
        let service = "\(AppIdentity.id).provider.\(instanceId)"
        let acct = "oauth-token"
        // Try synchronizable first
        let syncQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: acct,
            kSecAttrSynchronizable as String: true,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var result: AnyObject?
        let syncStatus = SecItemCopyMatching(syncQuery as CFDictionary, &result)
        if syncStatus == errSecSuccess, let data = result as? Data {
            let decoded = try? JSONDecoder().decode(type, from: data)
            AppLogger(category: "Keychain").info("read oauthToken instanceId=\(instanceId.prefix(8)) src=sync hit=true decoded=\(decoded != nil) caller=\(caller)")
            return decoded
        }
        // Fallback to legacy
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: acct,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        let legacyStatus = SecItemCopyMatching(query as CFDictionary, &result)
        guard legacyStatus == errSecSuccess, let data = result as? Data else {
            AppLogger(category: "Keychain").info("read oauthToken instanceId=\(instanceId.prefix(8)) hit=false syncStatus=\(syncStatus) legacyStatus=\(legacyStatus) caller=\(caller)")
            return nil
        }
        let decoded = try? JSONDecoder().decode(type, from: data)
        AppLogger(category: "Keychain").info("read oauthToken instanceId=\(instanceId.prefix(8)) src=legacy hit=true decoded=\(decoded != nil) syncStatus=\(syncStatus) caller=\(caller)")
        return decoded
    }

    static func deleteOAuthToken(instanceId: String, caller: String = #function) {
        let service = "\(AppIdentity.id).provider.\(instanceId)"
        let acct = "oauth-token"
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: acct,
        ]
        let s1 = SecItemDelete(query as CFDictionary)
        var syncQuery = query
        syncQuery[kSecAttrSynchronizable as String] = true
        let s2 = SecItemDelete(syncQuery as CFDictionary)
        AppLogger(category: "Keychain").info("delete oauthToken instanceId=\(instanceId.prefix(8)) legacyStatus=\(s1) syncStatus=\(s2) caller=\(caller)")
        notifyAuthChanged(instanceId: instanceId)
    }

    // MARK: - OAuth Strings (per-instance, e.g. email, project ID)

    static func saveOAuthString(_ value: String, instanceId: String, account: String, caller: String = #function) {
        let service = "\(AppIdentity.id).provider.\(instanceId)"
        let deleteQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(deleteQuery as CFDictionary)
        var syncDelete = deleteQuery
        syncDelete[kSecAttrSynchronizable as String] = true
        SecItemDelete(syncDelete as CFDictionary)
        var addQuery = deleteQuery
        addQuery[kSecValueData as String] = Data(value.utf8)
        addQuery[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        addQuery[kSecAttrSynchronizable as String] = true
        let addStatus = SecItemAdd(addQuery as CFDictionary, nil)
        AppLogger(category: "Keychain").info("write oauthString instanceId=\(instanceId.prefix(8)) acct=\(account) valLen=\(value.count) addStatus=\(addStatus) caller=\(caller)")
        notifyAuthChanged(instanceId: instanceId)
    }

    static func loadOAuthString(instanceId: String, account: String, caller: String = #function) -> String? {
        let service = "\(AppIdentity.id).provider.\(instanceId)"
        // Try synchronizable first
        let syncQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecAttrSynchronizable as String: true,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var result: AnyObject?
        let syncStatus = SecItemCopyMatching(syncQuery as CFDictionary, &result)
        if syncStatus == errSecSuccess, let data = result as? Data {
            let s = String(data: data, encoding: .utf8)
            AppLogger(category: "Keychain").info("read oauthString instanceId=\(instanceId.prefix(8)) acct=\(account) src=sync hit=\(s != nil) valLen=\(s?.count ?? 0) caller=\(caller)")
            return s
        }
        // Fallback to legacy
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        let legacyStatus = SecItemCopyMatching(query as CFDictionary, &result)
        guard legacyStatus == errSecSuccess, let data = result as? Data else {
            AppLogger(category: "Keychain").info("read oauthString instanceId=\(instanceId.prefix(8)) acct=\(account) hit=false syncStatus=\(syncStatus) legacyStatus=\(legacyStatus) caller=\(caller)")
            return nil
        }
        let s = String(data: data, encoding: .utf8)
        AppLogger(category: "Keychain").info("read oauthString instanceId=\(instanceId.prefix(8)) acct=\(account) src=legacy hit=\(s != nil) valLen=\(s?.count ?? 0) syncStatus=\(syncStatus) caller=\(caller)")
        return s
    }

    static func deleteOAuthString(instanceId: String, account: String, caller: String = #function) {
        let service = "\(AppIdentity.id).provider.\(instanceId)"
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: account,
        ]
        let s1 = SecItemDelete(query as CFDictionary)
        var syncQuery = query
        syncQuery[kSecAttrSynchronizable as String] = true
        let s2 = SecItemDelete(syncQuery as CFDictionary)
        AppLogger(category: "Keychain").info("delete oauthString instanceId=\(instanceId.prefix(8)) acct=\(account) legacyStatus=\(s1) syncStatus=\(s2) caller=\(caller)")
        notifyAuthChanged(instanceId: instanceId)
    }
}
