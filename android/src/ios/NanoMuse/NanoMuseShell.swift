//
//  NanoMuseShell.swift
//  nanoMuse
//
//  The Muse shell on iPhone and iPad: one main chat pinned to the Chat tab,
//  a bottom bar for Chat / Feed / Ideas / Goals / Library, and a side
//  drawer with the other chats. The first
//  run (NanoMuseFirstRun) shows in front of it all until the account and a
//  model are in. Android: ui/home/*.
//

import SwiftUI
import Combine

// MARK: - Preferences

enum NanoMuseShellPrefs {
    private static let headerKey = "nanomuse.header.enabled"

    /// The face · name · status header in the chat's navigation bar.
    static var museHeader: Bool {
        get { UserDefaults.standard.object(forKey: headerKey) as? Bool ?? true }
        set { UserDefaults.standard.set(newValue, forKey: headerKey) }
    }
}

// MARK: - Tabs

enum NanoMuseTab: String, CaseIterable, Identifiable {
    case chat, feed, ideas, goals, library
    var id: String { rawValue }

    var title: String {
        switch self {
        case .chat: return AppLocalized("tab.chat") // its own key: 聊天 as on Android, not upstream's 闲聊
        case .feed: return AppLocalized("Feed")
        case .ideas: return AppLocalized("Ideas")
        case .goals: return AppLocalized("Tasks")
        case .library: return AppLocalized("Library")
        }
    }

    var symbol: String {
        switch self {
        case .chat: return "bubble.left"
        case .feed: return "newspaper"
        case .ideas: return "lightbulb"
        case .goals: return "checkmark.square"
        case .library: return "square.grid.2x2"
        }
    }

}

// MARK: - Root

/// What MinisApp shows: the Muse shell on phones, the upstream split
/// layout elsewhere. Also hosts the avatar studio sheet when the shell is
/// not around to do it.
struct NanoMuseRoot: View {
    @ObservedObject private var store = ProviderConfigStore.shared
    @Environment(\.scenePhase) private var scenePhase
    @State private var hasSessions: Bool?
    @State private var setupDone = NanoMuseFirstRun.isDone
    @State private var showSetupSettings = false

    /// The setup in front of everything until this phone is connected to a server (see NanoMuseFirstRun.needed).
    /// `nil` while the answer still hangs on the session list, so a fresh install never shows the
    /// shell for a frame before the welcome page.
    private var needsSetup: Bool? {
        _ = store.instances // the sign-in is kept there
        if let hasSessions {
            return NanoMuseFirstRun.needed(signedIn: NanoMuseCloud.isSignedIn, hasSessions: hasSessions, done: setupDone)
        }
        // Without the sessions: an app that is not signed in needs the setup whatever the list
        // says; a finished setup never does; the one case between waits.
        if !NanoMuseCloud.isSignedIn { return true }
        return setupDone ? false : nil
    }

    /// Signed in and past the setup: the question whether the server may notify this iPhone.
    private func offerServerPush() {
        guard needsSetup == false else { return }
        Task { await PuckPush.shared.offer() }
    }

    var body: some View {
        Group {
            if needsSetup == nil {
                Color.clear
            } else if needsSetup == true {
                NanoMuseFirstRunView(
                    onStart: { setupDone = true },
                    onSettings: { showSetupSettings = true }
                )
                .sheet(isPresented: $showSetupSettings) {
                    NavigationStack {
                        NanoMuseSettingsHomeView()
                    }
                }
            } else {
                NanoMuseHomeView()
            }
        }
        // The card for a step another device's Muse asks about.
        .nanoMuseRemoteApprovalPresenter()
        .nanoMuseTableViewerPresenter()
        .onAppear {
            NanoMuseDeadlineNotifications.shared.start()
            NanoMuseProfileSync.shared.start()
            NanoMuseDocsSync.shared.start()
            NanoMuseProviderSync.shared.start()
            NanoMuseAccountData.shared.start() // C12: whose chat is whose; the reinstall sweep
            NanoMuseSync.shared.start() // C7: conversations between the account's devices
            PuckChatLocks.shared.start() // the server's search leaves out what is locked here
            NanoMuseClientEvents.start() // what happened around a turn, as codes, to the account's record (relay 0.31)
            NanoMuseAnnouncements.shared.start()
        }
        .nmOnChange(of: scenePhase) { phase in
            NanoMuseDeadlineNotifications.shared.refresh()
            // C2: the release check, when stale.
            guard phase == .active else { return }
            NanoMuseUpdateCheck.shared.checkIfStale()
            NanoMuseAnnouncements.shared.refreshIfStale()
            NanoMuseDocsSync.shared.pull()
            NanoMuseProviderSync.shared.pull()
            NanoMuseFeedSync.shared.sync()
            Task { await PuckPhoneEvents.wake() }
            offerServerPush()
        }
        .nmOnChange(of: needsSetup) { _ in offerServerPush() }
        .onReceive(NotificationCenter.default.publisher(for: .nanoMuseAccountSwitched)) { _ in offerServerPush() }
        .task {
            hasSessions = !NanoMuseSync.shared.visible(await ChatStore.shared.listSessions()).isEmpty // C12: another account's chats do not count
            NanoMuseFeedFlow.retireRoutine() // the server writes the feed
        }
        .onReceive(NotificationCenter.default.publisher(for: .sessionDidCreate)) { _ in
            hasSessions = true
        }
    }
}

/// Presents the agent's page when the header's face is tapped.
struct NanoMuseAgentPagePresenter: ViewModifier {
    var onOpenSession: (String) -> Void
    var onPrefillChat: (String) -> Void
    /// nil → the page's "Manage routines" opens the routines list in place.
    var onOpenRoutines: (() -> Void)?
    @State private var shown = false
    @State private var showRoutines = false

    func body(content: Content) -> some View {
        content
            .onReceive(NotificationCenter.default.publisher(for: .nanoMuseOpenAgentPage)) { _ in
                shown = true
            }
            .sheet(isPresented: $shown) {
                NanoMuseAgentPage(
                    onOpenSession: { id in shown = false; onOpenSession(id) },
                    onPrefillChat: { text in shown = false; onPrefillChat(text) },
                    onOpenRoutines: {
                        shown = false
                        if let onOpenRoutines { onOpenRoutines() } else { showRoutines = true }
                    }
                )
            }
            .sheet(isPresented: $showRoutines) {
                NavigationStack {
                    NanoMuseRoutinesView()
                        .toolbar { ToolbarItem(placement: .cancellationAction) { Button(AppLocalized("Done")) { showRoutines = false } } }
                }
            }
    }
}

extension View {
    func nanoMuseAgentPagePresenter(onOpenSession: @escaping (String) -> Void, onPrefillChat: @escaping (String) -> Void, onOpenRoutines: (() -> Void)?) -> some View {
        modifier(NanoMuseAgentPagePresenter(onOpenSession: onOpenSession, onPrefillChat: onPrefillChat, onOpenRoutines: onOpenRoutines))
    }
}

/// Presents the avatar studio when the header's face is tapped.
struct NanoMuseStudioPresenter: ViewModifier {
    @State private var shown = false

    func body(content: Content) -> some View {
        content
            .onReceive(NotificationCenter.default.publisher(for: .nanoMuseOpenAvatarStudio)) { _ in
                shown = true
            }
            .sheet(isPresented: $shown) {
                NanoMuseAvatarStudioView()
            }
    }
}

extension View {
    func nanoMuseStudioPresenter() -> some View {
        modifier(NanoMuseStudioPresenter())
    }
}

// MARK: - Main chat

/// The one conversation the Chat tab always shows. Remembered across
/// launches (UserDefaults); resolved as: the remembered session when it
/// still exists → the most recent session → a fresh draft.
@MainActor
final class NanoMuseMainChat: ObservableObject {
    static let key = "nanomuse.main_chat.session"
    static let draftPrefix = "__new__"

    @Published private(set) var chatId: String?
    @Published private(set) var isDraft = false
    /// The id the view model is cached under: the session, or nil while a draft has not been sent yet.
    @Published private(set) var liveId: String?

    private var cancellables: Set<AnyCancellable> = []

    init() {
        NotificationCenter.default.publisher(for: .sessionDidCreate)
            .receive(on: RunLoop.main)
            .sink { [weak self] note in self?.sessionCreated(note) }
            .store(in: &cancellables)
        // C10: another account signed in — its own main chat, or a fresh draft; never the
        // conversation the previous account left pinned here.
        NotificationCenter.default.publisher(for: .nanoMuseAccountSwitched)
            .receive(on: RunLoop.main)
            .sink { [weak self] _ in self?.accountSwitched() }
            .store(in: &cancellables)
    }

    private var finding: Task<Void, Never>?

    @discardableResult
    func resolve() -> Task<Void, Never> {
        let task = Task { @MainActor [self] in await find() }
        finding = task
        return task
    }

    /// The chat of the tab, found or begun when there is none yet.
    func ready() async -> String {
        if chatId == nil { await (finding ?? resolve()).value }
        return liveId ?? chatId ?? ""
    }

    private func find() async {
        let remembered = UserDefaults.standard.string(forKey: Self.key)
        // C10: a remembered chat of another account is not shown (NanoMuseSync.shows)
        if let remembered, NanoMuseSync.shared.shows(remembered), await ChatStore.shared.sessionExists(id: remembered) {
            set(remembered, draft: false)
            return
        }
        let sessions = NanoMuseSync.shared.visible(await ChatStore.shared.listSessions())
        if let latest = sessions.filter({ !$0.isRemote }).max(by: { $0.updatedAt < $1.updatedAt }) {
            UserDefaults.standard.set(latest.id, forKey: Self.key)
            set(latest.id, draft: false)
            return
        }
        set(Self.draftPrefix + UUID().uuidString, draft: true)
    }

    /// C10: the account changed under the tab. The chat it showed for the account that came
    /// back is pinned again when it is still there; otherwise the tab resolves as on a first
    /// launch — the account's own conversations, or a draft the account's synced main adopts.
    private func accountSwitched() {
        Task { @MainActor [self] in
            if let remembered = NanoMuseSync.shared.rememberedMainSession, NanoMuseSync.shared.shows(remembered), await ChatStore.shared.sessionExists(id: remembered) {
                pin(remembered)
                return
            }
            UserDefaults.standard.removeObject(forKey: Self.key)
            resolve()
        }
    }

    /// Pin another conversation to the Chat tab.
    func pin(_ id: String) {
        UserDefaults.standard.set(id, forKey: Self.key)
        set(id, draft: false)
    }

    /// C7: a synced main conversation takes the place of a draft that has not been sent yet.
    func adoptIfDraft(_ id: String) {
        guard isDraft else { return }
        if let chatId { PuckReplies.shared.rebind(from: chatId, to: id) }
        pin(id)
    }

