//
//  SkillStore.swift
//  MinisApp
//
//  Manages AI skill (SKILL.md) lifecycle: import, storage, session overrides,
//  and system prompt injection.  All metadata is stored in a SQLite database
//  (skills.db) so SKILL.md files stay untouched and compatible with the
//  official Anthropic skill format.
//

import Foundation
import SQLite3
import Compression

// MARK: - Skill Model

enum SkillImportSource: Codable, Equatable {
    case url(String)
    case file       // imported via file picker / paste
    case bundled     // shipped with app
    case session     // created by the AI agent during a chat session

    /// Encode to a simple string for DB storage: "url:<value>", "file", "bundled", "session"
    var dbValue: String {
        switch self {
        case .url(let u): return "url:\(u)"
        case .file: return "file"
        case .bundled: return "bundled"
        case .session: return "session"
        }
    }

    static func fromDB(_ value: String) -> SkillImportSource {
        if value.hasPrefix("url:") {
            return .url(String(value.dropFirst(4)))
        } else if value == "bundled" {
            return .bundled
        } else if value == "session" {
            return .session
        }
        return .file
    }
}

struct Skill: Identifiable {
    let id: String
    var name: String
    var description: String
    var version: String
    var importSource: SkillImportSource
    var isEnabled: Bool
    var installedAt: Date
    var updatedAt: Date

    /// Raw body content (everything after YAML frontmatter)
    var body: String

    /// Normalized usage count (0–100 range after normalization, raw count before).
    var useCount: Double = 0

    var sourceURL: String? {
        if case .url(let u) = importSource { return u }
        return nil
    }
}

// MARK: - SkillStore

@MainActor
final class SkillStore: ObservableObject {
    static let shared = SkillStore()

    @Published private(set) var skills: [Skill] = []

    private let fm = FileManager.default
    private var db: OpaquePointer?

    private var skillsDir: URL {
        AIChatViewModel.minisSkillsPersistentDir
    }

    func skillDirectoryURL(for skillId: String) -> URL {
        return skillsDir.appendingPathComponent(skillId)
    }

    private var dbPath: String {
        let library = fm.urls(for: .libraryDirectory, in: .userDomainMask)[0]
        return library.appendingPathComponent("MinisChat/skills.db").path
    }

    private init() {
        openDatabase()
        createTables()
        loadSkills()
        migrateMarkBundledSkillsDirty()
    }

    deinit {
        sqlite3_close(db)
    }

    // MARK: - Reload / Close (for backup & restore)

    func closeDatabase() {
        if let db {
            sqlite3_close(db)
            self.db = nil
        }
    }

    func reloadDatabase() {
        closeDatabase()
        openDatabase()
        createTables()
        loadSkills()
    }

    // MARK: - Database

    private func openDatabase() {
        let dir = (dbPath as NSString).deletingLastPathComponent
        try? fm.createDirectory(atPath: dir, withIntermediateDirectories: true)
        if sqlite3_open(dbPath, &db) != SQLITE_OK {
            print("[SkillStore] Failed to open skills.db")
        }
    }

    private func createTables() {
        let sql = """
        CREATE TABLE IF NOT EXISTS skills (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            version TEXT NOT NULL DEFAULT '1.0.0',
            import_source TEXT NOT NULL DEFAULT 'file',
            is_enabled INTEGER NOT NULL DEFAULT 1,
            installed_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS session_skill_overrides (
            session_id TEXT NOT NULL,
            skill_id TEXT NOT NULL,
            is_enabled INTEGER NOT NULL,
            PRIMARY KEY (session_id, skill_id)
        );
        """
        sqlite3_exec(db, sql, nil, nil, nil)
        migrateAddUseCount()
    }

    /// Add use_count column if it doesn't exist (migration).
    private func migrateAddUseCount() {
        let sql = "ALTER TABLE skills ADD COLUMN use_count REAL NOT NULL DEFAULT 0"
        sqlite3_exec(db, sql, nil, nil, nil) // silently fails if column already exists
    }

    // MARK: - DB Operations

    private static let SQLITE_TRANSIENT_DB = unsafeBitCast(-1, to: sqlite3_destructor_type.self)

    private func dbInsertSkill(id: String, name: String, description: String, version: String,
                               importSource: SkillImportSource, isEnabled: Bool,
                               installedAt: Date, updatedAt: Date) {
        // Use INSERT … ON CONFLICT to preserve use_count (local-only, not synced).
        let sql = """
        INSERT INTO skills (id, name, description, version, import_source, is_enabled, installed_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(id) DO UPDATE SET
            name = excluded.name,
            description = excluded.description,
            version = excluded.version,
            import_source = excluded.import_source,
            is_enabled = excluded.is_enabled,
            updated_at = excluded.updated_at
        """
        var stmt: OpaquePointer?
        guard sqlite3_prepare_v2(db, sql, -1, &stmt, nil) == SQLITE_OK else { return }
        defer { sqlite3_finalize(stmt) }

        sqlite3_bind_text(stmt, 1, (id as NSString).utf8String, -1, Self.SQLITE_TRANSIENT_DB)
        sqlite3_bind_text(stmt, 2, (name as NSString).utf8String, -1, Self.SQLITE_TRANSIENT_DB)
        sqlite3_bind_text(stmt, 3, (description as NSString).utf8String, -1, Self.SQLITE_TRANSIENT_DB)
        sqlite3_bind_text(stmt, 4, (version as NSString).utf8String, -1, Self.SQLITE_TRANSIENT_DB)
        sqlite3_bind_text(stmt, 5, (importSource.dbValue as NSString).utf8String, -1, Self.SQLITE_TRANSIENT_DB)
        sqlite3_bind_int(stmt, 6, isEnabled ? 1 : 0)
        sqlite3_bind_double(stmt, 7, installedAt.timeIntervalSince1970)
        sqlite3_bind_double(stmt, 8, updatedAt.timeIntervalSince1970)
        sqlite3_step(stmt)
    }

