//
//  MCPStore.swift
//  MinisApp
//
//  nanoMuse: the tool connections an earlier version kept on this phone (MinisConfig/mcp-servers/servers.json).
//  The server has its own now; what lies here stays until the person deletes it (PuckOldSecrets).
//

import Foundation

// MARK: - MCP Server Model

/// One MCP server entry. `id` is the server name (the key under `mcpServers`).
/// HTTP transport uses url+headers; STDIO uses command+args+env.
struct MCPServerConfig: Codable, Identifiable, Hashable {
    var id: String          // servers.json key (server name)
    var note: String?
    var enabled: Bool       // default true
    /// Epoch seconds when this server was first added. Drives the Top-20
    /// prompt-selection sort (createdAt desc). Optional in the on-disk schema:
    /// a peer/CLI on an older build won't write it, in which case MCPStore
    /// assigns a stable value on first sight (see readServersFromDisk).
    /// [T-mcp-review-fixes-ios]
    var createdAt: Double?
    /// Epoch seconds of the last semantic edit to this entry — the per-server
    /// LWW clock for iCloud sync (MCPServerItem records). Stamped by every
    /// in-app mutation; CLI-authored edits get stamped when the external-edit
    /// scan detects a content change. Optional in the on-disk schema (older
    /// builds / CLI never write it); falls back to createdAt / file mtime.
    /// [T-mcp-per-server-sync]
    var updatedAt: Double?
    // HTTP transport
    var url: String?
    var headers: [String: String]?
    /// [T-mcp-static-oauth] Non-secret OAuth config (mode/clientId/endpoints/
    /// scopes). Secrets (client secret, tokens) live in the Keychain via
    /// MCPOAuthController; this struct is safe to sync in servers.json.
    var oauth: MCPOAuthConfig?
    // STDIO transport
    var command: String?
    var args: [String]?
    var env: [String: String]?
    /// Per-server startup/handshake timeout in seconds for a STDIO server's
    /// first MCP `initialize` (Minis config, not MCP protocol), kept so that
    /// a backup never drops it.
    var startupTimeoutSeconds: Int?

}

// MARK: - MCPStore

@MainActor
final class MCPStore: ObservableObject {
    static let shared = MCPStore()

    @Published private(set) var servers: [MCPServerConfig] = []

    private let fm = FileManager.default

    private init() {
        Self.migrateLegacyServersFile()
        load()
        scheduleLegacyRecordCleanupIfNeeded()
    }

    // MARK: - Paths

    /// In the MinisConfig dir and not in minisAppGroupRoot: servers.json carries
    /// credentials and must never surface in iOS Files.
    private var serversFileURL: URL { Self.syncFileURL }

    /// The same file for code off the main actor.
    nonisolated static var syncFileURL: URL {
        AIChatViewModel.minisMcpServersPersistentDir.appendingPathComponent("servers.json")
    }

    /// Pre-mount-mechanism location: a real file inside the rootfs data tree
    /// of the old Linux. Kept only for one-time migration.
    nonisolated private static var legacyServersFileURL: URL {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("alpine-rootfs/data/var/minis/mcp-servers", isDirectory: true)
            .appendingPathComponent("servers.json")
    }

    /// One-time migration of servers.json from the rootfs data tree into the
    /// MinisConfig persistent dir. Runs before load() on every launch; no-op
    /// once migrated. Guards with lstat: after the mount layer has run, the
    /// old parent is a symlink onto the NEW dir, and copying through it would
    /// be self-copy. copyItem preserves the modification date, which is the
    /// sync layer's LWW clock — a migrated file must not look like a fresh
    /// local edit.
    nonisolated private static func migrateLegacyServersFile() {
        let logger = AppLogger(category: "MCPStore")
        let fm = FileManager.default
        let newURL = syncFileURL
        guard !fm.fileExists(atPath: newURL.path) else {
            logger.info("[Migrate] skip: servers.json already at \(newURL.path)")
            return
        }
        let oldURL = legacyServersFileURL
        let oldParent = oldURL.deletingLastPathComponent()
        var st = stat()
        guard lstat(oldParent.path, &st) == 0 else {
            logger.info("[Migrate] skip: no legacy dir at \(oldParent.path) (fresh install)")
            return
        }
        guard (st.st_mode & S_IFMT) == S_IFDIR else {
            logger.info("[Migrate] skip: legacy dir is already a symlink (mode=0o\(String(st.st_mode & S_IFMT, radix: 8))) — mount layer converted it")
            return
        }
        guard fm.fileExists(atPath: oldURL.path) else {
            logger.info("[Migrate] skip: legacy dir exists but has no servers.json")
            return
        }
        do {
            try fm.createDirectory(at: newURL.deletingLastPathComponent(),
                                   withIntermediateDirectories: true)
            try fm.copyItem(at: oldURL, to: newURL)
            // Remove the old file so the mount layer's real-dir migration
            // doesn't find a stale duplicate; the dir itself is replaced with
            // a symlink by ensureMinisSymlinks/performMount.
            try? fm.removeItem(at: oldURL)
            let attrs = (try? fm.attributesOfItem(atPath: newURL.path)) ?? [:]
            let size = attrs[.size] as? Int ?? 0
            let mtime = attrs[.modificationDate] as? Date
            logger.info("[Migrate] OK: \(oldURL.path) -> \(newURL.path) (\(size) bytes, mtime=\(mtime?.description ?? "nil"))")
        } catch {
            logger.error("[Migrate] FAILED \(oldURL.path) -> \(newURL.path): \(error.localizedDescription)")
        }
    }

