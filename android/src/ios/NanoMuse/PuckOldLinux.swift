//
//  PuckOldLinux.swift
//  Puck
//
//  Earlier versions brought a Linux system along, in Documents/alpine-rootfs. Nothing runs it any more,
//  and nothing in it is touched on its own: a person may keep keys and passwords there. The page
//  *Storage* names it as long as it is there, copies the person's own files out of it, and deletes it.
//
//  How it is stored: the files lie under `data/`. A symbolic link made inside is an ordinary file
//  that holds the address, and `meta.db` says that it is a link. The links the app made are real ones.
//

import SQLite3
import SwiftUI

struct PuckOldLinux {
    enum Trouble: Error, Equatable { case noRoom }
    struct Copied: Equatable { var folder: URL; var files = 0; var left = 0 }

    static var system: URL {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("alpine-rootfs", isDirectory: true)
    }

    var documents = system.deletingLastPathComponent()
    var room: (URL) -> Int64? = { try? $0.resourceValues(forKeys: [.volumeAvailableCapacityForImportantUsageKey]).volumeAvailableCapacityForImportantUsage }

    private var fm: FileManager { .default }
    private var data: URL { documents.appendingPathComponent("alpine-rootfs/data", isDirectory: true) }

    /// The system and what an interrupted installation or update of it left beside it.
    var parts: [URL] {
        ((try? fm.contentsOfDirectory(at: documents, includingPropertiesForKeys: nil)) ?? []).filter { url in
            let name = url.lastPathComponent
            return name == "alpine-rootfs" || name.hasPrefix("alpine-rootfs-") || name.hasPrefix(".alpine-rootfs-")
        }
    }

    var size: Int64 { parts.reduce(0) { sum, part in sum + files(in: part).reduce(0) { $0 + size(of: $1) } } }

    /// What a person put there: the home folders, and what lies under /var/minis itself and is not a link to the app's folders.
    /// Links are left out, wherever they lead. `left` counts them.
    func own() -> (files: [String], size: Int64, left: Int) {
        let special = self.special
        var found: [String] = [], size: Int64 = 0, left = 0
        for home in ["root", "home", "var/minis"] {
            let top = data.appendingPathComponent(home, isDirectory: true)
            guard kind(top) == S_IFDIR else { continue }
            for url in files(in: top) {
                let path = home + String(url.path.dropFirst(top.path.count))
                if path == "root/.ashrc" { continue } // came with the system
                // the app's own links to its folders say nothing about the person's files
                if kind(url) == S_IFLNK { left += home == "var/minis" ? 0 : 1; continue }
                if special.contains(path) { left += 1; continue }
                found.append(path)
                size += self.size(of: url)
            }
        }
        return (found.sorted(), size, left)
    }

    /// Copies the person's files to `<shared>/Linux`, or `Linux 2` when that is taken. The folder appears
    /// when everything is in it. A file that cannot be read is counted and left out.
    func copy(to shared: URL, copyOne: (URL, URL) throws -> Void = { try FileManager.default.copyItem(at: $0, to: $1) }) throws -> Copied {
        let own = own()
        try fm.createDirectory(at: shared, withIntermediateDirectories: true)
        // some air: the phone needs room for itself too
        if let free = room(shared), free < own.size + 50_000_000 { throw Trouble.noRoom }
        let draft = try fm.url(for: .itemReplacementDirectory, in: .userDomainMask, appropriateFor: shared, create: true)
        defer { try? fm.removeItem(at: draft) }
        let folder = draft.appendingPathComponent("Linux", isDirectory: true)
        try fm.createDirectory(at: folder, withIntermediateDirectories: true)
        var done = Copied(folder: folder, left: own.left)
        for path in own.files {
            try Task.checkCancellation()
            let to = folder.appendingPathComponent(path)
            do {
                try fm.createDirectory(at: to.deletingLastPathComponent(), withIntermediateDirectories: true)
                try copyOne(data.appendingPathComponent(path), to)
                done.files += 1
            } catch where Self.isFull(error) {
                throw Trouble.noRoom
            } catch {
                try? fm.removeItem(at: to)
                done.left += 1
            }
        }
        try Task.checkCancellation()
        var number = 1
        repeat {
            done.folder = shared.appendingPathComponent(number == 1 ? "Linux" : "Linux \(number)", isDirectory: true)
            number += 1
        } while kind(done.folder) != nil
        try fm.moveItem(at: folder, to: done.folder)
        return done
    }

