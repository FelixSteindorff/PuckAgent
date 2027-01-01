//
//  NanoMuseUpdateCheck.swift
//  nanoMuse
//
//  The version row in Settings (contract C2): what is installed, and what the latest
//  release is. A newer one comes through TestFlight: the release page on GitHub has no
//  app for the iPhone, so nothing leads there. The index of the releases answers first,
//  GitHub's latest release is the fallback. Checked at most once a day on its own, or on
//  demand from the row; the answer is kept in UserDefaults so the row has something to
//  show straight away, until another version or build of Puck is installed.
//

import Combine
import Foundation

@MainActor
final class NanoMuseUpdateCheck: ObservableObject {
    static let shared = NanoMuseUpdateCheck()

    nonisolated static let indexURL = "https://github.com/FelixSteindorff/PuckAgent/releases/latest/download/index.json"
    nonisolated static let githubURL = "https://api.github.com/repos/FelixSteindorff/PuckAgent/releases/latest"

    private enum Keys {
        static let latest = "nm.update.latest"
        static let checkedAt = "nm.update.checked_at"
        /// The version and build of Puck that looked.
        static let checkedBy = "nm.update.checked_by"
    }

    nonisolated static let ttl: TimeInterval = 24 * 60 * 60
    /// For an answer older than what is installed: the release of that is likely the next news.
    nonisolated static let ttlAhead: TimeInterval = 60 * 60

    /// The newest version known, as the servers wrote it (`1.4.0`, `v1.4.0`); nil until a check succeeded.
    @Published private(set) var latest: String?
    @Published private(set) var checkedAt: Date?
    @Published private(set) var checking = false

    private let defaults: UserDefaults
    private let version: String
    private let buildNumber: String
    private var own: String { "\(version)+\(buildNumber)" }

    init(defaults: UserDefaults = .standard, version: String = NanoMuseUpdateCheck.installed, build: String = NanoMuseUpdateCheck.build) {
        self.defaults = defaults
        self.version = version
        buildNumber = build
        // what another version or build found out says nothing about this one
        guard defaults.string(forKey: Keys.checkedBy) == "\(version)+\(build)" else { return }
        latest = defaults.string(forKey: Keys.latest)
        let at = defaults.double(forKey: Keys.checkedAt)
        checkedAt = at > 0 ? Date(timeIntervalSince1970: at) : nil
    }

    // MARK: What the row shows

    /// `CFBundleShortVersionString`, or "0" when the bundle has none.
    nonisolated static var installed: String {
        (Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String) ?? "0"
    }

    /// `CFBundleVersion`, the build number.
    nonisolated static var build: String {
        (Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String) ?? ""
    }

    /// "Puck 1.1.0, build 18": what is installed, as the row's first line.
    nonisolated static var installedLine: String { NanoMuseVersions.label(NanoMuseVersions.own) }

    var installedLine: String { Self.installedLine }

    /// The row's second line: a check that runs, a newer release, a test version that is ahead of
    /// what is published, the latest one, or a check that failed.
    var latestLine: String {
        if checking { return AppLocalized("Checking for the latest release…") }
        guard let latest else { return AppLocalized("Could not check. Tap to try again") }
        let shown = Self.normalize(latest)
        if latestIsNewer { return String(format: AppLocalized("%@ is out. It comes through TestFlight"), shown) }
        return ahead
            ? String(format: AppLocalized("You have a test version, %@ is published"), shown)
            : String(format: AppLocalized("Latest %@. You have it"), shown)
    }

    /// Whether `latest` is newer than what is installed.
    var latestIsNewer: Bool {
        guard let latest else { return false }
        return Self.compareVersions(latest, version) > 0
    }

    /// Whether what is installed is newer than what is published.
    private var ahead: Bool {
        guard let latest else { return false }
        return Self.compareVersions(latest, version) < 0
    }

    /// Whether it is time to look again.
    func isStale(now: Date = Date()) -> Bool {
        guard latest != nil, let checkedAt else { return true }
        return now.timeIntervalSince(checkedAt) >= (ahead ? Self.ttlAhead : Self.ttl)
    }

    // MARK: Checking

    /// A check now, from the row. Returns when it is over; a second call while one runs does nothing.
    func checkNow() async {
        guard !checking else { return }
        checking = true
        defer { checking = false }
        guard let found = await Self.fetchLatest() else { return }
        keep(found)
    }