    /// Start the main chat over with an empty draft.
    func startFresh() {
        UserDefaults.standard.removeObject(forKey: Self.key)
        set(Self.draftPrefix + UUID().uuidString, draft: true)
    }

    /// The chat in the tab, a draft as well, for what only the main chat shows.
    private static var shown: String?
    static func isMain(_ chat: String) -> Bool { chat == shown || chat == UserDefaults.standard.string(forKey: key) }

    private func set(_ id: String, draft: Bool) {
        Self.shown = id
        isDraft = draft
        chatId = id
        liveId = draft ? nil : id
    }

    private func sessionCreated(_ note: Notification) {
        guard isDraft, let realId = note.object as? String else { return }
        let draftId = (note.userInfo as? [String: String])?["draftId"]
        guard draftId == chatId else { return }
        // The draft became a real session: remember it, keep the view as is
        // (the view model is already cached under the real id).
        UserDefaults.standard.set(realId, forKey: Self.key)
        liveId = realId
    }
}

// MARK: - Keyboard

/// Hides the bottom bar while the keyboard is up, as Android's IME does.
@MainActor
final class NanoMuseKeyboardWatcher: ObservableObject {
    @Published private(set) var visible = false
    private var cancellables: Set<AnyCancellable> = []

    init() {
        let center = NotificationCenter.default
        // The end frame has the last word: opening, closing or turning an iPhone Duo, the system says
        // "will show" for a keyboard of no height that nothing hides afterwards.
        for name in [UIResponder.keyboardWillShowNotification, UIResponder.keyboardDidShowNotification] {
            center.publisher(for: name)
                .map { Self.stands(($0.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? CGRect) ?? .null) }
                .receive(on: RunLoop.main)
                .sink { [weak self] in self?.set($0) }
                .store(in: &cancellables)
        }
        for name in [UIResponder.keyboardWillHideNotification, UIResponder.keyboardDidHideNotification] {
            center.publisher(for: name)
                .receive(on: RunLoop.main)
                .sink { [weak self] _ in self?.set(false) }
                .store(in: &cancellables)
        }
    }

    private func set(_ now: Bool) { if visible != now { visible = now } }

    nonisolated static func stands(_ frame: CGRect) -> Bool { !frame.isNull && frame.height > 1 && frame.width > 1 }
}

// MARK: - Home

struct NanoMuseHomeView: View {
    @ObservedObject private var outreach = NanoMuseChatOutreach.shared
    @ObservedObject private var voiceOutput = VoiceOutputState.shared
    @ObservedObject private var serverPush = PuckPush.shared
    @ObservedObject private var deadlineAlerts = NanoMuseDeadlineNotifications.shared
    @ObservedObject private var deadlineLocks = SessionLockStore.shared
    @StateObject private var main = NanoMuseMainChat()
    @ObservedObject private var deviceChats = NanoMuseDeviceConversations.shared
    @ObservedObject private var hub = NanoMuseHub.shared
    @State private var chooseChatDestination = false
    @State private var deviceChatError: String?
    private let deviceChatPrefix = "__device__"
    @StateObject private var keyboard = NanoMuseKeyboardWatcher()
    @ObservedObject private var shareCoordinator = ShareCoordinator.shared
    @ObservedObject private var menuOrderStore = NanoMuseChatMenuOrderStore.shared
    /// The composer's voice panel stands in for the keyboard: the bottom bar leaves the same way.
    @ObservedObject private var voiceMode = VoiceModePreference.shared
    /// "Rename chat" from the main chat's ••• menu.
    @StateObject private var rename = NanoMuseRenamePrompt()
    @ObservedObject private var lock = SessionLockStore.shared
    @State private var exported: PuckChatFile?

    @State private var tab: NanoMuseTab = .chat
    @State private var libraryGeneration = 0
    @ObservedObject private var server = NanoMuseServerPlan.shared
    /// The view of the Tasks room; it opens on what is going on now.
    @State private var tasksPart = NanoMuseGoalsRoom.Part.now
    @State private var chatMissing = false
    @State private var drawerOpen = false
    /// Beside the content the menu stays as the person left it, also over a fold and a restart.
    @AppStorage("puck.menu.beside") private var menuBeside = false
    /// VoiceOver moves into the menu when the person opened it, not when it was still open.
    @State private var menuTakesFocus = false
    @StateObject private var curtain = PuckChatCurtain()
    @State private var chatPath: [String] = []
    /// The Muse header's measured height over the main chat (`nmTopOverlay`), without the status bar.
    @State private var chatHeaderHeight: CGFloat = 0
    @State private var showNanoMuseSettings = false
    @State private var showCoding = false
    @State private var showRoutines = false
    /// The routine an idea just became, while its editor is up (the Ideas room has no sheet of its own).
    @State private var editingRoutine: NanoMuseRoutine?
    @State private var showSystemFiles = false
    @State private var showSharedFolders = false
    @State private var showChatFiles = false
    @State private var showDevices = false
    @State private var showChatMenuOrderSheet = false
    @State private var modelChat: NanoMuseModelChat?
    @State private var agentName = NanoMuseHomeView.currentAgentName()
    /// Reduce Motion on: the bottom bar fades out for the keyboard instead of sliding down.
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// iPhone Duo: the side the tabs stand on; nil everywhere else.
    @Environment(\.nmBarEdge) private var barEdge

    /// The clock and the camera in the strip on an iPhone Duo, measured (PuckStripProbe).
    @State private var stripEnds = PuckStripEnds()
    @State private var stripSafe = EdgeInsets()
    @State private var stripHeight: CGFloat = 0
    @State private var stripWidth: CGFloat = NanoMuseRail<EmptyView>.minimumWidth
    @State private var windowWidth: CGFloat = 0
    @State private var showConnectors = false

    /// The menu stands beside the content where there is room, but not next to a strip on its side.
    private var menuDocked: Bool { windowWidth >= PuckMenu.dockFrom && barEdge != .leading }
    /// The menu lies over the content.
    private var menuCovers: Bool { drawerOpen && !menuDocked }

    private func closeMenu() {
        if !menuDocked { drawerOpen = false }
    }

    private func toggleMenu() {
        menuTakesFocus = !drawerOpen
        drawerOpen.toggle()
        guard menuDocked else { return }
        menuBeside = drawerOpen
        if !drawerOpen { PuckPlace.shared.go([.menu]) }
    }

    private var strip: PuckStrip? {
        barEdge.map { edge in
            let top = max(0, stripEnds.top - stripSafe.top)
            let bottom = max(0, stripEnds.bottom - stripSafe.bottom)
            return PuckStrip(edge: edge, width: stripWidth, top: top, bottom: bottom, length: stripHeight - top - bottom,
                              wide: menuDocked)
        }
    }

    /// The gap between the header's buttons and the tabs, in the window.
    private var stripRoom: CGRect? {
        guard let strip, let gap = strip.gap(tabs: NanoMuseTab.allCases.count) else { return nil }
        let x = strip.edge == .trailing ? windowWidth - strip.width : 0
        return CGRect(x: x, y: stripSafe.top + gap.lowerBound, width: strip.width, height: gap.upperBound - gap.lowerBound)
    }

    /// What the pill takes from the bottom of the rooms and the chat: nothing at the side.
    private var bottomBarHeight: CGFloat { bottomBarHidden || barEdge != nil ? 0 : NanoMuseBottomBar.height }

    /// The agent's name from SOUL.md, "nanoMuse" until it has one.
    static func currentAgentName() -> String {
        let n = SoulStore.cachedMetadata.name
        return n.isEmpty ? "Puck" : n
    }

    /// Hidden while the keyboard is up (Android's IME) and while the chat's voice panel is
    /// open: the panel's own row — keyboard button, read-aloud, send — would otherwise sit
    /// under the bar with no way back to typing. Not beside the menu either: it lists the same tabs.
    private var bottomBarHidden: Bool {
        (drawerOpen && menuDocked) || keyboard.visible || (barEdge == nil && tab == .chat && voiceMode.isVoiceActive)
    }

    private func bottomBar(vertical: Bool) -> some View {
        NanoMuseBottomBar(selected: $tab, onPick: { picked in
            if picked == tab, picked != .chat { return }
            tab = picked
        }, vertical: vertical)
    }

    /// The chat on screen as the server names it (PuckServerApprovals).
    private var visiblePlace: String? {
        if visibleMainChat != nil { return "main" }
        guard tab == .chat, let id = chatPath.last, !menuCovers, !showNanoMuseSettings, !showCoding, !showRoutines,
              editingRoutine == nil, !showDevices, !chooseChatDestination, !showSystemFiles, !showSharedFolders, !showChatFiles else { return nil }
        return NanoMuseSync.shared.cid(for: id)
    }

    private var visibleMainChat: String? {
        guard tab == .chat, chatPath.isEmpty, !menuCovers, !showNanoMuseSettings,
              !showCoding, !showRoutines, editingRoutine == nil, !showDevices, !chooseChatDestination,
              !showSystemFiles, !showSharedFolders, !showChatFiles, !main.isDraft else { return nil }
        return main.chatId
    }

    private var roomsAndDrawer: some View {
        // The chat never gets the bottom bar as a `safeAreaInset`. 0.1.36 to 0.1.39 had it as
        // one, and an inset on the NavigationStack's ancestor reaches the chat inside it through
        // UIKit's safe area. What the device showed (iPad, 0.1.39; the maintainer's iPhone,
        // 0.1.36 to 0.1.38): the chat respected the bar's 56 pt at launch, and once the bar had
        // left for the keyboard and come back it no longer did: the chat ran under the bar and
        // its composer, bottom-aligned, sat behind it ("the input field shows until I dismiss
        // the keyboard, then never again"; the sliver of a composer's top edge above the bar in
        // the 0.1.36 screenshot). 0.1.40 made the bar a VStack row under the rooms, plain layout:
        // the chat is as tall as what is left over the bar, and over the keyboard, whether the
        // bar is there or not. The floating pill kept that for the chat as bottom padding of
        // the bar's height up to 1.0.3, which left a plain canvas behind the glass. Now the chat
        // gets the bar's height as an environment value instead (`nmBottomOverlay`): the chat
        // keeps its full height, its composer column stands above the bar and its rows scroll
        // under the column and the bar (NanoMuseComposerHost), so the pill blurs the transcript
        // the way it blurs the rooms. The rooms are plain SwiftUI scroll views with no
        // NavigationStack, so they take the bar's height as a safe-area inset: their content
        // scrolls under the pill too. The pill itself lies over both, aligned to the bottom,
        // inside the safe area.
        ZStack(alignment: .bottom) {
            ZStack {
                chatLayer
                    .environment(\.nmBottomOverlay, bottomBarHeight)
                    .background(ChatColors.background.ignoresSafeArea())
                    .opacity(tab == .chat ? 1 : 0)
                    .allowsHitTesting(tab == .chat)
                    .accessibilityHidden(tab != .chat)
                    .nmOnChange(of: tab) { curtain.set(closed: $0 != .chat) }
                if tab != .chat {
                    roomLayer
                        .safeAreaInset(edge: .bottom, spacing: 0) {
                            Color.clear
                                .frame(height: bottomBarHeight)
                                .allowsHitTesting(false)
                        }
                        .accessibilityHidden(menuCovers)
                        .transition(.opacity)
                }
            }
            .animation(.easeInOut(duration: 0.15), value: tab)
            .accessibilityElement(children: .contain)
            .accessibilitySortPriority(PuckReading.content)
            if !bottomBarHidden {
                if let barEdge {
                    NanoMuseRail(edge: barEdge) { measuredTabs(vertical: true) }
                        .padding(.bottom, strip?.bottom ?? 0)
                        .accessibilityElement(children: .contain)
                        .accessibilitySortPriority(PuckReading.tabs)
                        .transition(.opacity)
                } else {
                    measuredTabs(vertical: false)
                        .accessibilitySortPriority(PuckReading.tabs)
                        .transition(reduceMotion ? .opacity : .move(edge: .bottom).combined(with: .opacity))
                }
            }
        }
        .animation(.easeOut(duration: 0.2), value: bottomBarHidden)
    }

