import Foundation

/// Who this build is: every identifier the app derives from its own, so that anyone can build it
/// under an id of theirs. The values come from Configs/App.xcconfig through the Info.plist.
nonisolated enum AppIdentity {
    /// The app's id, the same in its extensions: `io.github.someone.puck`.
    static let id: String = {
        if let set = Bundle.main.object(forInfoDictionaryKey: "AppIdentityID") as? String, !set.isEmpty, !set.hasPrefix("$") { return set }
        return Bundle.main.bundleIdentifier ?? "puck"
    }()
    static let group = "group.\(id)"
    static let iCloudContainer = "iCloud.\(id)"
    /// Off: the app has no iCloud container; the server of one's own keeps the devices in step.
    static let usesICloud = false
    static let filesDomain = "\(id).files"
}
