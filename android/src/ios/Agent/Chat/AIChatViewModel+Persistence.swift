import Foundation

private let logger = AppLogger(category: "AIChatVM")

// MARK: - Session Persistence

extension AIChatViewModel {


    /// T-baseline-hash-drift: shared hasher used by reloadMessagesFromDB's
    /// reorder detector AND by send/drain paths that refresh the baseline
    /// without going through reloadMessagesFromDB. Without one shared
    /// implementation, the two writers can disagree and the reorder
    /// detector trips on every iCloud fetch after a send.
    static func computeOrderHash(of messages: [RawMessage]) -> Int {
        var hasher = Hasher()
        for m in messages {
            hasher.combine(m.id)
            hasher.combine(m.sortOrder)
        }
        return hasher.finalize()
    }

    func reloadMessagesFromDB(reason: String = "unspecified") async {
        guard let sessionId else {
            logger.info("[ReloadTrace] skip reason=\(reason) sid=nil")
            return
        }
        // [T-ios-cancel-reload-overwrite] If we skip because the loop is busy,
        // RE-ARM the deferred flag so the reload isn't lost. This matters for the
        // resume() path: tapping Resume sets canResume=false (whose didSet drains
        // pendingSyncReloadOnIdle and dispatches a reload) and then synchronously
        // sets isProcessing=true; by the time the dispatched reload runs, this
        // guard would skip it — and without re-arming, the deferred iCloud-sync
        // reload would be stranded forever. The next isProcessing→false drain
        // (line ~198) replays it. Mirrors the post-await guard below.
        guard !isProcessing, !isTruncatingForRetry else {
            self.pendingSyncReloadOnIdle = true
            logger.info("[ReloadTrace] skip+rearm reason=\(reason) sid=\(sessionId.prefix(8)) isProcessing=\(self.isProcessing) isTruncatingForRetry=\(self.isTruncatingForRetry)")
            return
        }
        // [T-ios-defer-icloud-sync-after-stop] During the post-stop grace window
        // (60s after the loop stops, or until the user leaves / backgrounds),
        // hold the pull-driven reload too. Re-arm so the hold release replays it.
        // Manual/explicit reloads (force-pull, session open) pass through —
        // they're user intent, not background sync, and use distinct reasons.
        if isSyncHeld, reason == "cloudSyncDidFetchChanges" || reason == "deferredSyncReloadOnIdle" {
            self.pendingSyncReloadOnIdle = true
            logger.info("[ReloadTrace] HOLD reason=\(reason) sid=\(sessionId.prefix(8)) — post-stop sync hold active; reload deferred until release")
            return
        }
        // [T-ios-cancel-reload-overwrite] A reload rebuilds `messages` wholesale
        // from the DB. Right after a Stop, handleUserCancelledCleanup has just
        // preserved the candidate's blocks IN MEMORY — including a cancelled
        // streaming tool block that was never persisted (committedBlockCount <
        // blocks.count). If a deferred iCloud-sync reload fires here (cancel sets
        // isProcessing=false, which drains pendingSyncReloadOnIdle), it overwrites
        // that in-memory candidate with the DB's shorter version and the kept
        // content vanishes from screen (field repro 2026-05-31 18:56, the
        // "read two iOS worker session screens" tool bubble). When the session holds
        // unpersisted interrupted content (canResume && a candidate whose
        // blocks exceed committedBlockCount), defer this reload; the next safe
        // idle (after Resume / normal completion persists everything) replays it.
        if canResume,
           let candidate = messages.last(where: { $0.role == .assistant }),
           candidate.blocks.count > committedBlockCount {
            pendingSyncReloadOnIdle = true
            logger.info("[ReloadTrace] DEFER reason=\(reason) sid=\(sessionId.prefix(8)) — canResume with unpersisted candidate (blocks=\(candidate.blocks.count) > committed=\(self.committedBlockCount)); not overwriting in-memory interrupted content")
            return
        }
        let dbMessages = await ChatStore.shared.loadMessages(sessionId: sessionId)
        // [T-stream-empty-banner-trace race fix] Re-check after the
        // `await loadMessages` suspension: a `send()` invocation
        // queued just behind us on the main thread can have flipped
        // `isProcessing` to true and appended a placeholder assistant
        // message while we were waiting on disk I/O. If we proceed
        // here and trigger `loadSession()` below, that placeholder
        // gets wiped by the wholesale `messages = loadedUIMessages`
        // reassignment — the symptom is the user seeing their just-
        // sent message bubble + a top error banner with no assistant
        // bubble (because the catch path can't find a trailing
        // assistant to attach the error to, so it falls back to
        // `vm.errorMessage`). Punt to the idle-drain path which will
        // pick this up after `isProcessing` returns to false.
        if isProcessing {
            self.pendingSyncReloadOnIdle = true
            logger.info("[ReloadTrace] DEFER-AFTER-AWAIT reason=\(reason) sid=\(sessionId.prefix(8)) isProcessing=\(self.isProcessing) — race detected after loadMessages await, will reload on idle")
            return
        }
        let lastDbSortOrder = dbMessages.last?.sortOrder ?? 0
        let dbCount = dbMessages.count
        // Reload when new messages exist beyond our baseline. The second condition
        // handles synced sessions that were initially empty (lastKnownDbSortOrder == 0)
        // — messages arriving via iCloud should trigger a reload in that case too.
        // Also reload when messages were removed (e.g. retry deletion propagated from
        // another device) — detected by DB count being less than the known baseline.
        let hasNewMessages = lastDbSortOrder > lastKnownDbSortOrder
        let wasEmptyNowHasMessages = lastKnownDbSortOrder == 0 && !dbMessages.isEmpty && messages.count <= 1
        let hasRemovedMessages = dbCount < lastKnownDbCount
        // Detect a silent sort_order rewrite by another sync path (e.g.
        // iCloud HEAL when LWW skipped the message but sort_order
        // disagreed with server). Without this, the view model's
        // in-memory ChatMessage array stays in the old order forever
        // because lastDbSortOrder is unchanged. Hash the sequence of
        // (id, sortOrder) pairs and compare against the last seen.
        let hash = Self.computeOrderHash(of: dbMessages)
        let hasReorderedMessages = hash != lastKnownDbOrderHash && lastKnownDbOrderHash != 0
        if hasNewMessages || wasEmptyNowHasMessages || hasRemovedMessages || hasReorderedMessages {
            let branch: String
            if hasRemovedMessages { branch = "hasRemovedMessages" }
            else if hasReorderedMessages { branch = "hasReorderedMessages" }
            else if wasEmptyNowHasMessages { branch = "wasEmptyNowHasMessages" }
            else { branch = "hasNewMessages" }
            logger.info("[ReloadTrace] LOAD reason=\(reason) branch=\(branch) sid=\(sessionId.prefix(8)) dbCount=\(dbCount) knownCount=\(self.lastKnownDbCount) lastDB=\(lastDbSortOrder) lastKnown=\(self.lastKnownDbSortOrder) uiMsgs=\(self.messages.count) hashDiff=\(hash != self.lastKnownDbOrderHash)")
            lastKnownDbSortOrder = lastDbSortOrder
            lastKnownDbCount = dbCount
            lastKnownDbOrderHash = hash
            await loadSession()
        } else {
            logger.info("[ReloadTrace] SKIP-LOAD reason=\(reason) sid=\(sessionId.prefix(8)) dbCount=\(dbCount) lastDB=\(lastDbSortOrder) hashSame=\(hash == self.lastKnownDbOrderHash)")
            // Update baseline without reloading
            lastKnownDbSortOrder = max(lastKnownDbSortOrder, lastDbSortOrder)
            lastKnownDbCount = dbCount
            lastKnownDbOrderHash = hash
            // [T-ios-paused-badge-desync] SKIP-LOAD skips loadSession(), which
            // is the only place that evaluates the interrupted-loop tail and
            // sets canResume. If reconcileInterruptedSessions (foreground
            // reconcile) set a .paused badge while this cached VM's canResume
            // is still false, the detail page shows no "Interrupted" banner
            // even though the list shows ⏸. Re-run the lightweight check here.
            recheckCanResumeFromHistory()
        }
    }

