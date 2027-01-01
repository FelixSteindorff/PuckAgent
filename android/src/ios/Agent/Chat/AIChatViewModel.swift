import AVFoundation
import Combine
import CryptoKit
import Foundation
import ImageIO
import SQLite3
import UIKit
import os.log

private let logger = AppLogger(category: "AIChatVM")

// MARK: - View Model

@MainActor
final class AIChatViewModel: ObservableObject, SpeechControlling {

    /// Maximum number of images retained in agent history when building the
    /// context sent to the model. Older images are replaced with a text
    /// placeholder (containing dimensions + byte size + persisted path) so
    /// they can be re-viewed via the `read_image` tool.
    static let kImageContextKeepCount = 20

    // MARK: - Image byte budgets (T-imgsize-13b7d81c)
    //
    // Anthropic rejects requests whose total inline image payload exceeds
    // 30 MB ("Downloaded image content cannot exceed 30MB" — the 30 MB
    // applies to decoded image bytes, NOT the base64-inflated wire form,
    // so we budget in raw bytes too). Other providers have similar but
    // undocumented caps. We enforce a tighter, pre-encoding budget so the
    // request never reaches the wire too big:
    //
    //   - Per image: 5 MB after JPEG re-encode. The Anthropic SDK's own
    //     per-image soft hint; well under the 30 MB request cap and
    //     ensures a single huge photo can't gobble the whole budget.
    //     Anything bigger runs the compressor ladder (smaller max edge +
    //     lower JPEG quality) until it fits or until we've shrunk it
    //     past readability.
    //   - Per message: 25 MB cumulative across all inlined images.
    //     Leaves ~5 MB headroom under Anthropic's 30 MB request cap for
    //     other parts of the payload (tool results, prior message
    //     attachments echoed back, etc.).
    //   - Above the message cap, additional images are dropped to a text
    //     placeholder (same fallback the count cap already uses).

    /// Hard ceiling per single image after compression (3 MB raw ≈ 4 MB base64).
    static let kPerImageMaxBytes = 3 * 1024 * 1024

    /// Hard ceiling across all inlined images in one user message (9 MB raw ≈ 12 MB base64,
    /// leaving comfortable headroom under the 16 MiB relay request cap).
    static let kMessageImageMaxBytes = 9 * 1024 * 1024


    /// Short unique ID for this ViewModel instance (for debugging lifecycle).
    let vmInstanceId = UUID().uuidString.prefix(6)

    /// [T-deferred-sync-reload] Set to true when a
    /// `.cloudSyncDidFetchChanges` notification fires WHILE
    /// `isProcessing == true`. The `$isProcessing` sink drains it on
    /// the false-edge by replaying exactly one `reloadMessagesFromDB`
    /// so the user sees the post-send DB state without waiting for the
    /// next 60s sync timer.
    var pendingSyncReloadOnIdle = false

    // MARK: - Post-stop sync hold (T-ios-defer-icloud-sync-after-stop)

    /// While the agent loop runs (`isProcessing`), and for a grace window AFTER
    /// it stops, BOTH iCloud directions are held: no push to cloud, no pull-
    /// driven local reload. This stops a deferred sync from overwriting the
    /// just-finished candidate the instant the loop ends (field repro: content
    /// vanished + a brief loading flash right after Stop). The hold is released
    /// — and a single catch-up sync (flush dirty push + replay reload) runs —
    /// when the earliest of these happens: the 60s timer fires, the user leaves
    /// the session (back to the list), or the app is backgrounded.
    static let postStopSyncHoldSeconds: TimeInterval = 60
    /// Deadline of the current hold; nil when not held.
    private(set) var postStopSyncHoldUntil: Date?
    private var postStopSyncHoldTimer: Timer?

    /// True while the post-stop grace window is active.
    var isSyncHeld: Bool {
        guard let until = postStopSyncHoldUntil else { return false }
        return until > Date()
    }

    /// Enter the post-stop hold: pause SyncCore (blocks push) for the grace
    /// window and arm a timer that releases at the deadline. Called when the
    /// agent loop transitions to idle.
    @MainActor
    private func beginPostStopSyncHold() {
        let until = Date().addingTimeInterval(Self.postStopSyncHoldSeconds)
        postStopSyncHoldUntil = until
        SyncCore.shared.pause(for: Self.postStopSyncHoldSeconds)
        postStopSyncHoldTimer?.invalidate()
        postStopSyncHoldTimer = Timer.scheduledTimer(withTimeInterval: Self.postStopSyncHoldSeconds, repeats: false) { [weak self] _ in
            Task { @MainActor in self?.releasePostStopSyncHold(reason: "timer-60s") }
        }
        logger.info("[SyncHold] BEGIN hold until \(until) (\(Int(Self.postStopSyncHoldSeconds))s) sid=\(self.sessionId?.prefix(8) ?? "nil")")
    }

    /// Release the hold early/at-deadline and run one catch-up sync: resume
    /// SyncCore, flush deferred dirty (push), and replay any pending reload
    /// (pull). Idempotent — safe to call from any of the release triggers.
    @MainActor
    func releasePostStopSyncHold(reason: String) {
        guard postStopSyncHoldUntil != nil else { return }
        postStopSyncHoldUntil = nil
        postStopSyncHoldTimer?.invalidate()
        postStopSyncHoldTimer = nil
        logger.info("[SyncHold] RELEASE reason=\(reason) sid=\(self.sessionId?.prefix(8) ?? "nil") — resuming sync + catch-up")
        SyncCore.shared.resume()
        // Push: flush whatever the agent turn marked dirty.
        Task { await ChatStore.shared.flushPendingSyncDirty() }
        // Pull: replay a deferred reload now that it's safe.
        if pendingSyncReloadOnIdle, !isProcessing, sessionId != nil {
            pendingSyncReloadOnIdle = false
            Task { @MainActor in await self.reloadMessagesFromDB(reason: "syncHoldReleased(\(reason))") }
        }
    }

    /// Cancellable for tracking `isProcessing` → `SessionActivityTracker`.
    private var activityTrackingCancellable: AnyCancellable?
    private var captureSuppressCancellable: AnyCancellable?
    private var mediaPreemptCancellable: AnyCancellable?
    private var voiceStateCancellable: AnyCancellable?
    /// Observer for font-size changes to invalidate cached attributed strings.
    private var fontChangeObserver: Any?
    /// Observer for iCloud sync changes to reload messages.
    private var syncChangeObserver: Any?
    /// Observer for group binding changes to update in-memory context limit.
    /// Observer that releases the post-stop sync hold when the app backgrounds.
    private var backgroundSyncHoldObserver: Any?
    /// [T-tool-bg-suspended-hint] Observer firing on foreground return; stamps
    /// still-running browser tool blocks that have spanned a background period
    /// and exceeded the long-run threshold so the chat capsule can hint at the
    /// likely background slowdown. In-memory only (not persisted).
    private var bgHintForegroundObserver: Any?
    private var snapshotForegroundObserver: Any?
    private var detachedLoopEndObserver: Any?
    /// Timestamp of the most recent background-entry, used to detect that a
    /// long-running browser task actually spanned a background period.
    private var bgHintBackgroundEntryDate: Date?
    /// A browser tool running longer than this when the app returns to the
    /// foreground (after having been backgrounded) gets the suspension hint.
    private static let bgHintBrowserThreshold: TimeInterval = 5 * 60

    init() {
        logger.info("🔄SESSION [vm=\(self.vmInstanceId)] init — new AIChatViewModel created")

        fontChangeObserver = NotificationCenter.default.addObserver(
            forName: .fontSettingsMessageBaseChanged, object: nil, queue: .main
        ) { [weak self] _ in
            guard let self else { return }
            Task { @MainActor in self.invalidateAttributedStringCaches() }
        }

        // [T-ios-defer-icloud-sync-after-stop] Backgrounding is a release
        // trigger for the post-stop sync hold — let the held catch-up sync run
        // before the app suspends, instead of waiting out the 60s window.
        backgroundSyncHoldObserver = NotificationCenter.default.addObserver(
            forName: UIApplication.didEnterBackgroundNotification, object: nil, queue: .main
        ) { [weak self] _ in
            guard let self else { return }
            // [T-tool-bg-suspended-hint] Remember when we went to background so
            // a foreground return can tell a browser task actually spanned it.
            self.bgHintBackgroundEntryDate = Date()
            Task { @MainActor in self.releasePostStopSyncHold(reason: "background") }
        }

        // [T-tool-bg-suspended-hint] On foreground return, flag any still-running
        // browser tool that spanned the background period and has now exceeded the
        // long-run threshold — the WebView/JS is likely throttled or stalled while
        // backgrounded, so the capsule surfaces the "enable enhanced background"
        // hint. In-memory only; skipped when enhanced background is already effective.
        bgHintForegroundObserver = NotificationCenter.default.addObserver(
            forName: UIApplication.willEnterForegroundNotification, object: nil, queue: .main
        ) { [weak self] _ in
            guard let self else { return }
            Task { @MainActor in self.markLongBackgroundBrowserTasks() }
        }

        // [T-ios-bg-blocks-lost] On foreground return, replay the deferred
        // snapshot rebuild if isProcessing went false while backgrounded.
        // When the app is in background with streamingUIUpdatesSuspended=false,
        // bind4b may call applySnapshot but UIKit can silently drop or
        // incompletely apply UICollectionView diffs while not in .active.
        // The isProcessing didSet sets needsSnapshotReloadOnResume=true for
        // this case, but clearStreamingUIUpdatesSuspended won't fire (the
        // flag was never set). This observer is the missing trigger.
        // [T-ios-bg-blocks-lost] Replay the deferred snapshot rebuild when the
        // app returns to .active. Uses didBecomeActiveNotification (not
        // willEnterForegroundNotification) because the deferred path triggers
        // for BOTH .background and .inactive states — inactive→active is
        // common (e.g. Control Center swipe, notification shade pull) and
        // willEnterForeground only fires from background, missing the
        // inactive case entirely.
        snapshotForegroundObserver = NotificationCenter.default.addObserver(
            forName: UIApplication.didBecomeActiveNotification, object: nil, queue: .main
        ) { [weak self] _ in
            guard let self else { return }
            Task { @MainActor in
                // [T-blockslost-defensive defect ②] Gate on being the
                // CURRENTLY-DISPLAYED session. This observer was written
                // (02970b7b) when the flag could only mean suspended /
                // backgrounded — cases where foreground-return implies this
                // VM's view is mounted. b5f6a1e1 later added the
                // "no subscriber" deferral (user viewing ANOTHER session):
                // for that case a foreground-return must NOT consume the
                // flag — the replay signal would fire with no CollectionView
                // subscriber bound and be lost, starving
                // consumeDeferredSnapshotIfNeeded (the in-app switch-back
                // path) of the flag it exists to consume.
                let sid = self.sessionId
                let gatePassed = (sid != nil && Self.activeSessionId == sid)
                let needsFlag = self.needsSnapshotReloadOnResume
                logger.info("[BlocksLost] didBecomeActive gate sid=\(sid?.prefix(8) ?? "nil") vm=\(self.vmInstanceId) activeSessionId=\(Self.activeSessionId?.prefix(8) ?? "nil") gatePassed=\(gatePassed) needsFlag=\(needsFlag)")
                guard needsFlag else { return }
                guard gatePassed else {
                    // Keep the flag: the user is on another session; the
                    // onAppear-reuse path consumes it when they switch back.
                    return
                }
                self.needsSnapshotReloadOnResume = false
                let totalBlocks = self.messages.reduce(0) { $0 + $1.blocks.count }
                let lastBlocks = self.messages.last?.blocks.count ?? 0
                logger.info("[BlocksLost] REPLAY retrySnapshot — app became active. sid=\(sid?.prefix(8) ?? "nil") totalBlocks=\(totalBlocks) lastMsgBlocks=\(lastBlocks) msgCount=\(self.messages.count)")
                self.retrySnapshotReloadSignal.send()
            }
        }

        // [T-ios-detached-vm-loop-end] When the agent loop finishes on a
        // detached VM (user navigated away mid-loop, or VM was evicted and
        // recreated), that VM posts .sessionAgentLoopDidEnd. The currently-
        // displayed VM for the same session picks it up here and reloads
        // from DB so the final tool results / assistant text appear.
        detachedLoopEndObserver = NotificationCenter.default.addObserver(
            forName: .sessionAgentLoopDidEnd, object: nil, queue: .main
        ) { [weak self] notification in
            guard let self, let sid = self.sessionId else { return }
            guard let notifSid = notification.object as? String, notifSid == sid else { return }
            guard Self.activeSessionId == sid else { return }
            guard !self.isProcessing else { return }
            logger.info("[BlocksLost] DETACHED reload — agent loop ended on another VM, reloading. sid=\(sid.prefix(8)) vm=\(self.vmInstanceId)")
            Task { @MainActor in
                await self.reloadMessagesFromDB(reason: "detachedVMLoopEnd")
            }
        }

        syncChangeObserver = NotificationCenter.default.addObserver(
            forName: .cloudSyncDidFetchChanges, object: nil, queue: .main
        ) { [weak self] _ in
            guard let self, let sid = self.sessionId else { return }
            // Only the foreground-visible VM reacts. ViewModelCache holds
            // every session the user has ever opened in this launch, and
            // each instance is a notification subscriber — without this
            // gate, one inbound batch fans out into N concurrent
            // reloadMessagesFromDB calls, each of which loadMessages-es
            // its session (potentially thousands of rows + JSON decode).
            // The hidden VMs catch up on their own via the
            // AIChatView.onAppear REUSING branch, which already does the
            // same hash+count comparison before reloading.
            if Self.activeSessionId != sid { return }
            // [T-deferred-sync-reload] If a send is in flight, don't
            // reload mid-stream — that would re-snapshot messages and
            // could clobber the streaming assistant block / hide the
            // "nanoMuse is thinking" indicator. Flip a flag instead; the
            // $isProcessing observer below picks it up and replays one
            // reload as soon as the send completes. This avoids waiting
            // the full sync-timer cycle (~60s) for the next refresh.
            if self.isProcessing {
                self.pendingSyncReloadOnIdle = true
                logger.info("[ReloadTrace] DEFER reason=cloudSyncDidFetchChanges sid=\(sid.prefix(8)) isProcessing=true — will reload on idle")
                return
            }
            Task { @MainActor in
                await self.reloadMessagesFromDB(reason: "cloudSyncDidFetchChanges")
            }
        }

        activityTrackingCancellable = $isProcessing
            .removeDuplicates()
            .sink { [weak self] processing in
                guard let self else { return }
                // Key selection:
                //   - Before the draft has a real session (sessionId == nil),
                //     fall back to draftId so the sidebar proxy row still
                //     reflects activity.
                //   - Once sessionId exists, use ONLY it; mixing in draftId
                //     caused leaks — ensureSession migrates draft→real but
                //     draftId stays set for sidebar UX, and a second send()
                //     would setActive(draftId) again while the first send's
                //     setInactive(sessionId) wasn't reliably paired.
                let activeKey: String
                if let sid = self.sessionId {
                    activeKey = sid
                } else if let did = self.draftId {
                    activeKey = did
                } else {
                    return
                }
                let src = "vm=\(self.vmInstanceId) isProcessing=\(processing)"
                logger.info("🔄SESSION [vm=\(self.vmInstanceId)] isProcessing=\(processing) key=\(activeKey) draftId=\(self.draftId ?? "nil") sessionId=\(self.sessionId ?? "nil")")
                if processing {
                    SessionActivityTracker.shared.setActive(activeKey, source: src)
                    if let sid = self.sessionId {
                        Task {
                            if let session = await ChatStore.shared.getSession(sid),
                               let title = session.title, !title.isEmpty {
                                await MainActor.run {
                                    SessionActivityTracker.shared.updateSessionTitle(sid, title: title)
                                }
                            }
                        }
                    }
                    // [T-ios-ipad-sidebar-spinner-stale-after-resend] Re-assert
                    // the draft→real alias on every activation. On iPad the
                    // sidebar keeps showing the new chat's row under its DRAFT
                    // id (ContentView.displaySessions builds a proxy with
                    // id=draftId so List(selection:) stays valid), and that row
                    // reads `isActive(draftId)`. The alias was registered once at
                    // draft→real migration, but `setInactive(real)` CLEARS it
                    // (it drops aliases pointing at a now-inactive session). So
                    // after the first stop the alias is gone; a resend calls
                    // setActive(real) but the sidebar proxy — still keyed by
                    // draftId — no longer resolves, and its spinner never spins
                    // again until the user navigates away (which collapses the
                    // proxy to the real id). Re-registering the alias here on
                    // each true-transition keeps the draft-keyed row in sync.
                    if let did = self.draftId, did != activeKey, self.sessionId != nil {
                        SessionActivityTracker.shared.setDraftAlias(draft: did, real: activeKey)
                    }
                } else {
                    SessionActivityTracker.shared.setInactive(activeKey, source: src)
                    // Safety net: if the draft id ever ended up in the tracker
                    // (e.g. from a prior send() that started before ensureSession
                    // returned), scrub it on this transition too so it can't
                    // orphan.
                    if let did = self.draftId, did != activeKey {
                        SessionActivityTracker.shared.setInactive(did, source: src + " (stray draftId)")
                    }
                    // [T-deferred-sync-reload] Drain any sync reloads that
                    // arrived during the send so the UI catches up with the DB
                    // now that the stream finished.
                    // [T-ios-defer-icloud-sync-after-stop] BUT not while the
                    // post-stop hold is active — replaying a reload here is the
                    // exact overwrite we're preventing. Keep the flag armed; the
                    // hold release (timer / leave / background) replays it.
                    if self.pendingSyncReloadOnIdle, let sid = self.sessionId {
                        if self.isSyncHeld {
                            logger.info("[ReloadTrace] HOLD reason=isProcessing→false sid=\(sid.prefix(8)) — deferred reload kept until post-stop hold releases")
                        } else {
                            self.pendingSyncReloadOnIdle = false
                            logger.info("[ReloadTrace] DRAIN reason=isProcessing→false sid=\(sid.prefix(8)) — replaying deferred sync reload")
                            Task { @MainActor in
                                await self.reloadMessagesFromDB(reason: "deferredSyncReloadOnIdle")
                            }
                        }
                    }
                }
            }

        // When the mic starts capturing, immediately silence any in-progress
        // reply TTS (capture and playback are mutually exclusive — no echo). New
        // speech is already suppressed by `canSpeakNow`; this stops the current
        // System utterance too (the cloud queue is stopped by the panel).
        captureSuppressCancellable = VoiceModePreference.shared.$isCapturing
            .removeDuplicates()
            .sink { [weak self] capturing in
                if capturing { self?.stopSpeech() }
            }

        // A media attachment preempted reply TTS — stop the System synthesizer
        // (cloud queue already stopped by the coordinator). Don't auto-resume.
        mediaPreemptCancellable = NotificationCenter.default
            .publisher(for: AudioSessionCoordinator.replyTTSPreemptedNotification)
            .sink { [weak self] _ in
                guard let self else { return }
                if self.speechSynthesizer.isSpeaking {
                    self.speechSynthesizer.stopSpeaking(at: .immediate)
                }
                self.isReadingAloud = false
                self.speechPaused = false
            }

        // Read-replies is now GLOBAL state (VoiceOutputState.shared). Forward its
        // changes so views observing `vm.speakEnabled` refresh, and stop this VM's
        // System TTS the moment it's turned off anywhere.
        voiceStateCancellable = VoiceOutputState.shared.$isEnabled
            .dropFirst()                 // skip the synchronous current-value emit
            .removeDuplicates()
            .sink { [weak self] enabled in
                guard let self else { return }
                self.objectWillChange.send()
                if !enabled { self.stopSpeech() }
            }
    }

