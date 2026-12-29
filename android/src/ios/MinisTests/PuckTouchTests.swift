import XCTest
@testable import Minis

/// What a finger finds with VoiceOver on: what stands in front, not the list behind it.
@MainActor
final class PuckTouchTests: XCTestCase {
    private final class Asked: UIView {}
    /// The app the tests run in has things in front of its own.
    private let front = PuckFront()

    private func element(_ label: String, _ frame: CGRect, in view: UIView) -> UIAccessibilityElement {
        let element = UIAccessibilityElement(accessibilityContainer: view)
        element.accessibilityLabel = label
        element.accessibilityFrame = frame
        return element
    }

    override func tearDown() async throws { PuckFront.shared.set("test", nil) }

    func testWhatIsReadLastWinsWhereSomethingStandsInFront() {
        let root = UIView(frame: CGRect(x: 0, y: 0, width: 400, height: 600))
        let row = element("row", CGRect(x: 0, y: 480, width: 400, height: 80), in: root)
        let send = element("send", CGRect(x: 340, y: 500, width: 40, height: 40), in: root)
        root.accessibilityElements = [row, send]
        XCTAssertNil(front.element(at: CGPoint(x: 350, y: 510), in: root), "nothing says it stands in front")
        front.set("test", CGRect(x: 0, y: 490, width: 400, height: 110))
        XCTAssertEqual(front.element(at: CGPoint(x: 350, y: 510), in: root), send)
        XCTAssertEqual(front.element(at: CGPoint(x: 10, y: 510), in: root), row)
        XCTAssertNil(front.element(at: CGPoint(x: 350, y: 485), in: root), "outside: the system's own answer")
        XCTAssertNil(front.element(at: CGPoint(x: 350, y: 595), in: root))
    }

    func testHiddenLayersAreNotFound() {
        let root = UIView(frame: CGRect(x: 0, y: 0, width: 400, height: 600))
        let page = UIView(frame: root.bounds), hidden = UIView(frame: root.bounds)
        root.addSubview(page)
        root.addSubview(hidden)
        let card = element("card", root.bounds, in: page)
        page.accessibilityElements = [card]
        hidden.accessibilityElements = [element("send", root.bounds, in: hidden)]
        hidden.accessibilityElementsHidden = true
        front.set("test", root.bounds)
        XCTAssertEqual(front.element(at: CGPoint(x: 9, y: 9), in: root), card)
    }

    func testTheOutermostViewAsksInFrontFirst() throws {
        guard #available(iOS 18.0, *) else { throw XCTSkip("iOS 18") }
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        let window = UIWindow(windowScene: scene)
        let controller = UIViewController()
        controller.view = Asked(frame: window.bounds)
        window.rootViewController = controller
        window.isHidden = false
        let send = element("send", CGRect(x: 0, y: 500, width: window.bounds.width, height: 100), in: controller.view)
        controller.view.accessibilityElements = [element("list", window.bounds, in: controller.view), send]
        PuckFront.shared.watch(window)
        PuckFront.shared.watch(window)
        PuckFront.shared.set("test", send.accessibilityFrame)
        let found = controller.view.accessibilityHitTest(CGPoint(x: 9, y: 550), event: nil) as? NSObject
        XCTAssertEqual(found?.accessibilityLabel, "send")
    }
}
