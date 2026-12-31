//
//  PuckLook.swift
//  Puck
//
//  The pieces the shell is laid out with: the round buttons in the strip an iPhone Duo keeps
//  free at its side, and the rows, headings and foot of the side menu.
//

import SwiftUI
import UIKit

// MARK: - The strip at the side

/// The strip beside the content where the system wants an app's bars (iPhone Duo).
struct PuckStrip: Equatable {
    var edge: HorizontalEdge
    var width: CGFloat
    /// Where the strip is free, under the clock and the camera.
    var top: CGFloat
    /// What the camera takes at the strip's lower end, over the bottom safe area (phone turned
    /// the other way round).
    var bottom: CGFloat = 0
    /// The free length between the two.
    var length: CGFloat = .infinity
    /// Room for the side menu beside the content (unfolded): its button stands at the content's
    /// top left, on the side the menu comes from, and only the other one stays in the strip.
    var wide = false

    /// The height of one tab, so the two header buttons and the five tabs fit under each other.
    func tabHeight(_ full: CGFloat, tabs: Int) -> CGFloat {
        min(full, max(34, ((length - 104) / CGFloat(tabs)).rounded(.down)))
    }

    /// What is left between the header's buttons and the tabs, from the strip's own top; nil when
    /// that is too little for a button.
    func gap(tabs: Int) -> ClosedRange<CGFloat>? {
        let from = top + (wide ? 48 : 96) + 8
        let to = top + length - CGFloat(tabs) * tabHeight(NanoMuseBottomBar.columnTabSize.height, tabs: tabs)
            - 2 * NanoMuseBottomBar.pillPadding - NanoMuseBottomBar.bottomGap - 8
        return to - from >= 40 ? from...to : nil
    }
}

/// The room left in the strip, in the window. The button that reads replies aloud stands there: it
/// belongs to the app, not to a page, and over a page it covered the menus at the end of the rows.
@MainActor
final class PuckStripRoom: ObservableObject {
    static let shared = PuckStripRoom()
    @Published private(set) var free: CGRect?

    private var wanted: CGRect?

    /// On the next turn of the run loop: the shell measures while the views are being updated, and a
    /// change published right then left the button's view standing still, over the send button.
    func set(_ rect: CGRect?) {
        wanted = rect
        DispatchQueue.main.async { [self] in
            if free != wanted { free = wanted }
        }
    }

    /// How far a button of `size` resting at `frame` has to move to stand at the upper end of the
    /// room, where the keyboard does not reach.
    nonisolated static func move(_ frame: CGRect, to free: CGRect?) -> CGSize? {
        guard let free, frame.width <= free.width, frame.height <= free.height else { return nil }
        return CGSize(width: free.midX - frame.midX, height: free.minY - frame.minY)
    }
}

private struct PuckStripKey: EnvironmentKey {
    static let defaultValue: PuckStrip? = nil
}

private struct PuckCallChatKey: EnvironmentKey {
    static let defaultValue: String? = nil
}

private struct PuckMenuBesideKey: EnvironmentKey {
    static let defaultValue = false
}

extension EnvironmentValues {
    /// nil on every device without the strip: the buttons stay in the corners.
    var puckStrip: PuckStrip? {
        get { self[PuckStripKey.self] }
        set { self[PuckStripKey.self] = newValue }
    }

    /// The chat a header's button calls in; nil where there is none, as in an empty draft.
    var puckCallChat: String? {
        get { self[PuckCallChatKey.self] }
        set { self[PuckCallChatKey.self] = newValue }
    }

    /// The side menu stands beside the content and has the button that closes it; the header's own
    /// button is not drawn then.
    var puckMenuBeside: Bool {
        get { self[PuckMenuBesideKey.self] }
        set { self[PuckMenuBesideKey.self] = newValue }
    }
}

/// What the system occupies at the two ends of the strip, measured from the window's edges.
struct PuckStripEnds: Equatable {
    var top: CGFloat = 0
    var bottom: CGFloat = 0
}

/// Measures the clock and the camera in the strip, behind a view that fills the window.
struct PuckStripProbe: UIViewRepresentable {
    var onEnds: (PuckStripEnds) -> Void

    func makeUIView(context: Context) -> Probe {
        let view = Probe()
        view.isUserInteractionEnabled = false
        view.isAccessibilityElement = false
        view.onEnds = onEnds
        return view
    }

    func updateUIView(_ view: Probe, context: Context) { view.onEnds = onEnds }

    final class Probe: UIView {
        var onEnds: ((PuckStripEnds) -> Void)?
        private var last: PuckStripEnds?

        override func didMoveToWindow() {
            super.didMoveToWindow()
            if let window { PuckFront.shared.watch(window) }
        }