    private func measuredTabs(vertical: Bool) -> some View {
        bottomBar(vertical: vertical).modifier(PuckInFront(name: "tabs")).accessibilityHidden(menuCovers)
    }

    private func menu(docked: Bool) -> some View {
            NanoMuseDrawer(
                isOpen: $drawerOpen,
                docked: docked,
                takesFocus: menuTakesFocus,
                onToggle: { toggleMenu() },
                windowWidth: windowWidth,
                tab: $tab,
                agentName: agentName,
                currentId: chatPath.last ?? main.chatId,
                mainId: main.chatId,
                onOpenMain: {
                    chatPath.removeAll()
                    tab = .chat
                },
                onOpenSession: { id in openSideChat(id) },
                onNewChat: { chooseNewChat() },
                deviceChats: deviceChats,
                deviceChatPrefix: deviceChatPrefix,
                onPinMain: { id in
                    chatPath.removeAll()
                    main.pin(id)
                    tab = .chat
                },
                onDevices: { showDevices = true },
                onCoding: { showCoding = true },
                onConnectors: { showConnectors = true },
                onSystemFiles: { showSystemFiles = true },
                onSettings: { showNanoMuseSettings = true }
            )
    }

    /// The rooms, with the menu beside them on a wide window and over them on a narrow one.
    private var home: some View {
        HStack(spacing: 0) {
            if drawerOpen && menuDocked {
                menu(docked: true)
                    .frame(width: PuckMenu.width(in: windowWidth, docked: true))
                    .accessibilityElement(children: .contain)
                    .accessibilitySortPriority(PuckReading.menu)
                    .transition(reduceMotion ? .opacity : .move(edge: .leading).combined(with: .opacity))
                NanoMuseTones.hairline
                    .frame(width: 1)
                    .ignoresSafeArea()
                    .accessibilityHidden(true)
            }
            roomsAndDrawer
                .accessibilityElement(children: .contain)
                .accessibilitySortPriority(PuckReading.content)
        }
        .environment(\.puckStrip, strip)
        // Another chat, wherever it was chosen: VoiceOver is at its name. A sheet it was chosen in goes first.
        .nmOnChange(of: chatPath) { _ in if tab == .chat { PuckPlace.shared.go([.title], waits: true) } }
        .nmOnChange(of: menuCovers || tab != .chat) { PuckHiddenChat.settle(hidden: $0) }
        .onAppear { PuckStripRoom.shared.set(stripRoom) }
        .nmOnChange(of: stripRoom) { PuckStripRoom.shared.set($0) }
        // Turned on its side the strip can change sides after the width did: a menu that was opened to
        // stand beside the content does not stay lying over it.
        .nmOnChange(of: menuDocked) { if !$0 { drawerOpen = false } }
        .environment(\.puckMenuBeside, drawerOpen && menuDocked)
        .animation(reduceMotion ? nil : .easeInOut(duration: 0.22), value: drawerOpen)
        .overlay {
            if !menuDocked { menu(docked: false) }
        }
        .background {
            GeometryReader { geo in
                PuckStripProbe { stripEnds = $0 }
                    .ignoresSafeArea()
                    .onAppear { measure(geo.size, geo.safeAreaInsets) }
                    .nmOnChange(of: geo.size) { measure($0, geo.safeAreaInsets) }
                    // Turned from one side to the other the size stays and only the insets change.
                    .nmOnChange(of: geo.safeAreaInsets) { measure(geo.size, $0) }
            }
            // The strip keeps its length while someone types, and gets the right one when the phone is
            // turned or opened meanwhile.
            .ignoresSafeArea(.keyboard)
        }
    }

    private func measure(_ size: CGSize, _ safe: EdgeInsets) {
        let window = size.width + safe.leading + safe.trailing
        // Only the strip's side has an inset. Which one is not asked of `barEdge`: turned over, the
        // insets can come before it.
        let side = max(safe.leading, safe.trailing)
        stripSafe = safe
        stripHeight = size.height
        // Too narrow for both now: a menu that stood beside the content does not jump over it.
        if windowWidth >= PuckMenu.dockFrom, window < PuckMenu.dockFrom { drawerOpen = false }
        // Unfolded, or turned to where there is room: the menu is back if it stood there before.
        if windowWidth < PuckMenu.dockFrom, window >= PuckMenu.dockFrom, menuBeside, barEdge != .leading {
            menuTakesFocus = false
            drawerOpen = true
        }
        windowWidth = window
        stripWidth = max(side, NanoMuseRail<EmptyView>.minimumWidth)
    }