    private func dbUpdateSkillMeta(id: String, name: String, description: String, version: String, updatedAt: Date) {
        let sql = "UPDATE skills SET name = ?, description = ?, version = ?, updated_at = ? WHERE id = ?"
        var stmt: OpaquePointer?
        guard sqlite3_prepare_v2(db, sql, -1, &stmt, nil) == SQLITE_OK else { return }
        defer { sqlite3_finalize(stmt) }

        sqlite3_bind_text(stmt, 1, (name as NSString).utf8String, -1, Self.SQLITE_TRANSIENT_DB)
        sqlite3_bind_text(stmt, 2, (description as NSString).utf8String, -1, Self.SQLITE_TRANSIENT_DB)
        sqlite3_bind_text(stmt, 3, (version as NSString).utf8String, -1, Self.SQLITE_TRANSIENT_DB)
        sqlite3_bind_double(stmt, 4, updatedAt.timeIntervalSince1970)
        sqlite3_bind_text(stmt, 5, (id as NSString).utf8String, -1, Self.SQLITE_TRANSIENT_DB)
        sqlite3_step(stmt)
    }

    /// Bump only the updatedAt timestamp (in-memory + DB) without changing other metadata.
    /// Called by CloudSyncEngine when filesystem files are newer than the DB timestamp.
    func bumpUpdatedAt(skillId: String, to date: Date) {
        if let idx = skills.firstIndex(where: { $0.id == skillId }) {
            skills[idx].updatedAt = date
            let sql = "UPDATE skills SET updated_at = ? WHERE id = ?"
            var stmt: OpaquePointer?
            guard sqlite3_prepare_v2(db, sql, -1, &stmt, nil) == SQLITE_OK else { return }
            defer { sqlite3_finalize(stmt) }
            sqlite3_bind_double(stmt, 1, date.timeIntervalSince1970)
            sqlite3_bind_text(stmt, 2, (skillId as NSString).utf8String, -1, Self.SQLITE_TRANSIENT_DB)
            sqlite3_step(stmt)
        }
    }

    private func dbDeleteSkill(id: String) {
        let sql = "DELETE FROM skills WHERE id = ?"
        var stmt: OpaquePointer?
        guard sqlite3_prepare_v2(db, sql, -1, &stmt, nil) == SQLITE_OK else { return }
        defer { sqlite3_finalize(stmt) }
        sqlite3_bind_text(stmt, 1, (id as NSString).utf8String, -1, Self.SQLITE_TRANSIENT_DB)
        sqlite3_step(stmt)

        // Also clean session overrides
        let sql2 = "DELETE FROM session_skill_overrides WHERE skill_id = ?"
        var stmt2: OpaquePointer?
        guard sqlite3_prepare_v2(db, sql2, -1, &stmt2, nil) == SQLITE_OK else { return }
        defer { sqlite3_finalize(stmt2) }
        sqlite3_bind_text(stmt2, 1, (id as NSString).utf8String, -1, Self.SQLITE_TRANSIENT_DB)
        sqlite3_step(stmt2)
    }

    // MARK: - Bundled Skills

    // MARK: - One-time Migration: re-sync skills with bundled files

    /// On first launch after the bundle-sync update, mark all skills that have bundled files
    /// (scripts, references, assets) as dirty so they get re-uploaded with the ZIP asset.
    /// Without this, skills synced by the old code (SKILL.md only) would never re-sync.
    private func migrateMarkBundledSkillsDirty() {
        let key = "skillStore.didMigrateBundleSync"
        guard !UserDefaults.standard.bool(forKey: key) else { return }
        UserDefaults.standard.set(true, forKey: key)

        var count = 0
        for skill in skills {
            let skillDir = skillsDir.appendingPathComponent(skill.id)
            let bundledFiles = collectRelativePaths(in: skillDir)  // excludes SKILL.md
            if !bundledFiles.isEmpty {
                AppLogger(category: "SkillSync").info("[MIGRATE] '\(skill.name)' has \(bundledFiles.count) bundled files — marking dirty for re-sync")
                Task { await ChatStore.shared.markDirty(recordType: "Skill", recordId: skill.id) }
                count += 1
            }
        }
        if count > 0 {
            AppLogger(category: "SkillSync").info("[MIGRATE] Marked \(count) skills with bundled files for re-sync")
        }
    }

    // MARK: - YAML Frontmatter Parser

    nonisolated static let defaultSkillName = "Untitled Skill"

    struct ParsedSkillMD {
        var name: String = SkillStore.defaultSkillName
        var description: String = ""
        var version: String = "1.0.0"
        var body: String = ""
    }