    /// For UI, we merge consecutive assistant + tool-result turns into a single ChatMessage,
    /// matching how they appeared during the live session.
    func loadSession() async {
        guard let sessionId else { return }

        let sinceAppear = (CFAbsoluteTimeGetCurrent() - Self.onAppearTimestamp) * 1000
        logger.info("[SessionLoad] loadSession START T+\(String(format: "%.0f", sinceAppear))ms session=\(sessionId) msgs=\(self.messages.count)")

        // [T-ios-scroll-suspend-leak] This vm may be re-entered via a cached VM
        // (ViewModelCache HIT) that still carries `messages` from a prior view of
        // this session. Annotate that state — a HIT with a non-empty `messages`
        // is exactly the reload path where a stale scroll-suspend would freeze the
        // UI on the pre-switch snapshot.
        let cacheState = self.messages.isEmpty ? "MISS/empty" : "HIT(msgs=\(self.messages.count))"
        logger.info("[SessionLoad] ViewModelCache \(cacheState) sid=\(sessionId.prefix(8)) suspended=\(self.streamingUIUpdatesSuspended)")

        // [T-ios-scroll-suspend-leak] Clear any scroll-induced suspend that leaked
        // from a previous view of this (or another) session. `scrollViewWillBeginDragging`
        // sets streamingUIUpdatesSuspended=true; if the user switches away or
        // backgrounds before scroll deceleration settles, `scrollViewDidEndDecelerating`
        // never fires (the collection view left the window), `setSuspendedForTransition`
        // only touches the outgoing vm, and `resumeAllStreamingUI` only runs on
        // foreground return — so the flag stays true and the Coordinator's pending
        // snapshot can never flush. Re-entering the session (this path) is the
        // guaranteed chokepoint: clear it here so the UI re-shows with fresh content.
        if streamingUIUpdatesSuspended {
            logger.warning("[SessionLoad] ⚠️ re-enter with stale streamingUIUpdatesSuspended=true — clearing to unblock pending snapshot")
            setStreamingUIUpdatesSuspended(false)
        }
        // [ReloadTrace] Caller stack at the spinner-on moment. UIKit
        // backtrace on device is unsymbolicated but the offsets are
        // enough to disambiguate whether the spinner came from a sync
        // inbound, AIChatView.onAppear, force-pull, or some unrelated
        // SwiftUI body re-evaluation.
        let stack = Thread.callStackSymbols.prefix(10).joined(separator: " | ")
        logger.info("[ReloadTrace] loadSession() → spinner ON sid=\(sessionId.prefix(8)) callerStack=\(stack)")

        Self.activeSessionId = sessionId
        isLoadingSession = true
        defer {
            isLoadingSession = false
            hasCompletedInitialLoad = true
            NanoMuseServerChat.shared.loaded(self) // nanoMuse: an answer still on its way goes on where it was
        }

        // Load persisted memory-write toggle
        memoryEnabled = await ChatStore.shared.getMemoryEnabled(sessionId: sessionId)
        // [T-memory-enabled-new-session-bug DIAG] confirm loadSession set
        // vm.memoryEnabled from the DB/global default, and which session.
        AppLogger(category: "MemDiag").info("[MemDiag] loadSession sid=\(sessionId.prefix(8)) → vm.memoryEnabled=\(self.memoryEnabled)")

        let loadStart = CFAbsoluteTimeGetCurrent()

        // Phase 1: Load raw messages from DB
        let dbStart = CFAbsoluteTimeGetCurrent()
        let rawMessages = await ChatStore.shared.loadMessages(sessionId: sessionId)
        let dbElapsed = (CFAbsoluteTimeGetCurrent() - dbStart) * 1000
        // Track the highest sortOrder and count so iCloud sync reload triggers for new or removed messages.
        lastKnownDbSortOrder = rawMessages.last?.sortOrder ?? 0
        lastKnownDbCount = rawMessages.count
        guard !rawMessages.isEmpty else {
            logger.info("[SessionLoad] \(sessionId) — empty session, DB query took \(String(format: "%.1f", dbElapsed))ms")
            // Still mount minis even for empty sessions so /var/minis works in terminal
            logger.info("🔍MOUNT loadSession empty-session fallback, still mounting for \(sessionId)")
            mountMinis(for: sessionId)
            return
        }

        let resolver = await ChatStore.shared.mediaFileURLResolver()
        logger.info("[SessionLoad] \(sessionId) — Phase 1 DB load: \(String(format: "%.1f", dbElapsed))ms (\(rawMessages.count) messages)")

        // Phase 2: Build UI messages and agent history
        let buildStart = CFAbsoluteTimeGetCurrent()
        let phase2aStart = CFAbsoluteTimeGetCurrent()
        var loadedUIMessages: [ChatMessage] = []
        var loadedHistory: [AgentMessage] = []

        // The current merged assistant ChatMessage (accumulates blocks across loop iterations)
        var currentAssistant: ChatMessage? = nil

        // Determine whether thinking blocks should be shown based on session config
        let showThinking = ProviderConfigStore.shared.inferenceConfig(for: sessionId)?.thinkingLevel.isEnabled ?? false

        for raw in rawMessages {
            // Always rebuild agent history (every message matters for API context).
            // Phase B: stamp the DB row id into dbMessageId so compact can resolve
            // boundaries by id after restore.
            var agentMsg = raw.toAgentMessage(mediaResolver: resolver)
            agentMsg.dbMessageId = raw.id
            // nanoMuse: a local watch offer is usable when the person replies, with external titles marked as evidence.
            if raw.id.hasPrefix(NanoMuseOutreachJournal.localPublicPrefix) {
                if raw.role == .assistant, raw.parts.count == 1, case .text(let display) = raw.parts.first,
                   let context = NanoMusePublicReview.historyText(displayed: display) {
                    agentMsg.parts = [.text(context)]
                    loadedHistory.append(agentMsg)
                }
            } else { loadedHistory.append(agentMsg) }

            // [T-bridge-message-ui-leak] The #579 role-alternation bridge is
            // LLM-context-only: it stays in loadedHistory (appended above, so
            // the …user(tool_result) → assistant(bridge) → user(queued)…
            // sequence survives reload) but must never surface as a chat
            // bubble. Without this skip it either merged into the previous
            // assistant message's blocks or rendered standalone after app
            // restart. currentAssistant is deliberately left untouched — the
            // bridge is invisible, so it must not affect the merge chain
            // either (the queued user message that follows breaks it anyway).
            if raw.isInternalBridge {
                continue
            }

            if raw.role == .user && raw.isToolResultOnly {
                // Tool-result user messages: apply results to the current assistant's tool blocks
                if let assistant = currentAssistant {
                    Self.applyToolResults(from: raw, to: assistant, mediaResolver: resolver)
                }
                // Don't create a UI message for tool results
                continue
            }

            if raw.role == .assistant {
                // nanoMuse: C8 — a reply that came down from another device is its own bubble; it
                // never folds into this phone's turn (nor the other way round), so the caption is honest.
                if raw.id.hasPrefix(NanoMuseOutreachJournal.messagePrefix) { currentAssistant = nil } // nanoMuse: a proactive check-in starts its own bubble.
                let nmOrigin = NanoMuseSync.shared.fromDevice(mid: raw.id) // nanoMuse:
                if let assistant = currentAssistant, assistant.nmFromDevice == nmOrigin { // nanoMuse: was `if let assistant = currentAssistant`
                    // Continuation of an agent loop — append new blocks to
                    // existing assistant message AND extend the source-sort
                    // range so compact-marker resolution can map raw[i] back
                    // to this merged UI row even when i is mid-stream.
                    let continuation = raw.toChatMessage(mediaResolver: resolver, showThinking: showThinking)
                    continuation.nmAnswer(of: raw, in: assistant) // nanoMuse: a thumb belongs to this row
                    let textParts = raw.parts.compactMap { if case .text(let s) = $0 { return s }; return nil }
                    let textBlockSummary = continuation.blocks.enumerated().compactMap { (i, b) -> String? in
                        guard b.kind == .text else { return nil }
                        return "len=\(b.content.count)"
                    }.joined(separator: ",")
                    // [T-log-noise-privacy 2026-07-18] info → debug: fires once
                    // per raw assistant row on EVERY session load.
                    logger.debug("[BlocksLost] RAW-MERGE so=\(raw.sortOrder) id=\(raw.id.prefix(8)) partsCount=\(raw.parts.count) textParts=\(textParts.count) rawTextLens=[\(textParts.map { "\($0.count)" }.joined(separator: ","))] blocks=\(continuation.blocks.count) textBlocks=[\(textBlockSummary)]")
                    for block in continuation.blocks {
                        assistant.blocks.append(block)
                    }
                    if let usage = continuation.usage {
                        assistant.usage = usage
                    }
                    // [T-error-persist-retry-clear-ios] Resolve stale-vs-genuine
                    // persisted errors across a merged agent run. A persisted
                    // error_info always sits on the row that was LAST at stall
                    // time; if further assistant rows follow, the loop provably
                    // progressed past that error (a retry succeeded), so the
                    // banner is stale — clear it rather than showing a red error
                    // mid-way through a visibly completed conversation (observed
                    // on device: DeepSeek stream stalled silently, watchdog
                    // persisted the error, retry() resumed and finished, reload
                    // re-materialised the banner from the orphaned row). A
                    // NEWER row's error wins in the other direction: a run that
                    // genuinely ends in a stall keeps its banner because the
                    // final row carries it (this also fixes the inverse bug
                    // where a mid-run continuation row's error was silently
                    // dropped by this merge and the banner vanished on reload).
                    if continuation.error != nil {
                        logger.info("[ErrorPersist] reload: carrying error from so=\(raw.sortOrder) onto merged message")
                        assistant.error = continuation.error
                    } else if assistant.error != nil {
                        logger.info("[ErrorPersist] reload: clearing stale mid-run error at so=\(raw.sortOrder) — later assistant rows exist")
                        assistant.error = nil
                    }
                    assistant.lastSourceSortOrder = raw.sortOrder
                } else {
                    // First assistant message in this turn
                    let msg = raw.toChatMessage(mediaResolver: resolver, showThinking: showThinking)
                    msg.sourceSortOrder = raw.sortOrder
                    msg.lastSourceSortOrder = raw.sortOrder
                    msg.nmFromDevice = nmOrigin // nanoMuse: C8 caption
                    msg.nmAnswer(of: raw) // nanoMuse: a thumb belongs to this row
                    // nanoMuse: a remote reply landing inside this phone's turn (by time) is shown
                    // there but does not take the turn over — later local rows and tool results
                    // keep folding into the local assistant message.
                    if nmOrigin != nil, currentAssistant != nil { // nanoMuse:
                        loadedUIMessages.append(msg) // nanoMuse:
                        continue // nanoMuse:
                    } // nanoMuse:
                    currentAssistant = msg
                    loadedUIMessages.append(msg)
                }
                continue
            }

            // Real user message — finalize any pending assistant and start fresh
            if currentAssistant != nil {
                let chainBreakBlocks = currentAssistant!.blocks.count
                // [T-log-noise-privacy 2026-07-18] Log the tail LENGTH, not the
                // tail text — message content must not land in log files.
                let lastTextLen = currentAssistant!.blocks.last(where: { $0.kind == .text })?.content.count ?? -1
                logger.info("[BlocksLost] MERGE-CHAIN-BREAK at so=\(raw.sortOrder) userParts=\(raw.parts.count) isToolResultOnly=\(raw.isToolResultOnly) prevAssistantBlocks=\(chainBreakBlocks) prevLastTextLen=\(lastTextLen) sid=\(sessionId.prefix(8))")
            }
            currentAssistant = nil
            let msg = raw.toChatMessage(mediaResolver: resolver, showThinking: showThinking)
            msg.nmVoice = NanoMuseVoiceNote(raw) // nanoMuse: a voice message, which may have no words yet
            if msg.content.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
               msg.nmVoice == nil, // nanoMuse:
               msg.attachments.isEmpty,
               msg.blocks.isEmpty {
                continue
            }
            msg.sourceSortOrder = raw.sortOrder
            msg.lastSourceSortOrder = raw.sortOrder
            msg.nmFromDevice = NanoMuseSync.shared.fromDevice(mid: raw.id) // nanoMuse: C8 caption
            msg.nmRoutine = NanoMuseRoutineWakes.shared.wake(mid: raw.id) // nanoMuse: a row a routine sent
            (msg.nmRow, msg.nmReplyTo) = (raw.id, NanoMuseSync.shared.replyTo(raw.id)) // nanoMuse: what it answers
            loadedUIMessages.append(msg)
        }

        // [BlocksLost] MERGE TRACE — log every text block of the last assistant
        // message so we can confirm whether the final 839-char (or whatever)
        // block actually made it through the merge.
        let assistantMsgCount = loadedUIMessages.filter { $0.role == .assistant }.count
        logger.info("[BlocksLost] MERGE totalUIMessages=\(loadedUIMessages.count) assistantMessages=\(assistantMsgCount) sid=\(sessionId.prefix(8))")
        // [T-log-noise-privacy 2026-07-18] Per-assistant / per-block trace rows
        // demoted to debug (they fire for EVERY assistant message on EVERY
        // session load — hundreds of info lines for a long session), and the
        // block descriptors carry lengths only: the old head/tail excerpts put
        // 40 chars of message content per block into the log files.
        for (aIdx, aMsg) in loadedUIMessages.enumerated() where aMsg.role == .assistant {
            let textBlocks = aMsg.blocks.enumerated().compactMap { (i, b) -> String? in
                guard b.kind == .text else { return nil }
                return "[\(i)] len=\(b.content.count)"
            }
            let toolBlocks = aMsg.blocks.filter { $0.kind != .text && $0.kind != .thinking }.count
            let isLast = aIdx == loadedUIMessages.lastIndex(where: { $0.role == .assistant })
            logger.debug("[BlocksLost] MERGE assistant[\(aIdx)] totalBlocks=\(aMsg.blocks.count) textBlocks=\(textBlocks.count) toolBlocks=\(toolBlocks) isLast=\(isLast) srcSO=\(aMsg.sourceSortOrder ?? -1)...\(aMsg.lastSourceSortOrder ?? -1) blocks=[\(textBlocks.joined(separator: " "))]")
        }

        // Finalize any tool blocks still seeded as .running / .streaming — these
        // are orphaned tool_uses whose tool_result user message was never
        // persisted (app killed / run cancelled mid-flight). Mark them .cancelled
        // so the UI no longer shows a spinner forever.
        for uiMsg in loadedUIMessages {
            for block in uiMsg.blocks {
                guard let status = block.toolStatus else { continue }
                switch status {
                case .running, .streaming:
                    block.toolStatus = .cancelled
                default:
                    break
                }
            }
        }

        let phase2aElapsed = (CFAbsoluteTimeGetCurrent() - phase2aStart) * 1000

        // Phase 2.5 (Phase B): Apply compact marker if present.
        //
        // New model: marker.firstKeptMessageId is the authoritative boundary. agentHistory
        // is NOT trimmed, it stays full. Here we only:
        //   1. Locate the UI boundary for the divider
        //   2. Gray all UI messages before the divider
        //
        // Fallback chain for legacy markers (no firstKeptMessageId):
        //   firstKeptMessageId → boundaryMessageId → firstKeptSortOrder
        let compactMarker = await ChatStore.shared.latestCompactMarker(sessionId: sessionId)
        self.cachedLatestMarker = compactMarker
        if let marker = compactMarker {
            logger.info("[Compact] ━━━ Phase 2.5: restore (Phase B id-first) ━━━")
            logger.info("[Compact] marker: id=\(marker.id.prefix(8)) fkmId=\(marker.firstKeptMessageId?.prefix(8) ?? "nil") bmId=\(marker.boundaryMessageId?.prefix(8) ?? "nil") lcmId=\(marker.lastCompactedMessageId?.prefix(8) ?? "nil") fkSO=\(marker.firstKeptSortOrder) compactedCount=\(marker.compactedCount) summary=\(marker.summary.count)chars createdAt=\(marker.createdAt)")
            logger.info("[Compact] DB: totalRaw=\(rawMessages.count) range=\(rawMessages.first?.sortOrder ?? -1)...\(rawMessages.last?.sortOrder ?? -1)")
            logger.info("[Compact] Memory: history=\(loadedHistory.count) uiMessages=\(loadedUIMessages.count)")
            // Diag: locate marker.lcmId in rawMessages so we can see the exact
            // sortOrder that needs to match a UI msg.sourceSortOrder later.
            if let lcmId = marker.lastCompactedMessageId,
               let lcmRaw = rawMessages.first(where: { $0.id == lcmId }) {
                let uiHit = loadedUIMessages.firstIndex(where: { $0.sourceSortOrder == lcmRaw.sortOrder })
                logger.info("[Compact] marker.lcmId → raw.sortOrder=\(lcmRaw.sortOrder) role=\(lcmRaw.role) → UIIdx=\(uiHit.map(String.init) ?? "MISS")")
            } else {
                logger.info("[Compact] marker.lcmId → \(marker.lastCompactedMessageId == nil ? "nil (marker has no lcmId)" : "NOT in rawMessages — orphaned id")")
            }

            // --- Resolve boundary messageId with priority: firstKeptMessageId → boundaryMessageId → sortOrder ---
            //
            // sortOrder fallback is SKIPPED when this is a compactAll-shape
            // marker (both firstKeptMessageId and boundaryMessageId are nil
            // but lastCompactedMessageId is set). For those markers,
            // firstKeptSortOrder was written as a past-end sentinel at
            // compact time — using it as a real boundary today (after the
            // session has grown past that sortOrder) silently points at a
            // coincidental row and bypasses the compactAll/v2 branches that
            // would otherwise heal via createdAt. Spec: compactAll markers
            // are anchored by lcmId alone.
            let isCompactAllShape = marker.firstKeptMessageId == nil
                && marker.boundaryMessageId == nil
                && marker.lastCompactedMessageId != nil
            var boundaryMsgId: String? = marker.firstKeptMessageId ?? marker.boundaryMessageId
            var boundaryResolutionPath: String = "none"
            if let mid = boundaryMsgId, rawMessages.contains(where: { $0.id == mid }) {
                boundaryResolutionPath = (marker.firstKeptMessageId == mid) ? "firstKeptMessageId" : "boundaryMessageId"
            } else if isCompactAllShape {
                // Leave boundaryMsgId nil so the compactAll branch (which
                // resolves via lcmId + createdAt heal) takes over.
                boundaryResolutionPath = "compactAll(skipLegacySortOrder)"
            } else {
                // Legacy fallback: use sort_order. This path is best-effort on broken data.
                boundaryMsgId = rawMessages.first(where: { $0.sortOrder >= marker.firstKeptSortOrder })?.id
                if boundaryMsgId != nil {
                    boundaryResolutionPath = "firstKeptSortOrder(legacy)"
                } else {
                    boundaryResolutionPath = "failed"
                }
            }
            logger.info("[Compact] boundary resolution path=\(boundaryResolutionPath) resolvedMsgId=\(boundaryMsgId?.prefix(8) ?? "nil")")

            // --- UI graying: locate divider position. ---
            //
            // Resolution order:
            //   1) compactAll marker (no firstKept/boundaryMessageId): use
            //      lastCompactedMessageId. The kept tail (last N user turns +
            //      tool/assistant follow-ups) sits AFTER the divider; only
            //      messages up to and including lastCompactedMessageId are
            //      grayed. If lcmId is missing (legacy marker), fall back to
            //      "gray everything" so behavior matches old builds.
            //   2) compactBefore marker (firstKept/boundaryMessageId set):
            //      divider goes BEFORE that boundary message (boundary is
            //      first kept/active).
            //   3) Total failure: divider at top, no graying.
            let insertIdx: Int

            // ─── v2 markers (id-only model) ───────────────────────────
            // Single source of truth: lastCompactedMessageId. Divider
            // sits AFTER that UI row; everything before is grayed; the
            // active anchor + new messages live below.
            if marker.version >= 2 {
                // Match by INCLUSIVE source-sort-order range. Phase 2 may have
                // folded multiple raw assistant continuation rows into a
                // single UI message — its sourceSortOrder is the FIRST raw's
                // sortOrder, lastSourceSortOrder is the LAST. The marker's
                // anchor can sit anywhere inside that range and still belongs
                // to that UI message.
                let lcmRaw = marker.lastCompactedMessageId.flatMap { id in rawMessages.first(where: { $0.id == id }) }
                if let lcmId = marker.lastCompactedMessageId, let lcmRaw,
                   let lcmUIIdx = Self.uiIndexForAnchorRaw(lcmRaw, in: loadedUIMessages) {
                    insertIdx = lcmUIIdx + 1
                    boundaryResolutionPath = "v2(lcmId)"
                    logger.info("[Compact] Phase2.5 v2 OK: divider after UIIdx=\(lcmUIIdx) (lcmId=\(lcmId.prefix(8)) raw.sortOrder=\(lcmRaw.sortOrder), UI range=[\(loadedUIMessages[lcmUIIdx].sourceSortOrder ?? -1)…\(loadedUIMessages[lcmUIIdx].lastSourceSortOrder ?? -1)]) → insertIdx=\(insertIdx)/uiCount=\(loadedUIMessages.count)")
                } else if lcmRaw == nil {
                    // lcmId genuinely orphaned (id not in rawMessages at all).
                    // Heal by createdAt. We deliberately do NOT heal when
                    // lcmRaw is present but UI failed to map it — that's a
                    // UI-fold edge case, not a corrupt marker, and rewriting
                    // would silently shrink the grayed range.
                    let historyDbIds = Set(loadedHistory.compactMap { $0.dbMessageId })
                    let healAnchor = Self.anchorByCreatedAt(in: rawMessages, markerCreatedAt: marker.createdAt, historyDbIds: historyDbIds)
                    let healUIIdx = healAnchor.flatMap { Self.uiIndexForAnchorRaw($0, in: loadedUIMessages) }
                    logger.info("[Compact] Phase2.5 v2 self-heal attempt: rawCount=\(rawMessages.count) historyDbIdsCount=\(historyDbIds.count) markerCreatedAt=\(marker.createdAt) → healAnchor=\(healAnchor?.id.prefix(8) ?? "nil") (sortOrder=\(healAnchor?.sortOrder.description ?? "nil"), createdAt=\(healAnchor?.createdAt.description ?? "nil")) → healUIIdx=\(healUIIdx?.description ?? "nil")")
                    if let healAnchor, let healUIIdx {
                        insertIdx = healUIIdx + 1
                        boundaryResolutionPath = "v2(orphan→healByCreatedAt)"
                        logger.warning("[Compact] Phase2.5 v2 self-heal: orphaned lcmId=\(marker.lastCompactedMessageId?.prefix(8) ?? "nil") → newAnchor=\(healAnchor.id.prefix(8)) (sortOrder=\(healAnchor.sortOrder)) → UIIdx=\(healUIIdx) insertIdx=\(insertIdx)")
                        let healed = Self.rewriteMarkerForHeal(marker, newAnchor: healAnchor, lastRaw: rawMessages.last)
                        await ChatStore.shared.updateCompactMarker(healed)
                        self.cachedLatestMarker = healed
                        logger.info("[Compact] Phase2.5 v2 self-heal: marker rewritten id=\(marker.id.prefix(8)) lcmId=\(marker.lastCompactedMessageId?.prefix(8) ?? "nil")→\(healAnchor.id.prefix(8)) version=\(marker.version)→2")
                    } else {
                        // createdAt fallback failed (no qualifying raw predates
                        // the marker). Place divider at top, no graying.
                        logger.warning("[Compact] Phase2.5 v2 unresolved (heal failed): marker.id=\(marker.id.prefix(8)) lcmId=\(marker.lastCompactedMessageId?.prefix(8) ?? "nil") healAnchor=\(healAnchor?.id.prefix(8) ?? "nil") healUIIdx=\(healUIIdx?.description ?? "nil") — placing divider at top, no graying (use revert to clear)")
                        insertIdx = 0
                        boundaryResolutionPath = "v2(unresolved→noGray)"
                    }
                } else {
                    // lcmRaw present but UI failed to map it (UI-fold edge
                    // case, not a corrupt marker). Don't rewrite — that would
                    // silently shrink grayed range. Place divider at top.
                    logger.warning("[Compact] Phase2.5 v2 unresolved (UI miss with lcmRaw present): marker.id=\(marker.id.prefix(8)) lcmId=\(marker.lastCompactedMessageId?.prefix(8) ?? "nil") raw.sortOrder=\(lcmRaw?.sortOrder ?? -1) uiCount=\(loadedUIMessages.count) — placing divider at top, no graying")
                    insertIdx = 0
                    boundaryResolutionPath = "v2(uiMiss→noGray)"
                }
            } else if boundaryMsgId == nil && marker.firstKeptMessageId == nil && marker.boundaryMessageId == nil {
                // compactAll marker — use lastCompactedMessageId for cutoff.
                if let lcmId = marker.lastCompactedMessageId,
                   let lcmRaw = rawMessages.first(where: { $0.id == lcmId }),
                   let lcmUIIdx = loadedUIMessages.firstIndex(where: { $0.sourceSortOrder == lcmRaw.sortOrder }) {
                    insertIdx = lcmUIIdx + 1
                    boundaryResolutionPath = "compactAll(lastCompactedMessageId)"
                    logger.info("[Compact] Phase2.5 compactAll OK: divider after UIIdx=\(lcmUIIdx) (lcmId=\(lcmId.prefix(8)) raw.sortOrder=\(lcmRaw.sortOrder)) → insertIdx=\(insertIdx)/uiCount=\(loadedUIMessages.count)")
                } else {
                    // Diagnostic: explain WHICH stage of resolution failed.
                    // Used to silently slide divider to messages.count, manifesting
                    // as "divider drifted to bottom + every UI message grayed."
                    // Real-world cause (M-team session, marker created 2026-05-06):
                    // marker.lcmId pointed at a row id that no longer exists in DB
                    // — the underlying messages were re-indexed by a v1→v2 sync
                    // migration, leaving the marker's lcmId orphaned.
                    let lcmIdStr = marker.lastCompactedMessageId?.prefix(8) ?? "nil"
                    let rawHit = marker.lastCompactedMessageId.flatMap { id in rawMessages.first(where: { $0.id == id }) }
                    let stage: String
                    if marker.lastCompactedMessageId == nil {
                        stage = "marker.lcmId is nil"
                    } else if rawHit == nil {
                        stage = "lcmId not in rawMessages(count=\(rawMessages.count))"
                    } else {
                        stage = "lcmId raw.sortOrder=\(rawHit!.sortOrder) not matched by any UI msg.sourceSortOrder (loadedUI.count=\(loadedUIMessages.count))"
                    }
                    let uiTail = loadedUIMessages.suffix(5).enumerated().map { (off, m) -> String in
                        let abs = loadedUIMessages.count - 5 + off
                        return "[\(abs)] role=\(m.role) sortOrder=\(m.sourceSortOrder.map(String.init) ?? "nil")"
                    }.joined(separator: " | ")
                    logger.warning("[Compact] Phase2.5 compactAll DIAG: marker.id=\(marker.id.prefix(8)) lcmId=\(lcmIdStr) reason=\(stage) uiTail5=\(uiTail)")

                    // Self-heal: recompute anchor by marker.createdAt — the
                    // last raw message that predates the marker is the natural
                    // replacement for the orphaned lcmId. On success, rewrite
                    // the marker and upgrade to v2 so subsequent loads
                    // resolve through the corrected id without recomputing. Avoids the marker-position drift
                    // bug where indexOfNthFromLastUserText slides forward as
                    // new messages arrive.
                    //
                    // Anchor candidate is filtered to raw rows whose id is
                    // present as a dbMessageId in agentHistory — otherwise the
                    // rewrite would be cosmetic.
                    let historyDbIds = Set(loadedHistory.compactMap { $0.dbMessageId })
                    let healAnchor = Self.anchorByCreatedAt(in: rawMessages, markerCreatedAt: marker.createdAt, historyDbIds: historyDbIds)
                    let healUIIdx = healAnchor.flatMap { Self.uiIndexForAnchorRaw($0, in: loadedUIMessages) }
                    logger.info("[Compact] Phase2.5 compactAll self-heal attempt: rawCount=\(rawMessages.count) historyDbIdsCount=\(historyDbIds.count) markerCreatedAt=\(marker.createdAt) → healAnchor=\(healAnchor?.id.prefix(8) ?? "nil") (sortOrder=\(healAnchor?.sortOrder.description ?? "nil"), createdAt=\(healAnchor?.createdAt.description ?? "nil")) → healUIIdx=\(healUIIdx?.description ?? "nil")")
                    if let healAnchor, let healUIIdx {
                        insertIdx = healUIIdx + 1
                        boundaryResolutionPath = "compactAll(orphanedLcm→healByCreatedAt)"
                        logger.warning("[Compact] Phase2.5 compactAll self-heal: orphaned lcmId → newAnchor=\(healAnchor.id.prefix(8)) (sortOrder=\(healAnchor.sortOrder)) → UIIdx=\(healUIIdx) insertIdx=\(insertIdx)")
                        let healed = Self.rewriteMarkerForHeal(marker, newAnchor: healAnchor, lastRaw: rawMessages.last)
                        await ChatStore.shared.updateCompactMarker(healed)
                        self.cachedLatestMarker = healed
                        logger.info("[Compact] Phase2.5 compactAll self-heal: marker rewritten id=\(marker.id.prefix(8)) lcmId=\(marker.lastCompactedMessageId?.prefix(8) ?? "nil")→\(healAnchor.id.prefix(8)) version=\(marker.version)→2")
                    } else {
                        // createdAt fallback also failed — walk back N user
                        // turns as last resort. This is the legacy behavior
                        // that drifts on every send but at least keeps SOME
                        // active tail rather than graying everything.
                        let anchor = Self.uiAnchorIndexForKeptTail(
                            in: loadedUIMessages,
                            keepUserTurns: Self.compactKeepRecentUserTurns
                        )
                        insertIdx = anchor
                        boundaryResolutionPath = "compactAll(orphanedLcm→tailAnchor)"
                        logger.warning("[Compact] Phase2.5 compactAll fallback: divider before UIIdx=\(anchor) (kept=\(loadedUIMessages.count - anchor) tail messages active, \(anchor) grayed)")
                    }
                }
            } else if let mid = boundaryMsgId,
               let bmRaw = rawMessages.first(where: { $0.id == mid }),
               let bmUIIdx = loadedUIMessages.firstIndex(where: { $0.sourceSortOrder == bmRaw.sortOrder }) {
                insertIdx = bmUIIdx  // divider BEFORE boundary (boundary message is first active)
            } else {
                // Total resolution failure: don't gray anything, but still show divider at top for the summary.
                logger.warning("[Compact] UI boundary unresolved; placing divider at top. This marker will not render a grayed zone.")
                insertIdx = 0
            }

            let compactedUICount = insertIdx
            logger.info("[Compact] UI: insertIdx=\(insertIdx) compactedUI=\(compactedUICount) totalUI=\(loadedUIMessages.count)")

            let divider = ChatMessage(role: .compactDivider, content: "\(compactedUICount) messages compacted")
            divider.compactSummary = marker.summary
            loadedUIMessages.insert(divider, at: insertIdx)
            for i in 0..<insertIdx {
                if loadedUIMessages[i].role != .systemInfo {
                    loadedUIMessages[i].isCompactedHistory = true
                }
            }

            let keptUICount = loadedUIMessages.count - insertIdx - 1
            logger.info("[Compact] History (Phase B): full-retain, loadedHistory=\(loadedHistory.count) (no trim, no summary injection)")
            logger.info("[Compact] ━━━ Phase 2.5 DONE: \(compactedUICount) compacted + divider + \(keptUICount) active ━━━")
        }

        // Defer assigning messages until after Phase 3 (tool snapshots) so the
        // UI never sees messages without their corresponding snapshot data.
        agentHistory = loadedHistory

        let phase25Elapsed = (CFAbsoluteTimeGetCurrent() - phase2aStart) * 1000 - phase2aElapsed

        // Phase 2b: Pre-cache NSAttributedString for all completed text blocks.
        // This ensures the first sizeThatFits call returns the correct height,
        // eliminating the estimated→actual contentSize oscillation that causes
        // scroll jitter when cells first enter the viewport.
        for msg in loadedUIMessages where msg.role == .assistant {
            for block in msg.blocks where block.kind == .text && !block.content.isEmpty {
                cacheAttributedString(for: block)
            }
        }

        let phase2bElapsed = (CFAbsoluteTimeGetCurrent() - buildStart) * 1000 - phase2aElapsed - phase25Elapsed
        let buildElapsed = (CFAbsoluteTimeGetCurrent() - buildStart) * 1000
        logger.info("[SessionLoad] \(sessionId) — Phase 2 build messages: \(String(format: "%.1f", buildElapsed))ms (\(loadedUIMessages.count) UI messages, \(loadedHistory.count) history entries)")
        logger.info("[SessionLoad] \(sessionId) — Phase 2 breakdown: [2a iterate: \(String(format: "%.1f", phase2aElapsed)) | 2.5 compact: \(String(format: "%.1f", phase25Elapsed)) | 2b attrStr: \(String(format: "%.1f", phase2bElapsed))]ms")

        // Phase 3: Extract tool snapshots
        let snapshotStart = CFAbsoluteTimeGetCurrent()
        var loadedSnapshots: [ToolSnapshotItem] = []
        for raw in rawMessages {
            for part in raw.parts {
                if case .toolResult(let tr) = part, let snap = tr.snapshot {
                    let toolName = Self.findToolName(for: tr.toolUseId, in: rawMessages)
                    // For file_write: ensure snapshot contains file content, not just tool result
                    let finalSnap: ToolSnapshot
                    if toolName == "file_write",
                       let text = snap.text, text.hasPrefix("Wrote to ") || text.hasPrefix("Appended to ") {
                        // Old-format snapshot — recover file content from ToolUse input or disk
                        let fileContent = Self.recoverFileWriteContent(for: tr.toolUseId, in: rawMessages)
                        if let fileContent, !fileContent.isEmpty {
                            let lines = fileContent.components(separatedBy: "\n")
                            let preview = lines.prefix(200).joined(separator: "\n")
                            finalSnap = ToolSnapshot(type: .text, text: preview, mediaRef: nil, duration: snap.duration)
                        } else {
                            finalSnap = snap
                        }
                    } else {
                        finalSnap = snap
                    }
                    loadedSnapshots.append(ToolSnapshotItem(
                        id: tr.toolUseId, toolName: toolName, snapshot: finalSnap, mediaResolver: resolver
                    ))
                }
            }
        }
        // Assign snapshots and messages together so the UI renders with
        // complete data — prevents tables/images from rendering without snapshots.
        toolSnapshots = loadedSnapshots
        messages = loadedUIMessages

        // [T-ios-scroll-suspend-leak] UI/DB consistency snapshot. `rawMessages` is
        // the source of truth (one row per persisted turn/iteration); `messages`
        // is the merged UI view (tool-result rows fold into their assistant turn,
        // so UI count is normally ≤ raw count). Log both plus the last UI message's
        // preview so a "UI shows old content but DB is fresh" report can be pinned
        // to whether loadSession itself under-loaded, vs the snapshot never flushing.
        // [T-log-noise-privacy 2026-07-18] Length instead of a 40-char content
        // preview — the consistency check only needs "is the last message the
        // fresh one", which the length + counts answer without putting user
        // text into the log files.
        let lastTextLen = loadedUIMessages.last.map { m in
            m.blocks.compactMap { b -> String? in
                if case .text = b.kind { return b.content }; return nil
            }.joined(separator: " ").count
        } ?? -1
        logger.info("[SessionLoad] DB raw=\(rawMessages.count) → VM messages=\(loadedUIMessages.count) suspended=\(self.streamingUIUpdatesSuspended) lastTextLen=\(lastTextLen)")

        if let lastAssistant = loadedUIMessages.last(where: { $0.role == .assistant }) {
            let lastTextBlock = lastAssistant.blocks.last(where: { $0.kind == .text })
            let lastRawSO = rawMessages.last(where: { $0.role == .assistant })?.sortOrder ?? -1
            let lastRawTextLen = rawMessages.last(where: { $0.role == .assistant })?.parts.compactMap {
                if case .text(let s) = $0 { return s }; return nil
            }.joined().count ?? 0
            // [T-log-noise-privacy 2026-07-18] Tail excerpt dropped — the
            // UI-vs-raw length pair already answers "did the final block
            // survive the merge" without logging message content.
            logger.info("[BlocksLost] POST-ASSIGN lastAssistant totalBlocks=\(lastAssistant.blocks.count) lastTextLen=\(lastTextBlock?.content.count ?? -1) lastRawSO=\(lastRawSO) lastRawTextLen=\(lastRawTextLen) sid=\(sessionId.prefix(8))")
        }

        let snapshotElapsed = (CFAbsoluteTimeGetCurrent() - snapshotStart) * 1000
        logger.info("[SessionLoad] \(sessionId) — Phase 3 tool snapshots: \(String(format: "%.1f", snapshotElapsed))ms (\(loadedSnapshots.count) snapshots)")

        // Phase 4: Migrate offloads + mount minis
        let mountStart = CFAbsoluteTimeGetCurrent()
        migrateOffloadsIfNeeded(for: sessionId)
        let migrateElapsed = (CFAbsoluteTimeGetCurrent() - mountStart) * 1000
        logger.info("🔍MOUNT loadSession Phase4 calling mountMinis for \(sessionId) (msgs=\(rawMessages.count))")
        mountMinis(for: sessionId)
        let mountElapsed = (CFAbsoluteTimeGetCurrent() - mountStart) * 1000
        logger.info("🔍MOUNT loadSession Phase4 done in \(String(format: "%.1f", mountElapsed))ms")

        // Detect interrupted agent loop:
        // Case A: last history entry is user with all toolResult parts → tools completed, next model call never happened
        // Case B: last history entry is assistant with toolUse parts → model called tools, but they never executed
        // Case C: last history entry is user with synthetic "Continue" message → text streaming was cancelled
        recheckCanResumeFromHistory()

        let totalElapsed = (CFAbsoluteTimeGetCurrent() - loadStart) * 1000
        let totalSinceAppear = (CFAbsoluteTimeGetCurrent() - Self.onAppearTimestamp) * 1000
        logger.info("[SessionLoad] \(sessionId) — TOTAL: \(String(format: "%.1f", totalElapsed))ms T+\(String(format: "%.0f", totalSinceAppear))ms [DB: \(String(format: "%.1f", dbElapsed)) | Build: \(String(format: "%.1f", buildElapsed)) | Snapshots: \(String(format: "%.1f", snapshotElapsed)) | Mount: \(String(format: "%.1f", mountElapsed))]")
    }

