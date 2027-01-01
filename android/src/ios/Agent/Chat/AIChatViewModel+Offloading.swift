import Foundation
import ImageIO
import UIKit

private let logger = AppLogger(category: "AIChatVM")

// MARK: - Context Window Offloading

extension AIChatViewModel {

    // MARK: - Context Window Offloading

    /// Decode the pixel dimensions of an image blob without fully decoding it.
    /// Returns (width, height) or nil on failure.
    private static func imagePixelSize(_ data: Data) -> (Int, Int)? {
        guard let src = CGImageSourceCreateWithData(data as CFData, nil),
              let props = CGImageSourceCopyPropertiesAtIndex(src, 0, nil) as? [CFString: Any],
              let w = props[kCGImagePropertyPixelWidth] as? Int,
              let h = props[kCGImagePropertyPixelHeight] as? Int else { return nil }
        return (w, h)
    }

    private static let byteFormatter: ByteCountFormatter = {
        let f = ByteCountFormatter()
        f.countStyle = .file
        f.allowedUnits = [.useKB, .useMB]
        return f
    }()

    /// Build the text placeholder that replaces an image omitted from the
    /// sent context. Dimensions + byte size give the model enough semantic
    /// context to recognize the image from memory, and the path hints let
    /// it re-fetch the bytes via `read_image` when needed.
    ///
    /// Two forms:
    /// - Stable original (no snapshot needed): `originalPath` set,
    ///   `snapshotPath` nil.
    /// - Volatile original (snapshot written as fallback): both set.
    static func imagePlaceholderText(
        data: Data,
        originalPath: String?,
        snapshotPath: String?
    ) -> String {
        let size = byteFormatter.string(fromByteCount: Int64(data.count))
        let dims: String
        if let (w, h) = imagePixelSize(data) { dims = "\(w)×\(h), \(size)" }
        else { dims = size }

        switch (originalPath, snapshotPath) {
        case let (orig?, snap?):
            return "[image omitted to save context — \(dims) — original: \(orig); snapshot: \(snap), use read_image on snapshot if original is unavailable]"
        case let (orig?, nil):
            return "[image omitted to save context — \(dims) — original: \(orig), use read_image to view again]"
        case let (nil, snap?):
            return "[image omitted to save context — \(dims) — saved to \(snap), use read_image to view again]"
        case (nil, nil):
            return "[image omitted to save context — \(dims)]"
        }
    }

    /// Remove persistent minis data for a given session.
    private func cleanupMinis(for sid: String) {
        let fm = FileManager.default
        let persistDir = Self.minisPersistentBase.appendingPathComponent(sid, isDirectory: true)
        try? fm.removeItem(at: persistDir)
    }

    /// Sync a single minis subdirectory bidirectionally between persistent storage and iSH-visible path.
    /// One-time migration: moves old `Library/MinisChat/offloads/<sid>/` to
    /// `Library/MinisChat/minis/<sid>/offloads/`.
    func migrateOffloadsIfNeeded(for sid: String) {
        let fm = FileManager.default
        let lib = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask).first!
        let oldDir = lib.appendingPathComponent("MinisChat/offloads/\(sid)", isDirectory: true)
        guard fm.fileExists(atPath: oldDir.path) else { return }

        let newDir = Self.minisOffloadsPersistentDir(for: sid)
        try? fm.createDirectory(at: newDir, withIntermediateDirectories: true)

        // Move each file from old location to new
        if let files = try? fm.contentsOfDirectory(atPath: oldDir.path) {
            for file in files {
                let src = oldDir.appendingPathComponent(file)
                let dst = newDir.appendingPathComponent(file)
                try? fm.moveItem(at: src, to: dst)
            }
        }