    /// Deletes the whole system. False when something of it is still there.
    func delete(whole: (URL) throws -> Void = { try FileManager.default.removeItem(at: $0) }) -> Bool {
        for part in parts where (try? whole(part)) == nil { dismantle(part) }
        return parts.isEmpty
    }

    /// A tree nested too deeply has paths no call takes. Each folder is moved to the top before it is emptied.
    private func dismantle(_ top: URL) {
        let hold = documents.appendingPathComponent(".alpine-rootfs-" + UUID().uuidString, isDirectory: true)
        try? fm.createDirectory(at: hold, withIntermediateDirectories: true)
        var number = 0, folders: [URL] = []
        func take(_ url: URL) {
            number += 1
            let to = hold.appendingPathComponent("\(number)", isDirectory: true)
            if (try? fm.moveItem(at: url, to: to)) != nil { folders.append(to) }
        }
        take(top)
        while let folder = folders.popLast() {
            for name in (try? fm.contentsOfDirectory(atPath: folder.path)) ?? [] {
                let url = folder.appendingPathComponent(name)
                if kind(url) == S_IFDIR { take(url) } else { try? fm.removeItem(at: url) }
            }
            try? fm.removeItem(at: folder)
        }
        try? fm.removeItem(at: hold)
    }

    // MARK: Reading it

    /// Every file and link below, not followed and with the hidden ones.
    private func files(in folder: URL) -> [URL] {
        guard kind(folder) == S_IFDIR, let names = fm.enumerator(atPath: folder.path) else { return [] }
        return names.compactMap { $0 as? String }.map { folder.appendingPathComponent($0) }.filter { kind($0) != S_IFDIR }
    }

    private func kind(_ url: URL) -> mode_t? {
        var info = stat()
        return lstat(url.path, &info) == 0 ? info.st_mode & S_IFMT : nil
    }

    private func size(of url: URL) -> Int64 {
        var info = stat()
        return lstat(url.path, &info) == 0 ? Int64(info.st_size) : 0
    }

    /// The files that stand for something else inside: links, pipes, devices.
    private var special: Set<String> {
        var db: OpaquePointer?
        defer { sqlite3_close(db) }
        guard sqlite3_open_v2(documents.appendingPathComponent("alpine-rootfs/meta.db").path, &db, SQLITE_OPEN_READONLY, nil) == SQLITE_OK else { return [] }
        var row: OpaquePointer?
        defer { sqlite3_finalize(row) }
        guard sqlite3_prepare_v2(db, "select p.path, s.stat from paths p join stats s on s.inode = p.inode", -1, &row, nil) == SQLITE_OK else { return [] }
        var found: Set<String> = []
        while sqlite3_step(row) == SQLITE_ROW {
            guard let path = sqlite3_column_blob(row, 0), let info = sqlite3_column_blob(row, 1), sqlite3_column_bytes(row, 1) >= 4 else { continue }
            let mode = mode_t(truncatingIfNeeded: UInt32(littleEndian: info.loadUnaligned(as: UInt32.self))) & S_IFMT
            guard mode != S_IFREG, mode != S_IFDIR else { continue }
            let name = String(decoding: UnsafeRawBufferPointer(start: path, count: Int(sqlite3_column_bytes(row, 0))), as: UTF8.self)
            found.insert(String(name.drop { $0 == "/" }))
        }
        return found
    }

    private static func isFull(_ error: Error) -> Bool {
        let error = error as NSError
        return (error.domain == NSCocoaErrorDomain && error.code == NSFileWriteOutOfSpaceError)
            || (error.domain == NSPOSIXErrorDomain && error.code == Int(ENOSPC))
            || (error.userInfo[NSUnderlyingErrorKey] as? Error).map(isFull) == true
    }
}

// MARK: - On the page Storage

/// Nothing when there is no old system on this iPhone.
struct PuckOldLinuxSection: View {
    struct Found: Equatable { var own: Int; var ownSize: Int64; var size: Int64 }
    @State private var found: Found?

    var body: some View {
        Group {
            if let found {
                Section {
                    NavigationLink {
                        PuckOldLinuxView(found: found) { await look() }
                    } label: {
                        LabeledContent(found.own > 0 ? AppLocalized("Files from the old Linux") : AppLocalized("The old Linux"),
                                       value: PuckOldLinuxView.words(found.own > 0 ? found.ownSize : found.size))
                    }
                } footer: {
                    Text(AppLocalized("Left from an earlier version. Nothing uses it any more."))
                }
            }
        }
        .task { await look() }
    }

