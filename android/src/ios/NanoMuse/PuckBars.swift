//
//  PuckBars.swift
//  nanoMuse
//
//  Two things no form should have to think about: its buttons stay in reach, and the line being
//  written stays above the keyboard.
//

import SwiftUI
import UIKit

/// On a closed iPhone Duo the system lets the bar of a sheet scroll away with the content, and in
/// landscape every bar shrinks away. Cancel and Save were gone as soon as somebody wrote in the
/// lower half of a form. The bars stay; a screen that asks for something else still gets it.
@MainActor
enum PuckBars {
    private static var installed = false

    /// Once at launch. There is no appearance setting for this, and SwiftUI writes its own answer
    /// into the item whenever a screen changes, so it is asked for where the bar is laid out.
    static func install() {
        guard !installed, #available(iOS 27.0, *) else { return }
        installed = true
        let selector = #selector(UIView.layoutSubviews)
        guard let method = class_getInstanceMethod(UINavigationBar.self, selector) else { return }
        typealias Layout = @convention(c) (UINavigationBar, Selector) -> Void
        let before = unsafeBitCast(method_getImplementation(method), to: Layout.self)
        let block: @convention(block) (UINavigationBar) -> Void = { bar in
            for item in bar.items ?? [] { stay(item) }
            before(bar, selector)
        }
        let new = imp_implementationWithBlock(block)
        if !class_addMethod(UINavigationBar.self, selector, new, method_getTypeEncoding(method)) {
            method_setImplementation(method, new)
        }
    }

    @available(iOS 27.0, *)
    static func stay(_ item: UINavigationItem) {
        guard item.navigationBarMinimization.minimizationBehavior == .automatic else { return }
        item.navigationBarMinimization.minimizationBehavior = .never
    }
}

/// SwiftUI scrolls a text editor in a form into view once, when it gets the keyboard, and not
/// again while the text grows, so the line being written went under the keyboard.
@MainActor
final class PuckCaret {
    static let shared = PuckCaret()
    private var keyboard = CGRect.null
    private var watching = false

    func install() {
        guard !watching else { return }
        watching = true
        let center = NotificationCenter.default
        for name in [UIResponder.keyboardDidShowNotification, UIResponder.keyboardDidChangeFrameNotification] {
            center.addObserver(forName: name, object: nil, queue: .main) { note in
                let frame = note.userInfo?[UIResponder.keyboardFrameEndUserInfoKey] as? CGRect
                MainActor.assumeIsolated {
                    PuckCaret.shared.keyboard = frame ?? .null
                    PuckCaret.shared.follow(PuckCaret.shared.writing)
                }
            }
        }
        center.addObserver(forName: UIResponder.keyboardWillHideNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated { PuckCaret.shared.keyboard = .null }
        }
        for name in [UITextView.textDidBeginEditingNotification, UITextView.textDidChangeNotification] {
            center.addObserver(forName: name, object: nil, queue: .main) { note in
                let view = note.object as? UITextView
                MainActor.assumeIsolated {
                    PuckCaret.shared.writing = view
                    // the editor grows with the next layout
                    DispatchQueue.main.async { PuckCaret.shared.follow(view) }
                }
            }
        }
    }

    private weak var writing: UITextView?

    private func follow(_ text: UITextView?) {
        guard let text, text.isFirstResponder, !text.isScrollEnabled || text.contentSize.height <= text.bounds.height + 1,
              let window = text.window, !keyboard.isNull,
              let end = text.selectedTextRange?.end, let page = Self.page(around: text) else { return }
        let caret = text.convert(text.caretRect(for: end), to: window)
        let covered = window.convert(keyboard, from: window.screen.coordinateSpace)
        guard let by = Self.shift(caret: caret, page: page.convert(page.bounds, to: window), keyboard: covered) else { return }
        page.setContentOffset(CGPoint(x: page.contentOffset.x, y: page.contentOffset.y + by), animated: false)
    }

    /// How far to scroll so that the caret stands above the keyboard; nil when it does already.
    nonisolated static func shift(caret: CGRect, page: CGRect, keyboard: CGRect) -> CGFloat? {
        guard caret.height.isFinite, caret.maxY.isFinite, keyboard.intersects(page) else { return nil }
        let below = caret.maxY + 12 - keyboard.minY
        return below > 0 ? below : nil
    }

    private static func page(around view: UIView) -> UIScrollView? {
        var next = view.superview
        while let here = next {
            if let scroll = here as? UIScrollView, scroll.isScrollEnabled { return scroll }
            next = here.superview
        }
        return nil
    }
}

// MARK: - Half a sheet

/// Half the screen, as `.medium`, but the whole one where half would leave the buttons under the edge:
/// the iPhone Duo closed is 678 points tall, and the question whether a step may run had its answers
/// below the fold.
struct PuckHalf: CustomPresentationDetent {
    static let short: CGFloat = 700

    static func height(in context: Context) -> CGFloat? { height(of: context.maxDetentValue) }

    static func height(of room: CGFloat) -> CGFloat { room < short ? room : room / 2 }
}

extension PresentationDetent {
    static let puckHalf = PresentationDetent.custom(PuckHalf.self)
}
