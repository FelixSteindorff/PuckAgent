//
//  NanoMuseVersions.swift
//  nanoMuse
//
//  Which Puck runs where: this iPhone, the server and the account's computers, and whether there
//  is a newer build for one of them. Every device tells the hub its version as `1.1.0+18`; before
//  1.1.0 it had no build number. `Resources/version.json` is a copy of nanomuse/version.json
//  (scripts/version.py). The same rules as web/src/versions.ts.
//

import SwiftUI

enum NanoMuseVersions {
    /// What a device runs; `build` is nil before 1.1.0.
    struct Running: Equatable, Sendable {
        var version: String
        var build: Int?
    }

    struct Release: Decodable, Sendable {
        var version: String
        var build: Int
        /// The nanoMuse this Puck rests on.
        var base: String
        /// The newest build made for each kind of device; one that was left out keeps its number.
        var builds: [String: Int]
    }

    static let release: Release? = Bundle.main.url(forResource: "version", withExtension: "json")
        .flatMap { try? Data(contentsOf: $0) }
        .flatMap { try? JSONDecoder().decode(Release.self, from: $0) }

    /// This app, as its bundle says.
    static let own = Running(version: NanoMuseUpdateCheck.installed, build: Int(NanoMuseUpdateCheck.build))

    /// `1.1.0+18`, the form for the hub.
    static var id: String { own.build.map { "\(own.version)+\($0)" } ?? own.version }

    /// `dsh-nanomuse 1.1.0+18` → 1.1.0 and 18; nil when there is no number in it.
    static func running(_ text: String) -> Running? {
        guard let word = text.split(separator: " ").last(where: { $0.first?.isNumber == true }) else { return nil }
        let halves = word.split(separator: "+", maxSplits: 1)
        let numbers = halves[0].split(separator: ".", omittingEmptySubsequences: false)
        guard numbers.count == 3, numbers.allSatisfy({ Int($0) != nil }) else { return nil }
        if halves.count > 1 {
            guard let build = Int(halves[1]) else { return nil }
            return Running(version: String(halves[0]), build: build)
        }
        return Running(version: String(halves[0]), build: nil)
    }

    /// The kind of device a delivery is made for; nil for the ones Puck only builds from source.
    static func platform(_ d: HubDevice) -> String? {
        let os = d.os.lowercased()
        if d.isPhone { return os.hasPrefix("ios") || os.hasPrefix("ipados") ? "ios" : nil }
        guard d.kind == "computer" else { return nil }
        if d.version.hasPrefix("dsh-nanomuse ") { return os.hasPrefix("linux") ? "linux" : nil }
        return d.actions.contains(NanoMuseServerChat.action) ? "server" : nil
    }

    /// The newer build there is for this device; nil when it is up to date or nothing can be compared.
    static func newer(_ d: HubDevice, builds: [String: Int]) -> Int? {
        guard let platform = platform(d), let newest = builds[platform], let now = running(d.version) else { return nil }
        if let build = now.build { return build < newest ? newest : nil }
        return NanoMuseUpdateCheck.compareVersions(now.version, "1.1.0") < 0 ? newest : nil
    }

    static func newest(_ a: [String: Int], _ b: [String: Int]) -> [String: Int] { a.merging(b) { max($0, $1) } }

    // MARK: Words

    static func label(_ r: Running) -> String {
        guard let build = r.build else { return "Puck \(r.version)" }
        return String(format: AppLocalized("Puck %@, build %@"), r.version, String(build))
    }

    static func label(of d: HubDevice) -> String { running(d.version).map(label) ?? d.version }

    /// The sentence for a device whose Puck is older than the newest build for it.
    static func outdated(_ d: HubDevice, builds: [String: Int]) -> String? {
        guard let build = newer(d, builds: builds), let now = running(d.version) else { return nil }
        let says = d.online ? AppLocalized("%@ is still running %@. The newest is build %@.") : AppLocalized("%@ last ran %@. The newest is build %@.")
        let todo: String
        switch platform(d) {
        case "linux": todo = AppLocalized("Quit Puck there and start it again. If that changes nothing, install the new build there.")
        case "ios": todo = AppLocalized("Update Puck there, for example in TestFlight.")
        default: todo = AppLocalized("Update the server.")
        }
        return String(format: says, d.name, label(now), String(build)) + " " + todo
    }
}

/// The newest builds, as far as this app and the account's server know. The server is usually the
/// first to be updated, and an older app cannot know of its successor.
@MainActor
final class NanoMuseBuilds: ObservableObject {
    static let shared = NanoMuseBuilds()
    @Published private(set) var newest: [String: Int] = NanoMuseVersions.release?.builds ?? [:]

    func refresh() async {
        let hub = NanoMuseHub.shared
        for server in hub.others where server.online && server.actions.contains(NanoMuseServerChat.action) {
            guard let body = try? await hub.call(to: server.id, action: "info", timeout: 5),
                  let builds = (body["release"] as? [String: Any])?["builds"] as? [String: Int] else { continue }
            newest = NanoMuseVersions.newest(newest, builds)
        }
    }

    /// The newer build for this very iPhone.
    var forThisDevice: Int? {
        guard let build = NanoMuseVersions.own.build, let newest = newest["ios"], build < newest else { return nil }
        return newest
    }
}

/// Settings, About Puck: what this iPhone runs, what it rests on, and the account's other devices.
struct NanoMuseVersionsSection: View {
    @ObservedObject private var hub = NanoMuseHub.shared
    @ObservedObject private var builds = NanoMuseBuilds.shared

    private var others: [HubDevice] { hub.others.filter { NanoMuseVersions.running($0.version) != nil } }

    var body: some View {
        Section(AppLocalized("Version")) {
            VStack(alignment: .leading, spacing: 2) {
                Text(String(format: AppLocalized("This iPhone: %@"), NanoMuseVersions.label(NanoMuseVersions.own)))
                if let build = builds.forThisDevice {
                    Text(String(format: AppLocalized("Build %@ is out for this iPhone. Update Puck, for example in TestFlight."), String(build)))
                }
                if let base = NanoMuseVersions.release?.base {
                    Text(String(format: AppLocalized("Based on %@"), base)).font(.footnote).foregroundStyle(.secondary)
                }
            }
            .accessibilityElement(children: .combine)
            ForEach(others) { d in
                Text(NanoMuseVersions.outdated(d, builds: builds.newest) ?? "\(d.name): \(NanoMuseVersions.label(of: d))")
            }
        }
        .task(id: hub.connected) { await builds.refresh() }
    }
}