        override func layoutSubviews() {
            super.layoutSubviews()
            var ends = PuckStripEnds()
            if #available(iOS 27.1, *) {
                for region in reservedRegions(kind: .occlusion) {
                    if region.frame.midY < bounds.midY {
                        ends.top = max(ends.top, region.frame.maxY)
                    } else {
                        ends.bottom = max(ends.bottom, bounds.maxY - region.frame.minY)
                    }
                }
            }
            guard ends != last else { return }
            last = ends
            DispatchQueue.main.async { [weak self] in self?.onEnds?(ends) }
        }
    }
}

/// A header's two buttons: in the top corners, or one under the other in the strip. On a wide
/// window with a strip the menu's button keeps its corner. In a chat the button for a call stands
/// before *More*; the strip has no room for a third one, there it stands beside the strip.
struct PuckHeaderTools<Leading: View, Trailing: View>: View {
    @ViewBuilder var leading: () -> Leading
    @ViewBuilder var trailing: () -> Trailing
    @Environment(\.puckStrip) private var strip
    @Environment(\.puckMenuBeside) private var menuBeside
    @Environment(\.puckCallChat) private var callChat

    var body: some View {
        if let strip {
            PuckCallButton(session: callChat)
                .padding(.horizontal, 14)
                .padding(.top, 10)
                .frame(maxWidth: .infinity, alignment: strip.edge == .trailing ? .trailing : .leading)
                .accessibilitySortPriority(PuckReading.callButton)
            if strip.wide, !menuBeside {
                leading()
                    .padding(.leading, 14)
                    .padding(.top, 10)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .accessibilitySortPriority(PuckReading.menuButton)
            }
            VStack(spacing: 0) {
                if !strip.wide { leading().accessibilitySortPriority(PuckReading.menuButton) }
                trailing().accessibilitySortPriority(PuckReading.moreButton)
            }
            .frame(width: strip.width)
            .offset(x: strip.edge == .trailing ? strip.width : -strip.width, y: strip.top)
            .frame(maxWidth: .infinity, alignment: strip.edge == .trailing ? .trailing : .leading)
            .frame(height: 0, alignment: .top)
        } else {
            HStack(alignment: .top, spacing: 0) {
                if !menuBeside { leading().accessibilitySortPriority(PuckReading.menuButton) }
                Spacer(minLength: 0)
                PuckCallButton(session: callChat).accessibilitySortPriority(PuckReading.callButton)
                trailing().accessibilitySortPriority(PuckReading.moreButton)
            }
            .padding(.horizontal, 14)
            .padding(.top, 10)
        }
    }
}

// MARK: - The order VoiceOver reads in

/// What comes first for VoiceOver, wherever it stands on the screen: the menu's button, the other
/// header button, the agent, the page or the conversation, the message field, the tabs, the player.
enum PuckReading {
    /// A running call stands before everything else, so that *Hang up* is found at once.
    static let call: Double = 50
    /// The side menu where it stands beside the content.
    static let menu: Double = 40
    static let menuButton: Double = 30
    static let callButton: Double = 25
    static let moreButton: Double = 20
    static let header: Double = 10
    static let content: Double = 5
    static let composer: Double = 0
    static let tabs: Double = -10
    static let floating: Double = -20

    // Among themselves, in the message field's group: the field, what is attached, then the buttons.
    static let field: Double = 2
    static let attached: Double = 1
}

/// One group for VoiceOver with its place in the order; one link in a view's type, not two.
struct PuckReadingGroup: ViewModifier {
    var priority: Double = 0

    func body(content: Content) -> some View {
        content
            .accessibilityElement(children: .contain)
            .accessibilitySortPriority(priority)
    }
}

// MARK: - The chat behind the menu

/// The chat is hidden from VoiceOver while the menu covers it. `accessibilityHidden` does not do for
/// that: SwiftUI passes it on to the UIKit view of the NavigationStack and does not always take it back.
/// After the menu had closed the chat was on the screen and VoiceOver found nothing in it. So the view
/// is told directly.
@MainActor
enum PuckHiddenChat {
    private static var wanted = false

    static func settle(hidden: Bool) {
        wanted = hidden
        // Once after SwiftUI's own pass, once after the menu has slid away.
        for delay in [0, 0.4] {
            DispatchQueue.main.asyncAfter(deadline: .now() + delay) { apply() }
        }
    }

    private static func apply() {
        for scene in UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene }) {
            for window in scene.windows {
                guard let stack = stack(under: window.rootViewController), stack.view.accessibilityElementsHidden != wanted
                else { continue }
                stack.view.accessibilityElementsHidden = wanted
                UIAccessibility.post(notification: .layoutChanged, argument: nil)
            }
        }
    }

    /// The chat's stack: the first one in the window itself. Sheets are presented, not children.
    static func stack(under root: UIViewController?) -> UINavigationController? {
        guard let root else { return nil }
        if let found = root as? UINavigationController { return found }
        for child in root.children {
            if let found = stack(under: child) { return found }
        }
        return nil
    }
}