    static func parse(skillMD content: String) -> ParsedSkillMD {
        var result = ParsedSkillMD()
        let trimmed = content.trimmingCharacters(in: .whitespacesAndNewlines)

        let lines = content.components(separatedBy: "\n")
        let hasOpeningFence = trimmed.hasPrefix("---")

        // Locate the closing `---` fence. When the file starts with `---` we
        // skip the opening line; otherwise we accept a "headless" frontmatter
        // (a leading run of `key: value` lines followed by a `---` separator)
        // so files generated by tools that omit the opening fence still parse
        // — observed in the wild on user-imported SKILL.md files where the
        // opening `---` was stripped during copy/paste, leaving the entire
        // frontmatter to fall through into `body` and the skill to land as
        // "Untitled Skill" with the raw YAML rendered as the description.
        var frontmatterEnd: Int?
        let scanStart = hasOpeningFence ? 1 : 0
        if scanStart < lines.count {
            for i in scanStart..<lines.count {
                if lines[i].trimmingCharacters(in: .whitespaces) == "---" {
                    frontmatterEnd = i
                    break
                }
            }
        }

        guard let endIdx = frontmatterEnd else {
            result.body = content
            return result
        }

        // For the headless variant, only treat the leading block as
        // frontmatter when it actually looks like one — every non-blank line
        // before the fence must start with `key:`, AND at least one of those
        // keys must be a recognized frontmatter field (name / description /
        // version). The recognized-key gate keeps a regular markdown file
        // that just happens to open with a `Author: foo\n\n---` style intro
        // from being silently swallowed as frontmatter.
        if !hasOpeningFence {
            var sawRecognizedKey = false
            let looksLikeFrontmatter = (scanStart..<endIdx).allSatisfy { idx in
                let line = lines[idx]
                let stripped = line.trimmingCharacters(in: .whitespaces)
                if stripped.isEmpty { return true }
                if line.first?.isWhitespace == true { return true } // continuation of a previous block scalar
                guard let colon = line.firstIndex(of: ":") else { return false }
                let key = line[line.startIndex..<colon].trimmingCharacters(in: .whitespaces)
                guard !key.isEmpty,
                      key.allSatisfy({ $0.isLetter || $0.isNumber || $0 == "_" || $0 == "-" }) else {
                    return false
                }
                let lowered = key.lowercased()
                if lowered == "name" || lowered == "description" || lowered == "version" {
                    sawRecognizedKey = true
                }
                return true
            }
            guard looksLikeFrontmatter, sawRecognizedKey else {
                result.body = content
                return result
            }
        }

        var i = scanStart
        while i < endIdx {
            let line = lines[i]
            guard let colonIdx = line.firstIndex(of: ":") else { i += 1; continue }
            let key = line[line.startIndex..<colonIdx].trimmingCharacters(in: .whitespaces).lowercased()
            let value = line[line.index(after: colonIdx)...].trimmingCharacters(in: .whitespaces)

            // Handle YAML block scalars. Indicator is a leading `|` or `>`,
            // optionally followed by a chomping suffix (`-` strip, `+` keep)
            // and/or a 1-9 indentation digit, e.g. `|`, `|-`, `>-`, `>2`,
            // `|+`, `>-2`. All of these were previously falling through as
            // literal values, surfacing tokens like ">-" in skill picker
            // descriptions when authors wrote `description: >-`.
            let resolvedValue: String
            let isBlockScalar: Bool = {
                guard let first = value.first, first == "|" || first == ">" else { return false }
                let rest = value.dropFirst()
                // Each remaining char must be a chomping indicator or digit.
                return rest.allSatisfy { $0 == "-" || $0 == "+" || $0.isNumber }
            }()
            if isBlockScalar, i + 1 < endIdx {
                let fold = (value.first == ">")
                var blockLines: [String] = []
                var j = i + 1
                while j < endIdx {
                    let next = lines[j]
                    // Block continues while line is indented (starts with whitespace) or is empty
                    if next.isEmpty || next.first?.isWhitespace == true {
                        blockLines.append(next.trimmingCharacters(in: .whitespaces))
                    } else {
                        break
                    }
                    j += 1
                }
                if fold {
                    // > folds newlines into spaces
                    resolvedValue = blockLines.joined(separator: " ").trimmingCharacters(in: .whitespaces)
                } else {
                    // | preserves newlines
                    resolvedValue = blockLines.joined(separator: "\n").trimmingCharacters(in: .whitespacesAndNewlines)
                }
                i = j
            } else {
                resolvedValue = String(value)
                i += 1
            }

            switch key {
            case "name": result.name = resolvedValue
            case "description": result.description = resolvedValue
            case "version": result.version = resolvedValue
            default: break
            }
        }

        let bodyLines = Array(lines[(endIdx + 1)...])
        result.body = bodyLines.joined(separator: "\n").trimmingCharacters(in: .newlines)

        return result
    }

    // MARK: - Import

    /// Import a skill from iCloud sync using the remote's exact ID and metadata.
    /// Unlike `importSkill`, this preserves the remote `skillId` (no re-slugify)
    /// and does NOT mark dirty (to avoid sync ping-pong).
    /// Returns `true` if the remote skill was applied, `false` if it was
    /// skipped because the local copy is newer (LWW). Callers that also
    /// process a bundled-file ZIP (importSkillFromSyncWithAsset) MUST honour
    /// a `false` return and abort the ZIP unpack/prune — otherwise the prune
    /// step would still delete local bundled files against a stale record.
    @discardableResult
    func importSkillFromSync(
        skillId: String, content: String, source: SkillImportSource,
        isEnabled: Bool, installedAt: Date, updatedAt: Date
    ) -> Bool {
        // [T-icloud-cloud-overwrites-local-edits] Local-newer guard. Skill
        // files (SKILL.md + bundled files) are user-editable; below we
        // overwrite the on-disk SKILL.md + rootfs copy + DB row
        // unconditionally. A stale cloud record arriving during the window
        // between a local edit and its push would silently revert the
        // user's just-saved skill (issue #41, same root cause as the
        // SessionFile path). Mirror the LWW used by mergeRemoteSession: if
        // the local skill's updated_at is newer than the inbound record
        // (+ slack for clock drift), keep local and skip. A skill that
        // doesn't exist locally always applies.
        if let local = skills.first(where: { $0.id == skillId }) {
            let slack: TimeInterval = 5
            if local.updatedAt.timeIntervalSince(updatedAt) > slack {
                AppLogger(category: "SkillSync").info("[IMPORT] '\(skillId)' SKIP (local newer): localUpdatedAt=\(local.updatedAt) remoteUpdatedAt=\(updatedAt)")
                return false
            }
        }
        let parsed = Self.parse(skillMD: content)

        // If a local skill exists with the same slugified name but a different ID,
        // remove the old one to prevent duplicates.
        let slugId = Self.slugify(parsed.name)
        if slugId != skillId, let oldIdx = skills.firstIndex(where: { $0.id == slugId }) {
            let oldId = skills[oldIdx].id
            skills.remove(at: oldIdx)
            dbDeleteSkill(id: oldId)
            let oldDir = skillsDir.appendingPathComponent(oldId)
            try? fm.removeItem(at: oldDir)
        }

        // Preserve local enabled state if skill already exists
        let existingEnabled = skills.first(where: { $0.id == skillId })?.isEnabled ?? isEnabled

        let skill = Skill(
            id: skillId,
            name: parsed.name,
            description: parsed.description,
            version: parsed.version,
            importSource: source,
            isEnabled: existingEnabled,
            installedAt: skills.first(where: { $0.id == skillId })?.installedAt ?? installedAt,
            updatedAt: updatedAt,
            body: parsed.body
        )

        // Write SKILL.md to disk
        let skillDir = skillsDir.appendingPathComponent(skillId)
        try? fm.createDirectory(at: skillDir, withIntermediateDirectories: true)
        let skillFile = skillDir.appendingPathComponent("SKILL.md")
        try? content.write(to: skillFile, atomically: true, encoding: .utf8)

        // Save to DB
        dbInsertSkill(id: skillId, name: parsed.name, description: parsed.description,
                      version: parsed.version, importSource: source,
                      isEnabled: skill.isEnabled, installedAt: skill.installedAt, updatedAt: updatedAt)

        // Update in-memory list
        if let idx = skills.firstIndex(where: { $0.id == skillId }) {
            skills[idx] = skill
        } else {
            skills.append(skill)
        }

        // Do NOT markDirty — this came from sync, avoid ping-pong
        return true
    }

