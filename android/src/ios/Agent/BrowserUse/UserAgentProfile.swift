import CoreGraphics
import Foundation

// nanoMuse: the actions of the phone's own agent stood here; the browser a person opens keeps its name towards websites.

enum UserAgentProfile: String {
    case mobileSafari = "mobile_safari"
    case desktopSafari = "desktop_safari"
    case custom = "custom"

    /// Returns a UA string, or `nil` for `.custom` (caller uses the custom string stored externally).
    var userAgentString: String? {
        switch self {
        case .custom:
            return nil
        case .desktopSafari:
            return "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15"
        case .mobileSafari:
            return "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
        }
    }

    var displayName: String {
        switch self {
        case .desktopSafari: return AppLocalized("Like a computer")
        case .mobileSafari: return AppLocalized("Like an iPhone")
        case .custom: return AppLocalized("Custom")
        }
    }

    var icon: String {
        switch self {
        case .desktopSafari: return "desktopcomputer"
        case .mobileSafari: return "iphone"
        case .custom: return "pencil.line"
        }
    }

    /// The size a web view starts with. Once it is on the screen its container
    /// decides; the desktop width is forced by a viewport-meta script.
    var startSize: CGSize {
        switch self {
        case .desktopSafari: return CGSize(width: 1280, height: 800)
        case .mobileSafari, .custom: return CGSize(width: 390, height: 844)
        }
    }
}