// MARK: - What a finger finds

/// With VoiceOver on, a finger finds what is read first, not what lies on top, as soon as a UIKit
/// view is among SwiftUI's: the message list answered where the message field, the tabs or the
/// read-aloud button stand over it, and VoiceOver said nothing there. So what stands in front says
/// where it is (`PuckInFront`), and the app's outermost view asks there first.
@MainActor
final class PuckFront {
    static let shared = PuckFront()
    /// name → frame in the window.
    private(set) var frames: [String: CGRect] = [:]

    func set(_ name: String, _ frame: CGRect?) { frames[name] = frame }

    func covers(_ point: CGPoint) -> Bool { frames.values.contains { $0.contains(point) } }

    /// The element in front at a point of the window. What stands in front is read after what is
    /// behind it (`PuckReading`), so it is the last one there in reading order.
    func element(at point: CGPoint, in root: UIView) -> NSObject? {
        guard covers(point) else { return nil }
        return Self.last(at: root.window.map { $0.convert(point, to: $0.screen.coordinateSpace) } ?? point, in: root, depth: 0)
    }

    static func last(at point: CGPoint, in object: NSObject, depth: Int) -> NSObject? {
        if object.accessibilityElementsHidden || depth > 90 { return nil }
        if let view = object as? UIView, view.isHidden || view.alpha < 0.01 { return nil }
        if object.isAccessibilityElement { return object.accessibilityFrame.contains(point) ? object : nil }
        for child in children(of: object).reversed() {
            if let found = last(at: point, in: child, depth: depth + 1) { return found }
        }
        return nil
    }

    private static func children(of object: NSObject) -> [NSObject] {
        if let elements = object.accessibilityElements { return elements.compactMap { $0 as? NSObject } }
        let count = object.accessibilityElementCount()
        if count != NSNotFound, count > 0 { return (0..<count).compactMap { object.accessibilityElement(at: $0) as? NSObject } }
        return (object as? UIView)?.subviews ?? []
    }

    // The outermost view is SwiftUI's own, so the question is added to its class at run time.
    private static var asked = Set<ObjectIdentifier>()

    /// `accessibilityHitTest(_:event:)` of the window's outermost view looks in front first.
    func watch(_ window: UIWindow) {
        guard #available(iOS 18.0, *), let root = window.rootViewController?.view, let type = object_getClass(root),
              Self.asked.insert(ObjectIdentifier(type)).inserted else { return }
        typealias Ask = @convention(c) (AnyObject, Selector, CGPoint, UIEvent?) -> Any?
        let selector = #selector(NSObject.accessibilityHitTest(_:event:))
        guard let method = class_getInstanceMethod(type, selector) else { return }
        let before = unsafeBitCast(method_getImplementation(method), to: Ask.self)
        let block: @convention(block) (UIView, CGPoint, UIEvent?) -> Any? = { view, point, event in
            let place = view.convert(point, to: nil)
            return PuckFront.shared.element(at: place, in: view) ?? PuckReaderView.found(at: place, under: view) ?? before(view, selector, point, event)
        }
        // added to this class alone; only one of its own is replaced
        let new = imp_implementationWithBlock(block)
        if !class_addMethod(type, selector, new, method_getTypeEncoding(method)) { method_setImplementation(method, new) }
    }
}

/// On a view that stands over the page; `shown` is false while it is faded out.
struct PuckInFront: ViewModifier {
    var name: String
    var shown = true
    @State private var frame = CGRect.zero

    func body(content: Content) -> some View {
        content
            .onGeometryChange(for: CGRect.self) { $0.frame(in: .global) } action: {
                frame = $0
                PuckFront.shared.set(name, shown ? $0 : nil)
            }
            .nmOnChange(of: shown) { PuckFront.shared.set(name, $0 ? frame : nil) }
            .onAppear { if shown, !frame.isEmpty { PuckFront.shared.set(name, frame) } }
            .onDisappear { PuckFront.shared.set(name, nil) }
    }
}

/// Takes the chat off the screen while a room is shown, without taking it down: a stream goes on
/// and the place in the conversation stays. The chat is a navigation stack, a UIKit view that
/// SwiftUI's own `opacity` and `accessibilityHidden` leave in VoiceOver's reach, so VoiceOver went
/// through the hidden chat before it came to the room.
@MainActor
final class PuckChatCurtain: ObservableObject {
    private weak var stack: UINavigationController?
    private var closed = false