    /// Local file mtime of servers.json (epoch), or nil if absent — fallback
    /// clock for entries that predate the per-entry updatedAt field.
    nonisolated static func localMTime() -> Date? {
        (try? FileManager.default.attributesOfItem(atPath: syncFileURL.path)[.modificationDate]) as? Date
    }

    // MARK: - servers.json (co-read/write with minis-mcp-cli)

    /// The on-disk JSON shape: { "mcpServers": { "<name>": {...} } }
    private struct ServersFile: Codable {
        var mcpServers: [String: ServerEntry]
    }

    /// A single server entry as stored on disk. `enabled` is optional in the
    /// file (defaults to true) so externally-authored configs parse.
    private struct ServerEntry: Codable {
        var note: String?
        var enabled: Bool?
        var createdAt: Double?   // epoch seconds; optional for old/CLI-authored entries
        var updatedAt: Double?   // epoch seconds; per-server sync LWW clock [T-mcp-per-server-sync]
        var url: String?
        var headers: [String: String]?
        var oauth: MCPOAuthConfig?        // [T-mcp-static-oauth] non-secret oauth config
        var command: String?
        var args: [String]?
        var env: [String: String]?
        var startupTimeoutSeconds: Int?   // Minis STDIO startup timeout; round-tripped verbatim

        func config(_ name: String, createdAt: Double) -> MCPServerConfig {
            MCPServerConfig(id: name, note: note, enabled: enabled ?? true, createdAt: createdAt, updatedAt: updatedAt, url: url, headers: headers,
                            oauth: oauth, command: command, args: args, env: env, startupTimeoutSeconds: startupTimeoutSeconds)
        }
    }

    func load() {
        servers = readServersFromDisk()
    }

    private func readServersFromDisk() -> [MCPServerConfig] {
        guard let data = try? Data(contentsOf: serversFileURL) else {
            AppLogger(category: "MCPStore").info("[Load] no servers.json at \(serversFileURL.path)")
            return []
        }
        // [T-mcp-review-fixes-ios] FIX 1: per-entry decode tolerance. Read the
        // mcpServers object as a raw [name: Any] map via JSONSerialization, then
        // decode each entry INDIVIDUALLY in its own do/catch — one malformed
        // entry (e.g. args as a string, or a non-object value) is skipped +
        // logged instead of throwing out the whole list and blanking the UI.
        // Matches Android's leniency.
        guard let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let rawServers = root["mcpServers"] as? [String: Any] else {
            return []
        }

        let logger = AppLogger(category: "MCPStore")
        let decoder = JSONDecoder()
        var configs: [MCPServerConfig] = []
        var assignedCreatedAt = false
        // [T-mcp-review-fixes-ios] FIX 2: stable createdAt. An entry without
        // createdAt (older build / CLI-added) gets a stable value assigned ONCE
        // on first sight and persisted back, so it doesn't churn on every read.
        let now = Date().timeIntervalSince1970
        for (name, rawEntry) in rawServers.sorted(by: { $0.key.localizedCaseInsensitiveCompare($1.key) == .orderedAscending }) {
            do {
                let entryData = try JSONSerialization.data(withJSONObject: rawEntry)
                let entry = try decoder.decode(ServerEntry.self, from: entryData)
                let createdAt: Double
                if let existing = entry.createdAt {
                    createdAt = existing
                } else {
                    createdAt = now
                    assignedCreatedAt = true
                }
                configs.append(entry.config(name, createdAt: createdAt))
            } catch {
                logger.error("Skipping malformed MCP server entry '\(name)': \(error.localizedDescription)")
            }
        }

        // Persist the stable-assigned createdAt back to disk ONCE so subsequent
        // reads don't re-stamp (and so peers converge on the same value via the
        // whole-file LWW sync). Done after building `configs` to avoid mutating
        // `servers` mid-read; save() reads from the assigned configs.
        if assignedCreatedAt {
            servers = configs
            save()
        }
        AppLogger(category: "MCPStore").info("[Load] \(configs.count) server(s) from \(serversFileURL.path)")
        return configs
    }

