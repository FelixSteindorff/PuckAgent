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
}

private struct PuckStripKey: EnvironmentKey {
    static let defaultValue: PuckStrip? = nil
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
/// window with a strip the menu's button keeps its corner.
struct PuckHeaderTools<Leading: View, Trailing: View>: View {
    @ViewBuilder var leading: () -> Leading
    @ViewBuilder var trailing: () -> Trailing
    @Environment(\.puckStrip) private var strip
    @Environment(\.puckMenuBeside) private var menuBeside

    var body: some View {
        if let strip {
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
            HStack(alignment: .top) {
                if !menuBeside { leading().accessibilitySortPriority(PuckReading.menuButton) }
                Spacer(minLength: 0)
                trailing().accessibilitySortPriority(PuckReading.moreButton)
            }
            .padding(.horizontal, 14)
            .padding(.top, 10)
        }
    }
}

// MARK: - The order VoiceOver reads in

/// What comes first for VoiceOver, wherever it stands on the screen: the menu's button, the other
/// header button, the agent, the page or the conversation, the message field, the tabs.
enum PuckReading {
    /// The side menu where it stands beside the content.
    static let menu: Double = 40
    static let menuButton: Double = 30
    static let moreButton: Double = 20
    static let header: Double = 10
    static let content: Double = 5
    static let composer: Double = 0
    static let tabs: Double = -10
    static let floating: Double = -20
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
