import SwiftUI
import XCTest
@testable import Minis

/// The bar of a player: where the recording is, in words, and moved by a swipe.
@MainActor
final class PuckAudioTests: XCTestCase {
    private var window: UIWindow?

    override func setUp() async throws { XCTAssertTrue(AccessibilityOn.ready) }
    override func tearDown() async throws { window?.isHidden = true; window = nil }

    private func adjustable(_ view: UIView) -> NSObject? {
        func walk(_ object: NSObject, _ depth: Int) -> NSObject? {
            if depth > 60 { return nil }
            if object.isAccessibilityElement { return object.accessibilityTraits.contains(.adjustable) ? object : nil }
            var children = object.accessibilityElements?.compactMap { $0 as? NSObject } ?? []
            if children.isEmpty { children = (object as? UIView)?.subviews ?? [] }
            for child in children { if let found = walk(child, depth + 1) { return found } }
            return nil
        }
        return walk(view, 0)
    }

    func testTheBarSaysWhereItIsAndMovesTenSeconds() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        var went: [TimeInterval] = []
        let window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: Color.red.frame(width: 200, height: 14)
            .modifier(PuckAudioPlace(time: 35.4, duration: 200) { went.append($0) }))
        window.isHidden = false
        self.window = window
        for _ in 0..<5 { try await Task.sleep(nanoseconds: 60_000_000); window.layoutIfNeeded() }
        let bar = try XCTUnwrap(adjustable(window))
        XCTAssertEqual(bar.accessibilityLabel, AppLocalized("Playback position"))
        XCTAssertEqual(bar.accessibilityValue, String(format: AppLocalized("%1$@ of %2$@"), PuckSteps.duration(35), PuckSteps.duration(200)))
        bar.accessibilityIncrement()
        bar.accessibilityDecrement()
        XCTAssertEqual(went.map { $0.rounded() }, [45, 25])
    }

    func testTheEndsHold() {
        XCTAssertFalse(PuckAudio.place(0, of: 0).isEmpty)
        XCTAssertFalse(PuckAudio.place(.nan, of: .infinity).isEmpty)
        XCTAssertTrue(PuckAudio.place(0, of: 60).contains("0"))
    }
}