    deinit {
        let vmId = vmInstanceId
        // Snapshot tracker-relevant state at deinit so we can spot leaks: if
        // isProcessing was still true when the vm is about to die, the
        // corresponding sessionId/draftId keys will remain stuck in
        // `SessionActivityTracker.activeSessions` because the `$isProcessing`
        // sink won't fire once self is gone. Fields are MainActor-isolated
        // and deinit is nonisolated; `_deinitSnapshot` is updated on the
        // main actor during normal flow so we can read it here safely.
        logger.info("🔄SESSION [vm=\(vmId)] deinit lastKnown: \(self._deinitSnapshot)")
        if let observer = fontChangeObserver {
            NotificationCenter.default.removeObserver(observer)
        }
        if let observer = syncChangeObserver {
            NotificationCenter.default.removeObserver(observer)
        }
        if let observer = backgroundSyncHoldObserver {
            NotificationCenter.default.removeObserver(observer)
        }
        if let observer = bgHintForegroundObserver {
            NotificationCenter.default.removeObserver(observer)
        }
        if let observer = snapshotForegroundObserver {
            NotificationCenter.default.removeObserver(observer)
        }
        if let observer = detachedLoopEndObserver {
            NotificationCenter.default.removeObserver(observer)
        }
    }

    /// [T-tool-bg-suspended-hint] On foreground return, mark still-running
    /// browser tool blocks that spanned the just-ended background period and
    /// have now run longer than `bgHintBrowserThreshold`. Skips entirely when
    /// enhanced background is already effective (nothing to suggest). In-memory only.
    @MainActor
    func markLongBackgroundBrowserTasks() {
        defer { bgHintBackgroundEntryDate = nil }
        guard let _ = bgHintBackgroundEntryDate else { return }
        guard !BackgroundKeepAliveManager.shared.enhancedBackgroundEffective else { return }
        let now = Date()
        for msg in messages where msg.role == .assistant {
            for block in msg.blocks {
                guard case .browserTool = block.kind else { continue }
                guard case .running = block.toolStatus else { continue }
                guard let start = block.toolStartTime,
                      now.timeIntervalSince(start) > Self.bgHintBrowserThreshold else { continue }
                block.wasBackgroundSuspended = true
            }
        }
    }

    /// Clear all cached attributed strings so they re-render with the new font size.
    /// Called by the coordinator before reconfiguring cells to guarantee ordering.
    @MainActor
    func invalidateAttributedStringCaches() {
        for msg in messages {
            for block in msg.blocks {
                if block.cachedAttributedString != nil {
                    block.cachedAttributedString = nil
                }
            }
        }
        if !transitionSuspended { objectWillChange.send() }
    }

    // MARK: - Published State

    @Published var messages: [ChatMessage] = []
    /// [T-voice-input-mode-preference-ios] True when a voice session
    /// contributed to the CURRENT composition (set on recording start by any
    /// path: mic tap, quick action, preference auto-entry). Cleared whenever
    /// the composer empties, so send() can detect "composed without voice
    /// since the composer was last cleared" and flip the remembered
    /// input-mode preference back to "text".
    var voiceUsedInComposition = false
    @Published var inputText = "" {
        didSet {
            if inputText.isEmpty && !oldValue.isEmpty {
                voiceUsedInComposition = false
                #if DEBUG
                logger.info("🔑DRAFT [vm=\(self.vmInstanceId)] inputText CLEARED (was '\(String(oldValue.prefix(30)))') sessionId=\(self.sessionId ?? "nil") draftId=\(self.draftId ?? "nil") isProcessing=\(self.isProcessing)")
                #else
                logger.info("🔑DRAFT [vm=\(self.vmInstanceId)] inputText CLEARED (was \(oldValue.count)ch) sessionId=\(self.sessionId ?? "nil") draftId=\(self.draftId ?? "nil") isProcessing=\(self.isProcessing)")
                #endif
            }
            updateSlashMenuState()
            updateMentionMenuState()
        }
    }
    /// Caret position (character offset) published by the input text view.
    /// Used by the `@` mention detector to locate the active token.
    @Published var inputCaret: Int = 0 {
        didSet {
            updateMentionMenuState()
            // If the caret arrived at the desired location, clear the pending
            // request so subsequent edits aren't forced back.
            if let p = pendingCaret, p == inputCaret {
                pendingCaret = nil
            }
        }
    }
    /// One-shot request to move the caret to a specific offset. Cleared once
    /// the text view publishes a matching caret position via `inputCaret`.
    @Published var pendingCaret: Int?
    /// Plain string capture of the vm state for diagnostic logging from deinit
    /// (which is nonisolated and can't touch @Published MainActor properties).
    /// Updated on every isProcessing flip and on send entry.
    nonisolated(unsafe) var _deinitSnapshot: String = "isProcessing=false session=nil draft=nil"

    @Published var isProcessing = false {
        didSet {
            _deinitSnapshot = "isProcessing=\(isProcessing) session=\(sessionId ?? "nil") draft=\(draftId ?? "nil")"
            if isProcessing && !oldValue {
                // Agent loop starting — defer iCloud sync sends until completion
                Task { await ChatStore.shared.setSyncSendDeferred(true) }
                // [T-ios-defer-icloud-sync-after-stop] A new turn supersedes any
                // pending post-stop hold; clear it WITHOUT a catch-up sync (the
                // new turn re-pauses sync via setSyncSendDeferred anyway).
                if postStopSyncHoldUntil != nil {
                    postStopSyncHoldUntil = nil
                    postStopSyncHoldTimer?.invalidate()
                    postStopSyncHoldTimer = nil
                    logger.info("[SyncHold] CLEAR — new turn started, superseding post-stop hold")
                }
                // Begin watching for main-thread hangs while streaming is
                // active. Captures a backtrace whenever the main runloop
                // doesn't drain for >1s, plus a snapshot of streamed text
                // around the stall, so we can confirm whether the 0x8BADF00D
                // watchdog lands inside _fillLayoutHole, SwiftUI Layout, or
                // elsewhere — and correlate with the content being rendered.
                StreamingHangLogger.shared.acquire(reason: "isProcessing=true session=\(sessionId ?? "nil")")
            } else if !isProcessing && oldValue {
                // [T-ios-defer-icloud-sync-after-stop] Agent loop finished. Do
                // NOT flush the deferred iCloud push or replay a pull reload now
                // — that immediate sync is what overwrote the just-finished
                // candidate. Instead enter the post-stop hold: both directions
                // stay paused for the grace window, then a single catch-up sync
                // runs on release (60s timer / leave session / background).
                beginPostStopSyncHold()
                StreamingHangLogger.shared.release(reason: "isProcessing=false session=\(sessionId ?? "nil")")
                nmAfterTurn() // nanoMuse: goals, the feed and the naming flow read the reply just finished
                // [T-ios-ui-frozen-on-tool-while-loop-runs] Force one snapshot
                // re-apply from the CURRENT in-memory messages at loop end.
                //
                // Why this is needed: during a multi-turn agent loop, tool blocks
                // are appended to the EXISTING last-assistant ChatMessage. The
                // messages ARRAY doesn't change, so the Coordinator's `$messages`
                // sink never re-fires and the per-message block-count subscription
                // can miss the appends — the new tool capsules are in the data
                // model but never get cells. The loop-end full reload that should
                // rebuild them goes through `reloadMessagesFromDB`, which is held
                // by the post-stop SyncHold and then SKIP-LOADs (`hashSame=true`,
                // because the DB baseline already advanced as the loop persisted),
                // so it never repaints. Result: the UI froze on the last-rendered
                // capsule for minutes while many turns ran un-rendered.
                //
                // `retrySnapshotReloadSignal` already does exactly the right thing
                // — re-applies the diffable snapshot from `vm.messages` even when
                // the array identity is unchanged (its original use: in-place
                // block mutation on retry). It is a pure UI re-render from memory:
                // it does NOT touch the DB / reload / SyncHold, so it can't
                // overwrite unpersisted content. Idempotent (the snapshot diff is
                // a no-op when nothing changed).
                //
                // CRITICAL guard — only fire when FOREGROUND and not UI-suspended:
                // the Coordinator's applySnapshot does a synchronous
                // `layoutIfNeeded()` (cell creation + self-sizing) on the main
                // thread. For a large history that is heavy work; running it while
                // backgrounded risks the 0x8BADF00D background-render watchdog
                // SIGKILL that `streamingUIUpdatesSuspended` exists to prevent. If
                // the loop ends while suspended/backgrounded, the Coordinator
                // already has `hasPendingSnapshot=true` and the suspend-resume hook
                // (T-ios-ui-blocks-lost-suspend-resume) flushes it on the next
                // foreground transition — so we must NOT force-apply here. We only
                // cover the foreground case (the actual freeze: block-count sub
                // missed in-place appends with NO suspend involved). Also gated on
                // `!transitionSuspended` so a session-switch outgoing VM doesn't
                // poke a tearing-down view graph (same guard as the manual
                // objectWillChange.send sites).
                // [T-blockslost-defensive defect ③] The flag ASSIGNMENT is no
                // longer wrapped in the `!transitionSuspended` gate: setting
                // `needsSnapshotReloadOnResume` touches no view, so the gate —
                // which exists to keep view-graph pokes out of the 0.4s
                // session-switch animation window — was pure collateral here.
                // A loop that ended inside that window previously left NO flag
                // behind, so nothing ever replayed for it. The gate still
                // protects the only view-touching action (the immediate
                // signal send below), whose conditions are unchanged.
                let inTransitionWindow = transitionSuspended
                if !inTransitionWindow,
                   !streamingUIUpdatesSuspended,
                   UIApplication.shared.applicationState == .active,
                   let sid = sessionId, Self.activeSessionId == sid {
                    retrySnapshotReloadSignal.send()
                } else {
                    needsSnapshotReloadOnResume = true
                    let totalBlocks = messages.reduce(0) { $0 + $1.blocks.count }
                    let lastBlocks = messages.last?.blocks.count ?? 0
                    let reason: String
                    if streamingUIUpdatesSuspended {
                        reason = "suspended"
                    } else if UIApplication.shared.applicationState != .active {
                        reason = "backgrounded"
                    } else if let sid = sessionId, Self.activeSessionId != sid {
                        reason = "no subscriber (active=\(Self.activeSessionId?.prefix(8) ?? "nil"))"
                    } else {
                        reason = "transition window"
                    }
                    logger.info("[BlocksLost] DEFERRED retrySnapshot — \(reason) at loop end. sid=\(sessionId?.prefix(8) ?? "nil") vm=\(vmInstanceId) transitionWindow=\(inTransitionWindow) totalBlocks=\(totalBlocks) lastMsgBlocks=\(lastBlocks) msgCount=\(messages.count)")
                }
                // [T-ios-detached-vm-loop-end] When an agent loop finishes on
                // a VM that is NOT the currently-displayed one (user navigated
                // away mid-loop), the final DB writes are invisible to the
                // displayed VM. Post a notification so the active VM for this
                // session reloads from DB and picks up the new data.
                if let sid = sessionId, Self.activeSessionId != sid {
                    logger.info("[BlocksLost] DETACHED loop end — posting reload for sid=\(sid.prefix(8)) (active=\(Self.activeSessionId?.prefix(8) ?? "nil"))")
                    NotificationCenter.default.post(name: .sessionAgentLoopDidEnd, object: sid)
                }
            }
        }
    }
    @Published var canResume = false {
        didSet {
            // [T-ios-cancel-reload-overwrite] reloadMessagesFromDB defers a
            // sync reload while `canResume` is true and the in-memory candidate
            // holds unpersisted interrupted content (so the reload can't
            // overwrite it). Once the interrupted state clears (Resume finished
            // / a normal turn completed and persisted everything), replay the
            // deferred reload so iCloud-synced changes finally land.
            if oldValue && !canResume && pendingSyncReloadOnIdle, let sid = sessionId {
                // [T-ios-retry-usermsg-vanish] Don't replay the deferred reload
                // if canResume is being cleared as the FIRST step of a retry
                // truncation — the reload would race the in-flight
                // messages/DB truncation and can drop the retried user message
                // from the UI. Leave pendingSyncReloadOnIdle armed; the retry's
                // own completion (isProcessing→false) drains it safely.
                if isTruncatingForRetry {
                    logger.info("[ReloadTrace] SKIP reason=canResume→false sid=\(sid.prefix(8)) — retry truncation in progress; deferred reload stays armed")
                } else {
                    pendingSyncReloadOnIdle = false
                    logger.info("[ReloadTrace] DRAIN reason=canResume→false sid=\(sid.prefix(8)) — replaying deferred sync reload after interrupted state cleared")
                    Task { @MainActor [weak self] in
                        await self?.reloadMessagesFromDB(reason: "deferredAfterResumeCleared")
                    }
                }
            }
        }
    }
    /// [T-ios-streamdiag-phantom-model] LEGACY FALLBACK DEFAULT — never
    /// written anywhere; permanently holds `.claudeHaiku45`. The real model
    /// selection flows through `activeEntryId` → `ProviderConfigStore`.
    /// The only legitimate reads are `?? selectedModel`
    /// last-resort fallbacks when entry resolution fails. NEVER log or display this as "the current model":
    /// the SSE stall diagnostics did exactly that, and a stall investigation
    /// was nearly pinned on claude-haiku-4-5 — a model the session never used.
    @Published var selectedModel: LLMModel = .claudeHaiku45
    @Published var isLoadingSession = false
    /// False until the FIRST loadSession() for this vm completes. Lets the view
    /// distinguish "entering the session, nothing rendered yet" (show the soft
    /// centered loading card) from every later reload — iCloud sync, compaction,
    /// stale-cache refresh — which must keep the unobtrusive spinner and never
    /// cover content the user is already reading. Not @Published on purpose: it
    /// only ever changes alongside isLoadingSession, whose publish already
    /// re-evaluates the view.
    var hasCompletedInitialLoad = false
    @Published var errorMessage: String?

