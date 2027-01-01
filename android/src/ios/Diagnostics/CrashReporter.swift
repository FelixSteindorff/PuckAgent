import Foundation
import MachO
import MetricKit
import UIKit
import os

private let logger = AppLogger(category: "CrashReporter")

final class CrashReporter: NSObject, MXMetricManagerSubscriber {
    static let shared = CrashReporter()

    private let maxReports = 20

    private var crashReportsDir: URL {
        // Keep crash reports alongside running logs (LoggingManager.logDirectory)
        // so the unified Logs UI can list both from one directory.
        let lib = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask).first!
        return lib.appendingPathComponent("Logs", isDirectory: true)
    }

    private var launchMarkerURL: URL {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return support.appendingPathComponent("launch_marker")
    }

    static var hangSnapshotURL: URL {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return support.appendingPathComponent("last_hang_snapshot.txt")
    }

    static var crashStackURL: URL {
        let support = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        return support.appendingPathComponent("last_crash_stack.txt")
    }

    private var launched = false

    // MARK: - Log Ring Buffer

    private var logRing: [String] = []
    private let logRingCapacity = 20
    private var logRingLock = os_unfair_lock()

    func appendLog(_ line: String) {
        os_unfair_lock_lock(&logRingLock)
        if logRing.count >= logRingCapacity {
            logRing.removeFirst()
        }
        logRing.append(line)
        os_unfair_lock_unlock(&logRingLock)
    }

    func logRingSnapshot() -> [String] {
        os_unfair_lock_lock(&logRingLock)
        let snapshot = logRing
        os_unfair_lock_unlock(&logRingLock)
        return snapshot
    }

    private override init() {
        super.init()
    }

    // MARK: - Crash-loop protection [T-ios-session-crash-loop]

    /// A session that faults while loading kills the app, and the app then
    /// re-opens that same session on the next launch — an unrecoverable loop the
    /// user cannot escape from inside the app (they cannot reach Settings to
    /// change the launch screen, or the session list to delete the bad session).
    ///
    /// `checkStaleMarker()` already classifies "the previous run died in the
    /// foreground"; this turns that existing signal into an actual behaviour
    /// change instead of only writing it into a report file.
    private static let crashLoopLastCrashAtKey = "crashLoop_lastCrashAt"
    private static let crashLoopTriggeredKey = "crashLoop_triggered"

    /// Two foreground crashes inside this window count as a loop rather than two
    /// unrelated incidents. Short on purpose: a genuine restore loop crashes
    /// again within seconds of relaunching, whereas two crashes minutes apart
    /// are far more likely to be independent and should not cost the user their
    /// preferred launch screen.
    private static let crashLoopWindowSeconds: TimeInterval = 60

    /// Guard so the stale-marker → crash-loop evaluation happens exactly once
    /// per process, whichever caller gets there first.
    private var crashLoopEvaluated = false

    /// Run the previous-run classification and update the crash-loop counter.
    /// Safe to call repeatedly and from either the launch path or the first
    /// `shouldBypassSessionRestore` read.
    private func evaluateCrashLoopIfNeeded() {
        guard !crashLoopEvaluated else { return }
        crashLoopEvaluated = true
        let hadStaleMarker = checkStaleMarker()
        if !hadStaleMarker || !lastRunWasForegroundCrash {
            resetCrashLoopState()
        }
    }

    /// Record that the previous run ended in a foreground crash, and decide
    /// whether that makes a loop. Called from `checkStaleMarker()`, which is the
    /// one place that already knows the previous run's last phase.
    private func noteForegroundCrash() {
        let defaults = UserDefaults.standard
        let now = Date().timeIntervalSince1970
        let previous = defaults.double(forKey: Self.crashLoopLastCrashAtKey)
        // `double(forKey:)` returns 0 for an absent key — treat that as "no
        // prior crash recorded" rather than as the Unix epoch.
        let gap = previous > 0 ? now - previous : .infinity
        if gap < Self.crashLoopWindowSeconds {
            defaults.set(true, forKey: Self.crashLoopTriggeredKey)
            // nanoMuse: marker-based restore protection is a heuristic, not a confirmed crash.
            logger.warning("[CrashLoop] repeated foreground exit markers in \(String(format: "%.1f", gap))s, next launch will skip session restore")
        } else {
            defaults.removeObject(forKey: Self.crashLoopTriggeredKey)
            // nanoMuse: record the observation without claiming its cause or incident time.
            logger.info("[CrashLoop] foreground exit marker recorded (gap=\(previous > 0 ? String(format: "%.1fs", gap) : "first"))")
        }
        defaults.set(now, forKey: Self.crashLoopLastCrashAtKey)
    }

    /// Forget the crash history after a launch that did NOT follow a foreground
    /// crash — i.e. the app is healthy again, so an old timestamp must not
    /// combine with some future crash to look like a loop.
    private func resetCrashLoopState() {
        let defaults = UserDefaults.standard
        guard defaults.object(forKey: Self.crashLoopLastCrashAtKey) != nil
            || defaults.object(forKey: Self.crashLoopTriggeredKey) != nil else { return }
        defaults.removeObject(forKey: Self.crashLoopLastCrashAtKey)
        defaults.removeObject(forKey: Self.crashLoopTriggeredKey)
        logger.info("[CrashLoop] clean launch — crash-loop state reset")
    }

    // MARK: - Public API

    func onAppLaunch() {
        guard !launched else { return }
        launched = true
        CrashSignalHandler.install()
        // [T-ios-session-crash-loop] Classifies the previous run and updates the
        // crash-loop counter. May already have run if the launch path read
        // `shouldBypassSessionRestore` first — it is idempotent either way.
        evaluateCrashLoopIfNeeded()
        try? FileManager.default.removeItem(at: Self.hangSnapshotURL)
        try? FileManager.default.removeItem(at: Self.crashStackURL)
        writeLaunchMarker()
        // [T-crash-injected-dylib-tag] Scan + cache BEFORE registering the
        // MetricKit subscriber: `didReceive` delivers on a background queue
        // and its report writer reads the cache — priming it here (main
        // thread, single writer) keeps the static cache race-free. Also
        // gives one launch log line so injection is visible in the running
        // log, not only in post-mortem reports.
        let foreign = Self.detectInjectedDylibs()
        if !foreign.isEmpty {
            logger.warning("⚠️ Injected tweak/hook dylibs detected in-process: \(foreign.joined(separator: ", "))")
        }
        MXMetricManager.shared.add(self)
        logger.info("CrashReporter initialized, signal handlers + MetricKit subscriber registered")
    }

    /// [T-crash-injected-dylib-tag] Names of loaded images that match known
    /// tweak/hook-framework markers (Substrate, Substitute, ElleKit, libhooker,
    /// TweakInject, …). Detection only — no enforcement, no exit, no UI. The
    /// marker list is matched against the full image path lowercased, so both
    /// runtime-injected (/usr/lib/TweakInject/…) and repackaged-into-bundle
    /// (Minis.app/Frameworks/SomeTweak.dylib via CydiaSubstrate) variants hit.
    /// Cached after the first scan: the loaded-image set relevant to this
    /// check is fixed at process start.
    private static var cachedInjectedDylibs: [String]?
    static func detectInjectedDylibs() -> [String] {
        if let cached = cachedInjectedDylibs { return cached }
        let markers = [
            "cydiasubstrate", "mobilesubstrate", "substrate.dylib",
            "substitute", "ellekit", "libhooker", "tweakinject",
            "librocketbootstrap", "libblackjack", "choicy",
        ]
        var found: [String] = []
        for i in 0..<_dyld_image_count() {
            guard let cPath = _dyld_get_image_name(i) else { continue }
            let path = String(cString: cPath)
            let lower = path.lowercased()
            if markers.contains(where: { lower.contains($0) }) {
                found.append((path as NSString).lastPathComponent)
            }
        }
        // A hook framework rarely rides alone — when one is present, also name
        // its payload: any non-Apple image inside our own Frameworks dir that
        // is not part of the shipped app (heuristic: .dylib files; our own
        // embedded frameworks are .framework bundles).
        if !found.isEmpty {
            let bundleFrameworks = Bundle.main.bundlePath + "/Frameworks/"
            for i in 0..<_dyld_image_count() {
                guard let cPath = _dyld_get_image_name(i) else { continue }
                let path = String(cString: cPath)
                if path.hasPrefix(bundleFrameworks), path.hasSuffix(".dylib") {
                    let name = (path as NSString).lastPathComponent
                    if !found.contains(name) { found.append(name) }
                }
            }
        }
        cachedInjectedDylibs = found
        return found
    }

    func onWillTerminate() {
        removeLaunchMarker()
        try? FileManager.default.removeItem(at: Self.hangSnapshotURL)
        try? FileManager.default.removeItem(at: Self.crashStackURL)
        logger.info("Launch marker removed (normal termination)")
    }

    @MainActor
    func updateMarkerPhase(phase: String) {
        let url = launchMarkerURL
        guard FileManager.default.fileExists(atPath: url.path),
              let data = try? Data(contentsOf: url),
              var marker = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else { return }

        let df = DateFormatter()
        df.dateFormat = "yyyy-MM-dd'T'HH:mm:ssZ"
        marker["lastPhase"] = phase
        marker["lastPhaseAt"] = df.string(from: Date())
        marker["memoryMB"] = currentMemoryMB()
        marker["memoryFreeMB"] = systemFreeMB()
        marker["activeSessionCount"] = SessionActivityTracker.shared.activeSessions.count
        // [T-ios-bgkeepalive-diag] BackgroundKeepAliveManager.isActive, i.e. "we WANT
        // to stay alive" (derived from SessionActivityTracker).
        marker["bgKeepAliveIntent"] = BackgroundKeepAliveManager.shared.isActive
        marker["bgSilentAudioLeg"] = BackgroundKeepAliveManager.shared.silentAudioIsPlaying

        let remaining = UIApplication.shared.backgroundTimeRemaining
        marker["bgTaskRemaining"] = remaining > 99999 ? -1 : remaining

        // [T-bg-keepalive-debounce] BackgroundKeepAlive snapshot — so a crash
        // report shows the exact audio keep-alive state at the last phase change.
        let bka = BackgroundKeepAliveManager.shared
        marker["bkaSilentAudioPlaying"] = bka.silentAudioIsPlaying
        marker["bkaAudioSessionActive"] = bka.audioSessionIsActive
        marker["bkaStopDebouncePending"] = bka.stopDebouncePending
        if let evt = bka.lastBKAEvent {
            let at = bka.lastBKAEventAt.map { df.string(from: $0) } ?? "?"
            marker["bkaLastEvent"] = "[\(at)] \(evt)"
        }
        if let lc = bka.lastLifecycle {
            let at = bka.lastLifecycleAt.map { df.string(from: $0) } ?? "?"
            marker["bkaLastLifecycle"] = "[\(at)] \(lc)"
        }
        if bka.lastAudioInterruption != "none" {
            let at = bka.lastAudioInterruptionAt.map { df.string(from: $0) } ?? "?"
            marker["bkaAudioInterruption"] = "\(bka.lastAudioInterruption)(\(at))"
        } else {
            marker["bkaAudioInterruption"] = "none"
        }

        marker["webViewTotalTabs"] = BrowserTabPoolRegistry.shared.totalLiveTabs

        if let updated = try? JSONSerialization.data(withJSONObject: marker),
           let json = String(data: updated, encoding: .utf8) {
            try? json.write(to: url, atomically: true, encoding: .utf8)
        }
    }

    // MARK: - Memory

    private func currentMemoryMB() -> Int {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size) / 4
        let kr = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
                task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
            }
        }
        if kr == KERN_SUCCESS {
            return Int(info.phys_footprint / (1024 * 1024))
        }
        return 0
    }

    private func systemFreeMB() -> Int {
        return Int(os_proc_available_memory() / (1024 * 1024))
    }

    // MARK: - Launch Marker

    /// [T-crash-install-false-positive] The app's data-container UUID — the
    /// directory name iOS assigns per install. Stable for the life of an
    /// install, rotated on every update/reinstall.
    static func currentContainerId() -> String {
        URL(fileURLWithPath: NSHomeDirectory()).lastPathComponent
    }

    private func writeLaunchMarker() {
        let info = Bundle.main.infoDictionary
        let version = (info?["CFBundleShortVersionString"] as? String) ?? "?"
        let build = (info?["CFBundleVersion"] as? String) ?? "?"
        let pid = ProcessInfo.processInfo.processIdentifier

        let df = DateFormatter()
        df.dateFormat = "yyyy-MM-dd'T'HH:mm:ssZ"
        let now = df.string(from: Date())

        let marker: [String: Any] = [
            "build": "\(version) (\(build))",
            "pid": pid,
            "launchedAt": now,
            "lastPhase": "active",
            "lastPhaseAt": now,
            "memoryMB": currentMemoryMB(),
            "memoryFreeMB": systemFreeMB(),
            // [T-crash-install-false-positive] Data-container UUID of the run
            // that wrote this marker. iOS re-homes the data container to a NEW
            // UUID on every install/update (verified: four consecutive
            // installs → four UUIDs, contents migrated). A stale marker whose
            // UUID differs from the current run's therefore means "the process
            // was replaced by an install", never "the app crashed".
            "containerId": Self.currentContainerId(),
        ]

        let url = launchMarkerURL
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        if let data = try? JSONSerialization.data(withJSONObject: marker),
           let json = String(data: data, encoding: .utf8) {
            try? json.write(to: url, atomically: true, encoding: .utf8)
        }
    }

    private func removeLaunchMarker() {
        try? FileManager.default.removeItem(at: launchMarkerURL)
    }

    /// [T-ios-session-crash-loop] Set while `checkStaleMarker()` runs, so
    /// `onAppLaunch()` can tell "previous run crashed in the FOREGROUND" from
    /// "previous run crashed in the background / was jetsammed". Only the
    /// foreground case feeds the crash-loop counter — a background jetsam does
    /// not reproduce on relaunch and must not cost the user their launch screen.
    private var lastRunWasForegroundCrash = false

    /// Returns true when a stale launch marker was found, i.e. the previous run
    /// did NOT exit cleanly.
    @discardableResult
    private func checkStaleMarker() -> Bool {
        let url = launchMarkerURL
        guard FileManager.default.fileExists(atPath: url.path) else { return false }

        var markerInfo: [String: Any]?
        if let data = try? Data(contentsOf: url),
           let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
            markerInfo = json
        }

        let lastPhase = (markerInfo?["lastPhase"] as? String) ?? "unknown"
        let lastPhaseAt = markerInfo?["lastPhaseAt"] as? String
        let memoryMB = markerInfo?["memoryMB"] as? Int
        let memoryFreeMB = markerInfo?["memoryFreeMB"] as? Int
        let markerBuild = markerInfo?["build"] as? String
        // [T-ios-bgkeepalive-diag] `bgTaskActive` was the old, misleadingly
        // named field carrying the keep-alive INTENT flag. Read the new split
        // fields, falling back to the legacy key so reports written by an older
        // build still render.
        let bgKeepAliveIntent = (markerInfo?["bgKeepAliveIntent"] as? Bool)
            ?? (markerInfo?["bgTaskActive"] as? Bool) ?? false
        let bgSilentAudioLeg = markerInfo?["bgSilentAudioLeg"] as? Bool
        let bgTaskRemaining = markerInfo?["bgTaskRemaining"] as? Double
        let activeSessionCount = markerInfo?["activeSessionCount"] as? Int
        let bkaSilentAudioPlaying = markerInfo?["bkaSilentAudioPlaying"] as? Bool
        let bkaAudioSessionActive = markerInfo?["bkaAudioSessionActive"] as? Bool
        let bkaStopDebouncePending = markerInfo?["bkaStopDebouncePending"] as? Bool
        let bkaLastEvent = markerInfo?["bkaLastEvent"] as? String
        let bkaLastLifecycle = markerInfo?["bkaLastLifecycle"] as? String
        let bkaAudioInterruption = markerInfo?["bkaAudioInterruption"] as? String
        let webViewTotalTabs = markerInfo?["webViewTotalTabs"] as? Int
        let memPressure: String = {
            if let free = memoryFreeMB {
                if free < 200 { return "critical" }
                if free < 500 { return "warning" }
            }
            return "normal"
        }()

        // [T-crash-install-false-positive] Rule out the install/update case
        // BEFORE any crash classification. Two independent hard signals, either
        // of which is conclusive on its own:
        //   • container UUID changed — iOS re-homes the data container on every
        //     install/update, so the previous run literally cannot have been
        //     this same install (markers written before this build ship without
        //     the field, so a missing value is NOT treated as a match);
        //   • build string changed — an update to a different version/build.
        // Field evidence (iPhone10,2, 2026-08-01): five "FOREGROUND CRASH
        // (SIGKILL)" reports in one day, all with 56-81MB footprint, 700MB+
        // free, pressure=normal, clean didEnterBackground tails — and a
        // different container UUID on every relaunch. All five were the
        // installer replacing a running process, not crashes.
        let markerContainerId = markerInfo?["containerId"] as? String
        let currentContainerId = Self.currentContainerId()
        let currentBuild = { () -> String in
            let info = Bundle.main.infoDictionary
            let v = (info?["CFBundleShortVersionString"] as? String) ?? "?"
            let b = (info?["CFBundleVersion"] as? String) ?? "?"
            return "\(v) (\(b))"
        }()
        let containerChanged = markerContainerId != nil && markerContainerId != currentContainerId
        let buildChanged = markerBuild != nil && markerBuild != currentBuild
        if containerChanged || buildChanged {
            let why = containerChanged
                ? "data container re-homed (\(markerContainerId?.prefix(8) ?? "?")… → \(currentContainerId.prefix(8))…)"
                : "build changed (\(markerBuild ?? "?") → \(currentBuild))"
            logger.info("Previous run ended because the app was installed/updated — \(why). Not a crash; no report written.")
            // Deliberately NOT counted as a foreground crash: leaving
            // `lastRunWasForegroundCrash` false also keeps the crash-loop
            // detector (T-ios-session-crash-loop) from arming on two
            // consecutive installs, which would wrongly suppress session
            // restore for the user.
            resetCrashLoopState()
            removeLaunchMarker()
            return false
        }

        // nanoMuse: phase snapshots cannot establish the signal, termination cause or exact time.
        let crashType = NanoMuseCrashEvidence.markerType(lastPhase: lastPhase)
        if lastPhase == "active" || lastPhase == "inactive" {
            // [T-ios-session-crash-loop] The previous run died while the user
            // was looking at it — the shape of the session-restore loop. Feed
            // the counter that decides whether to skip restore next launch.
            lastRunWasForegroundCrash = true
            noteForegroundCrash()
        }

        // nanoMuse: absence of a clean-exit callback is not proof of abnormal termination.
        logger.warning("Stale launch marker found, previous termination unconfirmed: phase=\(lastPhase)")

        writeReport(
            type: crashType,
            evidence: NanoMuseCrashEvidence(source: .launchMarker), // nanoMuse: provenance.
            callStack: nil,
            lastPhase: lastPhase,
            lastPhaseAt: lastPhaseAt,
            memoryMB: memoryMB,
            memoryFreeMB: memoryFreeMB,
            memoryPressure: memPressure,
            activeSessionCount: activeSessionCount,
            bgKeepAliveIntent: bgKeepAliveIntent,
            bgSilentAudioLeg: bgSilentAudioLeg,
            bgTaskRemaining: bgTaskRemaining,
            markerBuild: markerBuild,
            bkaSilentAudioPlaying: bkaSilentAudioPlaying,
            bkaAudioSessionActive: bkaAudioSessionActive,
            bkaStopDebouncePending: bkaStopDebouncePending,
            bkaLastEvent: bkaLastEvent,
            bkaLastLifecycle: bkaLastLifecycle,
            bkaAudioInterruption: bkaAudioInterruption,
            webViewTotalTabs: webViewTotalTabs
        )
        return true
    }

    // MARK: - MetricKit

    func didReceive(_ payloads: [MXDiagnosticPayload]) {
        for payload in payloads {
            if let crashDiags = payload.crashDiagnostics, !crashDiags.isEmpty {
                for diag in crashDiags {
                    let exceptionType = diag.exceptionType?.description ?? "unknown"
                    let signal = diag.signal?.description ?? "unknown"
                    let type = "Exception: \(exceptionType) / Signal: \(signal)"

                    var stack: String?
                    let callStackTree = diag.callStackTree
                    let data = callStackTree.jsonRepresentation()
                    if let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                       let threads = json["callStacks"] as? [[String: Any]] {
                        var lines: [String] = []
                        for (ti, thread) in threads.enumerated() {
                            let crashed = (thread["threadAttributed"] as? Bool) ?? false
                            lines.append("Thread \(ti)\(crashed ? " (Crashed)" : ""):")
                            if let frames = thread["callStackRootFrames"] as? [[String: Any]] {
                                appendFrames(frames, to: &lines, depth: 0)
                            }
                        }
                        stack = lines.joined(separator: "\n")
                    }

                    // nanoMuse: the delivered diagnostic is not evidence about this process's commands.
                    writeReport(type: type, evidence: NanoMuseCrashEvidence(
                        source: .metricKit, periodStart: payload.timeStampBegin,
                        periodEnd: payload.timeStampEnd,
                        diagnosticBuild: "\(diag.applicationVersion) (\(diag.metaData.applicationBuildVersion))"
                    ), callStack: stack)
                }
            }

            if let hangDiags = payload.hangDiagnostics, !hangDiags.isEmpty {
                for diag in hangDiags {
                    let durationMs = diag.hangDuration.converted(to: .milliseconds).value
                    let type = "Hang: \(String(format: "%.0f", durationMs))ms"
                    var stack: String?
                    let data = diag.callStackTree.jsonRepresentation()
                    if let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                       let threads = json["callStacks"] as? [[String: Any]] {
                        var lines: [String] = []
                        for (ti, thread) in threads.enumerated() {
                            let attributed = (thread["threadAttributed"] as? Bool) ?? false
                            lines.append("Thread \(ti)\(attributed ? " (Hung)" : ""):")
                            if let frames = thread["callStackRootFrames"] as? [[String: Any]] {
                                appendFrames(frames, to: &lines, depth: 0)
                            }
                        }
                        stack = lines.joined(separator: "\n")
                    }
                    // nanoMuse: distinguish the collection period from the time of delivery.
                    writeReport(type: type, evidence: NanoMuseCrashEvidence(
                        source: .metricKit, periodStart: payload.timeStampBegin,
                        periodEnd: payload.timeStampEnd,
                        diagnosticBuild: "\(diag.applicationVersion) (\(diag.metaData.applicationBuildVersion))"
                    ), callStack: stack)
                    logger.warning("[MetricKit] Hang diagnostic: \(type)")
                }
            }
        }
    }

    func didReceive(_ payloads: [MXMetricPayload]) {
        for payload in payloads {
            guard let exitMetrics = payload.applicationExitMetrics else { continue }
            let fg = exitMetrics.foregroundExitData
            let bg = exitMetrics.backgroundExitData
            logger.info("[ExitMetrics] FG: normal=\(fg.cumulativeNormalAppExitCount) badAccess=\(fg.cumulativeBadAccessExitCount) watchdog=\(fg.cumulativeAppWatchdogExitCount) abnormal=\(fg.cumulativeAbnormalExitCount)")
            logger.info("[ExitMetrics] BG: normal=\(bg.cumulativeNormalAppExitCount) memLimit=\(bg.cumulativeMemoryResourceLimitExitCount) memPressure=\(bg.cumulativeMemoryPressureExitCount) watchdog=\(bg.cumulativeAppWatchdogExitCount) bgTimeout=\(bg.cumulativeBackgroundTaskAssertionTimeoutExitCount) cpu=\(bg.cumulativeCPUResourceLimitExitCount)")
        }
    }

    private func appendFrames(_ frames: [[String: Any]], to lines: inout [String], depth: Int) {
        for frame in frames {
            let binary = (frame["binaryName"] as? String) ?? "?"
            let offset = (frame["offsetIntoBinaryTextSegment"] as? Int) ?? 0
            let address = (frame["address"] as? Int) ?? 0
            let indent = String(repeating: "  ", count: depth)
            // nanoMuse: retain the image identity needed to select matching symbols.
            let image = (frame["binaryUUID"] as? String).map { " uuid=\($0)" } ?? ""
            lines.append("\(indent)\(binary) 0x\(String(address, radix: 16)) +\(offset)\(image)")
            if let subFrames = frame["subFrames"] as? [[String: Any]] {
                appendFrames(subFrames, to: &lines, depth: depth + 1)
            }
        }
    }

    // MARK: - Report Writing

    private func writeReport(
        type: String,
        evidence: NanoMuseCrashEvidence, // nanoMuse: every report names its evidence source.
        callStack: String?,
        lastPhase: String? = nil,
        lastPhaseAt: String? = nil,
        memoryMB: Int? = nil,
        memoryFreeMB: Int? = nil,
        memoryPressure: String? = nil,
        activeSessionCount: Int? = nil,
        bgKeepAliveIntent: Bool = false,
        bgSilentAudioLeg: Bool? = nil,
        bgTaskRemaining: Double? = nil,
        markerBuild: String? = nil,
        bkaSilentAudioPlaying: Bool? = nil,
        bkaAudioSessionActive: Bool? = nil,
        bkaStopDebouncePending: Bool? = nil,
        bkaLastEvent: String? = nil,
        bkaLastLifecycle: String? = nil,
        bkaAudioInterruption: String? = nil,
        webViewTotalTabs: Int? = nil
    ) {
        let fm = FileManager.default
        let dir = crashReportsDir
        try? fm.createDirectory(at: dir, withIntermediateDirectories: true)

        let now = Date()
        let df = DateFormatter()

        // nanoMuse: last phase time is an observation, not an incident timestamp.
        // A unique suffix also preserves diagnostics delivered within the same second.
        let filename = evidence.filename(generatedAt: now)

        let info = Bundle.main.infoDictionary
        let version = (info?["CFBundleShortVersionString"] as? String) ?? "?"
        let build = (info?["CFBundleVersion"] as? String) ?? "?"
        // nanoMuse: a delayed diagnostic may describe a different app build.
        let displayBuild = markerBuild ?? evidence.diagnosticBuild ?? "unknown"
        let osVersion = ProcessInfo.processInfo.operatingSystemVersionString
        var deviceModel = "unknown"
        var sysinfo = utsname()
        uname(&sysinfo)
        deviceModel = withUnsafePointer(to: &sysinfo.machine) {
            $0.withMemoryRebound(to: CChar.self, capacity: 1) { String(cString: $0) }
        }

        df.dateFormat = "yyyy-MM-dd HH:mm:ss"
        let dateStr = df.string(from: now) // nanoMuse: report generation time only.

        var report = """
        === Puck Crash Report ===
        Date:    \(dateStr)
        Type:    \(type)
        Build:   \(displayBuild)
        Report writer OS: \(osVersion)
        Report writer device: \(deviceModel)
        """
        // nanoMuse: make delayed MetricKit reports and marker inference explicit.
        report += "\n" + evidence.header(generatedAt: now)
        report += "\nReport writer build: \(version) (\(build))" // nanoMuse: separate provenance.

        // [T-crash-injected-dylib-tag] Surface tweak/hook injection right in
        // the header. Field case 2026-08-01 (1.11 build 14, iPhone14,3): five
        // "launch crash" SIGABRTs burned hours of triage before the Apple-side
        // .ips revealed ActionBarReborn.dylib + CydiaSubstrate injected into
        // the app bundle — the tweak forwarded a nonexistent selector from a
        // UIButton action (doesNotRecognizeSelector → NSInvalidArgumentException).
        // Our own reports carried no hint of the injection. Detection is for
        // the CURRENT run (injection is install-stable, so it describes the
        // crashed run too); a report about a crash is exactly where the fact
        // belongs — no enforcement, no user-facing behavior.
        let foreign = Self.detectInjectedDylibs()
        if !foreign.isEmpty {
            report += "\n⚠️ Injected: \(foreign.joined(separator: ", "))"
            report += "\n         (third-party tweak/hook libraries loaded in-process — crashes may originate there, not in Puck)"
        }

        if let phase = lastPhase {
            var phaseTime = ""
            if let ts = lastPhaseAt {
                let inputDf = DateFormatter()
                inputDf.dateFormat = "yyyy-MM-dd'T'HH:mm:ssZ"
                if let date = inputDf.date(from: ts) {
                    let timeDf = DateFormatter()
                    timeDf.dateFormat = "HH:mm:ss"
                    phaseTime = " (since \(timeDf.string(from: date)))"
                }
            }
            report += "\nLast Phase:  \(phase)\(phaseTime)"
        }

        if let mem = memoryMB {
            report += "\nMemory:      \(mem) MB"
        }

        // Memory State section
        if memoryMB != nil || memoryFreeMB != nil || activeSessionCount != nil {
            report += "\n\n--- Memory State (at last phase change) ---"
            if let mem = memoryMB {
                report += "\nApp footprint:    \(mem) MB"
            }
            if let free = memoryFreeMB {
                report += "\nSystem free:      \(free) MB"
            }
            if let pressure = memoryPressure {
                report += "\nMemory pressure:  \(pressure)"
            }
            if let sessions = activeSessionCount {
                report += "\nActive sessions:  \(sessions)"
            }
            // [T-ios-bgkeepalive-diag] Keep the INTENT and the real OS
            // grant on separate lines — the single old "BG task active" line
            // reported the intent flag and read as the grant.
            report += "\nKeep-alive intent: \(bgKeepAliveIntent)"
            if let audioLeg = bgSilentAudioLeg {
                report += "\nSilent-audio leg: \(audioLeg ? "yes" : "no")"
            }
            if let rem = bgTaskRemaining {
                if rem < 0 {
                    // `unlimited` means backgroundTimeRemaining returned
                    // .greatestFiniteMagnitude, which is what iOS reports while an
                    // audio/location background mode is holding the process — it is
                    // NOT evidence that a finite bgTask grant was alive.
                    report += "\nBG time remaining: unlimited (background mode active, not a bgTask guarantee)"
                } else {
                    report += "\nBG time remaining: \(String(format: "%.1f", rem))s"
                }
            }
            // [T-bg-keepalive-debounce] BackgroundKeepAlive audio state at crash.
            if let playing = bkaSilentAudioPlaying {
                report += "\nSilent audio playing: \(playing ? "yes" : "no")"
            }
            if let active = bkaAudioSessionActive {
                report += "\nAudio session active: \(active ? "yes" : "no")"
            }
            if let pending = bkaStopDebouncePending {
                report += "\nStop debounce pending: \(pending ? "yes" : "no")"
            }
            if let evt = bkaLastEvent {
                report += "\nLast BKA event:   \(evt)"
            }
            if let lc = bkaLastLifecycle {
                report += "\nLast lifecycle:   \(lc)"
            }
            if let interrupt = bkaAudioInterruption {
                report += "\nAudio interruption: \(interrupt)"
            }
        }

        // WebView section
        report += "\n\n--- Active WebViews (at last phase change) ---\n"
        if let total = webViewTotalTabs {
            report += "Total tabs: \(total)\n"
        } else {
            // nanoMuse: missing historical data does not mean that no views were active.
            report += evidence.includesPreviousRunArtifacts ? "(none recorded)\n" : "(not captured for this MetricKit diagnostic)\n"
        }

        let logLines = logRingSnapshot()
        // nanoMuse: this ring belongs to the report-writing process, often a later launch.
        report += "\n--- Current Report-Writing Process Log Tail (not incident-time evidence) ---\n"
        if logLines.isEmpty {
            report += "(none recorded)\n"
        } else {
            for line in logLines {
                report += "\(line)\n"
            }
        }

        // nanoMuse: do not attach this run's signal/hang files to a delayed system diagnostic.
        let hangSnapshot = evidence.includesPreviousRunArtifacts
            ? ((try? String(contentsOf: Self.hangSnapshotURL, encoding: .utf8)) ?? "") : ""
        if !hangSnapshot.isEmpty {
            report += "\n--- Last HangDetector Stacks (before exit) ---\n"
            report += hangSnapshot + "\n"
        }

        // nanoMuse: only the launch marker can refer to retained previous-run artifacts.
        let crashStack = evidence.includesPreviousRunArtifacts
            ? ((try? String(contentsOf: Self.crashStackURL, encoding: .utf8)) ?? "") : ""
        if !crashStack.isEmpty {
            report += "\n--- Signal/Exception Crash Stack ---\n"
            report += crashStack + "\n"
        }

        report += "\n--- MetricKit Call Stack ---\n"
        if let stack = callStack {
            report += stack + "\n"
        } else {
            report += evidence.unavailableStack + "\n" // nanoMuse: no inferred signal.
        }
        report += "\n=== End ===\n"

        let fileURL = dir.appendingPathComponent(filename)
        try? report.write(to: fileURL, atomically: true, encoding: .utf8)
        logger.info("Crash report written: \(filename)")

        pruneOldReports()
    }

    private func pruneOldReports() {
        let fm = FileManager.default
        let dir = crashReportsDir
        // Only prune crash reports (crash-*.log). Running logs (minis-*.log) now
        // share this directory and are pruned by LoggingManager, not here.
        guard let files = try? fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: [.creationDateKey])
            .filter({ $0.pathExtension == "log" && $0.lastPathComponent.hasPrefix("crash-") })
            .sorted(by: { ($0.lastPathComponent) < ($1.lastPathComponent) })
        else { return }

        if files.count > maxReports {
            for file in files.prefix(files.count - maxReports) {
                try? fm.removeItem(at: file)
                logger.info("Pruned old crash report: \(file.lastPathComponent)")
            }
        }
    }
}