    func keep(_ version: String, at now: Date = Date()) {
        latest = version
        checkedAt = now
        defaults.set(version, forKey: Keys.latest)
        defaults.set(now.timeIntervalSince1970, forKey: Keys.checkedAt)
        defaults.set(own, forKey: Keys.checkedBy)
    }

    /// A check in the background when the last answer is too old.
    func checkIfStale() {
        guard isStale() else { return }
        Task { @MainActor [self] in await checkNow() }
    }

    /// The download index first, GitHub second. Nil when neither answered usefully.
    private static func fetchLatest() async -> String? {
        if let json = await fetchJSON(indexURL), let found = parseIndex(json) {
            return found
        }
        if let json = await fetchJSON(githubURL), let found = parseGitHubLatest(json) {
            return found
        }
        return nil
    }

    /// The index as `scripts/release-sync.py` writes it, `{"releases": [{"tag": "v1.0.0", …}, …]}`
    /// newest first (what Android reads): the first release with a tag. Older shapes
    /// (`ios.version`, `latest`, `version`) still count, so a changed index does not leave the row
    /// saying "Could not check".
    nonisolated static func parseIndex(_ json: [String: Any]) -> String? {
        if let releases = json["releases"] as? [[String: Any]] {
            for release in releases {
                if let tag = release["tag"] as? String, !normalize(tag).isEmpty { return tag }
            }
        }
        let ios = json["ios"] as? [String: Any]
        let version = (ios?["version"] as? String) ?? (json["latest"] as? String) ?? (json["version"] as? String)
        guard let version, !normalize(version).isEmpty else { return nil }
        return version
    }

    /// GitHub's release object: `tag_name`.
    nonisolated static func parseGitHubLatest(_ json: [String: Any]) -> String? {
        guard let tag = json["tag_name"] as? String, !normalize(tag).isEmpty else { return nil }
        return tag
    }

    private static func fetchJSON(_ address: String) async -> [String: Any]? {
        guard let url = URL(string: address) else { return nil }
        var request = URLRequest(url: url)
        request.timeoutInterval = 10
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("Puck/\(installed)", forHTTPHeaderField: "User-Agent")
        guard let result = try? await URLSession.shared.data(for: request) else { return nil }
        let (data, response) = result
        guard (200..<300).contains((response as? HTTPURLResponse)?.statusCode ?? 0) else { return nil }
        return (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
    }

    // MARK: Versions (pure)

    /// "v1.4.0-beta.2" → "1.4.0-beta.2".
    nonisolated static func normalize(_ version: String) -> String {
        var s = version.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.hasPrefix("v") || s.hasPrefix("V") { s.removeFirst() }
        return s
    }

    /// Semver-ish: the dotted numbers compare as numbers (missing parts are 0); a release beats
    /// its pre-release ("1.4.0" > "1.4.0-beta.1"); two pre-releases compare by their labels.
    /// Returns -1, 0 or 1.
    nonisolated static func compareVersions(_ a: String, _ b: String) -> Int {
        let (an, ap) = split(normalize(a))
        let (bn, bp) = split(normalize(b))
        let count = max(an.count, bn.count)
        for i in 0..<count {
            let x = i < an.count ? an[i] : 0
            let y = i < bn.count ? bn[i] : 0
            if x != y { return x < y ? -1 : 1 }
        }
        switch (ap.isEmpty, bp.isEmpty) {
        case (true, true): return 0
        case (true, false): return 1
        case (false, true): return -1
        case (false, false): return ap == bp ? 0 : (ap < bp ? -1 : 1)
        }
    }

    /// "1.4.0-beta.2+7" → ([1, 4, 0], "beta.2"); build metadata after "+" is ignored.
    private nonisolated static func split(_ version: String) -> ([Int], String) {
        let noBuild = version.split(separator: "+", maxSplits: 1).first.map(String.init) ?? version
        let parts = noBuild.split(separator: "-", maxSplits: 1).map(String.init)
        let numbers = (parts.first ?? "").split(separator: ".").map { Int($0.filter(\.isNumber)) ?? 0 }
        return (numbers, parts.count > 1 ? parts[1] : "")
    }
}