    private func look() async {
        found = await Task.detached { () -> Found? in
            let linux = PuckOldLinux(), own = linux.own(), size = linux.size
            return size == 0 ? nil : Found(own: own.files.count, ownSize: own.size, size: size)
        }.value
    }
}

private struct PuckOldLinuxView: View {
    var found: PuckOldLinuxSection.Found
    var changed: () async -> Void

    @State private var copying: Task<Void, Never>?
    @State private var deleting = false
    @State private var asks = false
    @State private var said: String?
    @Environment(\.dismiss) private var dismiss

    static func words(_ size: Int64) -> String { ByteCountFormatter.string(fromByteCount: size, countStyle: .file) }

    var body: some View {
        Form {
            Section {
                if found.own > 0 {
                    Text(AppLocalized("Earlier versions of Puck had a Linux system on this iPhone. Files of your own are still in it."))
                    LabeledContent(AppLocalized("Your own files"), value: Self.words(found.ownSize))
                } else {
                    Text(AppLocalized("Earlier versions of Puck had a Linux system on this iPhone. Nothing was found in your personal folders (/root, /home and /var/minis)."))
                }
                LabeledContent(AppLocalized("The whole system"), value: Self.words(found.size))
            } footer: {
                if let said { Text(said) }
            }
            if found.own > 0 {
                Section {
                    if copying == nil {
                        Button(AppLocalized("Copy to the Files app"), action: copy).disabled(deleting)
                    } else {
                        HStack {
                            ProgressView().accessibilityHidden(true)
                            Text(AppLocalized("Copying…"))
                            Spacer()
                            Button(AppLocalized("Cancel")) { copying?.cancel() }
                        }
                    }
                } footer: {
                    Text(AppLocalized("Copies them into the folder Linux, in the Files app under Puck. The originals stay. From then on they are part of Puck's backups too, also keys and passwords among them. Puck on your server only sees a file when you attach it."))
                }
            }
            Section {
                Button(role: .destructive) { asks = true } label: {
                    if deleting { ProgressView().accessibilityLabel(AppLocalized("Deleting…")) } else { Text(AppLocalized("Delete the old Linux")) }
                }
                .disabled(copying != nil || deleting)
            }
        }
        .navigationTitle(found.own > 0 ? AppLocalized("Files from the old Linux") : AppLocalized("The old Linux"))
        .navigationBarTitleDisplayMode(.inline)
        .onDisappear { copying?.cancel() }
        .alert(AppLocalized("Delete the old Linux?"), isPresented: $asks) {
            Button(AppLocalized("Delete"), role: .destructive, action: delete)
            Button(AppLocalized("Cancel"), role: .cancel) {}
        } message: {
            Text(AppLocalized("Everything in it is deleted, also files of your own in any of its folders. This cannot be undone."))
        }
    }

    private func say(_ words: String) {
        said = words
        UIAccessibility.post(notification: .announcement, argument: words)
    }

    private func copy() {
        said = nil
        copying = Task {
            let work = Task.detached { try PuckOldLinux().copy(to: AIChatViewModel.minisSharedPersistentDir) }
            do {
                let done = try await withTaskCancellationHandler { try await work.value } onCancel: { work.cancel() }
                var words = String(format: AppLocalized("Copied to the folder %@."), done.folder.lastPathComponent)
                if done.left > 0 { words += " " + String(format: AppLocalized("Left out, because they are links or cannot be read: %lld."), done.left) }
                say(words)
            } catch is CancellationError {
                say(AppLocalized("Cancelled. Nothing was copied."))
            } catch PuckOldLinux.Trouble.noRoom {
                say(AppLocalized("There is not enough room on this iPhone. Nothing was copied."))
            } catch {
                say(AppLocalized("That did not work. Nothing was copied."))
            }
            copying = nil
        }
    }

    private func delete() {
        deleting = true
        Task {
            let gone = await Task.detached { PuckOldLinux().delete() }.value
            deleting = false
            await changed()
            if gone { dismiss() } else { say(AppLocalized("Not everything could be deleted. Try it again after a restart of the iPhone.")) }
        }
    }
}