    var body: some View {
        home
        .nanoMuseStudioPresenter()
        .nanoMuseAgentPagePresenter(
            onOpenSession: { id in openSideChat(id) },
            onPrefillChat: { text in prefillMainChat(text) },
            onOpenRoutines: { showRoutines = true }
        )
        .modifier(PuckSettingsLinks(makeRoom: closeSheets) { showNanoMuseSettings = true })
        .sheet(isPresented: $showCoding) {
            NanoMusePageSheet(title: AppLocalized("Coding agents")) { NanoMuseCodingView() }
        }
        .sheet(isPresented: $showRoutines) {
            NanoMusePageSheet(title: AppLocalized("All routines")) { NanoMuseRoutinesView() }
        }
        .sheet(item: $editingRoutine) { routine in
            NanoMuseRoutineEditor(routine: routine)
        }
        .sheet(item: $exported) { MinisShareSheet(url: $0.url) }
        .sheet(isPresented: $showSystemFiles) {
            NanoMusePageSheet(title: AppLocalized("System files")) { NanoMuseSystemFilesView() }
        }
        .sheet(isPresented: $showConnectors) {
            NanoMusePageSheet(title: AppLocalized("Connectors")) { NanoMuseServerConnectorsView() }
        }
        .sheet(isPresented: $showSharedFolders) {
            NanoMusePageSheet(title: AppLocalized("Shared Folders")) { SharedFoldersSettingsView() }
        }
        .sheet(isPresented: $showChatFiles) {
            NanoMusePageSheet(title: AppLocalized("Chat files")) {
                FileBrowserView(rootPath: PuckPhonePaths.minis, rootLabel: "/var/minis")
            }
        }
        .sheet(isPresented: $showDevices) {
            NanoMusePageSheet(title: AppLocalized("Computers")) {
                NanoMuseComputersView(onDeviceChat: deviceChats.available ? startDeviceChat : nil)
            }
        }
        .sheet(isPresented: $chooseChatDestination) {
            NanoMusePageSheet(title: AppLocalized("New Chat")) {
                NanoMuseDeviceChatPicker(onLocal: startLocalChat, onDevice: startDeviceChat)
            }
        }
        .alert(AppLocalized("Device chat"), isPresented: Binding(
            get: { deviceChatError != nil }, set: { if !$0 { deviceChatError = nil } }
        )) {
            Button(AppLocalized("OK"), role: .cancel) {}
        } message: {
            Text(deviceChatError ?? "")
        }
        .sheet(isPresented: $showNanoMuseSettings) {
            NavigationStack {
                NanoMuseSettingsHomeView()
            }
        }
        .sheet(item: $modelChat) { NanoMuseChatModelSheet(chat: $0) }
        .sheet(isPresented: $showChatMenuOrderSheet) {
            NanoMuseChatMenuOrderSheet()
        }
        .onAppear {
            deviceChats.load()
            if main.chatId == nil { main.resolve() }
            // A notification tap that launched the app cold: the conversation it named.
            if let id = NotificationNavigationStore.shared.takePending() { openSideChat(id) }
            openDeadlineFeedIfNeeded()
            consumeShareIntoChatIfNeeded()
        }
        .nmOnChange(of: shareCoordinator.hasPendingShare) { hasPending in
            guard hasPending else { return }
            consumeShareIntoChatIfNeeded()
        }
        .onAppear { outreach.showingMain(visibleMainChat) }
        .onAppear { PuckServerApprovals.shared.place = visiblePlace }
        .onDisappear { PuckServerApprovals.shared.place = nil }
        .nmOnChange(of: visiblePlace) { PuckServerApprovals.shared.place = $0 }
        .nmOnChange(of: deadlineLocks.appIsLocked) { if !$0 { PuckServerApprovals.shared.settle() } }
        .alert(AppLocalized("This chat is not on this iPhone yet."), isPresented: $chatMissing) { Button(AppLocalized("OK"), role: .cancel) {} }
        .onDisappear { outreach.showingMain(nil) }
        .nmOnChange(of: visibleMainChat) { outreach.showingMain($0) }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didBecomeActiveNotification)) { _ in
            outreach.showingMain(visibleMainChat)
        }
        .nmOnChange(of: outreach.tapRevision) { _ in openDeadlineFeedIfNeeded() }
        .nmOnChange(of: deadlineAlerts.tapVersion) { _ in openDeadlineFeedIfNeeded() }
        .nmOnChange(of: deadlineLocks.appIsLocked) { _ in openDeadlineFeedIfNeeded() }
        .nmOnChange(of: serverPush.destination) { _ in openDeadlineFeedIfNeeded() }
        .onReceive(NotificationCenter.default.publisher(for: .nanoMuseAccountSwitched)) { _ in
            libraryGeneration += 1 // Drop the previous account's previews and pending library scan.
            deviceChats.load()
            if let id = chatPath.last, id.hasPrefix(deviceChatPrefix),
               !deviceChats.chats.contains(where: { deviceChatPrefix + $0.id == id }) {
                chatPath.removeAll()
            }
        }
        .nmOnChange(of: hub.connected) { _ in deviceChats.load() }
        .onReceive(NotificationCenter.default.publisher(for: .soulMdChanged)) { _ in
            agentName = Self.currentAgentName()
        }
        .onReceive(NotificationCenter.default.publisher(for: .nanoMuseHomeAction)) { note in
            // The Muse header's ••• menu on the rooms, and the rooms' own shortcuts.
            switch note.object as? String {
            case "settings": showNanoMuseSettings = true
            case "coding": showCoding = true
            case "routines": showRoutines = true
            case "systemFiles": showSystemFiles = true
            case "sharedFolders": showSharedFolders = true
            case "chatFiles": showChatFiles = true
            case "askDevice":
                // C7: "Ask this device" in the Devices list — the main chat with "@<name> " in the composer.
                guard let text = note.userInfo?["text"] as? String else { return }
                showDevices = false
                showNanoMuseSettings = false
                prefillMainChat(text)
            default: break
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .nanoMuseMainChatAdopt)) { note in
            // C7: the account's main chat arrived while ours was still an empty draft.
            guard let id = note.object as? String else { return }
            main.adoptIfDraft(id)
        }
        .onReceive(NotificationCenter.default.publisher(for: .nanoMuseOpenChat)) { note in
            guard let id = note.object as? String else { return }
            openSideChat(id)
        }
        .onReceive(NotificationCenter.default.publisher(for: .nanoMuseOpenRoom)) { note in
            // A fence card's "See in Goals" / "Open the feed".
            switch note.object as? String {
            case "goals":
                tasksPart = .goals
                tab = .goals
            case "feed": tab = .feed
            case "ideas": tab = .ideas
            case "library": tab = .library
            default: break
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .nanoMuseOpenRoutines)) { _ in
            tasksPart = .routines
            tab = .goals
        }
        .onReceive(NotificationCenter.default.publisher(for: .openSessionFromIntent)) { note in
            // A notification tap ("Check-in: … — open to run it") or a Shortcut: show that conversation.
            guard let id = note.userInfo?["sessionId"] as? String, !id.isEmpty else { return }
            openSideChat(id)
        }
        .onReceive(NotificationCenter.default.publisher(for: .newChatRequested)) { note in
            // *New Chat* in the ••• menu, ⌘N, the *Context Full* alert and the relay's refusal
            // cards all post this (#392). A fresh draft side chat, as the drawer's new chat button
            // opens one.
            if note.object as? String == "menu" { chooseNewChat() }
            else { startLocalChat() }
        }
        .onReceive(QuickActionRouter.shared.$newChatTrigger) { _ in
            // The app icon's menu: a new chat, or one that listens or opens the camera at once.
            guard QuickActionRouter.shared.takeNewChat() else { return }
            let id = NanoMuseMainChat.draftPrefix + UUID().uuidString
            _ = closeSheets()
            openSideChat(id)
            QuickActionWorkflow.shared.markHome()
            QuickActionWorkflow.shared.attachTargetSession(id)
        }
        .onReceive(NotificationCenter.default.publisher(for: .moveInputToSession)) { note in
            // *Move to…* over something shared: the chat it was moved to.
            if let id = note.userInfo?["targetId"] as? String { openSideChat(id) }
        }
        .onReceive(NanoMuseVoicePrompt.shared.$pending) { request in
            // The Action Button's voice prompt with no chat named (#296): the main chat, on
            // screen, is the one to listen. Aimed at it by id, so a side chat pushed over it
            // does not take the press; the id follows once the main chat has resolved.
            guard let request, request.session == nil else { return }
            closeMenu()
            tab = .chat
            chatPath.removeAll()
            if let id = main.chatId { NanoMuseVoicePrompt.shared.aim(at: id) }
        }
        .onReceive(main.$chatId) { id in
            if let id, NanoMuseVoicePrompt.shared.pending?.session == nil { NanoMuseVoicePrompt.shared.aim(at: id) }
            if id != nil && (shareCoordinator.hasPendingShare || shareCoordinator.pendingShareBuffer != nil) {
                consumeShareIntoChatIfNeeded()
            }
        }
    }

    /// Route an incoming iOS Share Extension payload into the active chat composer when the Muse shell is frontmost.
    private func consumeShareIntoChatIfNeeded() {
        guard shareCoordinator.hasPendingShare || SharedContainerStore.loadPendingShare() != nil else { return }
        closeMenu()
        showNanoMuseSettings = false
        showCoding = false
        showRoutines = false
        editingRoutine = nil
        showSystemFiles = false
        showSharedFolders = false
        showChatFiles = false
        showDevices = false
        chooseChatDestination = false
        tab = .chat
        if let top = chatPath.last, top.hasPrefix(deviceChatPrefix) {
            chatPath.removeAll()
        }
        let targetId = chatPath.last ?? main.liveId ?? main.chatId
        shareCoordinator.consumePendingShareFromStore(targetSessionId: targetId)
    }

    /// Whether one of the shell's own sheets was up. The menu goes too.
    private func closeSheets() -> Bool {
        let open = showNanoMuseSettings || showCoding || showRoutines || editingRoutine != nil || showSystemFiles || showConnectors
            || showSharedFolders || showChatFiles || showDevices || chooseChatDestination || showChatMenuOrderSheet
        closeMenu()
        showNanoMuseSettings = false
        showCoding = false
        showRoutines = false
        editingRoutine = nil
        showSystemFiles = false
        showConnectors = false
        showSharedFolders = false
        showChatFiles = false
        showDevices = false
        chooseChatDestination = false
        showChatMenuOrderSheet = false
        return open
    }

    /// Words in the main chat's composer ("Change your avatar to "), with the chat on screen.
    private func prefillMainChat(_ text: String) {
        chatPath.removeAll()
        tab = .chat
        NotificationCenter.default.post(name: .nanoMuseComposerPrefill, object: main.chatId, userInfo: ["text": text])
    }

    /// A message sent in the main chat on the person's behalf (a goal's opener, as Android's sendToMainChat).
    private func sendToMainChat(_ text: String) {
        chatPath.removeAll()
        tab = .chat
        if let id = main.chatId, !main.isDraft, let vm = ViewModelCache.shared.get(for: id) {
            vm.nmSendNow(text)
        } else {
            NotificationCenter.default.post(name: .nanoMuseComposerPrefill, object: main.chatId, userInfo: ["text": text, "send": true])
        }
    }

    private func chooseNewChat() {
        deviceChats.load()
        if deviceChats.storageError {
            deviceChatError = AppLocalized("Could not open the saved device chats.")
        }
        if deviceChats.available, !hub.others.filter(\.online).isEmpty {
            chooseChatDestination = true
        } else {
            startLocalChat()
        }
    }

    private func startLocalChat() {
        chooseChatDestination = false
        openSideChat(NanoMuseMainChat.draftPrefix + UUID().uuidString)
    }

    private func startDeviceChat(_ device: HubDevice) {
        do {
            let id = try deviceChats.openOrCreate(device)
            chooseChatDestination = false
            showDevices = false
            openSideChat(deviceChatPrefix + id)
        } catch let failure as HubError {
            deviceChatError = NanoMuseHubErrors.describe(failure)
        } catch {
            deviceChatError = AppLocalized("Could not save the device chat.")
        }
    }

    private func openDeadlineFeedIfNeeded() {
        if outreach.takeTap() {
            showNanoMuseSettings = false
            showCoding = false
            showRoutines = false
            editingRoutine = nil
            showDevices = false
            chooseChatDestination = false
            showSystemFiles = false
            showSharedFolders = false
            showChatFiles = false
            chatPath.removeAll()
            closeMenu()
            tab = .chat
        } else if deadlineAlerts.takeTap() {
            closeMenu()
            tab = .feed
        } else if let next = serverPush.takeDestination() {
            closeMenu()
            showNanoMuseSettings = false
            tab = next
        }
    }

    private func openSideChat(_ id: String) {
        let closingOverlay = menuCovers || chooseChatDestination || showDevices || showNanoMuseSettings
        closeMenu()
        tab = .chat
        if id == main.chatId {
            chatPath.removeAll()
            return
        }
        if closingOverlay {
            DispatchQueue.main.async {
                chatPath = [id]
            }
        } else {
            chatPath = [id]
        }
    }

    /// One of the account's conversations, as the server names it: `main` or its sync id.
    private func openServerChat(_ chat: String) {
        if chat == "main" {
            closeMenu()
            tab = .chat
            chatPath.removeAll()
        } else if let id = NanoMuseSync.shared.session(forCid: chat) {
            openSideChat(id)
        } else { chatMissing = true }
    }

    // MARK: Chat layer

    private var chatLayer: some View {
        NavigationStack(path: $chatPath) {
            Group {
                if let id = main.chatId {
                    AIChatView(sessionId: main.isDraft ? nil : id, draftId: main.isDraft ? id : nil)
                        .id(id)
                } else {
                    ProgressView()
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
            // Android: the header floats over the transcript, which scrolls under it. The header
            // is a safe-area inset with its measured height handed to the chat as `nmTopOverlay`:
            // the chat lets its message list extend under the header and gives the list that
            // much top content inset (AIChatView.messagesArea), so the rows pass under the face
            // the way they pass under the composer and the bottom bar. Behind the header a scrim
            // of the canvas colour fading to clear, not a blur and not a bar, and there is no
            // divider line (NanoMuseHeaderScrim). Up to 1.0.4 the inset alone shortened the
            // list, a UIKit view, and the rows stopped at a hard edge under the face.
            .environment(\.nmTopOverlay, chatHeaderHeight)
            .safeAreaInset(edge: .top, spacing: 0) {
                VStack(spacing: 0) {
                    // MuseHeader over the main chat — the face, the name pill, the drawer and ••• discs.
                    NanoMuseChatHeaderHost(
                        liveId: main.liveId,
                        name: agentName,
                        onFace: { NotificationCenter.default.post(name: .nanoMuseOpenAgentPage, object: main.liveId ?? main.chatId) },
                        leading: { drawerDisc },
                        trailing: { chatMenu }
                    )
                    .environment(\.puckCallChat, main.liveId)
                    NanoMuseAnnouncementBanner()
                }
                .onGeometryChange(for: CGFloat.self) { proxy in
                    proxy.size.height
                } action: { height in
                    if abs(height - chatHeaderHeight) > 0.5 { chatHeaderHeight = height }
                }
                .background {
                    NanoMuseChatScrimHost(liveId: main.liveId)
                        .ignoresSafeArea(edges: .top)
                }
            }
            .background(ChatColors.background.ignoresSafeArea())
            // Android: a swipe in from the leading edge opens the drawer on the Chat tab; here too,
            // on the main chat (a pushed side chat keeps the system's back swipe).
            .background(NanoMuseEdgeSwipe(enabled: tab == .chat && chatPath.isEmpty && !drawerOpen) { toggleMenu() })
            .background(PuckStackFinder { curtain.found($0) })
            .nmRenameAlert(rename)
            // The system bar stays out of the main chat; side chats pushed from here keep theirs.
            .toolbar(.hidden, for: .navigationBar)
            .navigationDestination(for: String.self) { id in
                if id.hasPrefix(deviceChatPrefix) {
                    NanoMuseDeviceChatView(conversations: deviceChats, id: String(id.dropFirst(deviceChatPrefix.count)))
                        .id(id)
                } else {
                    let draft = id.hasPrefix(NanoMuseMainChat.draftPrefix)
                    AIChatView(sessionId: draft ? nil : id, draftId: draft ? id : nil)
                        .id(id)
                        .modifier(PuckCallTool(id: id, draft: draft))
                        // The side chat keeps the system bar and no Muse header over its list.
                        .environment(\.nmSystemBarScrim, true)
                        .environment(\.nmTopOverlay, 0)
                }
            }
        }
    }

    /// The round hamburger: the drawer with the side chats.
    private var drawerDisc: some View {
        NanoMuseRoundButton(symbol: "equal", label: AppLocalized("Chats and settings")) {
            toggleMenu()
        }
        .puckPlace(.menu)
    }

    /// Android: the Chat room's ••• menu — user-reorderable entries plus a customize action.
    private var chatMenu: some View {
        Menu {
            ForEach(menuOrderStore.items) { item in
                chatMenuItemView(item)
            }
            // Not one of the entries to put in order: it is only there while the main chat has a lock.
            if let id = main.liveId, lock.canRemoveLock(id) {
                Button { Task { @MainActor in await lock.unlockChat(id) } } label: {
                    Label(AppLocalized("Remove the lock"), systemImage: "lock.open")
                }
            }
            Divider()
            Button { showChatMenuOrderSheet = true } label: {
                Label(AppLocalized("Customize menu order"), systemImage: "arrow.up.arrow.down")
            }
        } label: {
            NanoMuseRoundDisc(symbol: "ellipsis")
        }
        .contentShape(Rectangle())
        .accessibilityLabel(Text(AppLocalized("More")))
    }

    @ViewBuilder
    private func chatMenuItemView(_ item: NanoMuseChatMenuItem) -> some View {
        switch item {
        case .newChat:
            Button { chatAction(.newChat) } label: { Label(item.label, systemImage: item.systemImage) }
        case .rename:
            if let id = main.chatId, !main.isDraft {
                Button { rename.open(id) } label: { Label(item.label, systemImage: item.systemImage) }
            }
        case .export:
            if let id = main.liveId, !lock.isVisuallyLocked(id) {
                Button {
                    Task { @MainActor in
                        if let file = await PuckChatSearch.export(id) { exported = PuckChatFile(url: file) }
                    }
                } label: { Label(item.label, systemImage: item.systemImage) }
            }
        case .model:
            if let id = main.chatId, !main.isDraft {
                Button { modelChat = NanoMuseModelChat(session: main.liveId ?? id) } label: { Label(item.label, systemImage: item.systemImage) }
            }
        case .readReplies:
            Toggle(
                isOn: Binding(
                    get: { voiceOutput.isEnabled && !voiceOutput.isMuted },
                    set: { on in
                        VoiceOutputState.shared.isEnabled = on
                        VoiceOutputPreferences.isEnabled = on
                        if on {
                            VoiceOutputState.shared.isMuted = false
                        } else {
                            VoiceOutputPlayer.shared.stopAll()
                        }
                    }
                )
            ) {
                Label(
                    item.label,
                    systemImage: (voiceOutput.isEnabled && !voiceOutput.isMuted) ? "speaker.wave.2" : "speaker.slash"
                )
            }
        case .clearChat:
            Button(role: .destructive) { chatAction(.clearChat) } label: { Label(item.label, systemImage: item.systemImage) }
        case .browser:
            Button { chatAction(.browser) } label: { Label(item.label, systemImage: item.systemImage) }
        case .files:
            Button { chatAction(.files) } label: { Label(item.label, systemImage: item.systemImage) }
        case .coding:
            Button { showCoding = true } label: { Label(item.label, systemImage: item.systemImage) }
        case .routines:
            Button { showRoutines = true } label: { Label(item.label, systemImage: item.systemImage) }
        case .systemFiles:
            Button { showSystemFiles = true } label: { Label(item.label, systemImage: item.systemImage) }
        case .settings:
            Button { showNanoMuseSettings = true } label: { Label(item.label, systemImage: item.systemImage) }
        }
    }

    /// One of this chat's own menu entries: AIChatView acts on it (see its `// nanoMuse:` hook).
    private func chatAction(_ action: NanoMuseChatAction) {
        guard let id = main.chatId else { return }
        NanoMuseChatAction.post(action, session: main.liveId ?? id)
    }

    // MARK: Rooms

    @ViewBuilder
    private var roomLayer: some View {
        switch tab {
        case .chat:
            EmptyView()
        case .feed:
            NanoMuseFeedRoom(
                chrome: chrome,
                onReply: { reply(to: $0) },
                onDiscuss: { discuss($0) },
                onOpenSession: { id in openSideChat(id) }
            )
        case .ideas:
            if server.plan.rooms != nil { NanoMuseServerIdeasRoom(chrome: chrome, onOpenChat: { openServerChat($0) }) } else {
            NanoMuseIdeasRoom(
                chrome: chrome,
                onSend: { prompt in startChat(with: prompt) },
                onCreateRoutine: { idea in createRoutine(from: idea) },
                onStartGoal: { category, seed in startGoal(category, seed: seed) }
            )
            }
        case .goals:
            NanoMuseGoalsRoom(
                chrome: chrome,
                onStartGoal: { category in startGoal(category) },
                onOpenSession: { id in openSideChat(id) },
                onOpenChat: { openServerChat($0) },
                part: $tasksPart
            )
        case .library:
            NanoMuseLibraryTab(chrome: chrome, sessionId: main.isDraft ? nil : main.chatId, onOpenChat: { openServerChat($0) })
                .id(libraryGeneration)
        }
    }

    /// What the rooms need for their Muse header.
    private var chrome: NanoMuseRoomChrome {
        NanoMuseRoomChrome(liveId: main.liveId, name: agentName, hasMainSession: !main.isDraft && main.chatId != nil, onMenu: { toggleMenu() })
    }

    /// "Create a goal › Health": the opener goes to the main chat; the model takes it from there (GoalFlow).
    private func startGoal(_ category: NanoMuseGoalCategory, seed: String? = nil) {
        guard let id = main.chatId else { return }
        let opener = NanoMuseGoalFlow.startCreation(session: id, category: category)
        let trimmed = (seed ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        sendToMainChat(trimmed.isEmpty ? opener : opener + " " + trimmed)
    }

    /// A routine from an idea: created at the idea's time (9:00 when it has none), then the editor,
    /// as a sheet of this view. Up to 1.0.4 the Goals room was asked to open it, and that room is
    /// not on screen while the Ideas room is, so the routine was made and nothing opened.
    private func createRoutine(from idea: NanoMuseIdea) {
        let at = NanoMuseDay.parseClock(idea.time) ?? (hour: 9, minute: 0)
        // the editor saves it, on the server when there is one
        let routine = NanoMuseRoutine(
            label: String(idea.title.prefix(40)),
            prompt: idea.promptText,
            hour: at.hour,
            minute: at.minute,
            repeatMode: .daily
        )
        editingRoutine = routine
    }

    /// *Reply* on a post: the main chat, where the next message answers it. What was begun there stays.
    private func reply(to about: PuckReplyTo) {
        let elsewhere = !chatPath.isEmpty
        chatPath.removeAll()
        tab = .chat
        Task { @MainActor in
            let id = await main.ready()
            PuckReplies.shared.begin(about, in: id, said: elsewhere ? AppLocalized("You are in the main chat.") : "")
        }
    }

    /// *Discuss in a new side chat*, which is named after the post.
    private func discuss(_ about: PuckReplyTo) {
        Task { @MainActor in
            let vm = ViewModelCache.shared.createDraft()
            let id = await vm.ensureSessionReturningId()
            await ChatStore.shared.updateSessionTitle(id, title: String((about.title ?? "").prefix(40)))
            ViewModelCache.shared.cacheDraft(vm, sessionId: id)
            openSideChat(id)
            PuckReplies.shared.begin(about, in: id, said: AppLocalized("You are in a new side chat."))
        }
    }

    /// A new side chat with the text already in the composer.
    private func startChat(with prompt: String) {
        let draftId = NanoMuseMainChat.draftPrefix + UUID().uuidString
        ViewModelCache.pendingTransfer = ViewModelCache.PendingTransfer(targetId: draftId, inputText: prompt, attachments: [])
        openSideChat(draftId)
    }
}

extension Notification.Name {
    /// `object` is a session id (or a `__new__…` draft id): the shell shows it.
    static let nanoMuseOpenChat = Notification.Name("nanoMuse.openChat")
}

// MARK: - The column on a wide window

/// The chat on a regular width (an iPad, a wide Split View pane): the message list, the
/// composer pill and the bottom bar share one centred column, so the conversation reads as one
/// column and not as three widths. Up to 1.0.3 the list was capped at 900 pt, the composer with
/// it and the bar at 420 pt: on an iPad in portrait the composer ran across the window, the bar
/// sat 420 pt wide under it and the agent's replies stayed in a 340 pt pill at the left edge.
/// The column is 760 pt, the width the web console gives its chat (`max-w-[760px]` in
/// `web/src/App.tsx`); the rows keep their 16 pt padding inside it and the two pills are as wide
/// as the rows' content, so their edges line up with the bubbles'. A compact width (every
/// iPhone, a narrow pane) is unchanged: the rows and the composer take the window and the bar
/// keeps its 420 pt cap, which no phone reaches.
enum NanoMuseColumn {
    /// The column's outer width, the rows' 16 pt padding included.
    static let width: CGFloat = 760
    /// The rows' horizontal padding, the composer's margins and the bar's inset: one number.
    static let margin: CGFloat = 16
    /// The composer pill and the bottom bar on a regular width: the column less its margins.
    static var pillWidth: CGFloat { width - margin * 2 }
    /// The agent's reply pill on a regular width, the web console's `wide:max-w-[600px]`; on a
    /// compact one it takes the row but for `agentPillGap`, so a phone held sideways uses its width.
    static let agentPillWidth: CGFloat = 600

    /// The width of a pill for a size class: the column's on a regular width, `fallback` on a
    /// compact one (the bar's 420 pt cap; nothing for the composer, which takes the window).
    static func pillWidth(for sizeClass: UserInterfaceSizeClass?, otherwise fallback: CGFloat?) -> CGFloat? {
        sizeClass == .regular ? pillWidth : fallback
    }

    /// What stays free beside the agent's longest reply on a compact width.
    static let agentPillGap: CGFloat = 22

    /// The agent's reply pill for a size class.
    static func agentPillWidth(for sizeClass: UserInterfaceSizeClass?) -> CGFloat {
        sizeClass == .regular ? agentPillWidth : .infinity
    }
}

// MARK: - Bottom bar

/// Android's MuseBottomBar: a floating frosted-glass pill a little above the bottom edge, five
/// glyphs and no labels. The pill is `.ultraThinMaterial` under the shell's surface tone at 55
/// percent, with a 1 pt hairline; the current tab stands on a grey indicator
/// capsule that springs across to the tab tapped next. The
/// pill is as wide as the composer above it (the same 16 pt margins): capped at 420 pt on a
/// compact width, the column's width on a regular one (NanoMuseColumn).
struct NanoMuseBottomBar: View {
    @Binding var selected: NanoMuseTab
    var onPick: (NanoMuseTab) -> Void
    /// iPhone Duo: one column in the strip at the side (`NanoMuseRail`).
    var vertical = false
    @Namespace private var indicator
    @Environment(\.puckStrip) private var strip
    @ObservedObject private var server = NanoMuseServerPlan.shared
    /// Reduce Motion on: the indicator moves to the tapped tab without the spring.
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    /// Regular on an iPad: the pill takes the column's width, the composer's.
    @Environment(\.horizontalSizeClass) private var sizeClass

    /// The indicator capsule behind the selected glyph, centred in its slot; the five slots share
    /// the pill's width equally.
    static let tabSize = CGSize(width: 60, height: 46)
    /// In the strip the five stand a little closer: it is only as tall as the phone is wide.
    static let columnTabSize = CGSize(width: 40, height: 42)
    /// The pill's padding above and below the slots.
    static let pillPadding: CGFloat = 6
    /// Between the pill and the bottom safe area.
    static let bottomGap: CGFloat = 12
    /// The pill's distance from the screen's sides: the composer's margins in the shell
    /// (AIChatView, `nmPill`), so the two capsules stack with one edge.
    static let inset: CGFloat = 16
    /// The pill's cap on a compact width (an iPhone's composer never reaches it); a regular width
    /// takes `NanoMuseColumn.pillWidth` instead, so the pill is as wide as the composer there too.
    static let maxWidth: CGFloat = 420
    /// How much of the screen the bar takes above the safe area: the rooms' bottom safe-area
    /// inset and the chat's `nmBottomOverlay`, so their content scrolls under the pill and stops
    /// above it at rest; the glass blurs whatever passes behind.
    static var height: CGFloat { tabSize.height + pillPadding * 2 + bottomGap }

    var body: some View {
        if vertical { column } else { row }
    }

    private var column: some View {
        VStack(spacing: 0) { slots }
            .padding(2)
            .modifier(NanoMuseBarGlass(shape: Capsule()))
            .animation(reduceMotion ? nil : Animation.spring(response: 0.35, dampingFraction: 0.8), value: selected)
            .accessibilityElement(children: .contain)
            .modifier(NanoMuseTabBarTrait())
    }

    private var row: some View {
        HStack(spacing: 2) { slots }
        .padding(.horizontal, 14)
        .padding(.vertical, Self.pillPadding)
        .modifier(NanoMuseBarGlass(shape: Capsule()))
        .animation(reduceMotion ? nil : Animation.spring(response: 0.35, dampingFraction: 0.8), value: selected)
        .frame(maxWidth: NanoMuseColumn.pillWidth(for: sizeClass, otherwise: Self.maxWidth))
        .accessibilityElement(children: .contain)
        .modifier(NanoMuseTabBarTrait())
        .frame(maxWidth: .infinity)
        .padding(.horizontal, Self.inset)
        .padding(.bottom, Self.bottomGap)
    }

    /// Something waits for an answer: a dot, and the number in the label.
    private func waiting(_ tab: NanoMuseTab) -> Bool { tab == .goals && server.waiting > 0 }

    private var slots: some View {
            ForEach(NanoMuseTab.allCases) { tab in
                let isSelected = selected == tab
                let size = vertical ? Self.columnTabSize : Self.tabSize
                Button {
                    onPick(tab)
                } label: {
                    NanoMuseTabGlyph(tab: tab)
                    .font(.system(size: vertical ? 19 : 22, weight: isSelected ? .medium : .regular))
                    .foregroundStyle(NanoMuseTones.tabIndicatorGlyph)
                    // The capsule keeps its size (narrower only when the slot is).
                    .frame(maxWidth: size.width)
                    .frame(height: vertical ? strip?.tabHeight(size.height, tabs: NanoMuseTab.allCases.count) ?? size.height : size.height)
                    .background {
                        if isSelected {
                            Capsule()
                                .fill(NanoMuseTones.tabIndicator)
                                .matchedGeometryEffect(id: "indicator", in: indicator)
                        }
                    }
                    .overlay(alignment: .topTrailing) {
                        if waiting(tab) { Circle().fill(NanoMuseTones.waiting).frame(width: 9, height: 9).padding(vertical ? 4 : 8) }
                    }
                    // Held down with a large text size, the bar names the tab in the middle of the screen.
                    .accessibilityShowsLargeContentViewer { Text(tab.title) }
                    // The slot: an equal share of the pill, all of it tappable.
                    .frame(maxWidth: vertical ? nil : .infinity)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(tab == .goals ? server.tasksLabel : tab.title))
                .accessibilityAddTraits(isSelected ? .isSelected : [])
                // SwiftUI reads the goals' checkmark glyph as "selected".
                .accessibilityRemoveTraits(isSelected ? [] : .isSelected)
            }
    }
}

/// A tab's outline glyph, in the bar and in the menu.
struct NanoMuseTabGlyph: View {
    var tab: NanoMuseTab

    var body: some View {
        if tab == .library {
            NanoMuseCategoryShape(filled: false)
                .fill(style: FillStyle(eoFill: true))
                .frame(width: 22, height: 22)
        } else {
            Image(systemName: tab.symbol)
        }
    }
}

/// The bar's frosted glass and hairline, in the pill's or the column's shape.
private struct NanoMuseBarGlass<S: InsettableShape>: ViewModifier {
    var shape: S

    func body(content: Content) -> some View {
        content
            .background {
                shape.fill(.ultraThinMaterial)
                shape.fill(NanoMuseTones.surface.opacity(0.55))
            }
            .overlay(shape.strokeBorder(NanoMuseTones.hairline, lineWidth: 1))
    }
}

/// Material's `Category` icon (top triangle, bottom-left square, bottom-right circle on a 24x24
/// grid), matching Android's Library tab icon (`Icons.Outlined.Category` / `Icons.Filled.Category`).
private struct NanoMuseCategoryShape: Shape {
    let filled: Bool

    func path(in rect: CGRect) -> Path {
        let s = min(rect.width, rect.height) / 24.0
        let ox = rect.minX + (rect.width - 24.0 * s) / 2.0
        let oy = rect.minY + (rect.height - 24.0 * s) / 2.0
        func pt(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
            CGPoint(x: ox + x * s, y: oy + y * s)
        }
        func box(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) -> CGRect {
            CGRect(x: ox + x * s, y: oy + y * s, width: w * s, height: h * s)
        }

        var p = Path()
        p.move(to: pt(12, 2))
        p.addLine(to: pt(6.5, 11))
        p.addLine(to: pt(17.5, 11))
        p.closeSubpath()
        if !filled {
            p.move(to: pt(12, 5.84))
            p.addLine(to: pt(13.93, 9))
            p.addLine(to: pt(10.07, 9))
            p.closeSubpath()
        }

        p.addEllipse(in: box(13, 13, 9, 9))
        if !filled {
            p.addEllipse(in: box(15, 15, 5, 5))
        }

        p.addRect(box(3, 13.5, 8, 8))
        if !filled {
            p.addRect(box(5, 15.5, 4, 4))
        }
        return p
    }
}

// MARK: - Room header

extension Notification.Name {
    /// `object` is one of "settings", "coding", "routines", "systemFiles", "sharedFolders",
    /// "chatFiles": the home opens that page over the current tab.
    static let nanoMuseHomeAction = Notification.Name("nanoMuse.homeAction")
}

/// What Feed / Ideas / Goals / Library need to draw the Muse header: the
/// main chat's live id (its mood and status stay on the face while the
/// person is elsewhere), the agent's name, and the drawer.
struct NanoMuseRoomChrome {
    var liveId: String?
    var name: String
    /// The main chat is a real session (its files can be browsed).
    var hasMainSession: Bool
    var onMenu: () -> Void

    /// Ask the home to open one of its pages ("settings", "systemFiles", …).
    func open(_ page: String) {
        NotificationCenter.default.post(name: .nanoMuseHomeAction, object: page)
    }
}

/// The big-face header on the four rooms: the drawer disc on the left, the
/// room's own trailing content on the right (Android: NanoMuseHome.TabHeader).
struct NanoMuseRoomHeader<Trailing: View>: View {
    var chrome: NanoMuseRoomChrome
    @ViewBuilder var trailing: () -> Trailing

    init(chrome: NanoMuseRoomChrome, @ViewBuilder trailing: @escaping () -> Trailing) {
        self.chrome = chrome
        self.trailing = trailing
    }

    var body: some View {
        NanoMuseChatHeaderHost(
            liveId: chrome.liveId,
            name: chrome.name,
            onFace: { NotificationCenter.default.post(name: .nanoMuseOpenAgentPage, object: chrome.liveId) },
            leading: {
                NanoMuseRoundButton(symbol: "equal", label: AppLocalized("Chats and settings"), action: chrome.onMenu)
                    .puckPlace(.menu)
            },
            trailing: trailing
        )
        // Over the page's scroll view, which reaches into the strip and took the taps on the buttons there.
        .zIndex(1)
    }
}

/// The ••• menu of a room: the room's own entries first, then System files and Settings, as Android.
struct NanoMuseRoomMenu<Items: View>: View {
    var chrome: NanoMuseRoomChrome
    @ViewBuilder var items: () -> Items

    init(chrome: NanoMuseRoomChrome, @ViewBuilder items: @escaping () -> Items) {
        self.chrome = chrome
        self.items = items
    }

    var body: some View {
        Menu {
            items()
            Button { chrome.open("systemFiles") } label: { Label(AppLocalized("System files"), systemImage: "doc.text") }
            Button { chrome.open("settings") } label: { Label(AppLocalized("Settings"), systemImage: "gearshape") }
        } label: {
            NanoMuseRoundDisc(symbol: "ellipsis")
        }
        .contentShape(Rectangle())
        .accessibilityLabel(Text(AppLocalized("More")))
    }
}

/// The big-face header bound to the main chat's view model once it exists
/// in the cache; until then (a draft that was never sent, the first frame
/// after launch) the face sits idle.
struct NanoMuseChatHeaderHost<Leading: View, Trailing: View>: View {
    /// The id the view model is cached under (nil for an unsent draft).
    var liveId: String?
    var name: String
    var onFace: () -> Void
    @ViewBuilder var leading: () -> Leading
    @ViewBuilder var trailing: () -> Trailing

    @State private var vm: AIChatViewModel?

    var body: some View {
        Group {
            if let vm {
                NanoMuseLiveHeader(vm: vm, name: name, onFace: onFace, leading: leading, trailing: trailing)
            } else {
                NanoMuseStillHeader(name: name, onFace: onFace, leading: leading, trailing: trailing)
            }
        }
        .task(id: liveId) { await bind() }
    }

    /// AIChatView puts the view model in the cache as it appears; look a few times, then give up quietly.
    private func bind() async {
        vm = nil
        vm = await NanoMuseChatLookup.viewModel(for: liveId)
    }
}

/// A page in a sheet: a navigation stack with a Done button.
struct NanoMusePageSheet<Content: View>: View {
    var title: String
    @ViewBuilder var content: () -> Content
    @Environment(\.dismiss) private var dismiss

    init(title: String, @ViewBuilder content: @escaping () -> Content) {
        self.title = title
        self.content = content
    }

    var body: some View {
        NavigationStack {
            content()
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button(AppLocalized("Done")) { dismiss() }
                    }
                }
        }
    }
}