    func found(_ controller: UINavigationController?) {
        guard let controller else { return }
        stack = controller
        apply()
    }

    func set(closed: Bool) {
        self.closed = closed
        apply()
    }

    private func apply() {
        guard let view = stack?.view else { return }
        if closed { view.endEditing(true) }
        view.isHidden = closed
        view.accessibilityElementsHidden = closed
    }
}

/// Finds the navigation stack it stands in, for `PuckChatCurtain`.
struct PuckStackFinder: UIViewControllerRepresentable {
    var onFound: (UINavigationController?) -> Void

    func makeUIViewController(context: Context) -> Finder {
        let finder = Finder()
        finder.onFound = onFound
        return finder
    }

    func updateUIViewController(_ finder: Finder, context: Context) { finder.onFound = onFound }

    final class Finder: UIViewController {
        var onFound: ((UINavigationController?) -> Void)?

        override func loadView() {
            view = UIView()
            view.isUserInteractionEnabled = false
            view.isAccessibilityElement = false
        }

        override func didMove(toParent parent: UIViewController?) {
            super.didMove(toParent: parent)
            onFound?(navigationController)
        }

        override func viewWillAppear(_ animated: Bool) {
            super.viewWillAppear(animated)
            onFound?(navigationController)
        }
    }
}

// MARK: - The side menu

/// How the side menu stands: over the content, or beside it where there is room for both.
enum PuckMenu {
    /// From this window width on the menu stands beside the content.
    static let dockFrom: CGFloat = 600

    static func width(in window: CGFloat, docked: Bool) -> CGFloat {
        docked ? min(320, max(212, window * 0.315)) : min(320, window * 0.82)
    }
}

/// A heading over a group of rows.
struct PuckMenuHeading: View {
    var title: String

    var body: some View {
        Text(title)
            .font(.footnote.weight(.medium))
            .textCase(.uppercase)
            .foregroundStyle(.secondary)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 14)
            .padding(.top, 14)
            .padding(.bottom, 4)
            // read as a word, not letter by letter
            .accessibilityLabel(Text(title))
            .accessibilityAddTraits(.isHeader)
    }
}

/// The line between two groups of rows.
struct PuckMenuDivider: View {
    var body: some View {
        NanoMuseTones.hairline
            .frame(height: 1)
            .padding(.horizontal, 14)
            .padding(.top, 12)
            .accessibilityHidden(true)
    }
}

/// A row: a glyph, a title, an optional value; the one on screen stands on a grey capsule.
struct PuckMenuRow<Glyph: View>: View {
    var title: String
    var value: String?
    var selected = false
    @ViewBuilder var glyph: () -> Glyph
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 10) {
                glyph()
                    .font(.system(size: 17))
                    .frame(width: 24, height: 24)
                    .accessibilityHidden(true)
                Text(title)
                    .font(.body.weight(.medium))
                    .multilineTextAlignment(.leading)
                Spacer(minLength: 4)
                if let value {
                    Text(value)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
            .foregroundStyle(.primary)
            .padding(.horizontal, 10)
            .padding(.vertical, 7)
            .frame(minHeight: 44)
            .background(selected ? NanoMuseTones.tabIndicator : Color.clear, in: RoundedRectangle(cornerRadius: 22, style: .continuous))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .padding(.horizontal, 6)
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(selected ? .isSelected : [])
    }
}

/// The foot of the menu, floating over the rows: settings, search, new chat.
struct PuckMenuFoot: View {
    @Binding var query: String
    var onSettings: () -> Void
    var onNewChat: () -> Void

    var body: some View {
        HStack(spacing: 2) {
            NanoMuseRoundButton(symbol: "gearshape", label: AppLocalized("Settings"), size: 38, action: onSettings)
            TextField(AppLocalized("Search"), text: $query)
                .font(.body)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .submitLabel(.search)
                .padding(.horizontal, 14)
                .frame(minHeight: 38)
                .background {
                    Capsule().fill(.ultraThinMaterial)
                    Capsule().fill(NanoMuseTones.surface.opacity(0.55))
                }
                .overlay(Capsule().strokeBorder(NanoMuseTones.hairline, lineWidth: 1))
                .accessibilityLabel(Text(AppLocalized("Search chats")))
            NanoMuseRoundButton(symbol: "square.and.pencil", label: AppLocalized("New side chat"), size: 38, action: onNewChat)
        }
        .padding(.horizontal, 6)
        .padding(.vertical, 6)
        .background {
            LinearGradient(colors: [NanoMuseTones.surface.opacity(0), NanoMuseTones.surface], startPoint: .top, endPoint: .bottom)
                .ignoresSafeArea()
                .allowsHitTesting(false)
        }
    }
}