    /// [T-ios-retry-keyboard] Marks the in-flight turn as one the user started
    /// by tapping Retry / Resume on an EXISTING failed message, rather than by
    /// sending something new.
    ///
    /// The auto-focus-after-reply observer keys off the `isProcessing` true→false
    /// edge, and a retry produces exactly that edge — so re-running an old
    /// failure looked identical to "a reply just finished" and popped the
    /// keyboard. That is wrong for a retry specifically: the user's gesture was
    /// "send this again", not "let me type", and the composer rising covers the
    /// error they are trying to read.
    ///
    /// Deliberately NOT "suppress focus whenever a turn fails": auto-focus at
    /// the moment a fresh send fails is existing, wanted behaviour. The
    /// distinction being drawn is the ORIGIN of the turn, not its outcome.
    ///
    /// Not @Published — the observer reads it synchronously inside the
    /// isProcessing handler, and publishing it would re-render the whole chat
    /// on every retry for no visual reason.
    var turnStartedByRetry = false
    /// Signal to trigger scroll-to-bottom in views (not @Published to avoid full view diff).
    let scrollToBottomSignal = PassthroughSubject<Void, Never>()
    /// Fired when the view model wants the composer to grab keyboard focus
    /// (e.g. after a `/skill` tap fills the input — the user expects to
    /// immediately type their question without an extra tap on the field).
    let requestComposerFocusSignal = PassthroughSubject<Void, Never>()
    /// Force scroll-to-bottom AND re-enable auto-scroll. Used only for explicit user actions
    /// (send, enqueue, session reuse) — NOT during streaming, so user scroll position is respected.
    let forceScrollToBottom = PassthroughSubject<Void, Never>()
    /// Force scroll-to-top (first message). Used by the floating "scroll to
    /// first message" button — a counterpart to forceScrollToBottom that does
    /// NOT change auto-scroll mode (jumping to the top is always a browse action).
    let forceScrollToTop = PassthroughSubject<Void, Never>()
    /// Signal sent when a text block transitions from empty to non-empty content.
    /// The coordinator reconfigures the affected cell so UIHostingConfiguration
    /// re-measures its height (UIKit doesn't always trigger preferredLayoutAttributesFitting
    /// reliably when the SwiftUI body changes inside a UIHostingConfiguration).
    let blockContentFilledSignal = PassthroughSubject<(messageId: UUID, blockId: UUID), Never>()
    /// Content offset Y published on each scroll event (for debug jitter monitoring).
    let contentOffsetYSignal = PassthroughSubject<CGFloat, Never>()
    /// Content size height delta signal (for debug jitter monitoring).
    let contentSizeDeltaSignal = PassthroughSubject<CGFloat, Never>()
    /// Fired after a retry truncation to force the message list to re-apply its
    /// diffable snapshot. Needed because `retryFromToolBlock`'s sub-message path
    /// mutates `messages[i].blocks` in-place without changing the messages
    /// array count, so `$messages` won't fire a new value and the UIKit-backed
    /// `CollectionViewMessageListV3` (which doesn't observe `objectWillChange`)
    /// would otherwise keep showing the pre-cut block identifiers.
    let retrySnapshotReloadSignal = PassthroughSubject<Void, Never>()
    /// Whether the message list is scrolled near the bottom. Updated by CollectionViewMessageList.
    @Published var isNearBottom: Bool = true

    /// Whether the viewport is already at the very first user turn's top — i.e.
    /// the up-button ("scroll to previous turn") has nowhere further up to go.
    /// Drives ONLY the up-button's visibility (the down-button still keys off
    /// isNearBottom): once the user has walked all the way up, the up-button
    /// hides. Updated by CollectionViewMessageList on scroll/jump.
    @Published var isAtFirstTurn: Bool = false

    /// [ScrollDiag] View-layer record of a scroll-jump button's actual SwiftUI
    /// mount/unmount, so a ring dump (debug.scrollMetrics) can be diffed against
    /// the VM-side buttonsVisible. `up` picks which button; `visible` is true on
    /// appear, false on disappear. DEBUG-only; compiled out in Release.
    func recordScrollButtonRender(up: Bool, visible: Bool) {
        #if DEBUG
        ScrollMetricsRecorder.shared.record(
            kind: "btnRender",
            a: visible ? 1 : 0,
            pos: "\(up ? "up" : "down")-\(visible ? "appear" : "disappear") vmNearBottom=\(isNearBottom)")
        #endif
    }

    // Note: Stream throttle timestamps (lastTextDeltaFlush, lastFileWriteStreamUpdate,
    // lastToolInputStreamUpdate) are now local vars inside processStreamEvents().
    /// When enabled, agent responses and tool descriptions are spoken aloud.
    /// Initialized from the persisted "Read replies" preference so an already-on
    /// toggle drives streaming TTS for new chats.
    /// Read-replies on/off. NOT per-session state — proxies the GLOBAL
    /// `VoiceOutputState.shared` so toggling in any session (or the home screen)
    /// is reflected everywhere. `voiceStateCancellable` (set in init) forwards the
    /// global object's changes to this VM so views observing `vm.speakEnabled`
    /// still refresh.
    var speakEnabled: Bool {
        get { VoiceOutputState.shared.isEnabled }
        set { VoiceOutputState.shared.isEnabled = newValue }
    }
    // MARK: - Compact State
    /// Whether the slash command menu should be shown.
    @Published var showSlashMenu = false
    /// Filter text after "/" in the input.
    @Published var slashFilter = ""
    /// Currently highlighted index in the slash menu (-1 = none selected).
    @Published var slashMenuSelectedIndex = -1
    /// When false, memory_write tool calls are skipped (returns "Memory disabled") in this session.
    @Published var memoryEnabled = true

    // MARK: - Session Stats
    // Tool snapshots
    @Published var toolSnapshots: [ToolSnapshotItem] = []

    // Attachments
    @Published var attachments: [InputAttachment] = []
    /// Number of videos currently being imported from the photo picker.
    @Published var loadingVideoCount = 0

    /// Old iOS releases visibly jitter when the actively streaming markdown block
    /// re-self-sizes during user scroll/deceleration. While this flag is set, the
    /// newest streamed text snapshot is buffered and only applied after scrolling settles.
    private struct DeferredStreamingTextUpdate {
        let messageId: UUID
        let blockId: UUID
        let text: String
        let parsedMarkdown: MarkdownContent?
        let cacheAttributedString: Bool
    }
    private var deferredStreamingTextUpdates: [DeferredStreamingTextUpdate] = []
    private(set) var streamingUIUpdatesSuspended = false

    /// Set when `isProcessing` transitions to false but `retrySnapshotReloadSignal`
    /// cannot fire because `streamingUIUpdatesSuspended` is true. Cleared when the
    /// suspend lifts — at that point the snapshot rebuild is safe and is replayed.
    private var needsSnapshotReloadOnResume = false

    /// [T-ios-ui-blocks-lost-suspend-resume] Fired on the main thread whenever
    /// `streamingUIUpdatesSuspended` transitions from true → false, from ANY
    /// path (scroll-settle resume, transition resume, explicit clear). The
    /// message-list Coordinator registers this so it can rebuild a snapshot it
    /// deferred while suspended (`hasPendingSnapshot`). Without it, a suspend
    /// window that opens during a multi-tool agent loop and closes after the
    /// stream ends has no subscription left to trigger the deferred flush, so
    /// the trailing assistant blocks never render even though they're in the DB.
    var onStreamingUIUpdatesResumed: (() -> Void)?

    /// Single chokepoint for clearing `streamingUIUpdatesSuspended`. Sets the
    /// flag false (idempotent) and, if it actually transitioned, fires the
    /// resume hook so deferred consumers (the Coordinator snapshot) can catch
    /// up. Callers that need the VM-side deferred-text flush still call it
    /// themselves; this only owns the flag + hook.
    private func clearStreamingUIUpdatesSuspended() {
        guard streamingUIUpdatesSuspended else { return }
        streamingUIUpdatesSuspended = false
        onStreamingUIUpdatesResumed?()
        if needsSnapshotReloadOnResume {
            needsSnapshotReloadOnResume = false
            let totalBlocks = messages.reduce(0) { $0 + $1.blocks.count }
            let lastBlocks = messages.last?.blocks.count ?? 0
            logger.info("[BlocksLost] REPLAY retrySnapshot — suspend cleared. sid=\(sessionId?.prefix(8) ?? "nil") totalBlocks=\(totalBlocks) lastMsgBlocks=\(lastBlocks) msgCount=\(messages.count)")
            retrySnapshotReloadSignal.send()
        }
    }

    /// Called from AIChatView.onAppear REUSING path. When the agent loop ended
    /// while the user was away (no CollectionView subscriber), the
    /// `retrySnapshotReloadSignal` fired into the void and
    /// `needsSnapshotReloadOnResume` may still be set. The `didBecomeActive`
    /// observer only covers background→foreground; this covers the in-app
    /// navigation case (user switches between sessions while the app stays
    /// active). Sends `retrySnapshotReloadSignal` after a short delay so the
    /// newly-mounted CollectionView's `bindViewModel` subscription is already
    /// installed when the signal arrives.
    @MainActor
    func consumeDeferredSnapshotIfNeeded() {
        // [T-blockslost-defensive] Entry state is logged even when there is
        // nothing to consume — a silent no-op here is indistinguishable from
        // "flag was consumed into the void earlier" (defect ②'s signature)
        // when triaging from device logs.
        logger.info("[BlocksLost] consumeDeferred onAppear-reuse sid=\(sessionId?.prefix(8) ?? "nil") vm=\(vmInstanceId) needsFlag=\(needsSnapshotReloadOnResume)")
        guard needsSnapshotReloadOnResume else { return }
        needsSnapshotReloadOnResume = false
        let totalBlocks = messages.reduce(0) { $0 + $1.blocks.count }
        let lastBlocks = messages.last?.blocks.count ?? 0
        logger.info("[BlocksLost] REPLAY retrySnapshot — onAppear reuse consumed deferred. sid=\(sessionId?.prefix(8) ?? "nil") totalBlocks=\(totalBlocks) lastMsgBlocks=\(lastBlocks) msgCount=\(messages.count)")
        DispatchQueue.main.async { [weak self] in
            self?.retrySnapshotReloadSignal.send()
        }
    }

    /// [T-ios-scroll-suspend-leak] Compress a `Thread.callStackSymbols` frame to
    /// just the demangled Swift function name (drops the module load address,
    /// index, and image name that make raw frames unreadable in logs). Used only
    /// for the [SuspendState] transition trace.
    private static func shortFrame(_ raw: String) -> String {
        // Raw frame looks like:
        // "3   nanoMuse   0x0000000104abcd12 $s5Minis... mangled ... + 40"
        // Prefer the human name after the mangled symbol if present, else the
        // whitespace-collapsed tail.
        let parts = raw.split(separator: " ", omittingEmptySubsequences: true)
        // The mangled/demangled symbol is typically the 4th token onward.
        guard parts.count >= 4 else { return raw.trimmingCharacters(in: .whitespaces) }
        let symbol = parts[3...].joined(separator: " ")
        // Strip the trailing " + <offset>" and cap length.
        let trimmed = symbol.split(separator: "+").first.map { String($0).trimmingCharacters(in: .whitespaces) } ?? symbol
        return String(trimmed.prefix(80))
    }

    /// True while this vm is the OUTGOING side of a session-switch transition.
    /// During the brief window when the UICollectionView/SwiftUI host views of
    /// the previous session are being torn down and the new session's views
    /// are being mounted, both ViewGraphs share the same AsyncRenderer thread.
    /// A concurrent mutation on the outgoing vm here can cause
    /// AG::Subgraph::NodeCache::~NodeCache to deref a dangling pointer
    /// (FB13213926, recurring), evidenced by build-48 crash
    /// Minis-2026-06-01-134710.ips: user switched sessions while both vms had
    /// `isProcessing=true`, EXC_BAD_ACCESS in
    /// `_UIHostingView.isHiddenForReuse.setter → ViewGraphHost.updateRemovedState
    /// → AG::Subgraph::invalidate_now → AG::Subgraph::NodeCache::~NodeCache`.
    /// While `transitionSuspended` is true:
    ///   * `streamingUIUpdatesSuspended` is force-true (text-block flush defer)
    ///   * Manual `objectWillChange.send()` callers consult `isTransitionSuspended`
    ///     and elide the publish when true (retry / edit / thinking-level
    ///     paths). The next genuine state change after resume re-publishes.
    private(set) var transitionSuspended = false
    /// Public read so the manual `objectWillChange.send()` call sites can gate.
    var isTransitionSuspended: Bool { transitionSuspended }

    /// [T-ios-stream-publish-transition-gap] Publish unless this vm is the
    /// outgoing side of a navigation transition.
    ///
    /// Every manual `objectWillChange.send()` on a STREAMING path must go
    /// through this. The audit that added it found the mitigation only half
    /// wired: `setSuspendedForTransition` was being set correctly by both
    /// ContentView observers (4300d0a29 iPad, db9fc144f iPhone), and the four
    /// low-frequency publishers (retry / edit / cache-invalidate /
    /// thinking-level) consulted `transitionSuspended` — but the four
    /// HIGHEST-frequency ones, all in `+SSEStream.swift`, published
    /// unconditionally. Those are precisely the mutations the 2026-08-10 crash
    /// log shows still running during (and after) the hosting-view teardown:
    /// `[TOOL:STREAMING]` at 19:23:26.735 / 27.138 / 27.349 is the `:718` site,
    /// firing across a transition that completed at 27.213.
    ///
    /// Eliding is safe because a suspended vm is off-screen by construction:
    /// SwiftUI re-reads the whole model when the view is next displayed, the
    /// resume path (`setSuspendedForTransition(false)`) publishes explicitly,
    /// and the underlying `messages` mutation has already happened — only the
    /// notification is dropped, never data.
    func publishUnlessTransitioning() {
        guard !transitionSuspended else { return }
        objectWillChange.send()
    }

