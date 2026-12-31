import Foundation

/// SwiftUI builds its accessibility elements only once somebody asks for them the way VoiceOver
/// does. In the tests nobody does, so they switch on what UI automation uses.
enum AccessibilityOn {
    static let ready: Bool = {
        let root = ProcessInfo.processInfo.environment["IPHONE_SIMULATOR_ROOT"] ?? ""
        guard let library = dlopen(root + "/usr/lib/libAccessibility.dylib", RTLD_NOW),
              let symbol = dlsym(library, "_AXSSetAutomationEnabled") else { return false }
        typealias Switch = @convention(c) (Int32) -> Void
        unsafeBitCast(symbol, to: Switch.self)(1)
        return true
    }()
}