    /// [T-ios-paused-badge-desync] Lightweight interrupted-loop tail check.
    /// Called from both `loadSession()` (full reload) and the SKIP-LOAD branch
    /// (cached VM re-enter) so the detail page's canResume/banner always
    /// matches the list's .paused badge.
    private func recheckCanResumeFromHistory() {
        guard let sessionId, !isProcessing, let lastEntry = agentHistory.last else { return }
        let isInterrupted: Bool
        if lastEntry.role == .user {
            let allToolResults = !lastEntry.parts.isEmpty && lastEntry.parts.allSatisfy {
                if case .toolResult = $0 { return true }; return false
            }
            let isContinueMessage = lastEntry.parts.count == 1 && {
                if case .text(let t) = lastEntry.parts.first,
                   t.contains("The user stopped the previous response") {
                    return true
                }
                return false
            }()
            // [T-ios-orphan-user-tail GH#262/#263] Third interrupted shape: a
            // plain-text user turn with NO reply after it at all.
            //
            // How it is produced: `send()` persists the user turn BEFORE the
            // request goes out (AIChatViewModel ~2645). If the process dies
            // between that write and the reply landing — iOS reclaiming a
            // backgrounded app is the reported case, `BG task grants: 0` — the
            // assistant side never reaches the store. And it cannot be
            // reconstructed later, because ChatStore.appendMessages drops any
            // assistant row with no echoable content (the ~2633 filter that
            // exists to avoid `400 content or tool_calls must be set`). The
            // same filter also swallows persistErrorInfo's empty-parts carrier
            // row, so an early network failure lands here too.
            //
            // The result is a tail that looks finished but never got a reply,
            // and — before this case existed — reported canResume=false: no
            // PAUSED badge, no Resume, and `retry()` bailing at its own
            // "last must be assistant" guard. The session had NO recovery
            // affordance at all and the user could only start a new chat.
            //
            // Deliberately the LAST clause: the two shapes above describe a
            // turn that was mid-flight, this one describes a turn that never
            // started. Ordering keeps their (more specific) logging and
            // semantics intact.
            //
            // False-positive safety — this must never fire on a turn that is
            // simply still waiting. Four independent gates already hold:
            //   1. `!isProcessing` (this function's guard) — send() sets it
            //      true at ~2424, BEFORE persisting the user row at ~2645, and
            //      only clears it in the task epilogue, so the entire in-flight
            //      window is excluded in-process.
            //   2. `SessionActivityTracker.isActive` (checked below) — covers a
            //      second VM observing a session another VM is driving.
            //   3. This function only runs from loadSession() / the SKIP-LOAD
            //      re-enter — never mid-stream.
            //   4. The list cell re-checks `!vm.isProcessing && !trackerActive`
            //      before drawing the banner (CollectionViewMessageListV3 ~1462).
            // A cold start after a kill satisfies all four precisely because
            // the process that was processing no longer exists.
            let isUnansweredUserTurn = !allToolResults && !isContinueMessage
            // nanoMuse: C9 — a line written on another device (it came down through account sync)
            // is never this phone's unfinished turn: no banner, no Resume, nothing re-sent.
            // Presence says "{device} is working…" under it instead (NanoMusePresence).
            let nmRemote = lastEntry.dbMessageId.map { NanoMuseSync.shared.fromDevice(mid: $0) != nil } ?? false // nanoMuse:
            isInterrupted = !nmRemote && (allToolResults || isContinueMessage || isUnansweredUserTurn) // nanoMuse: was `allToolResults || isContinueMessage || isUnansweredUserTurn`
        } else if lastEntry.role == .assistant {
            let hasToolUse = lastEntry.parts.contains {
                if case .toolUse = $0 { return true }; return false
            }
            isInterrupted = hasToolUse
        } else {
            isInterrupted = false
        }
        if isInterrupted {
            // [T-ios-session-status-mismatch] Cross-check the tracker before
            // declaring "interrupted" — a live loop's DB tail looks identical
            // to a stopped one.
            if SessionActivityTracker.shared.isActive(sessionId) {
                logger.info("[SessionLoad] \(sessionId.prefix(8)) — tail looks interrupted but tracker says active, skipping canResume=true")
            } else if !canResume {
                canResume = true
                if let lastAssistant = messages.last, lastAssistant.role == .assistant {
                    self.committedBlockCount = lastAssistant.blocks.count
                }
                logger.info("[SessionLoad] \(sessionId.prefix(8)) — detected interrupted agent loop, canResume=true, committedBlocks=\(self.committedBlockCount)")
            }
        } else if canResume {
            // Tail no longer looks interrupted (e.g. a normal turn completed
            // while the VM was cached) — clear canResume so the badge drops.
            canResume = false
            logger.info("[SessionLoad] \(sessionId.prefix(8)) — tail NOT interrupted, clearing stale canResume")
        }
    }