    /// True for the synchronous window of `retryFromMessage` /
    /// `retryFromToolBlock`: from the moment we start clearing `canResume` /
    /// truncating `messages` until the DB truncation (`deleteMessagesAfter`)
    /// has completed. While set, a deferred iCloud-sync `reloadMessagesFromDB`
    /// must NOT run — it would rebuild `messages` from a DB snapshot taken
    /// mid-truncation (before/around the delete) and can drop the retried user
    /// message from the UI even though it survives in agentHistory (so the
    /// reply is based on it but its bubble vanishes). Reload calls skip+rearm
    /// while this is true, and the canResume didSet does not replay the
    /// deferred reload; the next safe idle drains it. [T-ios-retry-usermsg-vanish]
    var isTruncatingForRetry = false

    // MARK: - Browser
    let browserTabPool = BrowserTabPool()

    // MARK: - Speech

    private let speechSynthesizer = AVSpeechSynthesizer()
    private lazy var speechDelegate = SpeechFinishedDelegate()
    /// True when speech is paused (not stopped). Toggled by the floating speech button.
    @Published var speechPaused = false
    var nmReadsOnce = false // nanoMuse: this one answer is read although Read replies is off (NanoMuseReadAloud)

    /// True when the synthesizer is actively speaking or has queued utterances.
    var isSpeaking: Bool {
        speechSynthesizer.isSpeaking
    }

    /// Current read-replies speed multiplier, mirrored for the player control.
    /// Source of truth is VoiceOutputPreferences.speedMultiplier.
    @Published var speechSpeed: Float = VoiceOutputPreferences.speedMultiplier

    /// True once the first reply utterance has been handed to a TTS engine — used
    /// by the player control to collapse from expanded to compact on first speak.
    @Published var isReadingAloud = false

    /// Whether the floating speech player control is expanded (vs compact). Lives
    /// here so the chat view can overlay a tap-to-dismiss layer while expanded.
    /// Defaults to COMPACT — expansion is only initiated by an explicit user action
    /// that turns reading on (so a new session / relaunch shows compact).
    @Published var speechPlayerExpanded = false

    /// Explicitly set the playback speed (player control speed chip).
    func setSpeechSpeed(_ s: Float) {
        VoiceOutputPreferences.speedMultiplier = s
        speechSpeed = s
        // Apply to the currently-playing cloud audio in real time (System TTS
        // can't re-rate a queued utterance, so it takes effect on the next one).
        VoiceOutputPlayer.shared.setRate(s)
        syncSpeechStateToGlobal()
    }

    /// Cycle to the next speed step (1.0→1.25→1.5→2.0→1.0).
    func nextSpeechSpeed() {
        let steps = VoiceOutputPreferences.speedSteps
        let cur = VoiceOutputPreferences.speedMultiplier
        let idx = steps.firstIndex(of: cur) ?? 0
        setSpeechSpeed(steps[(idx + 1) % steps.count])
    }

    /// Pause or resume speech playback (handles both System + cloud engines).
    func toggleSpeechPause() {
        if speechPaused {
            // Resume
            if speechSynthesizer.isPaused { speechSynthesizer.continueSpeaking() }
            VoiceOutputPlayer.shared.resume()
            speechPaused = false
        } else {
            // Pause
            if speechSynthesizer.isSpeaking { speechSynthesizer.pauseSpeaking(at: .word) }
            VoiceOutputPlayer.shared.pause()
            speechPaused = true
        }
        syncSpeechStateToGlobal()
    }

    /// Read an entire assistant reply aloud FROM THE START. Clears any in-progress
    /// TTS (so it doesn't overlap), enables read-replies, then queues the whole
    /// reply split into sentences. No-op while that reply is still streaming (the
    /// caller greys the menu item out, but we guard here too).
    func readReplyFromStart(_ message: ChatMessage) {
        // Build the reply's plain text from its text blocks.
        let fullText = message.blocks
            .compactMap { block -> String? in
                if case .text = block.kind { return block.content }
                return nil
            }
            .joined(separator: "\n\n")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !fullText.isEmpty else { return }
        if PuckCall.shared.keepsQuiet() { return } // nanoMuse: never over Puck's voice on a call
        NanoMuseReadAloud.shared.read(fullText, mid: message.id.uuidString, in: self) // nanoMuse: once, with the server's voice; no switch is turned
    }

    /// [T-readaloud-menu-force-unmute] Lift a TEMPORARY mute because the user
    /// explicitly asked for read-aloud from a long-press menu.
    ///
    /// The mute switch (capsule speaker) is meant to silence *automatic* reply
    /// TTS, not to veto a deliberate "read this" tap. Since `canSpeakNow` folds
    /// `isMuted` into its gate, leaving it set made those menu actions no-ops
    /// with no user-visible feedback.
    ///
    /// Only `isMuted` is touched — deliberately NOT `isEnabled`, so this cannot
    /// resurrect read-replies for someone who switched the feature fully off;
    /// callers that want it on (e.g. `readReplyFromStart`) enable it themselves.
    /// `isMuted`'s `didSet` persists the change, matching what a manual un-mute
    /// tap on the capsule does. Mirrors `SelectableMarkdownView`'s
    /// `activateReadAloudState()`, which already did this for the menus that
    /// bypass this view model.
    private func unmuteForExplicitReadAloud() {
        let state = VoiceOutputState.shared
        guard state.isMuted else { return }
        VoiceLog.log("[ReadAloud] explicit menu action — clearing temporary mute")
        state.isMuted = false
    }

    /// Turn read-replies off entirely, stopping playback.
    func disableSpeech(resetSpeed: Bool) {
        stopSpeech()
        speakEnabled = false
        VoiceOutputPreferences.isEnabled = false
        if resetSpeed {
            VoiceOutputPreferences.speedMultiplier = 1.0
            speechSpeed = 1.0
        }
    }

    /// Push this VM's live read-aloud state up to the global VoiceOutputState so
    /// the home-screen capsule reflects it. Also registers this VM as the active
    /// controller so global-capsule actions forward here.
    func syncSpeechStateToGlobal(registerActive: Bool = false) {
        if registerActive { VoiceOutputState.shared.registerActive(self) }
        VoiceOutputState.shared.syncState(reading: isReadingAloud,
                                          paused: speechPaused,
                                          speed: speechSpeed)
    }

    /// Stop all speech and reset paused state.
    func stopSpeech() {
        speechSynthesizer.stopSpeaking(at: .immediate)
        VoiceOutputPlayer.shared.stopAll()
        speechPaused = false
        isReadingAloud = false
        // End the reply-TTS intent (coordinator drops .replyTTS; if nothing else
        // needs audio it deactivates the session).
        AudioSessionCoordinator.shared.end(.replyTTS)
        syncSpeechStateToGlobal()
    }

    /// Session-scoped stop: clears only THIS session's units from the shared
    /// cloud TTS queue (other concurrent chats' queued speech keeps playing) and
    /// stops the System synthesizer (engine-global — it has no queue to scope).
    /// Used at reply start / read-from-start so one chat starting a new reply
    /// can't wipe another chat's in-flight speech, which the old global
    /// `stopSpeech()` did (queue hijack + text loss across concurrent sessions).
    func stopSpeechForThisSession() {
        speechSynthesizer.stopSpeaking(at: .immediate)
        VoiceOutputPlayer.shared.stopSession(sessionId ?? "")
        speechPaused = false
        isReadingAloud = false
        AudioSessionCoordinator.shared.end(.replyTTS)
        syncSpeechStateToGlobal()
    }

    /// Speak text aloud if speakEnabled is on. Interrupts any current speech.
    /// When Background Speak is enabled, configures audio session for .playback
    /// so TTS continues in the background and keeps the process alive.
    func speakText(_ rawText: String) {
        // Strip emoji / non-speakable glyphs before TTS.
        let text = VoiceTextSanitizer.sanitize(rawText)
        // [T-readaloud-menu-force-unmute] Sole caller is the "Read Selection"
        // long-press menu action, i.e. an explicit request to hear THIS text —
        // so lift a temporary mute rather than dropping the request on the
        // floor. Ordered before the `canSpeakNow` guard, which folds in
        // `isMuted` and would otherwise return early.
        unmuteForExplicitReadAloud()
        guard canSpeakNow, !text.isEmpty else { return }
        isReadingAloud = true
        syncSpeechStateToGlobal(registerActive: true)
        // Reply TTS (System + cloud are the SAME source/intent) — declare it once
        // up front; the resolved provider then picks the engine.
        AudioSessionCoordinator.shared.begin(.replyTTS)
        if BackgroundKeepAliveManager.shared.backgroundSpeakEnabled {
            BackgroundKeepAliveManager.shared.stopSilentAudio()
            speechSynthesizer.delegate = speechDelegate
        }
        if speechSynthesizer.isSpeaking {
            speechSynthesizer.stopSpeaking(at: .word)
        }
        let utterance = makeUtterance(text)
        speechSynthesizer.speak(utterance)
    }

    /// Enqueue text for speech without interrupting current utterance.
    /// Used for streaming text playback — sentences are queued in order.
    /// AVSpeechSynthesizer automatically queues multiple speak() calls; the cloud
    /// player keeps its own ordered queue + synthesize pipeline.
    func speakQueued(_ rawText: String) {
        // Strip emoji / non-speakable glyphs before TTS.
        let text = VoiceTextSanitizer.sanitize(rawText)
        guard canSpeakNow, !text.isEmpty else {
            VoiceLog.log("speakQueued SKIP — speakEnabled=\(speakEnabled) isCapturing=\(AudioSessionCoordinator.shared.isCapturing) empty=\(text.isEmpty)")
            return
        }
        isReadingAloud = true
        syncSpeechStateToGlobal(registerActive: true)
        AudioSessionCoordinator.shared.begin(.replyTTS)
        if BackgroundKeepAliveManager.shared.backgroundSpeakEnabled {
            BackgroundKeepAliveManager.shared.stopSilentAudio()
            speechSynthesizer.delegate = speechDelegate
        }
        let utterance = makeUtterance(text)
        speechSynthesizer.speak(utterance)  // queues automatically, does NOT interrupt
    }

    /// Declare the reply-TTS audio intent before System TTS speaks. The
    /// coordinator applies the `.playback/.spokenAudio/.duckOthers` profile (audible
    /// even on silent switch) with a FULL category+mode+options reconfigure — fixing
    /// the bug where a stale `.playback/.mixWithOthers` profile (from the keep-alive
    /// track) was inherited and left System TTS silent / un-ducked.
    @MainActor
    static func ensureSpeechPlaybackSession() {
        AudioSessionCoordinator.shared.begin(.replyTTS)
    }

    /// Whether reply TTS may speak right now: enabled AND the mic isn't capturing
    /// (capture and playback are mutually exclusive — no echo / session fight).
    private var canSpeakNow: Bool {
        // Enabled AND not muted AND not capturing. `canPlay` folds in the temporary
        // mute (capsule speaker) on top of the full on/off `isEnabled`.
        (VoiceOutputState.shared.canPlay || nmReadsOnce) && !VoiceModePreference.shared.isCapturing && PuckCall.shared.phase == .idle // nanoMuse: or this one answer; not during a call
    }

    /// Create an AVSpeechUtterance with the user's speech settings applied.
    private func makeUtterance(_ text: String) -> AVSpeechUtterance {
        let mgr = BackgroundKeepAliveManager.shared
        let utterance = AVSpeechUtterance(string: text)
        let lang = text.range(of: "\\p{Han}", options: .regularExpression) != nil ? "zh-CN" : "en-US"
        // Stage 1: if the user picked a SPECIFIC System voice model in the Voice
        // Output selection, honor it directly (one voice for all languages). Only
        // fall back to the legacy per-language auto-selection when no specific
        // voice is chosen — so existing users see no behavior change.
        if let vid = VoiceProviderResolver.resolvedSystemOutputVoiceId(),
           let picked = AVSpeechSynthesisVoice(identifier: vid) {
            utterance.voice = picked
        } else {
            utterance.voice = mgr.voiceForLanguage(lang)
        }
        // Apply the read-replies speed multiplier on top of the user's base rate,
        // clamped to AVSpeechUtterance's valid range.
        let mult = VoiceOutputPreferences.speedMultiplier
        utterance.rate = min(AVSpeechUtteranceMaximumSpeechRate,
                             max(AVSpeechUtteranceMinimumSpeechRate, mgr.speechRate * mult))
        utterance.pitchMultiplier = SystemVoicePreferences.pitch
        utterance.volume = SystemVoicePreferences.volume
        return utterance
    }

    // MARK: - Private

    /// Session ID for persistence integration. Set by the view on appear.
    var sessionId: String? {
        didSet { browserTabPool.sessionId = sessionId }
    }

    /// The draft ID assigned by the parent view (e.g. "__new__<UUID>").
    /// Included in `.sessionDidCreate` notification so the parent can correlate.
    var draftId: String?

    /// Source tag written to the session record on creation (e.g. "shortcut").
    var sessionSource: String?

    /// Currently active session ID — accessible from anywhere for minis:// URL resolution.
    /// Updated whenever a session is loaded.
    nonisolated(unsafe) static var activeSessionId: String?
    /// Timestamp when onAppear fires — used to measure end-to-end load latency.
    nonisolated(unsafe) static var onAppearTimestamp: CFAbsoluteTime = 0

    /// The conversation as it is stored.
    var agentHistory: [AgentMessage] = []

    // MARK: - Compact Marker (Phase B)
    /// The latest compact marker of this session, for the line in the chat. Set by loadSession.
    var cachedLatestMarker: CompactMarker?
    // `internal` (not `private`): the +Compaction extension's
    // schedulePostCompactDrain() runs the post-compact queue drain on this
    // task so cancel() can stop it. [T-compact-queued-drain]
    var currentTask: Task<Void, Never>?

    /// Tracks how many blocks on the current assistant message have been fully committed
    /// to agentHistory. Used by retry()/resume() to trim partial iteration content.
    var committedBlockCount: Int = 0
    /// Set by cancel() so the task's error handler knows this was a user stop.
    var userDidCancel = false
    /// When non-nil, the next send() acts as an edit: truncates conversation from this
    /// message index and re-sends. Cleared after the edit is applied.
    @Published var editingMessageIndex: Int?

    /// nanoMuse: the server has the models; the phone needs its account.
    var isReady: Bool { NanoMuseCloud.isSignedIn }

    // MARK: - Send Message

    func send() { send(fromFeedComposer: false) } // nanoMuse: programmatic messages never enter the personal Feed index

