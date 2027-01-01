import XCTest
@testable import Minis

@MainActor
final class NanoMuseAppLanguageTests: XCTestCase {
    /// Earlier versions could save a regional name that has no folder in the app.
    func testASavedLanguageIsReadAtTheStart() throws {
        let suite = "NanoMuseAppLanguageTests-" + UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        for (saved, used, kept) in [("zh-CN", "zh-Hans", "zh-Hans"), ("en_US", "en", "en"), ("de", "de", "de"), ("", nil, ""), ("xx", nil, "xx")] as [(String, String?, String)] {
            defaults.set(saved, forKey: NanoMuseAppLanguage.preferenceKey)
            var set: String? = "none"
            NanoMuseAppLanguage.restore(defaults: defaults, localizations: NanoMuseAppLanguage.availableLocalizations()) { set = $0 }
            XCTAssertEqual(set, used, saved)
            XCTAssertEqual(defaults.string(forKey: NanoMuseAppLanguage.preferenceKey), kept, saved)
        }
    }
}
