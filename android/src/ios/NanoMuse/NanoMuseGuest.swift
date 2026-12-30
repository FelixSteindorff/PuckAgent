//
//  NanoMuseGuest.swift
//  nanoMuse
//
//  Whether the Linux system in the app can start a shell. It is asked once per launch, before the
//  first command. A system that cannot is laid out again from the app (RootfsManager.repairBase),
//  and if that does not help it is replaced at the next start; what the person has in /root and
//  /var/minis moves along. Commands that fail to start name the reason.
//

import Foundation

enum NanoMuseGuest {
    private static let logger = AppLogger(category: "NanoMuseGuest")
    private static let lock = NSLock()
    nonisolated(unsafe) private static var checked = false
    private static let replaceKey = "nanomuse.guest.replace"
    private static let replacedKey = "nanomuse.guest.replaced_at"

    /// Set when a repair did not help; RootfsManager.installIfNeeded reads and clears it.
    static var wantsNewSystem: Bool {
        get { UserDefaults.standard.bool(forKey: replaceKey) }
        set { UserDefaults.standard.set(newValue, forKey: replaceKey) }
    }

    /// Call from a background thread, on a booted system.
    static func checkOnce() {
        lock.lock()
        defer { lock.unlock() }
        guard !checked, ISHKernel.shared.isBooted else { return }
        checked = true
        guard let problem = problem() else { return }
        logger.warning("[Guest] no shell: \(problem)")
        do {
            let changed = try RootfsManager.shared.repairBase()
            logger.info("[Guest] repaired \(changed) file(s) and row(s)")
        } catch {
            logger.error("[Guest] repair failed: \(error.localizedDescription)")
        }
        // the running system may still remember the state from before for a moment
        var left = ""
        for pause in [0.0, 0.3, 0.7, 1.5] {
            Thread.sleep(forTimeInterval: pause)
            guard let found = Self.problem() else {
                logger.info("[Guest] shell starts again")
                return
            }
            left = found
        }
        logger.error("[Guest] still no shell: \(left)")
        replaceNextTime()
    }

    /// The installed system could not be mounted at all: puts a new one in its place and boots that.
    static func bootAnew() throws -> Int32 {
        logger.error("[Guest] could not be mounted, replacing it")
        wantsNewSystem = true
        try RootfsManager.shared.installIfNeeded()
        return Int32(ISHKernel.shared.boot(withRootPath: RootfsManager.shared.rootfsPath.path))
    }

    /// At most once a day: if a new system does not help either, the reason is another one.
    private static func replaceNextTime() {
        let defaults = UserDefaults.standard
        let now = Date().timeIntervalSince1970
        guard now - defaults.double(forKey: replacedKey) > 86_400 else { return }
        defaults.set(now, forKey: replacedKey)
        wantsNewSystem = true
    }

    /// nil: a shell starts and runs a program.
    private static func problem() -> String? {
        let result = ISHShellExecutor.executeCommandSync("/bin/busybox true && echo ready", timeout: 10, lineCallback: nil)
        if result.output.contains("ready") { return nil }
        if result.error != .none { return "error \(result.error.rawValue), guest error \(ISHShellExecutor.lastStartError)" }
        return "exit code \(result.exitCode): \(result.errorOutput.prefix(200))"
    }

    /// What the agent reads when a command did not start.
    static func startFailure(_ what: String) -> String {
        var text = "Error: \(what). The Linux system inside the app could not start it (guest error \(ISHShellExecutor.lastStartError)). "
            + "Trying the same again does not help."
        if wantsNewSystem {
            text += " The app replaces that system when it is closed and opened again; tell the user so."
        }
        return text + " Tool servers work without it: run `minis-mcp-cli …` as a command of its own, without pipes or other commands."
    }
}