    func send(fromFeedComposer: Bool) {

        // [T-ios-retry-keyboard] A real send clears the retry origin, so the
        // flag can never leak from a retried turn into the next fresh one and
        // suppress a focus the user does want.
        turnStartedByRetry = false

        // [T-ios-photo-pick-placeholder] Drop any non-ready attachments (failed
        // photo loads, or a stray still-loading placeholder) so only fully-loaded
        // files are sent. `canSend` already blocks sending while anything loads,
        // so in practice this just prunes failed chips the user left in place.
        attachments.removeAll { $0.loadState != .ready }

        let text = inputText.trimmingCharacters(in: .whitespacesAndNewlines)
        let pendingAttachments = attachments
        // nanoMuse: only accept a send explicitly made from the local chat composer.
        let feedTicket = fromFeedComposer && pendingAttachments.isEmpty && sessionSource == nil && NanoMuseFeedChatContext.textLength.contains(text.count)
            ? NanoMuseFeedChatIndex.ticket(session: sessionId, memory: memoryEnabled) : nil
        #if DEBUG
        logger.info("🔑DRAFT [vm=\(self.vmInstanceId)] send() text=\(text.count)ch attachments=\(pendingAttachments.count) isProcessing=\(self.isProcessing) sessionId=\(self.sessionId ?? "nil") draftId=\(self.draftId ?? "nil") inputText='\(String(self.inputText.prefix(30)))'")
        #else
        logger.info("🔑DRAFT [vm=\(self.vmInstanceId)] send() text=\(text.count)ch attachments=\(pendingAttachments.count) isProcessing=\(self.isProcessing) sessionId=\(self.sessionId ?? "nil") draftId=\(self.draftId ?? "nil")")
        #endif
        guard !text.isEmpty || !pendingAttachments.isEmpty, !isProcessing else {
            logger.warning("🔑DRAFT [vm=\(self.vmInstanceId)] send() GUARD FAILED — text.isEmpty=\(text.isEmpty) attachments.isEmpty=\(pendingAttachments.isEmpty) isProcessing=\(self.isProcessing)")
            return
        }
        // nanoMuse: "change your avatar to …" (and a pick while the options are up) is handled in the app, not by the model.
        if pendingAttachments.isEmpty, nmInterceptSend(text) { return }

        // [T-voice-mode-memory-refine-ios] The SEND commits the composer mode.
        // "voice" is recorded ONLY here — when a voice-composed message is
        // actually sent — so an accidental mic tap that never leads to a send
        // can't flip the default (mic-start no longer writes "voice"). A typed
        // send with no voice session records "text". Attachment-only sends say
        // nothing about typing. (text is also written eagerly on switch-to-text
        // in the composer; saveInputModePreference no-ops when unchanged.)
        if !text.isEmpty {
            SpeechRecognitionManager.saveInputModePreference(voiceUsedInComposition ? "voice" : "text")
        }

        UIImpactFeedbackGenerator(style: .light).impactOccurred()
        canResume = false
        committedBlockCount = 0
        userDidCancel = false

        inputText = ""

        // If editing a previous message, truncate conversation from that point first
        if let editIdx = editingMessageIndex {
            editingMessageIndex = nil
            // Remove the edited message and everything after it from UI
            if editIdx < messages.count {
                messages.removeSubrange(editIdx...)
            }
            // Trim agentHistory: count remaining user BUBBLES (not synthetic
            // user-role entries — see isUserBubbleEntry), then keep all
            // history entries through the assistant reply (+ tool results)
            // that follow the last remaining user bubble.
            let remainingUserCount = messages.filter { $0.role == .user }.count
            var usersSeen = 0
            var keepUpTo = -1
            for (i, entry) in agentHistory.enumerated() {
                if Self.isUserBubbleEntry(entry) {
                    usersSeen += 1
                    if usersSeen > remainingUserCount {
                        // This is the edited message's entry — stop before it
                        break
                    }
                }
                keepUpTo = i
            }
            if remainingUserCount == 0 {
                agentHistory.removeAll()
            } else if keepUpTo + 1 < agentHistory.count {
                agentHistory.removeSubrange((keepUpTo + 1)...)
            }
            // Trim persisted messages.
            // Phase B: agentHistory is no longer mutated by compact, so agentHistory.count
            // is 1:1 with the DB row count; passing it as keepCount is semantically correct.
            let persistedKeepCount = agentHistory.count
            let hasMarker = cachedLatestMarker != nil
            logger.info("[DeleteAfter] edit path: sid=\(sessionId?.prefix(8) ?? "nil") keepCount=\(persistedKeepCount) hasMarker=\(hasMarker)")
            if let sessionId {
                Task { await ChatStore.shared.deleteMessagesAfter(sessionId: sessionId, keepCount: persistedKeepCount) }
            }
            // Rebuild toolSnapshots from remaining messages
            toolSnapshots = messages
                .filter { $0.role == .assistant }
                .flatMap { msg in
                    msg.blocks.compactMap { block -> ToolSnapshotItem? in
                        guard let tuId = block.toolUseId else { return nil }
                        return toolSnapshots.first(where: { $0.id == tuId })
                    }
                }
            logger.info("✏️ send() edit applied: truncated to \(self.messages.count) messages, \(self.agentHistory.count) history entries")
        }

        // Close any stale tool blocks still showing as streaming/running from a
        // previous interrupted response so the UI stops showing loading indicators.
        for msg in messages where msg.role == .assistant {
            for block in msg.blocks {
                if let status = block.toolStatus {
                    switch status {
                    case .streaming, .running:
                        block.toolStatus = .cancelled
                    default: break
                    }
                }
            }
        }

        // Note: toolSnapshots are NOT cleared here so the floating toolbar shows the full session history
        let displayText = text.isEmpty && pendingAttachments.isEmpty ? "" : text
        let userMsg = ChatMessage(role: .user, content: displayText)
        if fromFeedComposer { userMsg.nmReplyTo = PuckReplies.shared.take(nmSessionKey) } // nanoMuse: what the person answers with it
        // [T-ios-user-attach-two-phase-birth] Attach the user's OWN selection before
        // the row is inserted, so the cell is born with its final height.
        //
        // The list's height estimator already prefers `attachments` and falls back to
        // `inputAttachments` (CollectionViewMessageListV3 ~3036 and ~3334), and the tile
        // block is pure geometry — `UserAttachmentTileMetrics.blockHeight(count:availableWidth:)`
        // takes only a COUNT and a width (tile 64pt, gap 6pt). Nothing in `AttachmentMeta`
        // (path / size / modified) feeds the height, so the count is fully known here and
        // never needed the file I/O below.
        //
        // Without this line the fallback always read 0: `attachments` is only assigned
        // after the copy/compress/upload pass (~2500), so the row was inserted as
        // text-only, estimated short, and grew a second time when the metas landed —
        // an UNDER-estimate, the harmful direction (f1304a3e1 measured est=48 at insert
        // vs est=118 some 350ms later). That two-phase birth is the race the mount-time
        // invalidations (988f67b8, 9be8058f) were added to chase; seeding here removes
        // the window itself rather than reacting to it. The later
        // `userMsg.attachments = attachmentMetas` then only adds metadata and no longer
        // changes the height.
        //
        // `enqueuePrompt` (AIChatViewModel+Misc ~72) has always done exactly this before
        // its own append; this is the send path catching up, not a new mechanism.
        userMsg.inputAttachments = pendingAttachments
        messages.append(userMsg)

        // Snapshot and clear attachments synchronously so the UI clears immediately
        clearAttachments()
        scrollToBottomSignal.send()

        isProcessing = true
        errorMessage = nil
        logger.info("🔄SESSION [vm=\(self.vmInstanceId)] send START session=\(self.sessionId ?? "nil")")

        currentTask = Task { [weak self] in
            guard let self else { return }

            // Lazily create session before persisting anything
            await self.ensureSession()

            // Defensive: ensure tracker reflects the real session ID after draft→real migration.
            if let sid = self.sessionId, self.isProcessing {
                SessionActivityTracker.shared.setActive(sid, source: "vm=\(self.vmInstanceId) send/ensureSession draft→real")
            }

            // Copy attachment files to session uploads dir and build metadata
            let fm = FileManager.default
            let sid = self.sessionId ?? "unknown"
            let uploadsDir = Self.minisUploadsDir(for: sid)
            try? fm.createDirectory(at: uploadsDir, withIntermediateDirectories: true)

            let isoFormatter = ISO8601DateFormatter()
            isoFormatter.formatOptions = [.withInternetDateTime]
            let now = Date()
            let nowStr = isoFormatter.string(from: now)

            var attachmentMetas: [AttachmentMeta] = []
            var userParts: [AgentContentPart] = []

            // User attachments always take priority over history images — see
            // the same rationale in buildUserMessageParts. Stale history
            // images will be evicted by the trim pass before the next API
            // call.
            let inlineBudget = Self.kImageContextKeepCount
            var inlinedImages = 0
            // Cumulative bytes of all inlined image payloads in this message.
            // Once this passes kMessageImageMaxBytes the remaining images are
            // dropped to a text placeholder instead of being base64-inlined.
            // T-imgsize-13b7d81c.
            var cumulativeImageBytes = 0
            let totalPlannedImages = min(inlineBudget, pendingAttachments.filter { $0.kind == .image }.count)

            logger.info("📎[SEND-ASYNC] Processing \(pendingAttachments.count) attachments, uploadsDir=\(uploadsDir.path), imageBudget=\(inlineBudget) byteBudget=\(Self.kMessageImageMaxBytes)")
            for (i, attachment) in pendingAttachments.enumerated() {
                let fileExists = fm.fileExists(atPath: attachment.cacheURL.path)
                logger.info("📎[SEND-ASYNC] attachment[\(i)] kind=\(String(describing: attachment.kind)) file=\(attachment.fileName) cacheExists=\(fileExists)")

                guard fileExists else {
                    logger.error("📎[SEND-ASYNC]   FAILED — source missing at \(attachment.cacheURL.path)")
                    continue
                }

                // [T-ios-attachment-oom-bg-kill] Read file metadata (date + size)
                // WITHOUT loading the file into memory. Previously this did
                // `Data(contentsOf:)` on every attachment just to copy it to the
                // uploads dir and record its size — for a large attachment (e.g. a
                // 368 MB sysdiagnose) that spiked the app footprint by the file's
                // full size (~370 MB → ~690 MB total) for several seconds per send.
                // Backgrounding inside that window let iOS jetsam-SIGKILL the
                // process (it reclaims high-memory background apps first), which
                // looked like "the message stopped instantly / was never sent".
                let attrs = try? fm.attributesOfItem(atPath: attachment.cacheURL.path)
                // Preserve original file date if available (e.g. PHAsset creation date)
                let fileDate: Date = (attrs?[.modificationDate] as? Date) ?? now
                let fileSize = (attrs?[.size] as? Int) ?? 0

                let safeName = Self.uniqueFileName(for: attachment.fileName, in: uploadsDir)
                let destURL = uploadsDir.appendingPathComponent(safeName)
                // Stream the file on disk (near-zero RAM) instead of materializing
                // it as Data and writing it back out. copyItem won't overwrite, and
                // uniqueFileName already guarantees a fresh name, so no clobber.
                do {
                    try fm.copyItem(at: attachment.cacheURL, to: destURL)
                } catch {
                    logger.error("📎[SEND-ASYNC]   FAILED to copy \(attachment.cacheURL.lastPathComponent) → \(destURL.path): \(error.localizedDescription)")
                    continue
                }
                try? fm.setAttributes([.creationDate: fileDate, .modificationDate: fileDate], ofItemAtPath: destURL.path)
                let linuxPath = "/var/minis/attachments/uploads/\(safeName)"
                let meta = AttachmentMeta(path: linuxPath, size: fileSize, modified: fileDate)
                attachmentMetas.append(meta)
                logger.info("📎[SEND-ASYNC]   saved \(safeName): \(fileSize) bytes → \(linuxPath)")

                // [T-ios-attachment-oom-bg-kill] Only IMAGES need the bytes in
                // memory (for resize/compress/inline below). Non-image attachments
                // are already persisted via the streaming copy above — never load
                // them into RAM. Images are small (camera/screenshot/photo), so
                // loading them here is bounded and safe.
                guard attachment.kind == .image else { continue }
                guard let data = try? Data(contentsOf: attachment.cacheURL) else {
                    logger.error("📎[SEND-ASYNC]   image load failed (kept on disk) \(attachment.cacheURL.path)")
                    continue
                }

                // For images: send a resized + size-budgeted copy to the
                // model. Two budgets layered on top of the existing 20-image
                // count cap:
                //   1. Per-image: if the resize-to-2000px output is still
                //      over 5 MB, run the compressor ladder (smaller edges,
                //      lower JPEG quality) until it fits or until we've
                //      shrunk it as far as we usefully can.
                //   2. Per-message: cap cumulative inlined bytes at 20 MB.
                //      Once that's hit, remaining images fall through to
                //      the same text placeholder the count cap uses.
                // T-imgsize-13b7d81c.
                // (Reaching here implies .image — the non-image guard above
                // already `continue`d. Kept as an explicit guard for clarity.)
                if attachment.kind == .image {
                    if inlinedImages < inlineBudget {
                        let remainingImages = max(1, totalPlannedImages - inlinedImages)
                        let remainingBytes = max(0, Self.kMessageImageMaxBytes - cumulativeImageBytes)
                        let perImageTarget = min(
                            Self.kPerImageMaxBytes,
                            max(200 * 1024, remainingBytes / remainingImages)
                        )
                        let ext = attachment.cacheURL.pathExtension.lowercased()
                        let prepared = Self.prepareImageForUpload(
                            data,
                            fileExtension: ext,
                            targetMaxBytes: perImageTarget
                        )
                        let compressed = prepared.data
                        let mime = prepared.mimeType
                        let stillOversize = compressed.count > Self.kPerImageMaxBytes
                        let wouldOverflowMessage = (cumulativeImageBytes + compressed.count) > Self.kMessageImageMaxBytes
                        if wouldOverflowMessage {
                            let placeholder = Self.imagePlaceholderText(data: data, originalPath: linuxPath, snapshotPath: nil)
                            userParts.append(.text(placeholder))
                            logger.warning("📎[SEND-ASYNC]   image \(i) dropped to placeholder — cumulative \(cumulativeImageBytes) + this \(compressed.count) > \(Self.kMessageImageMaxBytes) message budget")
                        } else {
                            userParts.append(.text("[attached image: \(linuxPath)]"))
                            userParts.append(.imageData(data: compressed, mimeType: mime, linuxPath: linuxPath))
                            inlinedImages += 1
                            cumulativeImageBytes += compressed.count
                            logger.info("📎[SEND-ASYNC]   image \(inlinedImages)/\(inlineBudget) inlined: orig=\(data.count) final=\(compressed.count) target=\(perImageTarget) cumulative=\(cumulativeImageBytes)/\(Self.kMessageImageMaxBytes) mime=\(mime) stillOversize=\(stillOversize)")
                            if stillOversize {
                                logger.warning("📎[SEND-ASYNC]   image \(i) still over per-image budget after compression ladder — Provider may 413; sent anyway")
                            }
                        }
                    } else {
                        let placeholder = Self.imagePlaceholderText(data: data, originalPath: linuxPath, snapshotPath: nil)
                        userParts.append(.text(placeholder))
                        logger.info("📎[SEND-ASYNC]   image not inlined (count budget \(inlineBudget) exhausted), placeholder for \(linuxPath)")
                    }
                }
            }

            // Clean up cached attachment files now that data has been copied
            Self.cleanupAttachmentFiles(pendingAttachments)

            // Update ChatMessage with structured attachment metadata for UI display
            //
            // [T-ios-user-attach-mount-invalidate] THIRD mount site. 988f67b8
            // covered only the two queued-drain sites (both keyed on
            // `queuedPromptId`); this is the ORDINARY send path, and it has the
            // same two-phase birth: `messages.append(userMsg)` runs
            // synchronously before this Task, so the message is inserted
            // TEXT-ONLY and the tiles arrive here, one attachment-I/O later. If
            // the cell's first real self-size lands in that window it caches a
            // tile-less height, and without an invalidation pair the width-
            // matched cell cache (b4268586) plus the streaming-window
            // short-circuit (81e43b58) serve it for the rest of the turn —
            // the truncated bubble with a seemingly detached tile.
            //
            // Field report 2026-08-09 (msg F70F81DD, image via the system share
            // sheet) reproduced exactly this on a build where `AttachMount` had
            // zero hits across the whole log: est=48 attachCount=0 at insert,
            // est=118 attachCount=1 some 350ms later, and no idx=0 real measure
            // in between. Share/voice sends widen the window precisely because
            // they do more attachment I/O — which 988f67b8's own message called
            // out while still leaving this site unpatched.
            await MainActor.run {
                userMsg.attachments = attachmentMetas
                if !attachmentMetas.isEmpty {
                    NotificationCenter.default.post(name: .minisUserAttachmentsMounted,
                                                    object: userMsg.id)
                }
            }

            // Build <user-attached-files> XML metadata for the model (no base64 data)
            if !attachmentMetas.isEmpty {
                var xml = "<user-attached-files>\n"
                for meta in attachmentMetas {
                    xml += "  <file path=\"\(meta.path)\" url=\"\(meta.minisURL)\" size=\"\(meta.size)\" modified=\"\(nowStr)\" />\n"
                }
                xml += "</user-attached-files>"
                userParts.append(.text(xml))
            }

            // Batch-reading tip when images were omitted
            let totalImageAttachments = pendingAttachments.filter { $0.kind == .image }.count
            if totalImageAttachments > inlinedImages {
                let omitted = totalImageAttachments - inlinedImages
                userParts.append(.text(
                    "<system-reminder>Only \(inlinedImages) of \(totalImageAttachments) images are inlined above."
                    + " The remaining \(omitted) are saved to disk — use read_image to view them."
                    + " To stay within the context image limit (\(Self.kImageContextKeepCount)),"
                    + " process images in batches: read a batch, analyze, then summarize your findings"
                    + " before reading the next batch.</system-reminder>"
                ))
            }

            if !text.isEmpty {
                userParts.append(.text(text))
            }
            let userMessage = AgentMessage(role: .user, parts: userParts)
            let userIdx = self.agentHistory.count
            self.agentHistory.append(userMessage)

            // Persist user message and write the DB id back into agentHistory so
            // compact can later resolve boundaries by id.
            if let persistedId = await self.persistAgentMessage(userMessage), userIdx < self.agentHistory.count {
                self.agentHistory[userIdx].dbMessageId = persistedId
                userMsg.nmRow = persistedId // nanoMuse:
                NanoMuseSync.shared.learnReply(userMsg.nmReplyTo, of: persistedId) // nanoMuse: before anything reads the row to send it
                // nanoMuse: retain only an opaque pointer, recheck the original row when preparing a card.
                if let feedTicket, let sid = self.sessionId, userMsg.nmRoutine == nil {
                    NanoMuseFeedChatIndex.record(feedTicket, session: sid, message: persistedId)
                }
            }
            if let sid = self.sessionId { NanoMuseSync.shared.messageWritten(session: sid) } // nanoMuse: C8, the person's line goes up now
            if let wake = userMsg.nmRoutine, userIdx < self.agentHistory.count, let mid = self.agentHistory[userIdx].dbMessageId { NanoMuseRoutineWakes.shared.record(mid: mid, label: wake.label, at: wake.at) } // nanoMuse: a routine's row keeps its mark across reloads
            // nanoMuse: the account's server answers.
            if userIdx < self.agentHistory.count, let row = self.agentHistory[userIdx].dbMessageId {
                await NanoMuseServerChat.shared.answer(row: row, in: self)
            }
            await self.nmServerTurnEnded()
        }
    }