// MARK: - Drawer

/// The side menu: the agent's name, the tabs by name, the pages that have no tab, the side
/// chats, and floating at the foot settings, search and a new side chat. It stands beside the
/// content on a wide window and lies over it on a narrow one.
struct NanoMuseDrawer: View {
    @Binding var isOpen: Bool
    /// Beside the content instead of over it: it stays open while the person moves about.
    var docked: Bool
    /// The person has just opened it: VoiceOver goes to its first line.
    var takesFocus: Bool
    var onToggle: () -> Void
    var windowWidth: CGFloat
    @Binding var tab: NanoMuseTab
    var agentName: String
    var currentId: String?
    var mainId: String?
    var onOpenMain: () -> Void
    var onOpenSession: (String) -> Void
    var onNewChat: () -> Void
    @ObservedObject var deviceChats: NanoMuseDeviceConversations
    var deviceChatPrefix: String
    var onPinMain: (String) -> Void
    var onDevices: () -> Void
    var onCoding: () -> Void
    var onConnectors: () -> Void
    var onSystemFiles: () -> Void
    var onSettings: () -> Void

    @ObservedObject private var hub = NanoMuseHub.shared
    @ObservedObject private var sync = NanoMuseSync.shared
    @ObservedObject private var server = NanoMuseServerPlan.shared
    @StateObject private var rename = NanoMuseRenamePrompt()
    @State private var sessions: [ChatSession] = []
    @State private var query = ""
    @StateObject private var search = PuckChatSearch()
    @ObservedObject private var lock = SessionLockStore.shared
    /// A chat found on the server that is being fetched.
    @State private var fetching: String?
    @State private var notFetched = false
    @State private var exported: PuckChatFile?
    @State private var dragOffset: CGFloat = 0
    @State private var deleteCandidate: String?
    @State private var deleteDeviceChat: NanoMuseDeviceConversations.Chat?
    @State private var deviceChatSaveError = false
    /// Reduce Motion on: the panel fades in instead of sliding in from the edge.
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @AccessibilityFocusState private var titleFocused: Bool
    /// Where VoiceOver goes when the menu is closed: what was chosen, else the menu's button.
    @State private var going = PuckPlace.Stop.menu
    /// The agent's name follows Dynamic Type, capped as the header's lines are (NanoMuseHeaderMetrics).
    @ScaledMetric(relativeTo: .title2) private var nameSize: CGFloat = 24