    /// [T-ios-shell-created-skill-not-syncing] Reconcile a skill directory that
    /// exists on disk (`<skillsDir>/<id>/SKILL.md`) but has no skills.db row and
    /// is absent from the in-memory `skills` array — e.g. a skill created purely
    /// via the iSH shell (`mkdir /var/minis/skills/<id>` + write SKILL.md),
    /// bypassing the import UI. Such orphans were registered into the DB by
    /// `discoverNewSkillsOnDisk` at launch but never `markDirty`'d, so the
    /// CloudKit upload builder found the row yet the dirty queue never carried
    /// it — the skill silently never synced to other devices.
    ///
    /// Registers the orphan (parse frontmatter → DB row with `.session` source →
    /// in-memory array) AND markDirty so it enters the upload queue. The
    /// directory name is the id (NOT a re-slugified name) so the `minis://` link
    /// keeps resolving. Idempotent: a no-op when the id is already loaded, and
    /// `dbInsertSkill`'s `ON CONFLICT` preserves `use_count`. Returns true if a
    /// new orphan was ingested.
    ///
    /// Shared by the launch reconcile (`discoverNewSkillsOnDisk`) and the
    /// `SyncDirtyScanner` backstop (skills that appear on disk mid-session).
    @discardableResult
    func reconcileOrphanSkill(id: String) -> Bool {
        // Idempotent: never duplicate an already-loaded skill.
        guard !skills.contains(where: { $0.id == id }) else { return false }

        let skillFile = skillsDir.appendingPathComponent(id).appendingPathComponent("SKILL.md")
        guard let content = try? String(contentsOf: skillFile, encoding: .utf8),
              !content.isEmpty else { return false }

        let parsed = Self.parse(skillMD: content)
        let now = Date()
        let skill = Skill(
            id: id,
            name: parsed.name,
            description: parsed.description,
            version: parsed.version,
            importSource: .session,
            isEnabled: true,
            installedAt: now,
            updatedAt: now,
            body: parsed.body
        )
        dbInsertSkill(id: id, name: parsed.name, description: parsed.description,
                      version: parsed.version, importSource: .session,
                      isEnabled: true, installedAt: now, updatedAt: now)
        skills.append(skill)
        // The whole point: enter the upload queue so this reaches CloudKit.
        Task { await ChatStore.shared.markDirty(recordType: "Skill", recordId: id) }
        AppLogger(category: "SkillSync").info("[Reconcile] ingested orphan shell-created skill id=\(id) → markDirty for upload")
        return true
    }

    func readSkillContent(_ skillId: String) -> String? {
        let skillFile = skillsDir.appendingPathComponent(skillId).appendingPathComponent("SKILL.md")
        return try? String(contentsOf: skillFile, encoding: .utf8)
    }

    /// Collect relative file paths from a directory, excluding "SKILL.md".
    /// Enumerate regular files under `dir` and return their paths relative to `dir`.
    /// "SKILL.md" is excluded (it is always added separately by the caller).
    private func collectRelativePaths(in dir: URL) -> [String] {
        guard let enumerator = fm.enumerator(
            at: dir,
            includingPropertiesForKeys: [.isRegularFileKey],
            options: [.skipsHiddenFiles]
        ) else { return [] }

        let dirComponents = dir.standardizedFileURL.pathComponents
        var paths: [String] = []
        for case let fileURL as URL in enumerator {
            let isRegular = (try? fileURL.resourceValues(forKeys: [.isRegularFileKey]))?.isRegularFile ?? false
            guard isRegular else { continue }
            let fileComponents = fileURL.standardizedFileURL.pathComponents
            guard fileComponents.count > dirComponents.count else { continue }
            let rel = fileComponents[dirComponents.count...].joined(separator: "/")
            if rel != "SKILL.md" { paths.append(rel) }
        }
        return paths
    }

    /// Hard-delete a skill locally without re-queueing a cloud delete.
    /// Called by the sync hydrator when a peer pushes op=delete for
    /// this skill id; the cloud already holds the tombstone so we
    /// must NOT echo it back. Mirrors the SessionV2 / EnvVarItem
    /// inbound-delete pattern.
    func applyRemoteDeletion(id skillId: String) {
        guard skills.contains(where: { $0.id == skillId }) else { return }
        skills.removeAll { $0.id == skillId }
        dbDeleteSkill(id: skillId)
        let skillDir = skillsDir.appendingPathComponent(skillId)
        try? fm.removeItem(at: skillDir)
    }

    // MARK: - Load from DB

    /// Re-scan DB and disk for new/updated skills. Call after agent creates a skill file,
    /// or when returning to foreground.
    func reload() {
        loadSkills()
    }