    /// Ask the server again after an answer that failed.
    func retry() {
        guard !isProcessing, messages.last?.role == .assistant else { return }
        turnStartedByRetry = true
        NanoMuseServerChat.shared.again(self, asked: true) // nanoMuse:
    }

    /// Take up an interrupted answer.
    func resume() {
        guard !isProcessing, canResume else { return }
        turnStartedByRetry = true
        NanoMuseServerChat.shared.again(self, asked: false) // nanoMuse: the server may still be at it, or be done; it is asked first
    }

    /// Retry from a specific user message: roll back UI and history to the state
    /// just after that user message was sent, then re-run the agent loop.
    /// [T-ios-retry-anchor-synthetic-user] True when this agentHistory entry
    /// corresponds to a user bubble in `messages`. The agent loop also appends
    /// user-role entries that have NO bubble: pure tool_result carriers, the
    /// resume() stop-continue `<system-reminder>` message (see resume()), and
    /// the browser-takeover note (text + screenshot, AIChatViewModel+
    /// BackgroundTask.waitIfBrowserTakeover). Counting those against the UI
    /// bubble ordinal made retry/edit truncation anchor one user message too
    /// early — silently dropping the retried message plus the whole last turn,
    /// so the model "re-answered" the previous instruction instead.
    /// A user entry counts as a bubble iff it carries user-visible payload:
    /// a non-synthetic text part, or a non-tool payload (image/attachment)
    /// not accompanied by synthetic text.
    static func isUserBubbleEntry(_ entry: AgentMessage) -> Bool {
        guard entry.role == .user else { return false }
        var hasVisibleText = false
        var hasSyntheticText = false
        var hasNonToolPayload = false
        for part in entry.parts {
            switch part {
            case .text(let t):
                let trimmed = t.trimmingCharacters(in: .whitespacesAndNewlines)
                if trimmed.isEmpty { continue }
                if trimmed.hasPrefix("<system-reminder>") || trimmed.hasPrefix("[Browser takeover]") {
                    hasSyntheticText = true
                } else {
                    hasVisibleText = true
                }
            case .imageData:
                hasNonToolPayload = true
            case .toolUse, .toolResult:
                continue
            }
        }
        return hasVisibleText || (hasNonToolPayload && !hasSyntheticText)
    }

    func retryFromMessage(_ messageId: UUID, replacementAttachments: [InputAttachment]? = nil) {
        guard !isProcessing else { return }
        // [T-ios-retry-keyboard] Re-running from an existing user message is a
        // retry, not a new send.
        turnStartedByRetry = true
        // [T-ios-retry-usermsg-vanish] Guard the whole truncation window so a
        // deferred iCloud-sync reload can't rebuild `messages` from a
        // mid-truncation DB snapshot and drop the retried user message. Cleared
        // once the DB truncation Task below finishes; isProcessing=true (set when
        // the server is asked again) keeps suppressing reloads afterward.
        isTruncatingForRetry = true
        canResume = false
        userDidCancel = false
        guard let idx = messages.firstIndex(where: { $0.id == messageId }),
              messages[idx].role == .user else {
            isTruncatingForRetry = false
            return
        }

        // Remove everything AFTER the selected user message (keep the user message itself)
        if idx + 1 < messages.count {
            messages.removeSubrange((idx + 1)...)
        }
        // [T-ios-retry-ui-clear] symmetric with retryFromToolBlock's paths —
        // force a top-level publish so the UI clears synchronously on this
        // tick. The vm.$messages sink already fires off-tick (main-queue
        // receive), so without this the stale cells linger one runloop.
        if !transitionSuspended { objectWillChange.send() }
        AppLogger(category: "RetryDiag").info("[RetryDiag] retryFromMessage truncated userIdx=\(idx) messagesCount=\(self.messages.count)")

        // Trim agentHistory: count how many user BUBBLES (not synthetic
        // user-role entries — see isUserBubbleEntry) up to and including this
        // one, then find the matching entry in agentHistory and remove
        // everything after it.
        let targetUserCount = messages[...idx].filter { $0.role == .user }.count
        var usersSeen = 0
        var keepUpTo = -1  // index of the last entry to keep (inclusive)
        for (i, entry) in agentHistory.enumerated() {
            if Self.isUserBubbleEntry(entry) {
                usersSeen += 1
            }
            if usersSeen == targetUserCount {
                keepUpTo = i
                break
            }
        }
        // [T-ios-retry-anchor-synthetic-user] Fail OPEN on a UI↔history
        // mismatch: anchor to the end (truncation becomes a no-op) and let the
        // rerun proceed with full history. Keeping too much is recoverable;
        // the old behavior (keepUpTo = 0) silently nuked the session down to
        // one entry.
        if keepUpTo < 0 {
            logger.error("[RetryDiag] retryFromMessage anchor NOT FOUND (targetUserCount=\(targetUserCount), history=\(self.agentHistory.count)) — keeping full history")
            keepUpTo = agentHistory.count - 1
        }
        // Keep entries 0...keepUpTo, remove the rest
        if keepUpTo + 1 < agentHistory.count {
            agentHistory.removeSubrange((keepUpTo + 1)...)
        }

        // Replace attachments in the last user message of agentHistory if new ones are provided
        if let newAttachments = replacementAttachments, !newAttachments.isEmpty {
            let uploadsDir = Self.minisUploadsDir(for: sessionId ?? "draft")
            let fm = FileManager.default
            try? fm.createDirectory(at: uploadsDir, withIntermediateDirectories: true)
            let nowStr = ISO8601DateFormatter().string(from: Date())
            let (newParts, newMetas) = processAttachments(newAttachments, uploadsDir: uploadsDir, nowStr: nowStr)
            Self.cleanupAttachmentFiles(newAttachments)

            // Replace parts in the last user agentHistory entry:
            // keep only .text parts that are NOT <user-attached-files>, then append new parts
            if !agentHistory.isEmpty {
                var lastEntry = agentHistory[keepUpTo]
                let filteredParts = lastEntry.parts.filter { part in
                    if case .text(let t) = part, t.contains("<user-attached-files>") { return false }
                    if case .imageData = part { return false }
                    return true
                }
                lastEntry.parts = filteredParts + newParts
                agentHistory[keepUpTo] = lastEntry
            }

            // Update the ChatMessage's attachments for display
            messages[idx].attachments = newMetas
            // [T-ios-user-attach-mount-invalidate] FOURTH mount site. Unlike the
            // send/drain sites this one has no two-phase race — it rewrites the
            // attachments of an EXISTING message — but that is precisely why it
            // needs the pair: the cell has certainly measured and cached a
            // height by now, and swapping the tile set is an in-place height
            // change on an item whose identity does not move, so the cached
            // value would be served until something else forced a relayout.
            if !newMetas.isEmpty {
                NotificationCenter.default.post(name: .minisUserAttachmentsMounted,
                                                object: messages[idx].id)
            }
        }

        // Trim persisted messages to match.
        // Phase B: agentHistory is no longer mutated by compact, so keepCount is valid.
        let persistedKeepCount = agentHistory.count
        let hasMarkerResend = cachedLatestMarker != nil
        logger.info("[DeleteAfter] resend path: sid=\(sessionId?.prefix(8) ?? "nil") keepCount=\(persistedKeepCount) hasMarker=\(hasMarkerResend)")
        if let sessionId {
            Task { @MainActor [weak self] in
                await ChatStore.shared.deleteMessagesAfter(sessionId: sessionId, keepCount: persistedKeepCount)
                // DB truncation done, the truncation window is closed. By now the
                // server is asked again (isProcessing=true), so reloads stay
                // suppressed; this just releases the retry-specific guard.
                self?.isTruncatingForRetry = false
            }
        } else {
            isTruncatingForRetry = false
        }

        rebuildToolSnapshotsFromMessages()
        NanoMuseServerChat.shared.again(self, asked: true) // nanoMuse:
    }

    /// [T-ios-delete-from-message] Delete a user message and everything after
    /// it, from the UI, the model-facing history, and the DB.
    ///
    /// Deliberately built as `retryFromMessage` minus the rerun, plus one row:
    /// deleting an arbitrary message would leave `tool_use` blocks without
    /// their `tool_result` (a hard 400 from every provider on the next turn),
    /// so the only safe cut is a SUFFIX cut. Reusing the retry rule gives that
    /// for free — it anchors on user BUBBLES in `agentHistory`
    /// (`isUserBubbleEntry` skips synthetic tool_result user-role entries), so
    /// the boundary always lands on a completed turn and can never split a
    /// tool_use/tool_result pair.
    ///
    /// The one difference from retry: the anchor user message is removed too
    /// (`keepUpTo - 1`), so the surviving history ends on the PREVIOUS
    /// assistant turn — still a valid, self-consistent context.
    func deleteFromMessage(_ messageId: UUID) {
        guard !isProcessing else { return }
        // Same truncation guard as retry: a deferred iCloud-sync reload landing
        // mid-truncation would rebuild `messages` from a stale DB snapshot and
        // resurrect the rows we are deleting. Unlike retry there is no
        // `isProcessing = true` afterwards to keep suppressing reloads, so this
        // flag must stay set until the DB delete has actually committed.
        isTruncatingForRetry = true
        canResume = false
        userDidCancel = false
        guard let idx = messages.firstIndex(where: { $0.id == messageId }),
              messages[idx].role == .user else {
            isTruncatingForRetry = false
            return
        }

        let deletedCount = messages.count - idx

        // Remove the selected user message AND everything after it.
        messages.removeSubrange(idx...)
        // [T-ios-retry-ui-clear] Force a top-level publish so the cells clear on
        // this tick; the $messages sink alone fires off-tick.
        if !transitionSuspended { objectWillChange.send() }

        // Anchor in agentHistory by user-bubble count, exactly as retry does.
        // `messages` is already truncated, so its remaining .user rows are
        // precisely the bubbles that must survive; the deleted bubble is the
        // (keepUserCount + 1)-th one in agentHistory, and we keep everything
        // strictly before it.
        // The bubble being deleted is the (keepUserCount + 1)-th in
        // agentHistory. Find its index and keep everything strictly before it;
        // that index IS the cut point whether or not more bubbles follow.
        let keepUserCount = messages.filter { $0.role == .user }.count
        var usersSeen = 0
        var keepUpTo = -1  // index of the last agentHistory entry to keep
        var anchorFound = false
        for (i, entry) in agentHistory.enumerated() where Self.isUserBubbleEntry(entry) {
            usersSeen += 1
            if usersSeen == keepUserCount + 1 {
                keepUpTo = i - 1
                anchorFound = true
                break
            }
        }
        // [T-ios-retry-anchor-synthetic-user] Fail OPEN on a UI↔history
        // mismatch, same as retry: keep the full history rather than silently
        // nuking the session. The UI + DB still truncate, so the worst case is
        // an over-long context, not a corrupt one. Deleting the FIRST user
        // bubble legitimately yields keepUpTo = -1 with anchorFound = true —
        // that clears the whole history and is not an error.
        if !anchorFound {
            logger.error("[DeleteDiag] deleteFromMessage anchor NOT FOUND (keepUserCount=\(keepUserCount), history=\(self.agentHistory.count)) — keeping full history")
            keepUpTo = agentHistory.count - 1
        }
        if keepUpTo + 1 < agentHistory.count {
            agentHistory.removeSubrange((keepUpTo + 1)...)
        }

        logger.info("[DeleteDiag] deleteFromMessage idx=\(idx) deleted=\(deletedCount) messagesLeft=\(self.messages.count) historyLeft=\(self.agentHistory.count)")

        let persistedKeepCount = agentHistory.count
        if let sessionId {
            Task { @MainActor [weak self] in
                await ChatStore.shared.deleteMessagesAfter(sessionId: sessionId, keepCount: persistedKeepCount)
                self?.isTruncatingForRetry = false
            }
        } else {
            isTruncatingForRetry = false
        }

        rebuildToolSnapshotsFromMessages()
    }

    /// Rebuild `toolSnapshots` to only those still referenced by a tool_use
    /// block in the (post-truncation) messages list. Shared by the user-
    /// message retry path and the tool-block re-run path.
    private func rebuildToolSnapshotsFromMessages() {
        toolSnapshots = messages
            .filter { $0.role == .assistant }
            .flatMap { msg in
                msg.blocks.compactMap { block -> ToolSnapshotItem? in
                    guard let tuId = block.toolUseId else { return nil }
                    return toolSnapshots.first(where: { $0.id == tuId })
                }
            }
    }

