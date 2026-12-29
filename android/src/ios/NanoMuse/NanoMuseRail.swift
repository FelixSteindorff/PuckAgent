//
//  NanoMuseRail.swift
//  nanoMuse
//
//  iPhone Duo puts the bars at the side: the system keeps a strip free beside the content for
//  the camera, the status bar and the app's own bars. Its own tab bar moves there by itself, a
//  drawn one has to be put there. The tabs go to the bottom of the strip, as the system's do.
//

import SwiftUI

extension EnvironmentValues {
    /// The side the system wants bars on; nil where they belong at the top and bottom.
    var nmBarEdge: HorizontalEdge? {
        if #available(iOS 27.1, *) { return toolbarVerticalEdge }
        return nil
    }
}

/// Lays `bar` into the free strip at `edge`, over the content's side safe area.
struct NanoMuseRail<Bar: View>: View {
    var edge: HorizontalEdge
    @ViewBuilder var bar: () -> Bar
    /// Used when the system keeps no strip free, so the tabs are never lost.
    static var minimumWidth: CGFloat { 72 }

    var body: some View {
        GeometryReader { geo in
            let inset = edge == .trailing ? geo.safeAreaInsets.trailing : geo.safeAreaInsets.leading
            bar()
                .frame(width: max(inset, Self.minimumWidth))
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: edge == .trailing ? .bottomTrailing : .bottomLeading)
                .ignoresSafeArea(.container, edges: .horizontal)
        }
    }
}

/// VoiceOver calls the glyphs tabs and counts them ("Tab, 1 of 5").
struct NanoMuseTabBarTrait: ViewModifier {
    func body(content: Content) -> some View {
        if #available(iOS 17.0, *) { content.accessibilityAddTraits(.isTabBar) } else { content }
    }
}