    /// Find the tool name for a given toolUseId by scanning all messages for a matching toolUse part.
    private static func findToolName(for toolUseId: String, in messages: [RawMessage]) -> String {
        for msg in messages {
            for part in msg.parts {
                if case .toolUse(let tu) = part, tu.toolUseId == toolUseId {
                    return tu.name
                }
            }
        }
        return "tool"
    }

    /// Recover original file content for a file_write tool from persisted ToolUse input.
    private static func recoverFileWriteContent(for toolUseId: String, in messages: [RawMessage]) -> String? {
        for msg in messages {
            for part in msg.parts {
                if case .toolUse(let tu) = part, tu.toolUseId == toolUseId, tu.name == "file_write" {
                    guard let data = tu.input.data(using: .utf8),
                          let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                          let content = dict["content"] as? String else { return nil }
                    return content
                }
            }
        }
        return nil
    }

    /// Apply tool results from a tool-result RawMessage onto an assistant ChatMessage's tool blocks.
    private static func applyToolResults(from raw: RawMessage, to assistant: ChatMessage, mediaResolver: (MediaRef) -> URL) {
        let toolResults: [ToolResult] = raw.parts.compactMap {
            if case .toolResult(let tr) = $0 { return tr }
            return nil
        }

        // Find unapplied tool blocks (those still showing placeholder content)
        var resultIdx = 0
        for block in assistant.blocks {
            guard resultIdx < toolResults.count else { break }

            let isToolBlock: Bool
            switch block.kind {
            case .shellTool, .fileReadTool, .fileWriteTool, .fileEditTool, .browserTool, .readImageTool, .memoryTool:
                isToolBlock = true
            default:
                isToolBlock = false
            }
            guard isToolBlock else { continue }

            // A tool block "needs update" when its status is still a non-terminal
            // seed (running / streaming) set by toChatMessage for a tool_use whose
            // tool_result hasn't been applied yet. Terminal statuses (.success,
            // .failed, .cancelled) mean the block was already finalized by an
            // earlier apply pass and must not be overwritten.
            let needsUpdate: Bool = {
                guard let status = block.toolStatus else { return false }
                switch status {
                case .running, .streaming: return true
                case .success, .failed, .cancelled: return false
                }
            }()
            guard needsUpdate else { continue }

            let tr = toolResults[resultIdx]
            resultIdx += 1

            switch block.kind {
            case .shellTool(let cmd):
                block.content = tr.output
            case .browserTool, .readImageTool:
                block.content = tr.output
                if let ref = tr.mediaRef {
                    block.imageFilePath = mediaResolver(ref).path
                }
            default:
                block.content = tr.output
            }
            // Prefer the explicit persisted status (distinguishes cancelled from failed);
            // fall back to the success bool for rows written before the status field existed.
            switch tr.status {
            case "cancelled":
                block.toolStatus = .cancelled
            case "failed":
                block.toolStatus = .failed(message: tr.output.components(separatedBy: "\n").first ?? "Failed")
            case "success":
                block.toolStatus = .success
            default:
                block.toolStatus = tr.success
                    ? .success
                    : .failed(message: tr.output.components(separatedBy: "\n").first ?? "Failed")
            }

            // [T-tool-duration-restore] Restore the capsule's execution time from
            // the persisted snapshot. ToolSnapshot.duration is
            // persisted (ChatStore), but reload never copied it back — so the
            // capsule's "耗时" vanished after a session reload. Seed it here, on
            // the same finalize pass that sets status, so it survives reload.
            if let dur = tr.snapshot?.duration {
                block.toolDuration = dur
            }
        }
    }