    /// [T-ios-rerun-from-tool-block-position] Re-run the agent loop from the
    /// point a specific tool_use was about to be issued. Block-boundary cut:
    /// keep the blocks BEFORE the target tool_use in its assistant turn, drop
    /// the target block + later blocks in that turn + all later messages, then
    /// re-run so the model re-decides from that point.
    ///
    /// Anchor is the block's `toolUseId` (stable, unique) — NOT positional
    /// counting — so streaming / multi-entry-per-UI-message alignment can't
    /// drift.
    ///
    /// Degenerate case: if the target is the FIRST block of its assistant
    /// message and nothing precedes it in that turn, this is equivalent to
    /// truncating at the preceding user message — delegate to
    /// retryFromMessage(precedingUser) and skip the sub-message rewrite.
    func retryFromToolBlock(blockId: UUID) {
        guard !isProcessing else { return }

        // Locate the assistant UI message + the target block's index within it.
        guard let asstMsgIdx = messages.firstIndex(where: { m in
            m.role == .assistant && m.blocks.contains(where: { $0.id == blockId })
        }) else { return }
        let asstMsg = messages[asstMsgIdx]
        guard let blockIdx = asstMsg.blocks.firstIndex(where: { $0.id == blockId }) else { return }
        guard let targetToolUseId = asstMsg.blocks[blockIdx].toolUseId, !targetToolUseId.isEmpty else {
            // Not a tool block — nothing to anchor on.
            return
        }

        // Degenerate: target is the first block and no real content precedes it
        // in this turn → fall back to the preceding-user-message truncation.
        let hasPrecedingContent = asstMsg.blocks[..<blockIdx].contains { blk in
            switch blk.kind {
            case .text: return !blk.content.isEmpty
            default: return true  // any earlier tool/info block counts
            }
        }
        if !hasPrecedingContent {
            if let userIdx = messages[..<asstMsgIdx].lastIndex(where: { $0.role == .user }) {
                // Normal degenerate case: a user message precedes this turn —
                // truncate at it and re-run (existing whole-turn path).
                logger.info("[RerunToolBlock] degenerate → retryFromMessage(precedingUser) tuId=\(targetToolUseId.prefix(12))")
                retryFromMessage(messages[userIdx].id)
                return
            }
            // [T-ios-retry-double-header] No preceding user message (session
            // opens with an assistant turn — e.g. SOUL greeting / system-
            // triggered). Don't silently no-op: truncate from this assistant
            // message's START (drop the whole message + everything after, drop
            // its agentHistory entry + everything after) and re-run fresh.
            canResume = false
            userDidCancel = false
            messages.removeSubrange(asstMsgIdx...)
            // [T-ios-retry-ui-clear] mirror the sub-message path: force a
            // top-level publish so the UI clears immediately on this tick
            // even when the snapshot binding's main-queue receive hasn't
            // fired yet.
            if !transitionSuspended { objectWillChange.send() }
            retrySnapshotReloadSignal.send()
            AppLogger(category: "RetryDiag").info("[RetryDiag] degenerate(noPrecedingUser) truncated asstMsgIdx=\(asstMsgIdx) messagesCount=\(self.messages.count)")
            // Find this assistant turn's agentHistory entry via the target's
            // toolUseId and drop it + all later entries.
            var dropFromEntry: Int? = nil
            outer0: for (ei, entry) in agentHistory.enumerated() where entry.role == .assistant {
                for part in entry.parts {
                    if case .toolUse(let id, _, _) = part, id == targetToolUseId {
                        dropFromEntry = ei
                        break outer0
                    }
                }
            }
            if let ei = dropFromEntry, ei < agentHistory.count {
                agentHistory.removeSubrange(ei...)
            }
            let keepCount = agentHistory.count
            logger.info("[RerunToolBlock] degenerate (no precedingUser) → truncate from assistant start tuId=\(targetToolUseId.prefix(12)) keepCount=\(keepCount)")
            if let sessionId {
                Task { await ChatStore.shared.deleteMessagesAfter(sessionId: sessionId, keepCount: keepCount) }
            }
            rebuildToolSnapshotsFromMessages()
            NanoMuseServerChat.shared.again(self, asked: true) // nanoMuse:
            return
        }

        canResume = false
        userDidCancel = false

        // --- Sub-message cut ---
        // 1. UI: trim this assistant message's blocks to before the target,
        //    and drop all later messages.
        // [T-ios-retry-ui-clear] Mutating `messages[asstMsgIdx].blocks` only
        // fires the *nested* ChatMessage.$blocks publisher; the collection
        // view's `lastMessageBlockCountSub` is wired to the CURRENT last
        // message (which at this moment is something AFTER asstMsgIdx, not
        // asstMsgIdx itself), so that publisher fires on an unrelated
        // message — no snapshot rebuild keys off the trim. The
        // removeSubrange below DOES publish on `vm.$messages` and triggers
        // applySnapshot, but the in-snapshot identifiers come from
        // `block.id` so the stale block items can linger one runloop tick
        // before the cells are dropped. Force a top-level publish so SwiftUI
        // / the collection-view bindings see the cut synchronously.
        messages[asstMsgIdx].blocks = Array(asstMsg.blocks[..<blockIdx])
        if asstMsgIdx + 1 < messages.count {
            messages.removeSubrange((asstMsgIdx + 1)...)
        }
        if !transitionSuspended { objectWillChange.send() }
        retrySnapshotReloadSignal.send()
        AppLogger(category: "RetryDiag").info("[RetryDiag] blocks truncated asstMsgIdx=\(asstMsgIdx) blockIdx=\(blockIdx) remainingBlocks=\(self.messages[asstMsgIdx].blocks.count) messagesCount=\(self.messages.count)")

        // 2. agentHistory: find the assistant entry carrying the target
        //    .toolUse(id==targetToolUseId), trim its parts to before that
        //    part, and drop every entry after it.
        var cutEntryIdx: Int? = nil
        var cutPartIdx: Int? = nil
        outer: for (ei, entry) in agentHistory.enumerated() where entry.role == .assistant {
            for (pi, part) in entry.parts.enumerated() {
                if case .toolUse(let id, _, _) = part, id == targetToolUseId {
                    cutEntryIdx = ei
                    cutPartIdx = pi
                    break outer
                }
            }
        }
        guard let entryIdx = cutEntryIdx, let partIdx = cutPartIdx else {
            // Anchor not found in agentHistory — abort without mutating further
            // to avoid a half-applied truncation. (Shouldn't happen: UI block
            // implies a persisted tool_use entry.)
            logger.warning("[RerunToolBlock] toolUseId \(targetToolUseId.prefix(12)) not found in agentHistory — aborting sub-message cut")
            return
        }

        // [RetryDiag] Index/parts alignment for the sub-message cut. asstMsgIdx
        // is the UI message; entryIdx/partIdx are the agentHistory cut point.
        // Under merged rendering one UI message maps to MANY agentHistory
        // entries, so blockIdx (UI) and partIdx (history) are NOT expected to
        // match — log both to confirm the anchor resolved to the right entry.
        AppLogger(category: "RetryDiag").info("[RetryDiag] sub-cut anchor tuId=\(targetToolUseId.prefix(12)) UI(asstMsgIdx=\(asstMsgIdx) blockIdx=\(blockIdx) blocks=\(self.messages[asstMsgIdx].blocks.count)) history(entryIdx=\(entryIdx) partIdx=\(partIdx) entryParts=\(self.agentHistory[entryIdx].parts.count) totalEntries=\(self.agentHistory.count))")

        dumpHistoryPairing("subcut-BEFORE entryIdx=\(entryIdx) partIdx=\(partIdx) targetTU=\(targetToolUseId.prefix(8))")
        let trimmedEntryDbId = agentHistory[entryIdx].dbMessageId
        let partsBefore = agentHistory[entryIdx].parts.count
        // Log exactly which parts the cut removes from this entry (partIdx...).
        // A tool_use here whose tool_result lives in a kept entry → orphan.
        let removedParts = agentHistory[entryIdx].parts[partIdx...].map { p -> String in
            switch p {
            case .text(let t): return "text(\(t.count)ch)"
            case .toolUse(let id, let name, _): return "TU(\(name),\(id.prefix(8)))"
            case .toolResult(let id, _, _, _, _, _, _, _): return "TR(\(id.prefix(8)))"
            case .imageData: return "image"
            }
        }
        AppLogger(category: "PairDiag").info("[PairDiag] subcut removes entry[\(entryIdx)].parts[\(partIdx)...]: [\(removedParts.joined(separator: ", "))]")
        agentHistory[entryIdx].parts = Array(agentHistory[entryIdx].parts[..<partIdx])
        let droppedEntries = (entryIdx + 1 < agentHistory.count) ? (agentHistory.count - (entryIdx + 1)) : 0
        if entryIdx + 1 < agentHistory.count {
            agentHistory.removeSubrange((entryIdx + 1)...)
        }
        AppLogger(category: "RetryDiag").info("[RetryDiag] sub-cut applied entry[\(entryIdx)] parts \(partsBefore)→\(self.agentHistory[entryIdx].parts.count), droppedTrailingEntries=\(droppedEntries), newHistoryCount=\(self.agentHistory.count), trimmedRowDbId=\(trimmedEntryDbId?.prefix(8) ?? "nil")")
        // If this fires ORPHANS, the sub-cut stranded a tool_result — i.e. the
        // (entryIdx, partIdx) cut point removed a tool_use whose tool_result
        // sits in an entry that was NOT dropped. That's the bug to chase.
        dumpHistoryPairing("subcut-AFTER")

        // 3. Persist: delete rows after the trimmed assistant entry, then
        //    rewrite the trimmed entry's row in place.
        let persistedKeepCount = agentHistory.count
        logger.info("[RerunToolBlock] sub-message cut tuId=\(targetToolUseId.prefix(12)) keepCount=\(persistedKeepCount) trimmedRow=\(trimmedEntryDbId?.prefix(8) ?? "nil")")
        if let sessionId {
            // [T-ios-retry-from-tool-block-oob] Snapshot the whole trimmed entry
            // (a value type) SYNCHRONOUSLY, before the Task suspends. The Task
            // below first awaits deleteMessagesAfter; during that suspension the
            // below first awaits deleteMessagesAfter; during that suspension
            // agentHistory can shrink (e.g. 19→18). If we then read `agentHistory[entryIdx]`
            // after the await, entryIdx is stale and the subscript traps with
            // "Index out of range" (ContiguousArrayBuffer.swift:692, crash
            // 2026-05-31). buildRawMessage takes an AgentMessage by value, so the
            // captured snapshot is all we need — never index the live array here.
            let trimmedEntry = agentHistory[entryIdx]
            let trimmedParts = trimmedEntry.parts
            let dbId = trimmedEntryDbId
            Task {
                await ChatStore.shared.deleteMessagesAfter(sessionId: sessionId, keepCount: persistedKeepCount)
                if let dbId {
                    let raw = await self.buildRawMessage(trimmedEntry)
                    await ChatStore.shared.updateMessageParts(messageId: dbId, parts: raw?.parts ?? Self.contentPartsFallback(trimmedParts))
                }
            }
        }

        // 4. toolSnapshots + re-run.
        // Mark its still-streaming/running tool blocks cancelled first (none
        // should remain before the cut point, but guard).
        for block in messages[asstMsgIdx].blocks {
            if case .streaming = block.toolStatus { block.toolStatus = .cancelled }
            else if case .running = block.toolStatus { block.toolStatus = .cancelled }
        }
        rebuildToolSnapshotsFromMessages()
        NanoMuseServerChat.shared.again(self, asked: true) // nanoMuse:
    }

    /// Fallback ContentPart serialization if buildRawMessage returns nil
    /// (e.g. empty session id). Encodes only text/toolUse/toolResult parts —
    /// imageData parts are dropped (they're re-fetchable and not part of the
    /// truncation invariant). [T-ios-rerun-from-tool-block-position]
    private static func contentPartsFallback(_ parts: [AgentContentPart]) -> [ContentPart] {
        parts.compactMap { p in
            switch p {
            case .text(let t): return .text(t)
            default: return nil
            }
        }
    }