    var body: some View {
        Group {
            if docked {
                panel(width: PuckMenu.width(in: windowWidth, docked: true))
                    .onAppear { opened() }
            } else {
                overContent
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: .sessionDidUpdate).throttle(for: .seconds(1), scheduler: RunLoop.main, latest: true)) { _ in
            if isOpen { refresh() }
        }
    }

    private var overContent: some View {
        let width = PuckMenu.width(in: windowWidth, docked: false)
        return ZStack(alignment: .leading) {
            if isOpen {
                Color.black.opacity(0.35)
                    .ignoresSafeArea()
                    .onTapGesture { close() }
                    .accessibilityHidden(true)
                    .transition(.opacity)
                panel(width: width)
                    .frame(width: width)
                    .offset(x: min(0, dragOffset))
                    // VoiceOver stays in the menu until it closes; the two-finger Z closes it.
                    .accessibilityElement(children: .contain)
                    .accessibilityAddTraits(.isModal)
                    .accessibilityAction(.escape) { close() }
                    .transition(reduceMotion ? .opacity : .move(edge: .leading))
                    .gesture(
                        DragGesture()
                            .onChanged { v in dragOffset = v.translation.width }
                            .onEnded { v in
                                if v.translation.width < -60 { close() }
                                dragOffset = 0
                            }
                    )
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .leading)
        .allowsHitTesting(isOpen)
        .animation(.easeInOut(duration: 0.22), value: isOpen)
        .nmOnChange(of: isOpen) { open in
            if open { opened() } else { PuckPlace.shared.go([going, .menu]) }
        }
    }

    /// The list is fresh and VoiceOver starts at the menu's name.
    private func opened() {
        refresh()
        going = .menu
        guard takesFocus else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { titleFocused = true }
    }

    /// The side chats: everything but the main chat.
    private var sideChats: [ChatSession] { sessions.filter { !$0.isRemote && $0.id != mainId } }
    private var searching: Bool { !query.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    private var filteredDeviceChats: [NanoMuseDeviceConversations.Chat] {
        guard deviceChats.available else { return [] }
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        return deviceChats.chats.filter { chat in
            let isActive = currentId == deviceChatPrefix + chat.id
            let hasContent = !chat.turns.isEmpty || !chat.draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            if !hasContent && !isActive { return false }
            let name = deviceChats.device(for: chat.destination)?.name ?? chat.destination.name
            return q.isEmpty || name.localizedCaseInsensitiveContains(q)
                || chat.turns.contains { $0.prompt.localizedCaseInsensitiveContains(q) || $0.answer?.localizedCaseInsensitiveContains(q) == true }
        }
    }

    private var mainSelected: Bool { currentId == nil || currentId == mainId }

    /// Android: "Off" when the hub is off, "Only this one" when no other device is online, else the count.
    private var devicesLine: String {
        if !hub.enabled { return AppLocalized("Off") }
        if !hub.connected { return AppLocalized("Unknown") }
        let online = hub.others.filter(\.online).count
        if online == 0 { return AppLocalized("Only this one") }
        if online == 1 { return AppLocalized("1 device") }
        return String(format: AppLocalized("%d devices"), online)
    }

    /// Computers online whose runtime can show and steer coding agents (Cursor, Codex, Claude Code).
    private var codingComputers: Int {
        hub.others.filter { $0.online && $0.isComputer && ($0.actions.isEmpty || $0.actions.contains("coding.sessions")) }.count
    }

    /// One plain row of the menu's list.
    private func plain<Row: View>(@ViewBuilder _ row: () -> Row) -> some View {
        row()
            .listRowInsets(EdgeInsets())
            .listRowSeparator(.hidden)
            .listRowBackground(Color.clear)
    }

    private func tabRow(_ item: NanoMuseTab) -> some View {
        PuckMenuRow(title: item == .chat ? AppLocalized("Main chat") : item.title,
                    value: item == .goals && server.waiting > 0 ? server.waitingWords : nil,
                    selected: item == tab && (item != .chat || mainSelected)) {
            NanoMuseTabGlyph(tab: item)
        } action: {
            close(to: item == .chat ? .title : .page)
            if item == .chat { onOpenMain() } else { tab = item }
        }
    }

    private func pageRow(_ title: String, symbol: String, value: String? = nil, open: @escaping () -> Void) -> some View {
        PuckMenuRow(title: title, value: value) { Image(systemName: symbol) } action: {
            close()
            open()
        }
    }

    private func panel(width: CGFloat) -> some View {
                List {
                    plain {
                        HStack(spacing: 0) {
                            if docked {
                                NanoMuseRoundButton(symbol: "equal", label: AppLocalized("Close the side menu"), action: onToggle)
                                    .padding(.leading, 6)
                            }
                            Text(agentName)
                                .font(.system(size: NanoMuseHeaderMetrics.capped(nameSize, base: 24), weight: .bold))
                                .lineLimit(1)
                                .padding(.horizontal, docked ? 6 : 14)
                                .accessibilityAddTraits(.isHeader)
                                .accessibilityFocused($titleFocused)
                        }
                        .padding(.top, docked ? 10 : 14)
                    }
                    if searching {
                        found(width: width)
                    } else {
                        plain { PuckMenuHeading(title: AppLocalized("Tabs")) }
                        ForEach(NanoMuseTab.allCases.filter { $0 != .library }) { item in plain { tabRow(item) } }
                        plain { PuckMenuDivider() }
                        plain { PuckMenuHeading(title: AppLocalized("More")) }
                        plain { tabRow(.library) }
                        plain { pageRow(AppLocalized("Connectors"), symbol: "powerplug", open: onConnectors) }
                        plain { pageRow(AppLocalized("Devices"), symbol: "laptopcomputer.and.iphone", value: devicesLine, open: onDevices) }
                        // Android: the row shows once a computer that can list coding agents is online, with their count.
                        if codingComputers > 0 {
                            plain { pageRow(AppLocalized("Coding agents"), symbol: "terminal", value: "\(codingComputers)", open: onCoding) }
                        }
                        plain { pageRow(AppLocalized("System files"), symbol: "doc.text", open: onSystemFiles) }
                        plain { PuckMenuDivider() }
                        plain { PuckMenuHeading(title: AppLocalized("Side chats")) }
                        if sideChats.isEmpty && filteredDeviceChats.isEmpty {
                            plain {
                                VStack(alignment: .leading, spacing: 6) {
                                    Text(AppLocalized("Start a side chat"))
                                        .font(.body.weight(.medium))
                                    Text(AppLocalized("Side chats are an optional way to keep conversations organised by topic."))
                                        .font(.footnote)
                                        .foregroundStyle(.secondary)
                                }
                                .padding(.horizontal, 14)
                                .padding(.vertical, 8)
                                .accessibilityElement(children: .combine)
                            }
                        }
                        deviceChatRows
                        ForEach(sideChats) { chatRow($0, width: width) { row($0) } }
                    }
                }
                .listStyle(.plain)
                .environment(\.defaultMinListRowHeight, 0)
                .scrollContentBackground(.hidden)
                .safeAreaInset(edge: .bottom, spacing: 0) {
                    PuckMenuFoot(query: $query, onSettings: { close(); onSettings() }, onNewChat: { close(); onNewChat() })
                }
                .nmOnChange(of: query) { search.look(for: $0) }
                .sheet(item: $exported) { MinisShareSheet(url: $0.url) }
                .alert(AppLocalized("The chat could not be fetched from the server."), isPresented: $notFetched) {
                    Button(AppLocalized("OK"), role: .cancel) {}
                }
                .nmRenameAlert(rename)
                .alert(AppLocalized("Delete chat"), isPresented: Binding(get: { deleteCandidate != nil }, set: { if !$0 { deleteCandidate = nil } })) {
                    Button(AppLocalized("Cancel"), role: .cancel) {}
                    Button(AppLocalized("Delete"), role: .destructive) {
                        if let id = deleteCandidate {
                            NanoMuseChatDelete.delete(id)
                            sessions.removeAll { $0.id == id }
                        }
                        deleteCandidate = nil
                    }
                } message: {
                    Text(AppLocalized("The chat and its messages are removed from this device. With sync on, the other devices remove it too."))
                }
        .background(NanoMuseTones.surface.ignoresSafeArea())
        .alert(AppLocalized("Delete chat"), isPresented: Binding(
            get: { deleteDeviceChat != nil }, set: { if !$0 { deleteDeviceChat = nil } }
        ), presenting: deleteDeviceChat) { chat in
            Button(AppLocalized("Cancel"), role: .cancel) {}
            Button(AppLocalized("Delete"), role: .destructive) {
                do {
                    try deviceChats.remove(chat)
                    if currentId == deviceChatPrefix + chat.id { onOpenMain() }
                } catch {
                    deviceChatSaveError = true
                }
            }
        } message: { chat in
            if chat.pending?.state == .unknown {
                Text(AppLocalized("The turn may still be running on the other device. Removing this chat does not stop it, and you will lose this iPhone's saved way to recover its result."))
            } else {
                Text(AppLocalized("This removes the device chat from this iPhone."))
            }
        }
        .alert(AppLocalized("Could not save the device chat."), isPresented: $deviceChatSaveError) {
            Button(AppLocalized("OK"), role: .cancel) {}
        }
    }

    private var deviceChatRows: some View {
        ForEach(filteredDeviceChats) { chat in
            let id = deviceChatPrefix + chat.id
            let name = deviceChats.device(for: chat.destination)?.name ?? chat.destination.name
            Button {
                close(to: .title)
                onOpenSession(id)
            } label: {
                Label {
                    VStack(alignment: .leading, spacing: 3) {
                        Text(chat.turns.isEmpty ? name : chat.title).lineLimit(1)
                        if !chat.turns.isEmpty {
                            Text(name).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                        }
                    }
                } icon: {
                    Image(systemName: chat.destination.symbol)
                }
            }
            .listRowBackground(id == currentId ? NanoMuseTones.fill : Color.clear)
            .contextMenu {
                if chat.pending?.state != .accepted, !deviceChats.sending.contains(chat.id) {
                    Button(role: .destructive) { deleteDeviceChat = chat } label: {
                        Label(AppLocalized("Delete chat"), systemImage: "trash")
                    }
                }
            }
        }
    }

    /// A side chat with its menu. VoiceOver has the menu's entries as actions.
    private func chatRow<Row: View>(_ session: ChatSession, width: CGFloat, @ViewBuilder _ label: (ChatSession) -> Row) -> some View {
        let shown = label(session)
        return Button {
            close(to: .title)
            onOpenSession(session.id)
        } label: {
            shown
        }
        .listRowSeparator(.hidden)
        .listRowBackground(
            RoundedRectangle(cornerRadius: 22, style: .continuous)
                .fill(session.id == currentId ? NanoMuseTones.tabIndicator : Color.clear)
                .padding(.horizontal, 6)
        )
        .contextMenu {
            chatMenu(session)
        } preview: {
            // The default preview lifts the List cell, which the system lays out
            // wider than the drawer; the drawer then clips it at its edge and the
            // chat shows through. An explicit preview does not: the system sets it
            // 16 pt in from the edge, so it is the panel's width less 16 pt each side.
            shown
                .padding(.horizontal, 20)
                .padding(.vertical, 12)
                .frame(width: width - 32, alignment: .leading)
                .background(NanoMuseTones.surface)
        }
        .accessibilityActions { chatMenu(session) }
    }

    @ViewBuilder private func chatMenu(_ session: ChatSession) -> some View {
        let hidden = lock.isVisuallyLocked(session.id)
        Button {
            close(to: .title)
            onPinMain(session.id)
        } label: {
            Label(AppLocalized("Make this the main chat"), systemImage: "house")
        }
        if !hidden {
            Button {
                rename.open(session.id)
            } label: {
                Label(AppLocalized("Rename chat"), systemImage: "pencil")
            }
            Button {
                Task { @MainActor in
                    if let file = await PuckChatSearch.export(session.id) { exported = PuckChatFile(url: file) }
                }
            } label: {
                Label(AppLocalized("Export as text"), systemImage: "square.and.arrow.up")
            }
        }
        if BiometricAuth.isAvailable {
            if lock.canRemoveLock(session.id) {
                Button {
                    Task { @MainActor in await lock.unlockChat(session.id) }
                } label: {
                    Label(AppLocalized("Remove the lock"), systemImage: "lock.open")
                }
            } else {
                Button {
                    Task { @MainActor in await lock.lockChat(session.id) }
                } label: {
                    Label(AppLocalized("Lock chat"), systemImage: "lock")
                }
            }
        }
        Divider()
        Button(role: .destructive) {
            deleteCandidate = session.id
        } label: {
            Label(AppLocalized("Delete chat"), systemImage: "trash")
        }
    }

    // MARK: What was found

    @ViewBuilder private func found(width: CGFloat) -> some View {
        let hits = PuckChatSearch.open(search.hits)
        plain { PuckMenuHeading(title: AppLocalized("Found")) }
        deviceChatRows
        ForEach(hits) { hit in
            if let session = sideChats.first(where: { $0.id == hit.session }) {
                chatRow(session, width: width) { _ in hitRow(hit) }
            } else {
                Button { open(hit) } label: { hitRow(hit) }
                    .disabled(fetching != nil)
                    .listRowSeparator(.hidden)
                    .listRowBackground(Color.clear)
            }
        }
        plain {
            VStack(alignment: .leading, spacing: 6) {
                if search.asking {
                    HStack(spacing: 8) { ProgressView(); Text(AppLocalized("Searching the server…")) }.accessibilityElement(children: .combine)
                } else if hits.isEmpty && filteredDeviceChats.isEmpty {
                    Text(AppLocalized("Nothing found."))
                }
                if search.onlyHere { Text(AppLocalized("The server could not be reached. Only the chats on this iPhone were searched.")) }
                if !sync.sideChats { Text(AppLocalized("Side chats are not synced on this iPhone, so those of your other devices are not searched.")) }
                if sessions.contains(where: { lock.isVisuallyLocked($0.id) }) { Text(AppLocalized("Locked chats are not searched.")) }
            }
            .font(.footnote)
            .foregroundStyle(.secondary)
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
        }
    }

    private func hitRow(_ hit: PuckChatHit) -> some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(hit.isMain ? AppLocalized("Main chat") : hit.title.isEmpty ? AppLocalized("New chat") : hit.title)
                    .font(.body)
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                if !hit.excerpt.isEmpty {
                    Text(hit.excerpt).font(.footnote).foregroundStyle(.secondary).lineLimit(2)
                }
                if hit.session == nil {
                    Text(fetching == hit.id ? AppLocalized("Loading…") : AppLocalized("On the server")).font(.caption2).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 0)
            Text(Self.when(hit.at)).font(.caption2).foregroundStyle(.tertiary)
        }
        .contentShape(Rectangle())
    }