    /// Lazily create a session on first message send (draft mode).
    func ensureSession() async {
        guard sessionId == nil else { return }
        await ensureSessionReturningId()
    }

    /// Creates a session if needed and returns its ID.
    @discardableResult
    func ensureSessionReturningId() async -> String {
        if let sid = sessionId {
            logger.info("🔑DRAFT [vm=\(self.vmInstanceId)] ensureSession already has sessionId=\(sid)")
            return sid
        }
        let model = selectedModel
        let session = await ChatStore.shared.createSession(modelId: model.id, source: sessionSource)
        sessionId = session.id
        Self.activeSessionId = session.id
        // [T-memory-enabled-new-session-bug] Sync the @Published memoryEnabled
        // to the value createSession just persisted from the global default.
        // A draft VM initializes memoryEnabled = true and never runs
        // loadSession() (it's a fresh session, not a load), so without this
        // the in-memory flag stays true even when the DB row (and the global
        // toggle) say false.
        // Read it back through getMemoryEnabled so this single source of truth
        // (DB row, which createSession wrote from the global default) drives
        // the flag.
        memoryEnabled = await ChatStore.shared.getMemoryEnabled(sessionId: session.id)
        AppLogger(category: "MemDiag").info("[MemDiag] ensureSession sid=\(session.id.prefix(8)) → vm.memoryEnabled=\(self.memoryEnabled)")
        // Tracker migration: if this vm was marked active under its draftId,
        // swap that entry to the real session id. draftId is kept on the vm
        // itself (sidebar UX still references it until the proxy row is
        // replaced), but the tracker should no longer key off the draftId —
        // otherwise a second send() would re-insert the draftId alongside the
        // real id and setInactive may miss one on the way back.
        //
        // We also register a draftId→realId alias so sidebar rows that still
        // identify themselves by draftId (the `displaySessions` proxy in
        // ContentView.swift keeps the draft tag to preserve List(selection:)
        // across the migration) can still query `isActive(draftId)` and get
        // the current running state of the real session underneath. Alias is
        // cleared in the $isProcessing sink's inactive branch.
        if isProcessing {
            let src = "vm=\(vmInstanceId) ensureSession draft=\(draftId ?? "nil")→real"
            SessionActivityTracker.shared.setActive(session.id, source: src)
            if let did = draftId {
                SessionActivityTracker.shared.setDraftAlias(draft: did, real: session.id)
                SessionActivityTracker.shared.setInactive(did, source: src + " (migrate off draftId)")
            }
        }
        // Cache this draft VM now that it has a session ID
        ViewModelCache.shared.cacheDraft(self, sessionId: session.id)
        logger.info("🔑DRAFT [vm=\(self.vmInstanceId)] ensureSession CREATED sessionId=\(session.id) draftId=\(self.draftId ?? "nil")")
        mountMinis(for: session.id)

        // Notify sidebar to replace placeholder with the real session.
        // Include draftId so the receiver can verify this came from the active draft.
        var userInfo: [String: String] = [:]
        if let draftId { userInfo["draftId"] = draftId }
        NotificationCenter.default.post(name: .sessionDidCreate, object: session.id, userInfo: userInfo)

        return session.id
    }