    private func loadSkills() {
        skills.removeAll()

        // 1. Load skills already registered in the DB
        var knownIds = Set<String>()
        let sql = "SELECT id, name, description, version, import_source, is_enabled, installed_at, updated_at, use_count FROM skills"
        var stmt: OpaquePointer?
        if sqlite3_prepare_v2(db, sql, -1, &stmt, nil) == SQLITE_OK {
            defer { sqlite3_finalize(stmt) }
            while sqlite3_step(stmt) == SQLITE_ROW {
                let id = String(cString: sqlite3_column_text(stmt, 0))
                let name = String(cString: sqlite3_column_text(stmt, 1))
                let description = String(cString: sqlite3_column_text(stmt, 2))
                let version = String(cString: sqlite3_column_text(stmt, 3))
                let importSourceStr = String(cString: sqlite3_column_text(stmt, 4))
                let isEnabled = sqlite3_column_int(stmt, 5) != 0
                let installedAt = Date(timeIntervalSince1970: sqlite3_column_double(stmt, 6))
                let updatedAt = Date(timeIntervalSince1970: sqlite3_column_double(stmt, 7))
                let useCount = sqlite3_column_double(stmt, 8)

                let skillFile = skillsDir.appendingPathComponent(id).appendingPathComponent("SKILL.md")
                var resolvedName = name
                var resolvedDesc = description
                let body: String
                if let content = try? String(contentsOf: skillFile, encoding: .utf8) {
                    let parsed = Self.parse(skillMD: content)
                    body = parsed.body
                    // Re-resolve name/description from disk when DB has stale values
                    let nameStale = (name == Self.defaultSkillName && parsed.name != Self.defaultSkillName)
                    // [T-ios-skill-empty-description-never-refreshes] GH#215.
                    // An EMPTY DB description is stale too, not just the literal
                    // "|" / ">" block-scalar indicators the original check knew
                    // about.
                    //
                    // How a skill gets stuck: the agent writes
                    // /var/minis/skills/<name>/SKILL.md from the iSH shell, and
                    // `discoverNewSkillsOnDisk` → `reconcileOrphanSkill` can
                    // register it while the file is still being written and has
                    // no `description:` line yet. "" is then persisted, and
                    // because the stale test only matched "|" / ">", every later
                    // load trusted that "" forever. The reporter confirmed
                    // touch, rewriting the frontmatter, and even `rm -rf` +
                    // recreate all failed — nothing re-parses, because the DB
                    // row (keyed by directory name) survives. Only renaming the
                    // skill worked, since that mints a new DB id.
                    //
                    // Safe by construction against the a720585db concern
                    // (a mid-edit / malformed SKILL.md must never wipe good
                    // metadata): the refresh requires `!parsed.description
                    // .isEmpty`, and a parse failure yields exactly
                    // name == defaultSkillName && description == "" (see
                    // `parseFailed` in rescanFromDisk). So a failed parse can
                    // never satisfy this condition — it can only ever REPLACE an
                    // empty value with a real one, never the reverse.
                    //
                    // It also cannot overwrite a user's deliberate description:
                    // the DB value must be empty for this to fire, and an empty
                    // description is not something a user meaningfully "set".
                    let descStale = (description == "|" || description == ">" || description.isEmpty)
                        && !parsed.description.isEmpty
                    if nameStale { resolvedName = parsed.name }
                    if descStale { resolvedDesc = parsed.description }
                    if nameStale || descStale {
                        dbUpdateSkillMeta(id: id, name: resolvedName, description: resolvedDesc, version: version, updatedAt: updatedAt)
                    }
                } else {
                    continue // nanoMuse: not listed without its files; the entry stays
                }

                let skill = Skill(
                    id: id,
                    name: resolvedName,
                    description: resolvedDesc,
                    version: version,
                    importSource: SkillImportSource.fromDB(importSourceStr),
                    isEnabled: isEnabled,
                    installedAt: installedAt,
                    updatedAt: updatedAt,
                    body: body,
                    useCount: useCount
                )
                skills.append(skill)
                knownIds.insert(id)
            }
        }

        // 2. Discover skills on disk that are not in the DB (e.g. created by agent in a session)
        discoverNewSkillsOnDisk(knownIds: knownIds)
    }

    /// Scan skills directory for subdirectories containing SKILL.md that aren't yet in the DB.
    /// These are treated as session-created skills.
    private func discoverNewSkillsOnDisk(knownIds: Set<String>) {
        guard let entries = try? fm.contentsOfDirectory(at: skillsDir, includingPropertiesForKeys: [.isDirectoryKey]) else { return }

        for entry in entries {
            guard (try? entry.resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true else { continue }
            let id = entry.lastPathComponent
            guard !knownIds.contains(id) else { continue }

            // [T-ios-shell-created-skill-not-syncing] Reuse the shared reconcile
            // so a disk-only skill (e.g. shell-created) is not just registered
            // into the DB but also markDirty'd — the previous inline version
            // ingested the row yet never queued it for CloudKit upload, so
            // shell-created skills silently never synced.
            reconcileOrphanSkill(id: id)
        }
    }

    static func slugify(_ name: String) -> String {
        let allowed = CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "-"))
        return name
            .lowercased()
            .components(separatedBy: allowed.inverted)
            .filter { !$0.isEmpty }
            .joined(separator: "-")
    }

}

// MARK: - Errors

enum SkillError: LocalizedError {
    case invalidURL
    case downloadFailed(statusCode: Int)
    case invalidContent
    case noSkillMDInArchive
    case invalidArchive

    var errorDescription: String? {
        switch self {
        case .invalidURL: return "Invalid GitHub URL. Use a link to a SKILL.md file or directory."
        case .downloadFailed(let code): return "Download failed (HTTP \(code))."
        case .invalidContent: return "The downloaded file is empty or not valid text."
        case .noSkillMDInArchive: return "No SKILL.md found in the archive."
        case .invalidArchive: return "Could not read the archive file."
        }
    }
}

// MARK: - CloudSync Helpers

extension SkillStore {
    /// Directory names to exclude when scanning/zipping a skill for sync.
    /// Covers package managers, caches, build artifacts, and VCS directories.
    nonisolated(unsafe) private static let excludedDirNames: Set<String> = [
        ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache", ".ruff_cache",
        "node_modules", ".npm", "bower_components",
        ".git", ".svn", ".hg",
        ".tox", ".nox", "eggs",
        ".build", "build", "dist", "DerivedData",
        ".gradle", ".idea", ".vscode",
        "vendor", "Pods", "Carthage",
    ]

