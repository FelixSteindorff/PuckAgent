//
//  PuckPlace.swift
//  Puck
//
//  Where VoiceOver goes when what it stood on is gone, or another chat was chosen: after a call,
//  after the side menu, after a change of the chat. The places have names (`accessibilityIdentifier`)
//  and are looked for when they are wanted, so nobody has to hold on to a view. Whoever stands
//  somewhere else is left there. The conversation has its own rules for its messages (PuckReader).
//

import SwiftUI
import UIKit

@MainActor
final class PuckPlace {
    static let shared = PuckPlace()

    enum Stop: String {
        case menu = "puck.menu"
        /// The agent's name in the main chat and over the rooms, the chat's name in a side chat.
        case title = "puck.title"
        /// What a room begins with: the first thing after the agent's name.
        case page = "puck.page"
        case call = "puck.call"
        // The bar of a call.
        case hangUp = "puck.bar.hangup"
        case mute = "puck.bar.mute"
        case proof = "puck.bar.proof"
        case yes = "puck.bar.yes"
        case no = "puck.bar.no"
        case state = "puck.bar.state"
        case reason = "puck.bar.reason"
        case close = "puck.bar.close"

        var inBar: Bool { rawValue.hasPrefix("puck.bar.") }
    }

    /// The stop of the call's bar VoiceOver is at.
    private(set) var inBar: Stop?
    /// Where it was before it came to the bar.
    private weak var before: NSObject?
    private var trip: Task<Void, Never>?
    private var watcher: NSObjectProtocol?

    /// How the place is moved, and in what is looked for it; the tests listen and look elsewhere.
    var move: (NSObject) -> Void = { UIAccessibility.post(notification: .layoutChanged, argument: $0) }
    var root: () -> UIViewController? = {
        UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first { $0.activationState == .foregroundActive }?.keyWindow?.rootViewController
    }

    private init() {
        watcher = NotificationCenter.default.addObserver(forName: UIAccessibility.elementFocusedNotification, object: nil, queue: nil) { note in
            let new = note.userInfo?[UIAccessibility.focusedElementUserInfoKey] as? NSObject
            MainActor.assumeIsolated { PuckPlace.shared.went(to: new) }
        }
    }

    func went(to element: NSObject?) {
        guard let element else { return }
        inBar = Self.name(of: element).flatMap(Stop.init).flatMap { $0.inBar ? $0 : nil }
        if inBar == nil { before = element }
    }

    // MARK: The bar of a call

    /// A call ends. When a reason stays in the bar, whoever stood there is taken to it.
    private(set) var toTheReason = false

    func callEnds(stays: Bool) {
        toTheReason = stays && inBar != nil
        if !stays { barGoes() }
    }

    /// The bar goes. Whoever stood in it is back where they were before, or at the button for a call.
    func barGoes() {
        guard inBar != nil else { return }
        inBar = nil
        go([.call, .title], back: before)
    }

    /// One of its buttons is gone. Not on to *Hang up*: the next double tap would end the call.
    func barLost(_ stops: Stop...) {
        guard let inBar, stops.contains(inBar) else { return }
        go([.state])
    }

    // MARK: Going there

    /// The first of them that is there; `back` before all. A page that lies over everything keeps the
    /// place, unless it is on its way out and `waits`.
    func go(_ stops: [Stop], back: NSObject? = nil, waits: Bool = false) {
        trip?.cancel()
        guard NanoMuseVoiceOver.shared.running else { return }
        trip = Task { @MainActor [weak self, weak back] in
            for turn in 0..<8 {
                // what was opened or closed has to stand first
                do { try await Task.sleep(nanoseconds: turn == 0 ? 500_000_000 : 250_000_000) } catch { return }
                guard let self, let root = root(), !SessionLockStore.shared.appIsLocked else { return }
                if root.presentedViewController != nil {
                    if waits { continue }
                    return
                }
                let all = Self.leaves(root.view)
                guard let target = all.first(where: { $0 === back })
                    ?? stops.lazy.compactMap({ Self.find($0, in: all) ?? ($0 == .title ? Self.barTitle(in: root.view) : nil) }).first else { continue }
                // there already, so that it is not read twice
                if UIAccessibility.focusedElement(using: .notificationVoiceOver) as? NSObject !== target { move(target) }
                return
            }
        }
    }

    static func find(_ stop: Stop, in all: [NSObject]) -> NSObject? {
        guard stop == .page else { return all.first { name(of: $0) == stop.rawValue } }
        guard let title = all.firstIndex(where: { name(of: $0) == Stop.title.rawValue }) else { return nil }
        return all.dropFirst(title + 1).first { name(of: $0)?.hasPrefix("puck.") != true }
    }

    /// A side chat has the system's bar, which drops the name given to what stands in its middle.
    static func barTitle(in view: UIView) -> NSObject? {
        if view.isHidden || view.accessibilityElementsHidden { return nil }
        if view is UINavigationBar { return leaves(view).first { name(of: $0) == nil && !($0 is UIControl) } }
        return view.subviews.lazy.compactMap(barTitle).first
    }

    static func name(of element: NSObject) -> String? {
        let ask = NSSelectorFromString("accessibilityIdentifier")
        guard element.responds(to: ask) else { return nil }
        return element.perform(ask)?.takeUnretainedValue() as? String
    }

    /// What VoiceOver can stand on, in its order.
    static func leaves(_ object: NSObject, _ depth: Int = 0) -> [NSObject] {
        if depth > 90 || object.accessibilityElementsHidden { return [] }
        if let view = object as? UIView, view.isHidden || view.alpha < 0.01 { return [] }
        if object.isAccessibilityElement { return [object] }
        return PuckFront.children(of: object).flatMap { leaves($0, depth + 1) }
    }
}

extension View {
    func puckPlace(_ stop: PuckPlace.Stop) -> some View { accessibilityIdentifier(stop.rawValue) }
}