    /// Persist an AgentMessage to the database as a RawMessage.
    /// Build a RawMessage from an AgentMessage without persisting it.
    /// [T-token-attribution-snapshot] `modelEntryId` identifies the entry that
    /// ACTUALLY served this turn, and must be supplied by the caller from the
    /// send loop's `activeEntryId` — the value failover reassigns when it moves
    /// to a backup model.
    ///
    /// Do NOT resolve it here from the session or from `selectedModel`: by the
    /// time a turn is persisted the session may already point somewhere else,
    /// which is the exact defect the snapshot exists to remove. nil simply
    /// leaves the row unattributed (rendered as "estimated") rather than
    /// recording a guess.
    func buildRawMessage(_ msg: AgentMessage, tokenUsage: TokenUsage? = nil, snapshots: [String: (toolName: String, snapshot: ToolSnapshot)] = [:], thoughtSignatures: [String: String] = [:], reasoningContent: String? = nil, streamInterruptCount: Int = 0, toolStatuses: [String: String] = [:], modelEntryId: String? = nil) async -> RawMessage? {
        await ensureSession()
        guard let sessionId else { return nil }

        var parts: [ContentPart] = []
        for part in msg.parts {
            switch part {
            case .text(let s):
                parts.append(.text(s))
            case .toolUse(let id, let name, let input):
                let inputJSON: String
                if let data = try? JSONSerialization.data(withJSONObject: input),
                   let str = String(data: data, encoding: .utf8) {
                    inputJSON = str
                } else {
                    inputJSON = "{}"
                }
                parts.append(.toolUse(ToolUse(
                    toolUseId: id, name: name, input: inputJSON,
                    description: input["tool_title"] as? String,
                    thoughtSignature: thoughtSignatures[id]
                )))
            case .toolResult(let id, let name, let content, let isError, let imgData, _, let pageURL, _):
                _ = name // name stored only in toolUse
                let snap = snapshots[id]?.snapshot
                // Only persist mediaRef for tool results that carried image data to the model
                // (i.e. screenshot action). Snapshot images are for display only and should
                // NOT be resent to the model on session reload.
                let mediaRef: MediaRef? = imgData != nil ? snap?.mediaRef : nil
                let truncatedURL = pageURL.map { ToolResult.truncateURL($0) }
                let statusStr = toolStatuses[id] ?? (isError ? "failed" : "success")
                parts.append(.toolResult(ToolResult(
                    toolUseId: id, output: content, success: !isError, mediaRef: mediaRef, snapshot: snap, pageURL: truncatedURL, status: statusStr
                )))
            case .imageData(let data, let mimeType, let linuxPath):
                let ref = await ChatStore.shared.saveMedia(
                    data: data, mimeType: mimeType, sessionId: sessionId,
                    linuxPath: linuxPath
                )
                parts.append(.mediaRef(ref))
            }
        }

        let storedUsage: StoredTokenUsage? = tokenUsage.map {
            StoredTokenUsage(
                inputTokens: $0.inputTokens, outputTokens: $0.outputTokens,
                cacheCreationTokens: $0.cacheCreationTokens, cacheReadTokens: $0.cacheReadTokens,
                latestContextTokens: $0.latestContextTokens
            )
        }

        var raw = RawMessage(
            id: UUID().uuidString, sessionId: sessionId,
            role: msg.role == .user ? .user : .assistant,
            parts: parts, createdAt: Date(), tokenUsage: storedUsage,
            reasoningContent: reasoningContent ?? msg.reasoningContent,
            streamInterruptCount: streamInterruptCount
        )
        // [T-token-attribution-snapshot] Resolved from the entry the caller
        // says served this turn — the provider TYPE is stored as its rawValue
        // so grouping never depends on a localized display string.
        if let eid = modelEntryId, let entry = ProviderConfigStore.shared.entry(for: eid) {
            raw.modelId = entry.model.id
            raw.modelDisplayName = entry.model.displayName
            raw.providerType = ProviderConfigStore.shared
                .instance(for: entry.providerInstanceId)?.providerType.rawValue
            raw.providerInstanceId = entry.providerInstanceId
        }
        return raw
    }