    /// Check if a directory name should be excluded (exact match or suffix pattern like .egg-info).
    nonisolated static func isExcludedDir(_ name: String) -> Bool {
        excludedDirNames.contains(name) || name.hasSuffix(".egg-info")
    }

    /// Returns true if no file in the skill directory has been modified within the last `quietSeconds`.
    /// This prevents syncing a skill while it's still being written (e.g. mid-install or mid-edit).
    func isSkillStable(_ skillId: String, quietSeconds: TimeInterval = 60) -> Bool {
        let syncLogger = AppLogger(category: "SkillSync")
        let skillDir = skillsDir.appendingPathComponent(skillId)
        guard fm.fileExists(atPath: skillDir.path) else {
            syncLogger.info("[STABLE] '\(skillId)' directory missing — not stable")
            return false
        }

        let cutoff = Date().addingTimeInterval(-quietSeconds)

        guard let enumerator = fm.enumerator(
            at: skillDir,
            includingPropertiesForKeys: [.contentModificationDateKey, .isRegularFileKey],
            options: [.skipsHiddenFiles]
        ) else { return true }

        for case let fileURL as URL in enumerator {
            // Skip excluded directories
            let lastComponent = fileURL.lastPathComponent
            if Self.isExcludedDir(lastComponent) {
                enumerator.skipDescendants()
                continue
            }

            let values = try? fileURL.resourceValues(forKeys: [.contentModificationDateKey, .isRegularFileKey])
            guard values?.isRegularFile == true else { continue }
            if let modDate = values?.contentModificationDate, modDate > cutoff {
                let age = Int(Date().timeIntervalSince(modDate))
                syncLogger.info("[STABLE] '\(skillId)' NOT stable — '\(lastComponent)' modified \(age)s ago (need >\(Int(quietSeconds))s)")
                return false
            }
        }
        syncLogger.info("[STABLE] '\(skillId)' is stable — all files older than \(Int(quietSeconds))s")
        return true
    }

    /// Build a ZIP archive of the skill directory for CloudSync.
    /// Includes SKILL.md and all bundled files, excluding package manager dirs.
    /// Returns nil if the skill directory doesn't exist or has no files.
    func buildSkillZipData(_ skillId: String) -> Data? {
        let syncLogger = AppLogger(category: "SkillSync")
        let skillDir = skillsDir.appendingPathComponent(skillId)
        guard fm.fileExists(atPath: skillDir.path) else {
            syncLogger.info("[ZIP] '\(skillId)' directory missing — cannot build ZIP")
            return nil
        }

        var files: [(relativePath: String, data: Data)] = []
        var skippedDirs: [String] = []

        guard let enumerator = fm.enumerator(
            at: skillDir,
            includingPropertiesForKeys: [.isRegularFileKey],
            options: [.skipsHiddenFiles]
        ) else { return nil }

        let dirComponents = skillDir.standardizedFileURL.pathComponents

        for case let fileURL as URL in enumerator {
            let lastComponent = fileURL.lastPathComponent
            if Self.isExcludedDir(lastComponent) {
                enumerator.skipDescendants()
                skippedDirs.append(lastComponent)
                continue
            }

            let isRegular = (try? fileURL.resourceValues(forKeys: [.isRegularFileKey]))?.isRegularFile ?? false
            guard isRegular else { continue }

            let fileComponents = fileURL.standardizedFileURL.pathComponents
            guard fileComponents.count > dirComponents.count else { continue }
            let rel = fileComponents[dirComponents.count...].joined(separator: "/")

            guard let data = try? Data(contentsOf: fileURL) else { continue }
            files.append((relativePath: rel, data: data))
        }

        if !skippedDirs.isEmpty {
            syncLogger.info("[ZIP] '\(skillId)' excluded dirs: \(skippedDirs.joined(separator: ", "))")
        }

        guard !files.isEmpty else {
            syncLogger.info("[ZIP] '\(skillId)' no files found — returning nil")
            return nil
        }

        // Sort so SKILL.md comes first
        files.sort { a, b in
            if a.relativePath == "SKILL.md" { return true }
            if b.relativePath == "SKILL.md" { return false }
            return a.relativePath < b.relativePath
        }

        let totalBytes = files.reduce(0) { $0 + $1.data.count }
        let fileList = files.map { "\($0.relativePath) (\($0.data.count)B)" }.joined(separator: ", ")
        syncLogger.info("[ZIP] '\(skillId)' packing \(files.count) files (\(totalBytes) bytes raw): \(fileList)")

        let zipData = Self.buildZipArchive(files: files)
        syncLogger.info("[ZIP] '\(skillId)' ZIP built: \(zipData.count) bytes")
        return zipData
    }