        // Remove old directory
        try? fm.removeItem(at: oldDir)
        logger.info("Migrated offloads for session \(sid) to new minis path")
    }

    /// Points the links the file browser goes through at this chat's folders.
    func mountMinis(for sid: String) {
        // Run symlink setup off the main thread so opening a side chat never blocks UI rendering
        // on FileManager / lstat / resolvingSymlinksInPath I/O.
        Task.detached(priority: .userInitiated) {
            Self.ensureMinisSymlinksOffMain(for: sid)
        }
    }

    /// [T-ish-container-identity GH#99] One-shot per launch: detect an iOS
    /// data-container migration (the UUID rotates on EVERY app update /
    /// reinstall; contents migrate). All /var/minis symlinks carry absolute
    /// paths from the previous container, so right after an update — before
    /// the first session mounts and re-points them — the shell sees dangling
    /// links / empty dirs, which users read as data loss. Log the migration
    /// explicitly so that window is diagnosable from the log alone.
    private nonisolated static let containerMigrationLock = NSLock()
    private nonisolated(unsafe) static var containerMigrationChecked = false
    private nonisolated static func noteContainerMigrationIfNeeded() {
        containerMigrationLock.lock()
        let already = containerMigrationChecked
        containerMigrationChecked = true
        containerMigrationLock.unlock()
        guard !already else { return }
        let current = URL(fileURLWithPath: NSHomeDirectory()).lastPathComponent
        let key = "lastKnownDataContainerUUID"
        let previous = UserDefaults.standard.string(forKey: key)
        if let previous, previous != current {
            AppLogger(category: "MinisSymlink").warning("[MinisSymlink] Data container migrated \(previous.prefix(8))… → \(current.prefix(8))… (normal after an app update; contents were migrated by iOS). Session symlinks will be re-pointed as sessions mount.")
        }
        if previous != current {
            UserDefaults.standard.set(current, forKey: key)
        }
    }

    /// Create the symlinks the file browser reaches a chat's directories through.
    private nonisolated static func ensureMinisSymlinksOffMain(for sid: String) {
        let fm = FileManager.default
        let dataPath = PuckPhonePaths.root
        Self.noteContainerMigrationIfNeeded()

        // Ensure /var/minis/ exists in data/
        let minisDataDir = dataPath.appendingPathComponent("var/minis")
        try? fm.createDirectory(at: minisDataDir, withIntermediateDirectories: true)

        let mappings: [(persistDir: URL, linuxDir: String)] = [
            (Self.minisOffloadsPersistentDir(for: sid), Self.minisOffloadsLinuxDir),
            (Self.minisAttachmentsPersistentDir(for: sid), Self.minisAttachmentsLinuxDir),
            (Self.minisWorkspacePersistentDir(for: sid), Self.minisWorkspaceLinuxDir),
            (Self.minisBrowserPersistentDir(for: sid), Self.minisBrowserLinuxDir),
            (Self.minisMemoryPersistentDir, Self.minisMemoryLinuxDir),
            (Self.minisSkillsPersistentDir, Self.minisSkillsLinuxDir),
            (Self.minisSharedPersistentDir, Self.minisSharedLinuxDir),
            (Self.minisMcpServersPersistentDir, Self.minisMcpServersLinuxDir),
        ]

        for (persistDir, linuxDir) in mappings {
            try? fm.createDirectory(at: persistDir, withIntermediateDirectories: true)
            let hostPath = dataPath.appendingPathComponent(String(linuxDir.dropFirst()))

            var lstatBuf = stat()
            let exists = lstat(hostPath.path, &lstatBuf) == 0

            if exists && (lstatBuf.st_mode & S_IFMT) == S_IFLNK {
                // Already a symlink — check if target is correct.
                // Use resolvingSymlinksInPath on both sides to normalize aliases
                // (e.g. GroupContainersAlias vs "Group Containers" on iOS).
                let resolved = hostPath.resolvingSymlinksInPath().standardized.path
                let expected = persistDir.resolvingSymlinksInPath().standardized.path
                if resolved == expected { continue }
                logger.info("[MinisSymlink] \(linuxDir): stale symlink (-> \(resolved), want \(expected)), replacing")
                unlink(hostPath.path)
            } else if exists && (lstatBuf.st_mode & S_IFMT) == S_IFDIR {
                // Real directory found where a symlink should be.
                // Migrate any existing content to the persistent directory,
                // then remove the real directory so we can create a symlink.
                // This handles the case where the directory was created before
                // the persistent storage location changed (e.g. shared -> App Group).
                var moved = 0, skipped = 0
                if let contents = try? fm.contentsOfDirectory(at: hostPath, includingPropertiesForKeys: nil) {
                    for item in contents {
                        let dest = persistDir.appendingPathComponent(item.lastPathComponent)
                        if !fm.fileExists(atPath: dest.path) {
                            do {
                                try fm.moveItem(at: item, to: dest)
                                moved += 1
                            } catch {
                                logger.error("[MinisSymlink] \(linuxDir): migrate FAILED for \(item.lastPathComponent): \(error.localizedDescription)")
                            }
                        } else {
                            skipped += 1
                        }
                    }
                }
                logger.info("[MinisSymlink] \(linuxDir): real dir -> persistDir migration, moved=\(moved) skipped(existing)=\(skipped)")
                try? fm.removeItem(at: hostPath)
            } else if exists {
                // Regular file — unexpected, remove
                logger.info("[MinisSymlink] \(linuxDir): unexpected regular file at \(hostPath.path), removing")
                unlink(hostPath.path)
            }

            // Create symlink
            do {
                try fm.createSymbolicLink(at: hostPath, withDestinationURL: persistDir)
                logger.info("[MinisSymlink] \(linuxDir): symlink created -> \(persistDir.path)")
            } catch {
                logger.error("[MinisSymlink] \(linuxDir): createSymbolicLink FAILED: \(error.localizedDescription)")
            }
        }

        // Ensure user-mounted external folders are symlinked too.
        Self.refreshMountedFolderSymlinks()
    }

    /// Create/refresh `/var/minis/mounts/<name>` symlinks for every entry in
    /// `MountedFoldersManager`. Removes stale symlinks whose mounts were deleted.
    ///
    /// Called from:
    ///   - `ensureMinisSymlinks` on each session mount
    ///   - `MountedFoldersManager` after add/rename/remove
    ///   - App launch after `activateAll`
    ///
    /// Safe to call before the iSH kernel is booted — writes only into `data/`.
    ///
    /// **Must not do filesystem work on the main thread.** A mount's resolved
    /// `target` can be a network- or FileProvider-backed volume (SMB share,
    /// iCloud Drive vault). Any path-resolving call on such a URL —
    /// `resolvingSymlinksInPath()`, `appendingPathComponent` on a `file:` URL,
    /// `resourceValues(forKeys:)` — becomes a `getattrlist(2)` that traps into
    /// a synchronous XPC round-trip to the owning provider. When the volume is
    /// slow or unreachable that parks the calling thread indefinitely; doing it
    /// on the main thread from the launch `.onAppear` tripped the 10s
    /// `scene-update` watchdog and iOS SIGKILLed the app (0x8BADF00D).
    /// So: snapshot the manager state on the main actor (cheap dictionary
    /// reads only), then do every filesystem touch on a detached task.
    nonisolated static func refreshMountedFolderSymlinks() {
        if Thread.isMainThread {
            let snapshot = MainActor.assumeIsolated { mountedFolderSymlinkSnapshot() }
            Task.detached(priority: .utility) {
                performMountedFolderSymlinkRefresh(snapshot: snapshot)
            }
        } else {
            Task.detached(priority: .utility) {
                let snapshot = await MainActor.run { mountedFolderSymlinkSnapshot() }
                performMountedFolderSymlinkRefresh(snapshot: snapshot)
            }
        }
    }

    /// One mount's desired symlink state, captured on the main actor.
    /// `target` is nil for entries that failed activation (stale bookmark,
    /// permission denied, contents unavailable) — those get their leftover
    /// symlink removed so FileBrowserView doesn't show a broken entry.
    struct MountedFolderSymlinkSpec: Sendable {
        let name: String
        let targetPath: String?
    }

    /// Cheap main-actor snapshot: reads `entries` and the `activeURLs`
    /// dictionary. Deliberately does **no** filesystem I/O — `url.path` is a
    /// pure string accessor, unlike `resolvingSymlinksInPath()`.
    @MainActor
    private static func mountedFolderSymlinkSnapshot() -> [MountedFolderSymlinkSpec] {
        let manager = MountedFoldersManager.shared
        return manager.entries.map { entry in
            MountedFolderSymlinkSpec(
                name: entry.name,
                targetPath: manager.resolvedURL(for: entry.id)?.path
            )
        }
    }

    /// Reconcile `/var/minis/mounts/<name>` against `snapshot`. Runs entirely
    /// off the main thread — see `refreshMountedFolderSymlinks` for why.
    nonisolated private static func performMountedFolderSymlinkRefresh(
        snapshot: [MountedFolderSymlinkSpec]
    ) {
        let fm = FileManager.default
        let dataPath = PuckPhonePaths.root
        let mountsDir = dataPath.appendingPathComponent("var/minis/mounts", isDirectory: true)
        try? fm.createDirectory(at: mountsDir, withIntermediateDirectories: true)

        let desiredNames = Set(snapshot.map(\.name))

        // 1. Remove symlinks for mounts that no longer exist.
        if let existing = try? fm.contentsOfDirectory(atPath: mountsDir.path) {
            for entry in existing where !desiredNames.contains(entry) {
                let stalePath = mountsDir.appendingPathComponent(entry)
                var buf = stat()
                if lstat(stalePath.path, &buf) == 0,
                   (buf.st_mode & S_IFMT) == S_IFLNK {
                    unlink(stalePath.path)
                }
            }
        }

        // 2. Create or fix symlinks for active mounts.
        for spec in snapshot {
            let link = mountsDir.appendingPathComponent(spec.name)
            guard let targetPath = spec.targetPath else {
                // Inactive (stale/denied) — remove any leftover symlink so the
                // user doesn't see a broken entry in FileBrowserView.
                var buf = stat()
                if lstat(link.path, &buf) == 0 { unlink(link.path) }
                continue
            }

            var buf = stat()
            let exists = lstat(link.path, &buf) == 0
            if exists && (buf.st_mode & S_IFMT) == S_IFLNK {
                // Compare the symlink's *stored* destination rather than
                // resolving both sides. `destinationOfSymbolicLink` is a plain
                // readlink(2) against the local fakefs — it never touches the
                // mount's backing volume, so an unreachable SMB/FileProvider
                // target can't stall us here. The previous
                // `resolvingSymlinksInPath()` comparison on both sides was the
                // watchdog-kill site. We write the link with `target.path`
                // below, so a byte-equal destination means it's already correct.
                let current = try? fm.destinationOfSymbolicLink(atPath: link.path)
                if current == targetPath { continue }
                unlink(link.path)
            } else if exists {
                // Non-symlink in the way — unexpected, remove.
                unlink(link.path)
            }
            try? fm.createSymbolicLink(
                atPath: link.path,
                withDestinationPath: targetPath
            )
        }
    }

    /// Save an attachment (image, media) to the session's persistent attachments directory.
    /// With bind mounts, writing to persistent storage is automatically visible to iSH.
    /// Returns a `minis://attachments/<filename>` URL string, or nil on failure.
    func saveAttachment(_ data: Data, filename: String) -> String? {
        let fm = FileManager.default
        let sid = sessionId ?? "unknown"

        // Write to persistent storage (bind-mounted, so iSH sees it automatically)
        let persistDir = Self.minisAttachmentsPersistentDir(for: sid)
        try? fm.createDirectory(at: persistDir, withIntermediateDirectories: true)

        let persistPath = persistDir.appendingPathComponent(filename)
        guard (try? data.write(to: persistPath)) != nil else { return nil }

        let encoded = filename.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? filename
        return "minis://attachments/\(encoded)"
    }

}