    /// Persist an agent message to DB. Returns the assigned DB row id on success,
    /// or nil if buildRawMessage fails (e.g. no sessionId yet).
    ///
    /// Callers should write the returned id back to `agentHistory[i].dbMessageId`
    /// so compact logic can later resolve boundaries by id.
    @discardableResult
    func persistAgentMessage(_ msg: AgentMessage, tokenUsage: TokenUsage? = nil, snapshots: [String: (toolName: String, snapshot: ToolSnapshot)] = [:], thoughtSignatures: [String: String] = [:], reasoningContent: String? = nil, streamInterruptCount: Int = 0, modelEntryId: String? = nil) async -> String? {
        let sid = self.sessionId ?? "nil"
        logger.info("[Persist] enter sid=\(sid.prefix(8)) role=\(msg.role.rawValue) parts=\(msg.parts.count)")
        guard let raw = await buildRawMessage(msg, tokenUsage: tokenUsage, snapshots: snapshots, thoughtSignatures: thoughtSignatures, reasoningContent: reasoningContent, streamInterruptCount: streamInterruptCount, modelEntryId: modelEntryId) else {
            logger.warning("[Persist] buildRawMessage returned nil sid=\(sid.prefix(8)) role=\(msg.role.rawValue) — NOT WRITTEN")
            return nil
        }
        logger.info("[Persist] built raw.sid=\(raw.sessionId.prefix(8)) raw.id=\(raw.id.prefix(8)) role=\(raw.role.rawValue)")
        await ChatStore.shared.appendMessage(raw)
        // Post-write DB sanity check: query count + max(sort_order) for this session
        let stats = await ChatStore.shared.sessionWriteStats(sessionId: raw.sessionId)
        logger.info("[Persist] post-write sid=\(raw.sessionId.prefix(8)) dbCount=\(stats.count) dbMaxSortOrder=\(stats.maxSortOrder)")
        // Bump baseline so iCloud sync doesn't mistake our own persisted messages for remote ones.
        lastKnownDbSortOrder += 1
        lastKnownDbCount += 1
        return raw.id
    }

}