    /// Import a skill from iCloud sync, unpacking bundled files from a ZIP asset.
    /// Preserves the remote `updatedAt` to avoid sync ping-pong.
    func importSkillFromSyncWithAsset(
        skillId: String, content: String, zipData: Data?,
        source: SkillImportSource,
        isEnabled: Bool, installedAt: Date, updatedAt: Date
    ) {
        let syncLogger = AppLogger(category: "SkillSync")

        // [T-icloud-cloud-overwrites-local-edits] Symmetric edit-window
        // guard. The SEND (upload) path defers a skill whose files were
        // touched within the last 60s (isSkillStable) so we never push a
        // half-written skill. The IMPORT (download) path had NO such guard:
        // while the user is actively editing, the locally-newer upload keeps
        // deferring (unstable) yet a STALE cloud record keeps importing every
        // cycle — and its ZIP-as-truth prune deletes the sibling files the
        // user just created (e.g. cookies.env vanishing in the debug log,
        // issue #41 "改完又被覆盖"). Mirror the upload gate here: if the local
        // skill dir has any file modified within the stability window, the
        // user is mid-edit — skip this import entirely (SKILL.md write AND
        // ZIP unpack/prune). A later cycle, once edits settle >60s, applies
        // genuine peer changes normally. A skill that doesn't exist locally
        // has no edit window and always applies (first download on a new
        // device).
        if skills.contains(where: { $0.id == skillId }), !isSkillStable(skillId) {
            syncLogger.info("[IMPORT] '\(skillId)' SKIP — local files modified within stability window (user mid-edit); deferring inbound apply to protect local edits")
            return
        }

        // [T-icloud-local-edit-clobber] Echo short circuit. Applying a record
        // rewrites SKILL.md (+ ZIP unpack), bumping file mtimes; the dirty
        // scanner then re-pushes the skill with the SAME updatedAt, every peer
        // applies + rewrites + re-pushes in turn, and the identical record
        // ping-pongs between devices forever. An inbound record whose
        // updatedAt matches the local row (±1s) and whose body matches the
        // local SKILL.md is that echo — same version, nothing to do.
        if let local = skills.first(where: { $0.id == skillId }),
           abs(local.updatedAt.timeIntervalSince(updatedAt)) <= 1,
           readSkillContent(skillId) == content {
            syncLogger.info("[IMPORT] '\(skillId)' SKIP — echo of the local version (same updatedAt + same body)")
            return
        }

        // First import metadata + SKILL.md (reuses existing importSkillFromSync)
        syncLogger.info("[IMPORT] '\(skillId)' writing SKILL.md (\(content.count) chars) and updating DB")
        let applied = importSkillFromSync(
            skillId: skillId, content: content, source: source,
            isEnabled: isEnabled, installedAt: installedAt, updatedAt: updatedAt
        )
        // [T-icloud-cloud-overwrites-local-edits] Local copy is newer — the
        // SKILL.md write was skipped above. Abort the ZIP unpack too, or the
        // "ZIP-as-truth" prune below would delete local bundled files that
        // the user just added/edited, against this stale remote record.
        guard applied else {
            syncLogger.info("[IMPORT] '\(skillId)' skipped ZIP unpack — local newer than remote record")
            return
        }

        // If ZIP asset is provided, extract bundled files
        guard let zipData, !zipData.isEmpty else {
            syncLogger.info("[IMPORT] '\(skillId)' complete — no bundled files (SKILL.md only)")
            return
        }
        do {
            let entries = try Self.readZipEntries(data: zipData)
            let bundledFiles = entries.filter { !$0.isDirectory && $0.name != "SKILL.md" && !$0.name.hasPrefix(".") }
            syncLogger.info("[IMPORT] '\(skillId)' unpacking ZIP: \(zipData.count) bytes, \(entries.count) entries total, \(bundledFiles.count) bundled files to extract")

            let skillDir = skillsDir.appendingPathComponent(skillId)

            // ZIP-as-truth pruning: every bundled file that exists locally
            // but isn't in the incoming ZIP must have been deleted on the
            // sender. Without this step the receiver kept stale bundled
            // files forever (the import only wrote new entries, never
            // removed obsolete ones), so a delete in scripts/ or
            // references/ on peer A would silently fail to propagate to
            // peer B. SKILL.md is excluded from this — it's written by
            // importSkillFromSync above.
            let zipPaths = Set(bundledFiles.map { $0.name })
            let localBundled = collectRelativePaths(in: skillDir).filter { $0 != "SKILL.md" }
            var prunedCount = 0
            for rel in localBundled where !zipPaths.contains(rel) {
                let libFile = skillDir.appendingPathComponent(rel)
                try? fm.removeItem(at: libFile)
                prunedCount += 1
                syncLogger.info("[IMPORT] '\(skillId)' pruned stale bundled file: \(rel)")
            }
            if prunedCount > 0 {
                syncLogger.info("[IMPORT] '\(skillId)' pruned \(prunedCount) local bundled file(s) missing from incoming ZIP")
            }

            var extractedCount = 0
            for entry in entries {
                guard !entry.isDirectory else { continue }
                let rel = entry.name
                if rel == "SKILL.md" { continue }   // already written by importSkillFromSync
                if rel.hasPrefix(".") { continue }

                // Write to Library skill dir
                let destFile = skillDir.appendingPathComponent(rel)
                try? fm.createDirectory(at: destFile.deletingLastPathComponent(), withIntermediateDirectories: true)
                try entry.data.write(to: destFile)

                extractedCount += 1
                syncLogger.info("[IMPORT] '\(skillId)' extracted: \(rel) (\(entry.data.count) bytes)")
            }

            syncLogger.info("[IMPORT] '\(skillId)' complete — \(extractedCount) bundled files extracted, \(prunedCount) pruned")
        } catch {
            syncLogger.error("[IMPORT] '\(skillId)' failed to unpack ZIP: \(error)")
        }
    }

    // MARK: - Minimal ZIP Writer

