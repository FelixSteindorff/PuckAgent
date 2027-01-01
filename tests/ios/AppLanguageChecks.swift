import Foundation

@main
private enum AppLanguageChecks {
    @MainActor
    static func main() throws {
        let languages = ["en", "zh-Hans", "zh-Hant", "ja", "ko", "es", "fr", "de", "ru"]
        for code in [""] + languages {
            precondition(NanoMuseAppLanguage.normalizedCode(code, localizations: languages) == code)
        }
        let aliases = [
            "zh-CN": "zh-Hans", "zh_SG": "zh-Hans", "zh": "zh-Hans",
            "zh-TW": "zh-Hant", "zh-HK": "zh-Hant", "zh-MO": "zh-Hant",
            "ZH-hAnS": "zh-Hans", "zh-Hant-CN": "zh-Hant", "zh-Hans-TW": "zh-Hans",
            " en_US ": "en", "ja-JP": "ja", "fr-CA": "fr", "es-419": "es", " \n": "",
        ]
        for (alias, code) in aliases {
            precondition(NanoMuseAppLanguage.normalizedCode(alias, localizations: languages) == code)
        }

        let suite = "NanoMuseAppLanguageChecks-" + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        for invalid in ["xx", "pt-BR", "Base", "system", "en-Cyrl", "zh-Latn", "en--US",
                        "../en", "en-US/private", String(repeating: "a", count: 17)] {
            precondition(NanoMuseAppLanguage.normalizedCode(invalid, localizations: languages) == nil, invalid)
        }
        precondition(NanoMuseAppLanguage.normalizedCode("zh-TW", localizations: ["en"]) == nil)

        var activeLanguage: String? = "en"
        for (saved, expected) in [("zh-CN", "zh-Hans"), ("zh-TW", "zh-Hant"),
                                  ("en", "en"), ("", ""), ("unknown", "unknown")] {
            defaults.set(saved, forKey: "appLanguage")
            NanoMuseAppLanguage.restore(
                defaults: defaults, localizations: languages,
                setLanguage: { activeLanguage = $0 }
            )
            precondition(defaults.string(forKey: "appLanguage") == expected)
            let bundleCode = expected.isEmpty || expected == "unknown" ? nil : expected
            precondition(activeLanguage == bundleCode)
        }
        print("App language checks passed")
    }
}