    /// The chat found, on screen. What only the server has of it comes along: before, when the chat is
    /// not here at all, else while it is open.
    private func open(_ hit: PuckChatHit) {
        if let session = hit.session {
            close(to: .title)
            if hit.isMain || session == mainId { onOpenMain() } else { onOpenSession(session) }
            if let cid = hit.cid { Task { @MainActor in _ = try? await PuckChatSearch.bring(cid) } }
            return
        }
        guard let cid = hit.cid, fetching == nil else { return }
        fetching = hit.id
        Task { @MainActor in
            let session = try? await PuckChatSearch.bring(cid)
            fetching = nil
            guard let session else { notFetched = true; return }
            close(to: .title)
            onOpenSession(session)
        }
    }

    @ViewBuilder private func row(_ session: ChatSession) -> some View {
        if lock.isVisuallyLocked(session.id) {
            HStack(spacing: 10) {
                Image(systemName: "lock.fill").foregroundStyle(.secondary).accessibilityHidden(true)
                Text(AppLocalized("Locked chat")).font(.body)
                Spacer(minLength: 0)
                Text(Self.when(session.updatedAt)).font(.caption2).foregroundStyle(.tertiary)
            }
            .contentShape(Rectangle())
        } else {
            openRow(session)
        }
    }

    private func openRow(_ session: ChatSession) -> some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text((session.title?.isEmpty == false ? session.title : nil) ?? AppLocalized("New chat"))
                    .font(.body)
                    .foregroundStyle(.primary)
                    .lineLimit(1)
                // C8: a chat that arrived through sync is an ordinary chat in this list; the
                // device shows under each of its bubbles ("From Pixel 8"), not here.
                if let last = session.lastMessage, !last.isEmpty {
                    Text(last)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
            }
            Spacer(minLength: 0)
            Text(Self.when(session.updatedAt))
                .font(.caption2)
                .foregroundStyle(.tertiary)
        }
        .contentShape(Rectangle())
    }

    private func close(to stop: PuckPlace.Stop = .menu) {
        going = stop
        if !docked { isOpen = false } else if stop != .menu { PuckPlace.shared.go([stop]) }
    }

    private func refresh() {
        Task { @MainActor [self] in
            // C10: the signed-in account's conversations and the unowned ones; another account's stay hidden
            let list = NanoMuseSync.shared.visible(await ChatStore.shared.listSessions())
            sessions = list.sorted { $0.updatedAt > $1.updatedAt }
        }
    }

    private static let relative: RelativeDateTimeFormatter = {
        let f = RelativeDateTimeFormatter()
        f.unitsStyle = .short
        return f
    }()

    static func when(_ date: Date) -> String {
        relative.localizedString(for: date, relativeTo: Date())
    }
}