    /// Append text to the chat input, separated by a single space on each side
    /// of an existing draft so quoted snippets stay visually distinct. A
    /// trailing space is always appended so the caret lands after a separator
    /// when the input regains focus. Whitespace-only inserts are dropped.
    ///
    /// Wired up to the `chatInputAppendRequested` notification posted by the
    /// long-press selection menu's "Add to Chat Input" action across markdown
    /// bubbles, table cells, etc.
    func appendToInputText(_ snippet: String) {
        let trimmed = snippet.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        // [T-ios-append-to-input-eats-draft] Trim the incoming SNIPPET only.
        // The old code trimmed `inputText` too and assigned the trimmed copy
        // back, so "Add to input" silently rewrote the user's existing draft:
        // a deliberate trailing newline (paragraph break they had just typed)
        // was swallowed and replaced by the separator space. The draft is the
        // user's own text and must come back byte-for-byte.
        //
        // The emptiness test still runs on a trimmed view — a draft of only
        // whitespace should be treated as empty rather than producing a
        // leading blank run — but that trimmed value is used for the decision
        // ONLY, never for the assignment.
        if inputText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            inputText = trimmed + " "
        } else {
            // Preserve the draft verbatim; only add a separator when it does
            // not already end in whitespace (a trailing newline is already a
            // separator, and appending a space after it would re-indent the
            // new line).
            let needsSeparator = !(inputText.last?.isWhitespace ?? false)
            inputText += (needsSeparator ? " " : "") + trimmed + " "
        }
    }

    /// Populate the input bar with the content of a user message for editing.
    /// The next call to send() will truncate the conversation from this message
    /// and re-run the agent loop with the edited content.
    func editMessage(_ messageId: UUID) {
        guard !isProcessing else { return }
        guard let idx = messages.firstIndex(where: { $0.id == messageId }),
              messages[idx].role == .user else { return }

        let msg = messages[idx]

        // Strip <user-attached-files> XML from content to get clean user text
        var text = msg.content
        if let start = text.range(of: "<user-attached-files>") {
            let end = text.range(of: "</user-attached-files>")
            let endBound = end?.upperBound ?? text.endIndex
            text = String(text[text.startIndex..<start.lowerBound] + text[endBound...])
                .trimmingCharacters(in: .whitespacesAndNewlines)
        }

        inputText = text
        editingMessageIndex = idx
        PuckReplies.shared.set(msg.nmReplyTo, in: nmSessionKey) // nanoMuse: it still answers what it answered

        // Restore attachments: convert AttachmentMeta back to InputAttachment
        // by locating the files in the session uploads directory.
        if !msg.attachments.isEmpty, let sid = sessionId {
            let uploadsDir = Self.minisUploadsDir(for: sid)
            var restored: [InputAttachment] = []
            for meta in msg.attachments {
                let fileName = (meta.path as NSString).lastPathComponent
                let fileURL = uploadsDir.appendingPathComponent(fileName)
                guard FileManager.default.fileExists(atPath: fileURL.path) else { continue }
                // Copy to Caches so the normal send() flow works
                let cacheDir = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
                    .appendingPathComponent("InputAttachments")
                try? FileManager.default.createDirectory(at: cacheDir, withIntermediateDirectories: true)
                let cacheURL = cacheDir.appendingPathComponent(fileName)
                try? FileManager.default.removeItem(at: cacheURL)
                try? FileManager.default.copyItem(at: fileURL, to: cacheURL)

                let ext = (fileName as NSString).pathExtension.lowercased()
                let kind: InputAttachment.Kind
                if ["jpg", "jpeg", "png", "gif", "webp", "heic"].contains(ext) {
                    kind = .image
                } else if ["mp4", "mov", "m4v"].contains(ext) {
                    kind = .video
                } else {
                    kind = .document
                }
                restored.append(InputAttachment(fileName: fileName, cacheURL: cacheURL, kind: kind))
            }
            attachments = restored
        }

        scrollToBottomSignal.send()
        logger.info("✏️ editMessage idx=\(idx) text=\(text.count)ch attachments=\(msg.attachments.count)")
    }

    func cancelEdit() {
        PuckReplies.shared.set(nil, in: nmSessionKey) // nanoMuse:
        editingMessageIndex = nil
        inputText = ""
        attachments = []
        logger.info("✏️ cancelEdit")
    }

    func cancel() {
        let lastBlocks = (messages.last?.role == .assistant) ? messages.last!.blocks.count : -1
        let lastRole = messages.last.map { $0.role == .assistant ? "assistant" : "user" } ?? "nil"
        logger.info("⏹️ cancel() START session=\(self.sessionId ?? "nil") isProcessing=\(self.isProcessing) lastRole=\(lastRole) lastBlocks=\(lastBlocks) currentTask=\(self.currentTask != nil)")
        NanoMuseDeviceReply.stop(in: self) // nanoMuse: a task this chat gave another device (@device) ends there too
        NanoMuseServerChat.shared.stop(in: self) // nanoMuse: and the answer the server is writing
        if isProcessing, let sid = sessionId { NanoMuseFeedback.shared.stopped(session: sid) } // nanoMuse: the record hears the Stop; the chat asks why, once (relay 0.31)
        userDidCancel = true
        currentTask?.cancel()
        currentTask = nil
        isProcessing = false
    }

    /// Handle post-cancellation cleanup on the assistant message.
    /// Called from task error handlers after the agent loop has stopped writing to blocks.
    /// Preserves visible content after user cancel and enables Resume.
    ///
    /// Case 1 (tool execution cancel): The tool loop already committed blocks and
    ///   tool_result to agentHistory — just mark non-terminal tool blocks as .cancelled.
    /// Case 2 (text/parameter streaming cancel): Preserve partial text, remove incomplete
    ///   tool blocks, commit to agentHistory, and inject a "Continue" user message.
    /// [T-ios-retry-orphan-toolresult] Compact dump of the agentHistory
    /// tool_use ↔ tool_result pairing. One line per entry showing role + the
    /// tool_use ids it issues (TU:) and tool_result ids it answers (TR:), then a
    /// summary flagging every orphan: a TR whose TU is absent, or a TU with no
    /// answering TR. Grep `[PairDiag]`. Used around retryFromToolBlock's
    /// sub-message cut to see whether the cut leaves a tool_result stranded.
    private func dumpHistoryPairing(_ tag: String) {
        var tuIds = Set<String>()
        var trIds = Set<String>()
        var lines: [String] = []
        for (i, msg) in agentHistory.enumerated() {
            var tus: [String] = []
            var trs: [String] = []
            for part in msg.parts {
                if case .toolUse(let id, _, _) = part { tus.append(String(id.prefix(8))); tuIds.insert(id) }
                if case .toolResult(let id, _, _, _, _, _, _, _) = part { trs.append(String(id.prefix(8))); trIds.insert(id) }
            }
            var hasText = false
            for part in msg.parts { if case .text(let t) = part, !t.isEmpty { hasText = true } }
            let tuStr = tus.isEmpty ? "" : " TU:[\(tus.joined(separator: ","))]"
            let trStr = trs.isEmpty ? "" : " TR:[\(trs.joined(separator: ","))]"
            let textStr = hasText ? " text" : ""
            lines.append("  [\(i)] \(msg.role.rawValue)\(textStr)\(tuStr)\(trStr)")
        }
        // Orphan detection (full-id compare).
        var orphanTR: [String] = []
        var orphanTU: [String] = []
        for (_, msg) in agentHistory.enumerated() {
            for part in msg.parts {
                if case .toolResult(let id, _, _, _, _, _, _, _) = part, !tuIds.contains(id) {
                    orphanTR.append(String(id.prefix(8)))
                }
                if case .toolUse(let id, _, _) = part, !trIds.contains(id) {
                    orphanTU.append(String(id.prefix(8)))
                }
            }
        }
        let verdict = (orphanTR.isEmpty && orphanTU.isEmpty)
            ? "PAIRING-OK"
            : "ORPHANS orphanTR=[\(orphanTR.joined(separator: ","))] orphanTU=[\(orphanTU.joined(separator: ","))]"
        AppLogger(category: "PairDiag").info("[PairDiag] \(tag) count=\(self.agentHistory.count) \(verdict)\n\(lines.joined(separator: "\n"))")
    }

    func playCompletionHaptic() { // nanoMuse: was private; NanoMuseChatGlue ends the server's turns
        UIImpactFeedbackGenerator(style: .soft).impactOccurred()
    }

    // MARK: - Session Persistence

    /// Load an existing session's messages from the database and rebuild UI + agent history.
    ///
    /// The DB stores one RawMessage per API turn: user, assistant, user(tool-results), assistant, ...
    /// Reload messages from DB after iCloud sync brings new data.
    /// Only reloads if there are new messages (avoids disrupting active sessions).
    /// Tracks the highest DB sortOrder seen after each load, so iCloud sync reload
    /// only triggers when genuinely new messages arrive from another device.
    var lastKnownDbSortOrder: Int = 0
    /// Tracks the DB message count so we can detect remote deletions (retry propagation).
    var lastKnownDbCount: Int = 0
    /// Hash of the (id, sort_order) pairs from the last DB load. Catches a
    /// silent reorder by another sync path (HEAL on LWW skip) where neither
    /// the count nor the max sort_order changed.
    var lastKnownDbOrderHash: Int = 0

    // MARK: - Agent Loop

    /// Builds the final NSAttributedString for a completed text block and stores it
    /// on the block. Must be called on the MainActor. No-op if content is empty.
    @MainActor
    func cacheAttributedString(for block: AssistantBlock) {
        guard !block.content.isEmpty else { return }
        // [T-ios-markdown-rerender-burst] Persist the parsed MarkdownContent back
        // onto the block, not just the rendered attributed string. Previously
        // this parsed `MarkdownContent(prepared)` to render the attributed
        // string but threw the parse away, leaving `block.cachedMarkdown` nil
        // for messages loaded from DB (loadSession calls this for every text
        // block). The SelectableMarkdownView render path then re-ran cmark on
        // EVERY updateUIView — and for table-containing messages (which
        // [TablePathFix] forces through fresh render, bypassing
        // cachedAttributedString) that re-parse fired 6–12× per scroll-decel
        // second, dropping 5–8 frames. Caching the parse makes the render path
        // hit `cachedContent` (skip re-parse) AND keys its content-hash off the
        // stable `blocks.hashValue` so the per-coordinator hash-skip can land.
        // No extra work: we were already computing this MarkdownContent here.
        let content = block.cachedMarkdown ?? MarkdownContent(prepareMarkdownForRender(block.content))
        block.cachedMarkdown = content
        block.cachedAttributedString = autoreleasepool {
            renderMarkdownBlocks(content.blocks)
        }
    }

    @MainActor
    func setStreamingUIUpdatesSuspended(_ suspended: Bool) {
        guard streamingUIUpdatesSuspended != suspended else { return }
        // [T-ios-scroll-suspend-leak] Full lifecycle trace of every true↔false
        // transition. When UI/DB inconsistency is reported, this lets us see
        // whether a SUSPEND ever got a matching RESUME (the leak = a SUSPEND with
        // no RESUME before the session was switched away). `caller` is the direct
        // caller frame (scrollViewWillBeginDragging / scenePhase / openSession …).
        let caller = Thread.callStackSymbols.count > 1 ? Self.shortFrame(Thread.callStackSymbols[1]) : "?"
        logger.info("[SuspendState] \(suspended ? "SUSPEND" : "RESUME") sid=\(sessionId?.prefix(8).description ?? "nil") caller=\(caller)")
        if suspended {
            streamingUIUpdatesSuspended = true
        } else {
            // [T-ios-ui-blocks-lost-suspend-resume] Flush VM-side deferred text
            // FIRST so `messages` holds the freshest content, then clear the
            // flag + fire the resume hook so the Coordinator rebuilds any
            // snapshot it deferred during the suspend window.
            flushDeferredStreamingTextUpdateIfNeeded()
            clearStreamingUIUpdatesSuspended()
            // [T-ios-tool-status-desync] Republish so tool-status views
            // (FloatingToolBar, ToolStatusBar) pick up any toolBlocks /
            // tool_use mutations that landed while suspended. Without this,
            // @Published only fires on assignment — in-place mutations to
            // `messages` during the suspend window are invisible to
            // subscribers. Mirrors setSuspendedForTransition(false).
            objectWillChange.send()
        }
    }

    /// Gate UI invalidation while this vm is on the outgoing side of a
    /// session-switch. ContentView calls `setSuspendedForTransition(true)` on
    /// the previously-selected vm immediately before `selectedSessionId`
    /// flips, then schedules a `setSuspendedForTransition(false)` after a
    /// short delay so the next time the user comes back to this session the
    /// streaming UI catches up.
    /// See `transitionSuspended` doc-comment for the full crash motivation.
    @MainActor
    func setSuspendedForTransition(_ suspended: Bool) {
        guard transitionSuspended != suspended else { return }
        transitionSuspended = suspended
        // While transition-suspended, also keep the streaming text path in
        // defer mode. On resume, fall back to whatever explicit value the
        // scroll-suppression callers had requested (we conservatively clear,
        // since the most common case during a transition is no scroll).
        if suspended {
            streamingUIUpdatesSuspended = true
        } else {
            flushDeferredStreamingTextUpdateIfNeeded()
            // [T-ios-ui-blocks-lost-suspend-resume] Clear via the chokepoint so
            // the Coordinator's resume hook fires too (rebuilds any deferred
            // snapshot), in addition to the republish below.
            clearStreamingUIUpdatesSuspended()
            // Republish so the new (or returning) message-list binding picks
            // up the current `messages` snapshot — Published only fires on
            // assignment, so any mutations that occurred during suspend are
            // now reflected in `messages` but no subscriber has been notified.
            objectWillChange.send()
        }
    }

    @MainActor
    func setStreamingTextBlockContent(
        msgIdx: Int,
        blockIdx: Int,
        text: String,
        parsedMarkdown: MarkdownContent?,
        cacheAttributedString shouldCacheAttributedString: Bool,
        requestScroll: Bool
    ) {
        guard msgIdx >= 0, msgIdx < messages.count,
              blockIdx >= 0, blockIdx < messages[msgIdx].blocks.count else { return }
        let message = messages[msgIdx]
        let block = message.blocks[blockIdx]
        PuckPictures.shared.wrote(message.id, done: shouldCacheAttributedString) // nanoMuse:

        // Record the streaming flush into the hang-logger's ring buffer so
        // any main-thread stall that occurs during streaming is logged
        // together with the most recent on-screen content tail. Cheap: a
        // substring + struct push on a background queue. No-op when no
        // streaming session is currently active.
        StreamingHangLogger.shared.recordStreamingFlush(
            messageId: message.id,
            blockId: block.id,
            text: text,
            finalFlush: shouldCacheAttributedString
        )

        if streamingUIUpdatesSuspended {
            // [DIAG-SUSPEND] UI updates are suspended (e.g. tool detail sheet is presented).
            // If this is the FINAL flush (cacheAttributedString=true), the content will be
            // deferred until the sheet is dismissed. If the sheet never dismisses properly,
            // the cell stays empty.
            logger.info("[StreamText] DEFERRED — uiSuspended=true text len=\(text.count) cacheAttr=\(shouldCacheAttributedString) blockId=\(block.id)")
            let existing = deferredStreamingTextUpdates.first(where: {
                $0.messageId == message.id && $0.blockId == block.id
            })
            let mergedCacheFlag = shouldCacheAttributedString || (existing?.cacheAttributedString == true)
            let pending = DeferredStreamingTextUpdate(
                messageId: message.id,
                blockId: block.id,
                text: text,
                parsedMarkdown: parsedMarkdown,
                cacheAttributedString: mergedCacheFlag
            )
            if let existingIdx = deferredStreamingTextUpdates.firstIndex(where: {
                $0.messageId == message.id && $0.blockId == block.id
            }) {
                deferredStreamingTextUpdates[existingIdx] = pending
            } else {
                deferredStreamingTextUpdates.append(pending)
            }
            return
        }

        applyStreamingTextBlockContent(
            block,
            text: text,
            parsedMarkdown: parsedMarkdown,
            cacheAttributedString: shouldCacheAttributedString
        )
        if requestScroll && isNearBottom {
            scrollToBottomSignal.send()
        }
    }

    @MainActor
    private func applyStreamingTextBlockContent(
        _ block: AssistantBlock,
        text: String,
        parsedMarkdown: MarkdownContent?,
        cacheAttributedString shouldCacheAttributedString: Bool
    ) {
        let wasBlank = !NanoMuseSteps.hasVisibleText(block.content) // nanoMuse: wait for visible text before caching or reconfiguring
        let hasVisible = NanoMuseSteps.hasVisibleText(text) // nanoMuse:
        block.content = text
        if hasVisible { // nanoMuse: avoid caching markdown or attributed text for whitespace-only tool separators
            if let parsedMarkdown {
                block.cachedMarkdown = parsedMarkdown
            } else if block.cachedMarkdown == nil {
                block.cachedMarkdown = MarkdownContent(prepareMarkdownForRender(text))
            }
            if shouldCacheAttributedString {
                cacheAttributedString(for: block)
            }
        }
        // When content transitions from blank to visible, signal the collection
        // view to reconfigure the cell. UIHostingConfiguration doesn't always
        // trigger preferredLayoutAttributesFitting when the SwiftUI body changes
        // from emitting nothing (EmptyView) to emitting content — the cell can
        // stay at ~0 height indefinitely without this explicit nudge.
        if wasBlank && hasVisible,
           let message = messages.first(where: { $0.blocks.contains(where: { $0.id == block.id }) }) {
            let prefix = String(text.prefix(30))
            let blockIdx = message.blocks.firstIndex(where: { $0.id == block.id }) ?? -1
            let prevBlockKind: String = blockIdx > 0 ? "\(message.blocks[blockIdx - 1].kind)" : "none"
            logger.info("[TextDrift] empty→filled blockIdx=\(blockIdx) prevBlockKind=\(prevBlockKind) len=\(text.count) text=\"\(prefix)\"")
            blockContentFilledSignal.send((messageId: message.id, blockId: block.id))
        }
    }

    @MainActor
    private func flushDeferredStreamingTextUpdateIfNeeded() {
        guard !deferredStreamingTextUpdates.isEmpty else { return }
        let pendingUpdates = deferredStreamingTextUpdates
        deferredStreamingTextUpdates.removeAll()
        for pending in pendingUpdates {
            guard let message = messages.first(where: { $0.id == pending.messageId }),
                  let block = message.blocks.first(where: { $0.id == pending.blockId }) else { continue }
            applyStreamingTextBlockContent(
                block,
                text: pending.text,
                parsedMarkdown: pending.parsedMarkdown,
                cacheAttributedString: pending.cacheAttributedString
            )
        }
        if isNearBottom {
            scrollToBottomSignal.send()
        }
    }

    // MARK: - Slash Commands (stored state)
    // Method bodies live in AIChatViewModel+SlashCommands.swift; stored
    // properties must stay on the class itself (extensions can't add them).

    /// Set by the slash-command handler to ask the view to show the
    /// "Clear Chat?" confirmation alert. The view mirrors this into its
    /// local @State and resets the flag back to false on observation.
    @Published var clearChatConfirmRequested = false

    /// Text saved before showing slash menu over existing input.
    /// When non-nil, the menu was opened via the "/" button while text existed —
    /// executing a command should restore this text instead of clearing it.
    var savedInputBeforeSlash: String?
    /// Caret offset saved alongside `savedInputBeforeSlash`.
    var savedCaretBeforeSlash: Int?

    // MARK: - File Mention (`@`) Menu

    /// Whether the `@`-file menu is visible.
    @Published var showMentionMenu = false
    /// Currently highlighted row index (-1 = none).
    @Published var mentionSelectedIndex: Int = -1
    /// Live filter extracted from the active `@<token>` in the input.
    @Published var mentionFilter: String = ""
    /// The `@` character's UTF-16 offset in `inputText` for the currently active trigger.
    /// Used to replace the token on selection. -1 when inactive.
    var mentionAnchor: Int = -1



    /// Append an ephemeral system info message (not sent to LLM).
    func appendSystemInfo(_ text: String, icon: String) {
        let msg = ChatMessage(role: .systemInfo, content: text)
        msg.systemIcon = icon
        messages.append(msg)
    }

}