    /// Build a ZIP archive in memory from a list of (relativePath, data) pairs.
    /// Uses Store method (no compression) for simplicity and speed.
    static func buildZipArchive(files: [(relativePath: String, data: Data)]) -> Data {
        var archive = Data()
        var centralDirectory = Data()
        var offset: UInt32 = 0

        for file in files {
            let nameData = Data(file.relativePath.utf8)
            let nameLen = UInt16(nameData.count)
            let fileSize = UInt32(file.data.count)
            let crc = crc32(file.data)

            // Local file header
            var local = Data()
            local.appendU32(0x04034B50)           // signature
            local.appendU16(20)                   // version needed
            local.appendU16(0)                    // flags
            local.appendU16(0)                    // method: Store
            local.appendU16(0)                    // mod time
            local.appendU16(0)                    // mod date
            local.appendU32(crc)                  // CRC-32
            local.appendU32(fileSize)             // compressed size
            local.appendU32(fileSize)             // uncompressed size
            local.appendU16(nameLen)              // file name length
            local.appendU16(0)                    // extra field length
            local.append(nameData)
            local.append(file.data)

            // Central directory entry
            var cd = Data()
            cd.appendU32(0x02014B50)              // signature
            cd.appendU16(20)                      // version made by
            cd.appendU16(20)                      // version needed
            cd.appendU16(0)                       // flags
            cd.appendU16(0)                       // method: Store
            cd.appendU16(0)                       // mod time
            cd.appendU16(0)                       // mod date
            cd.appendU32(crc)                     // CRC-32
            cd.appendU32(fileSize)                // compressed size
            cd.appendU32(fileSize)                // uncompressed size
            cd.appendU16(nameLen)                 // file name length
            cd.appendU16(0)                       // extra field length
            cd.appendU16(0)                       // comment length
            cd.appendU16(0)                       // disk number start
            cd.appendU16(0)                       // internal attributes
            cd.appendU32(0)                       // external attributes
            cd.appendU32(offset)                  // local header offset

            cd.append(nameData)

            archive.append(local)
            centralDirectory.append(cd)
            offset += UInt32(local.count)
        }

        let cdOffset = offset
        let cdSize = UInt32(centralDirectory.count)
        archive.append(centralDirectory)

        // End of central directory
        var eocd = Data()
        eocd.appendU32(0x06054B50)               // signature
        eocd.appendU16(0)                        // disk number
        eocd.appendU16(0)                        // disk with CD
        eocd.appendU16(UInt16(files.count))      // entries on disk
        eocd.appendU16(UInt16(files.count))      // total entries
        eocd.appendU32(cdSize)                   // CD size
        eocd.appendU32(cdOffset)                 // CD offset
        eocd.appendU16(0)                        // comment length
        archive.append(eocd)

        return archive
    }

    /// CRC-32 (ISO 3309 / ITU-T V.42)
    private static func crc32(_ data: Data) -> UInt32 {
        var crc: UInt32 = 0xFFFFFFFF
        for byte in data {
            crc ^= UInt32(byte)
            for _ in 0..<8 {
                crc = (crc >> 1) ^ (crc & 1 != 0 ? 0xEDB88320 : 0)
            }
        }
        return crc ^ 0xFFFFFFFF
    }
}

private extension Data {
    mutating func appendU16(_ value: UInt16) {
        var v = value.littleEndian
        append(Data(bytes: &v, count: 2))
    }
    mutating func appendU32(_ value: UInt32) {
        var v = value.littleEndian
        append(Data(bytes: &v, count: 4))
    }
}

// MARK: - Minimal ZIP Reader (in-memory)

extension SkillStore {
    struct ZipEntry {
        let name: String
        let isDirectory: Bool
        let data: Data
    }

    static func readZipEntries(data: Data) throws -> [ZipEntry] {
        guard data.count >= 22 else { throw SkillError.invalidArchive }

        var eocdOffset = -1
        let searchStart = max(0, data.count - 65557)
        for i in stride(from: data.count - 22, through: searchStart, by: -1) {
            if data[i] == 0x50 && data[i+1] == 0x4B && data[i+2] == 0x05 && data[i+3] == 0x06 {
                eocdOffset = i
                break
            }
        }
        guard eocdOffset >= 0 else { throw SkillError.invalidArchive }

        let entryCount = readU16(data, at: eocdOffset + 10)
        let cdOffset = Int(readU32(data, at: eocdOffset + 16))

        var entries: [ZipEntry] = []
        var pos = cdOffset

        for _ in 0..<entryCount {
            guard pos + 46 <= data.count else { break }
            let sig = readU32(data, at: pos)
            guard sig == 0x02014B50 else { break }

            let method = readU16(data, at: pos + 10)
            let compSize = Int(readU32(data, at: pos + 20))
            let uncompSize = Int(readU32(data, at: pos + 24))
            let nameLen = Int(readU16(data, at: pos + 28))
            let extraLen = Int(readU16(data, at: pos + 30))
            let commentLen = Int(readU16(data, at: pos + 32))
            let localOffset = Int(readU32(data, at: pos + 42))

            let nameData = data[pos+46 ..< pos+46+nameLen]
            let name = String(data: nameData, encoding: .utf8) ?? ""

            pos += 46 + nameLen + extraLen + commentLen

            let isDir = name.hasSuffix("/")

            guard localOffset + 30 <= data.count else { continue }
            let localNameLen = Int(readU16(data, at: localOffset + 26))
            let localExtraLen = Int(readU16(data, at: localOffset + 28))
            let dataStart = localOffset + 30 + localNameLen + localExtraLen

            guard dataStart + compSize <= data.count else { continue }
            let compData = data[dataStart ..< dataStart + compSize]

            let entryData: Data
            if isDir || uncompSize == 0 {
                entryData = Data()
            } else if method == 0 {
                entryData = Data(compData)
            } else if method == 8 {
                guard let decompressed = decompress(Data(compData), expectedSize: uncompSize) else { continue }
                entryData = decompressed
            } else {
                continue
            }

            entries.append(ZipEntry(name: name, isDirectory: isDir, data: entryData))
        }

        return entries
    }

    private static func readU16(_ data: Data, at offset: Int) -> UInt16 {
        UInt16(data[offset]) | (UInt16(data[offset + 1]) << 8)
    }

    private static func readU32(_ data: Data, at offset: Int) -> UInt32 {
        UInt32(data[offset]) |
        (UInt32(data[offset + 1]) << 8) |
        (UInt32(data[offset + 2]) << 16) |
        (UInt32(data[offset + 3]) << 24)
    }

    private static func decompress(_ data: Data, expectedSize: Int) -> Data? {
        guard expectedSize > 0 else { return Data() }
        var decompressed = Data(count: expectedSize)
        let result = decompressed.withUnsafeMutableBytes { destPtr -> Int in
            data.withUnsafeBytes { srcPtr -> Int in
                compression_decode_buffer(
                    destPtr.baseAddress!.assumingMemoryBound(to: UInt8.self),
                    expectedSize,
                    srcPtr.baseAddress!.assumingMemoryBound(to: UInt8.self),
                    data.count,
                    nil,
                    COMPRESSION_ZLIB
                )
            }
        }
        guard result > 0 else { return nil }
        decompressed.count = result
        return decompressed
    }
}