    func save() {
        var map: [String: ServerEntry] = [:]
        for s in servers {
            map[s.id] = ServerEntry(
                note: s.note,
                enabled: s.enabled,
                createdAt: s.createdAt,
                updatedAt: s.updatedAt,
                url: s.url,
                headers: s.headers,
                oauth: s.oauth,
                command: s.command,
                args: s.args,
                env: s.env,
                startupTimeoutSeconds: s.startupTimeoutSeconds
            )
        }
        let file = ServersFile(mcpServers: map)
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.prettyPrinted, .withoutEscapingSlashes, .sortedKeys]
        guard let data = try? encoder.encode(file) else {
            AppLogger(category: "MCPStore").error("Failed to encode servers.json")
            return
        }
        do {
            try fm.createDirectory(at: serversFileURL.deletingLastPathComponent(),
                                   withIntermediateDirectories: true)
            // Atomic write so a concurrent reader (CLI / agent) never sees a
            // half-written file.
            try data.write(to: serversFileURL, options: .atomic)
            AppLogger(category: "MCPStore").info("[Save] wrote \(servers.count) server(s), \(data.count) bytes to \(serversFileURL.path)")
        } catch {
            AppLogger(category: "MCPStore").error("[Save] FAILED writing \(serversFileURL.path): \(error.localizedDescription)")
        }
    }

    // MARK: - CRUD

    func delete(id: String) {
        servers.removeAll { $0.id == id }
        save()
        noteSyncedLocalDeletion(names: [id])
        // [T-mcp-static-oauth] Drop the server's OAuth credentials + guest
        // bridge file with it.
        MCPOAuthController.purge(server: id)
    }

    // MARK: - iCloud sync (per-server MCPServerItem records) [T-mcp-per-server-sync]
    //
    // One CK record per server (recordName = server name). Local mutations
    // mark per-server dirty rows event-driven; CLI/in-guest edits are caught
    // by the fingerprint scan below (SyncDirtyScanner triggers it on mtime
    // change). Inbound applies update the fingerprint WITHOUT marking dirty,
    // so a received record never echoes back with a fresh clock.

    /// Persisted semantic fingerprints of the last state the sync layer has
    /// acknowledged, keyed by server name. UserDefaults (tiny payload). Used
    /// to (a) detect CLI-authored edits that bypassed the CRUD paths and
    /// (b) suppress echo re-pushes after an inbound apply.
    private static let fingerprintsKey = "cloudSync.mcp.syncFingerprints"

    nonisolated private static func loadFingerprints() -> [String: String] {
        (UserDefaults.standard.dictionary(forKey: fingerprintsKey) as? [String: String]) ?? [:]
    }

    nonisolated private static func saveFingerprints(_ fp: [String: String]) {
        UserDefaults.standard.set(fp, forKey: fingerprintsKey)
    }

    /// Semantic content hash of an entry — everything the user cares about,
    /// EXCLUDING the bookkeeping clocks (createdAt/updatedAt). The clocks
    /// must not participate: a re-stamp would otherwise change the
    /// fingerprint and re-trigger the external-edit scan forever.
    private static func semanticFingerprint(_ s: MCPServerConfig) -> String {
        var obj: [String: Any] = ["enabled": s.enabled]
        if let v = s.note { obj["note"] = v }
        if let v = s.url { obj["url"] = v }
        if let v = s.headers { obj["headers"] = v }
        if let v = s.command { obj["command"] = v }
        if let v = s.args { obj["args"] = v }
        if let v = s.env { obj["env"] = v }
        if let v = s.startupTimeoutSeconds { obj["startupTimeoutSeconds"] = v }
        // [T-mcp-static-oauth] OAuth config is semantic content: an endpoint /
        // clientId edit must re-sync (and re-push) the entry.
        if let o = s.oauth {
            obj["oauth"] = ["mode": o.mode, "clientId": o.clientId,
                            "authorizationEndpoint": o.authorizationEndpoint,
                            "tokenEndpoint": o.tokenEndpoint,
                            "scopes": o.scopes ?? "", "redirectURI": o.redirectURI ?? ""]
        }
        let data = (try? JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys])) ?? Data()
        return String(data: data, encoding: .utf8) ?? ""
    }

    /// Record a local mutation: refresh fingerprints and queue per-server
    /// upsert dirty rows.
    private func noteSyncedLocalChange(names: [String]) {
        var fp = Self.loadFingerprints()
        for name in names {
            if let s = servers.first(where: { $0.id == name }) {
                fp[name] = Self.semanticFingerprint(s)
            }
            markServerDirty(name: name, operation: "upsert")
        }
        Self.saveFingerprints(fp)
    }

    /// Record a local deletion: drop the fingerprint and queue an op=delete
    /// dirty row (peers hard-delete via the deletionApplier; the tombstone
    /// guard in markDirty prevents resurrection by a racing re-fetch).
    private func noteSyncedLocalDeletion(names: [String]) {
        var fp = Self.loadFingerprints()
        for name in names {
            fp.removeValue(forKey: name)
            markServerDirty(name: name, operation: "delete")
        }
        Self.saveFingerprints(fp)
    }

    private func markServerDirty(name: String, operation: String) {
        // CK recordNames cannot start with an underscore. Server names are
        // user/CLI-authored; skip cloud sync for the (rare) invalid ones
        // rather than failing the push loop.
        guard !name.hasPrefix("_"), name.utf8.count <= 200 else {
            AppLogger(category: "MCPStore").warning("[Sync] skip '\(name)': not a valid CK recordName")
            return
        }
        Task { await ChatStore.shared.markDirty(
            recordType: "MCPServerItem",
            recordId: name,
            operation: operation
        ) }
    }

    /// Full ServerEntry JSON for the sync builder (verbatim round-trip shape,
    /// same encoder settings as save()). nil when the server doesn't exist.
    nonisolated static func entryJsonForSync(name: String) -> (json: String, createdAt: Date, updatedAt: Date)? {
        // Read straight from disk so the builder (off-MainActor) never races
        // the in-memory list.
        guard let data = try? Data(contentsOf: syncFileURL),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let rawServers = root["mcpServers"] as? [String: Any],
              let rawEntry = rawServers[name] as? [String: Any],
              let entryData = try? JSONSerialization.data(withJSONObject: rawEntry, options: [.sortedKeys]),
              let json = String(data: entryData, encoding: .utf8) else { return nil }
        let mtime = localMTime() ?? Date()
        let createdAt = (rawEntry["createdAt"] as? Double).map { Date(timeIntervalSince1970: $0) } ?? mtime
        let updatedAt = (rawEntry["updatedAt"] as? Double).map { Date(timeIntervalSince1970: $0) } ?? createdAt
        return (json, createdAt, updatedAt)
    }

    /// Apply an inbound per-server record. LWW by per-entry updatedAt: skip
    /// when the local entry is strictly newer (small slack for clock skew).
    /// Updates the fingerprint so the external-edit scan doesn't echo the
    /// applied content back with a fresh clock.
    func applyRemoteServerItem(name: String, entryJson: String, remoteCreatedAt: Date, remoteUpdatedAt: Date) {
        guard let data = entryJson.data(using: .utf8),
              let entry = try? JSONDecoder().decode(ServerEntry.self, from: data) else {
            AppLogger(category: "MCPStore").error("[Sync] applyRemoteServerItem '\(name)': unparseable entryJson")
            return
        }
        var incoming = entry.config(name, createdAt: entry.createdAt ?? remoteCreatedAt.timeIntervalSince1970)
        incoming.updatedAt = remoteUpdatedAt.timeIntervalSince1970

        if let idx = servers.firstIndex(where: { $0.id == name }) {
            let local = servers[idx]
            // Content-equality short circuit — echo of our own push.
            if Self.semanticFingerprint(local) == Self.semanticFingerprint(incoming) {
                var fp = Self.loadFingerprints()
                fp[name] = Self.semanticFingerprint(local)
                Self.saveFingerprints(fp)
                return
            }
            let localClock = local.updatedAt ?? local.createdAt ?? 0
            if localClock - remoteUpdatedAt.timeIntervalSince1970 > 2 {
                AppLogger(category: "MCPStore").info("[Sync] applyRemoteServerItem SKIP (local newer) '\(name)'")
                return
            }
            // Keep the earliest createdAt ever seen for stable Top-20 order.
            if let lc = local.createdAt, lc < (incoming.createdAt ?? lc) { incoming.createdAt = lc }
            servers[idx] = incoming
        } else {
            servers.append(incoming)
            servers.sort { $0.id.localizedCaseInsensitiveCompare($1.id) == .orderedAscending }
        }
        save()
        var fp = Self.loadFingerprints()
        fp[name] = Self.semanticFingerprint(incoming)
        Self.saveFingerprints(fp)
        AppLogger(category: "MCPStore").info("[Sync] applied MCPServerItem '\(name)' remoteUpdatedAt=\(remoteUpdatedAt)")
    }

    /// Hard-delete a server locally from an inbound op=delete tombstone,
    /// without re-queueing the delete back into the sync layer.
    func applyRemoteServerDeletion(name: String) {
        guard servers.contains(where: { $0.id == name }) else { return }
        servers.removeAll { $0.id == name }
        save()
        var fp = Self.loadFingerprints()
        fp.removeValue(forKey: name)
        Self.saveFingerprints(fp)
        AppLogger(category: "MCPStore").info("[Sync] applied MCPServerItem deletion '\(name)'")
    }

    /// Detect edits that bypassed the CRUD paths (in-guest minis-mcp-cli
    /// writes servers.json directly). Called by SyncDirtyScanner when the
    /// file mtime moves. Compares current semantic fingerprints against the
    /// persisted last-synced set:
    ///   changed/new → stamp updatedAt=now (the CLI never writes the clock),
    ///                 persist, mark dirty;
    ///   missing     → mark op=delete.
    /// Fingerprints persist across launches, so CLI edits made while the app
    /// was closed are caught by the first scan after launch.
    func scanExternalChanges() {
        load()   // pick up CLI writes
        var fp = Self.loadFingerprints()
        var changed: [String] = []
        var stamped = false
        let now = Date().timeIntervalSince1970
        for (idx, s) in servers.enumerated() {
            let cur = Self.semanticFingerprint(s)
            guard fp[s.id] != cur else { continue }
            // First-ever sight (no fingerprint at all) with no sync history:
            // still push — per-item sync wants the full set on cloud, and
            // upserts are idempotent (peer merger short-circuits on equal
            // content).
            if fp[s.id] != nil || s.updatedAt == nil {
                servers[idx].updatedAt = now
                stamped = true
            }
            fp[s.id] = Self.semanticFingerprint(servers[idx])
            changed.append(s.id)
        }
        let liveNames = Set(servers.map(\.id))
        let removed = fp.keys.filter { !liveNames.contains($0) }
        for name in removed { fp.removeValue(forKey: name) }
        guard !changed.isEmpty || !removed.isEmpty else { return }
        if stamped { save() }
        Self.saveFingerprints(fp)
        for name in changed { markServerDirty(name: name, operation: "upsert") }
        for name in removed { markServerDirty(name: name, operation: "delete") }
        AppLogger(category: "MCPStore").info("[Sync] external scan: \(changed.count) changed, \(removed.count) removed")
    }

    // MARK: - Legacy whole-file record cleanup

    private static let legacyCleanupKey = "cloudSync.mcp.legacyV2RecordDeleted"

    /// One-time job (mirrors EnvVarStore.scheduleLegacyRecordCleanupIfNeeded):
    /// re-emit every server as a per-item record, then queue an op=delete for
    /// the legacy whole-file MCPServersV2 record so it stops occupying cloud
    /// storage and confusing peers' inbound mergers. CloudKit orders the item
    /// upserts before the whole-file delete within the batch.
    private func scheduleLegacyRecordCleanupIfNeeded() {
        guard !UserDefaults.standard.bool(forKey: Self.legacyCleanupKey) else { return }
        Task { [weak self] in
            try? await Task.sleep(nanoseconds: 5_000_000_000) // 5s — let ChatStore/SyncCore finish wiring
            guard let self else { return }
            await MainActor.run {
                self.noteSyncedLocalChange(names: self.servers.map(\.id))
                Task { await ChatStore.shared.markDirty(
                    recordType: "MCPServers",
                    recordId: "mcp-servers",
                    operation: "delete"
                ) }
                UserDefaults.standard.set(true, forKey: Self.legacyCleanupKey)
                AppLogger(category: "MCPStore").info("[Sync] legacy MCPServersV2 cleanup scheduled (\(self.servers.count) servers re-emitted as MCPServerItem)")
            }
        }
    }
}
