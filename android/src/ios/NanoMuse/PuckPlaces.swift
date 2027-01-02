//
//  PuckPlaces.swift
//  Puck
//
//  The places with a name, and how the server hears that this iPhone came to one, left it or moved
//  on, also while the app is closed (docs/ios.md, "Places"). iOS watches for it with what it does
//  anyway: up to 20 circles and the change of the phone's cell. There is no tracking in between, and
//  what comes of it goes sealed to the person's own server (PuckPhoneEvents).
//
//  Nothing runs until the person allows it in the background here, iOS allows it, and the source
//  *Location* is read automatically.
//

import CoreLocation
import CoreMotion
import SwiftUI
import UIKit

struct PuckNamedPlace: Codable, Equatable, Identifiable {
    /// iOS names the circle by this.
    let id: String
    var name: String
    let lat: Double
    let lon: Double
    /// Nil until iOS has said it once.
    var inside: Bool?

    var spot: CLLocation { CLLocation(latitude: lat, longitude: lon) }
}

enum PuckPlaceProblem: Error, Equatable {
    case name, full, denied, unclear, unknown

    var words: String {
        switch self {
        case .name: return AppLocalized("Give the place a name.")
        case .full: return String(format: AppLocalized("iOS watches at most %lld places. Delete one first."), PuckPlaces.most)
        case .denied: return AppLocalized("Puck may not use the location. Allow it in the iOS settings.")
        case .unclear: return AppLocalized("The iPhone does not know precisely enough where it is. Try again at a window or outside.")
        case .unknown: return AppLocalized("There is no place with this name.")
        }
    }
}

@MainActor
final class PuckPlaces: NSObject, ObservableObject {
    static let shared = PuckPlaces()
    nonisolated static let most = 20
    static let radius: CLLocationDistance = 150
    /// Less than this is no move.
    static let far: CLLocationDistance = 500
    nonisolated static let source = "phone.location"
    nonisolated static let movement = "phone.movement"

    struct Kept: Codable, Equatable {
        /// *Allow in the background*.
        var background = false
        var places: [PuckNamedPlace] = []
        /// Where it was last said to be: latitude, longitude.
        var last: [Double]?
    }

    /// Whether anything comes while the app is closed, or the one thing that is in the way.
    enum Way: Equatable { case on, notAllowed, notAlways, notPrecise, noRefresh }

    nonisolated static let file = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("puck-places.json")

    @Published private(set) var kept = Kept()
    @Published private(set) var way = Way.notAllowed
    @Published private(set) var motion = CMMotionActivityManager.authorizationStatus()

    private let url: URL
    private let tell: @MainActor (PuckPhoneEvent) async -> Void
    /// Tests stand in for iOS.
    lazy var manager: CLLocationManager = {
        let manager = CLLocationManager()
        manager.desiredAccuracy = kCLLocationAccuracyNearestTenMeters
        manager.delegate = self
        return manager
    }()
    private let activity = CMMotionActivityManager()
    private var asking: [CheckedContinuation<CLLocation, Error>] = []
    private var askedAlways = false

    init(url: URL = PuckPlaces.file, tell: @escaping @MainActor (PuckPhoneEvent) async -> Void = { await PuckPhoneEvents.shared.add($0) }) {
        (self.url, self.tell) = (url, tell)
        super.init()
        kept = read()
    }

    private func read() -> Kept {
        (try? Data(contentsOf: url)).flatMap { try? JSONDecoder().decode(Kept.self, from: $0) } ?? Kept()
    }

    private func save() {
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? JSONEncoder().encode(kept).write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }

    // MARK: What iOS watches

    /// At every launch, also the ones iOS makes for a place, and after every change of what it goes by.
    func start() {
        // another account has other places
        kept = read()
        check()
        let wanted = way != .notAllowed && way != .notAlways && NanoMuseCloud.apiKey != nil && PuckPhoneEvents.shared.reach(Self.source) == .automatic
        watch(wanted, for: NanoMuseAccountData.shared.current, refresh: UIApplication.shared.backgroundRefreshStatus == .available)
    }

    /// Without `refresh` iOS starts the app for nothing, as in Low Power Mode. The circles stay then, or
    /// nobody would be there to draw them again; only what was known is forgotten and asked anew later.
    func watch(_ wanted: Bool, for account: String, refresh: Bool) {
        let before = UserDefaults.standard.string(forKey: Self.watching)
        let places = wanted ? kept.places : []
        let new = places.filter { place in !manager.monitoredRegions.contains { $0.identifier == place.id } }
        if wanted, refresh { begins(at: new, afterAPause: before != account) } else { begins(at: kept.places, afterAPause: true) }
        guard wanted || before != nil else { return }
        for region in manager.monitoredRegions where !places.contains(where: { $0.id == region.identifier }) { manager.stopMonitoring(for: region) }
        for place in new {
            let circle = CLCircularRegion(center: place.spot.coordinate, radius: Self.radius, identifier: place.id)
            manager.startMonitoring(for: circle)
        }
        // a new circle is asked about as soon as iOS has it
        let unknown = kept.places.filter { place in wanted && place.inside == nil && !new.contains { $0.id == place.id } }
        if refresh { for region in manager.monitoredRegions where unknown.contains(where: { $0.id == region.identifier }) { manager.requestState(for: region) } }
        if wanted { manager.startMonitoringSignificantLocationChanges() } else { manager.stopMonitoringSignificantLocationChanges() }
        UserDefaults.standard.set(wanted ? account : nil, forKey: Self.watching)
    }

    /// The account it is watched for. iOS goes on from one launch to the next, so it is told when to stop.
    private static let watching = "puck.places.watched-for"

    /// Nobody watched these until now, so what was known of them is old: the first word of iOS only
    /// says how it is. A launch by iOS in between changes nothing, its circles are still there.
    func begins(at new: [PuckNamedPlace], afterAPause: Bool) {
        var now = kept
        for n in now.places.indices where new.contains(where: { $0.id == now.places[n].id }) { now.places[n].inside = nil }
        if afterAPause { now.last = nil }
        guard now != kept else { return }
        kept = now
        save()
    }

    func check() {
        motion = CMMotionActivityManager.authorizationStatus()
        way = Self.way(background: kept.background, status: manager.authorizationStatus, precise: manager.accuracyAuthorization == .fullAccuracy,
                       refresh: UIApplication.shared.backgroundRefreshStatus == .available)
    }

    nonisolated static func way(background: Bool, status: CLAuthorizationStatus, precise: Bool, refresh: Bool) -> Way {
        guard background else { return .notAllowed }
        guard status == .authorizedAlways else { return .notAlways }
        return !precise ? .notPrecise : !refresh ? .noRefresh : .on
    }

    /// The button: iOS asks first for while the app is used, and then for always.
    func allow() {
        kept.background = true
        save()
        askedAlways = false
        ask()
        start()
    }

    private func ask() {
        switch manager.authorizationStatus {
        case .notDetermined: manager.requestWhenInUseAuthorization()
        case .authorizedWhenInUse where !askedAlways:
            askedAlways = true
            manager.requestAlwaysAuthorization()
        default: break
        }
    }

    func stop() {
        kept.background = false
        save()
        start()
    }

    // MARK: What happened

    func changed(_ id: String, inside: Bool) async {
        guard let n = kept.places.firstIndex(where: { $0.id == id }), kept.places[n].inside != inside else { return }
        let known = kept.places[n].inside != nil
        kept.places[n].inside = inside
        if known || inside { kept.last = [kept.places[n].lat, kept.places[n].lon] }
        save()
        // the first word of iOS about a place only says how it is
        guard known else { return }
        await say(PuckPhoneEvent(kind: inside ? "arrive" : "leave", place: kept.places[n].name))
    }

    func moved(_ spot: CLLocation) async {
        let before = kept.last.map { CLLocation(latitude: $0[0], longitude: $0[1]) }
        guard spot.horizontalAccuracy >= 0, before.map({ $0.distance(from: spot) >= Self.far }) ?? true,
              before == nil || !kept.places.contains(where: { $0.spot.distance(from: spot) <= Self.radius }) else { return }
        kept.last = [spot.coordinate.latitude, spot.coordinate.longitude]
        save()
        // the first one only says where it is
        guard before != nil else { return }
        await say(PuckPhoneEvent(kind: "move", lat: spot.coordinate.latitude, lon: spot.coordinate.longitude, at: spot.timestamp))
    }

    private func say(_ event: PuckPhoneEvent) async {
        var event = event
        if PuckPhoneEvents.shared.reach(Self.movement) == .automatic, motion == .authorized { event.motion = await moving() }
        await tell(event)
    }

    // MARK: How the phone moves

    /// The latest sure word of the last ten minutes; nil when there is none or it may not be asked.
    func moving() async -> String? {
        guard CMMotionActivityManager.isActivityAvailable() else { return nil }
        let now = Date()
        let found: [CMMotionActivity] = await withCheckedContinuation { done in
            activity.queryActivityStarting(from: now.addingTimeInterval(-600), to: now, to: .main) { list, _ in done.resume(returning: list ?? []) }
        }
        motion = CMMotionActivityManager.authorizationStatus()
        return found.reversed().lazy.filter { $0.confidence != .low }.compactMap(Self.word).first
    }

    nonisolated private static func word(_ now: CMMotionActivity) -> String? {
        now.automotive ? "driving" : now.cycling ? "cycling" : now.running ? "running" : now.walking ? "walking" : now.stationary ? "still" : nil
    }

    // MARK: Places with a name

    /// The place the iPhone is at now gets this name; one that had it moves here.
    func remember(_ name: String) async throws -> PuckNamedPlace {
        let name = String(name.split(whereSeparator: \.isWhitespace).joined(separator: " ").prefix(80))
        guard !name.isEmpty else { throw PuckPlaceProblem.name }
        let others = kept.places.filter { $0.name.compare(name, options: .caseInsensitive) != .orderedSame }
        guard others.count < Self.most else { throw PuckPlaceProblem.full }
        let spot = try await here()
        let place = PuckNamedPlace(id: "puck." + UUID().uuidString, name: name, lat: spot.coordinate.latitude, lon: spot.coordinate.longitude, inside: true)
        kept.places = kept.places.filter { $0.name.compare(name, options: .caseInsensitive) != .orderedSame } + [place]
        save()
        start()
        return place
    }

    func forget(_ name: String) throws {
        guard let place = kept.places.first(where: { $0.name.compare(name.trimmingCharacters(in: .whitespaces), options: .caseInsensitive) == .orderedSame }) else { throw PuckPlaceProblem.unknown }
        kept.places.removeAll { $0.id == place.id }
        save()
        start()
    }

    /// Tests stand in for iOS.
    var where_: (@MainActor () async throws -> CLLocation)?

    private func here() async throws -> CLLocation {
        if let where_ { return try await where_() }
        if manager.authorizationStatus == .denied || manager.authorizationStatus == .restricted { throw PuckPlaceProblem.denied }
        let spot = try await withCheckedThrowingContinuation { (done: CheckedContinuation<CLLocation, Error>) in
            asking.append(done)
            if manager.authorizationStatus == .notDetermined { manager.requestWhenInUseAuthorization() } else { manager.requestLocation() }
        }
        guard spot.horizontalAccuracy >= 0, spot.horizontalAccuracy <= Self.radius else { throw PuckPlaceProblem.unclear }
        return spot
    }

    private func answer(_ result: Result<CLLocation, Error>) {
        let waiting = asking
        asking = []
        for done in waiting { done.resume(with: result) }
    }

    // MARK: For the server (`phone.tool`)

    /// The words of `location` and `movement` that are answered here; nil for the others.
    func answer(area: String, words: [String]) async -> [String: Any]? {
        func said(_ object: [String: Any]) -> [String: Any] {
            let data = (try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])) ?? Data()
            return ["ok": true, "output": String(decoding: data, as: UTF8.self)]
        }
        func failed(_ why: String) -> [String: Any] { ["ok": false, "output": "", "error": why] }
        if area == "movement" {
            guard words.isEmpty || words[0] == "current" else { return failed("movement knows `current` only") }
            if let now = await moving() { return said(["movement": now]) }
            return failed(motion == .denied || motion == .restricted ? "iOS does not allow Puck to know how the iPhone moves; the user can change that in the iOS settings" : "the iPhone cannot say how it moves just now")
        }
        if area == "location", nm_app_is_closed, manager.authorizationStatus != .authorizedAlways, words.first.map({ ["current", "remember"].contains($0) }) ?? true {
            return failed("iOS gives Puck the location only while it is open on the iPhone. The user can change that there: Puck's settings, Sources, Allow in the background")
        }
        guard area == "location", let verb = words.first, ["places", "remember", "forget-place"].contains(verb) else { return nil }
        let name = words.firstIndex(of: "--name").map { words.dropFirst($0 + 1).prefix { !$0.hasPrefix("--") }.joined(separator: " ") } ?? ""
        do {
            if verb == "remember" { _ = try await remember(name) }
            if verb == "forget-place" { try forget(name) }
        } catch {
            return failed((error as? PuckPlaceProblem)?.words ?? error.localizedDescription)
        }
        let comes = way == .on && PuckPhoneEvents.shared.reach(Self.source) == .automatic
        return said(["places": kept.places.map { ["name": $0.name, "lat": $0.lat, "lon": $0.lon] as [String: Any] },
                     "arriving_and_leaving_is_told": comes,
                     "note": comes ? "" : "The user has to allow it on the iPhone: Puck's settings, Sources, under Location"])
    }
}

extension PuckPlaces: CLLocationManagerDelegate {
    // iOS calls these on the thread the manager was made on, which is the main one.
    nonisolated func locationManager(_ manager: CLLocationManager, didEnterRegion region: CLRegion) { told { await $0.changed(region.identifier, inside: true) } }
    nonisolated func locationManager(_ manager: CLLocationManager, didExitRegion region: CLRegion) { told { await $0.changed(region.identifier, inside: false) } }
    nonisolated func locationManager(_ manager: CLLocationManager, didStartMonitoringFor region: CLRegion) { manager.requestState(for: region) }

    nonisolated func locationManager(_ manager: CLLocationManager, didDetermineState state: CLRegionState, for region: CLRegion) {
        guard state != .unknown else { return }
        told { await $0.changed(region.identifier, inside: state == .inside) }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations locations: [CLLocation]) {
        guard let spot = locations.last else { return }
        MainActor.assumeIsolated {
            if !asking.isEmpty { return answer(.success(spot)) }
            guard UserDefaults.standard.string(forKey: Self.watching) != nil, abs(spot.timestamp.timeIntervalSinceNow) < 600 else { return }
            told { await $0.moved(spot) }
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {
        MainActor.assumeIsolated { answer(.failure((error as? CLError)?.code == .denied ? PuckPlaceProblem.denied : .unclear)) }
    }

    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        MainActor.assumeIsolated {
            start()
            if !asking.isEmpty {
                switch manager.authorizationStatus {
                case .notDetermined: break
                case .denied, .restricted: answer(.failure(PuckPlaceProblem.denied))
                default: manager.requestLocation()
                }
            } else if kept.background, UIApplication.shared.applicationState != .background {
                ask()
            }
        }
    }

    /// The app may have been started only for this, and stops again when it is done.
    nonisolated private func told(_ work: @escaping @MainActor (PuckPlaces) async -> Void) {
        Task { @MainActor in await PuckPhoneEvents.inBackground { await work(self) } }
    }
}

// MARK: - On the page Sources

/// Under *Location*: whether it also comes while Puck is closed, in one sentence, and the button for what is missing.
struct PuckPlacesRows: View {
    /// The level of a source, as the page shows it.
    let reach: (String) -> PuckReach?
    @ObservedObject private var places = PuckPlaces.shared
    @Environment(\.openURL) private var openURL

    var body: some View {
        Group {
            if reach(PuckPlaces.source) == .automatic {
                Text(words).font(.footnote).foregroundStyle(.secondary)
                switch places.way {
                case .on: Button(AppLocalized("No longer in the background")) { places.stop() }.accessibilityLabel(AppLocalized("No longer in the background") + ": " + AppLocalized("Location"))
                case .notAllowed: Button(AppLocalized("Allow in the background")) { places.allow() }.accessibilityLabel(AppLocalized("Allow in the background") + ": " + AppLocalized("Location"))
                default:
                    Button(AppLocalized("Open the iOS settings")) { settings() }
                    Button(AppLocalized("No longer in the background")) { places.stop() }.accessibilityLabel(AppLocalized("No longer in the background") + ": " + AppLocalized("Location"))
                }
                if places.way == .on, reach(PuckPlaces.movement) == .automatic, places.motion != .authorized {
                    Text(AppLocalized("How you move (on foot, in a vehicle, standing still) goes along with it once iOS allows that.")).font(.footnote).foregroundStyle(.secondary)
                    if places.motion == .notDetermined {
                        Button(AppLocalized("Allow movement")) { Task { _ = await places.moving() } }
                    } else {
                        Button(AppLocalized("Open the iOS settings")) { settings() }
                    }
                }
            }
            NavigationLink(AppLocalized("Places")) { PuckPlacesView() }
        }
        .onAppear { places.check() }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didBecomeActiveNotification)) { _ in places.check() }
    }

    private var words: String {
        switch places.way {
        case .on: return AppLocalized("Arriving, leaving and larger moves come also while Puck is closed.")
        case .notAllowed: return AppLocalized("Arriving, leaving and larger moves do not come by themselves yet. Allow it in the background, and they come also while Puck is closed.")
        case .notAlways: return AppLocalized("Nothing comes by itself yet: iOS allows Puck the location only while you use it. Choose Always under Location in the iOS settings.")
        case .notPrecise: return AppLocalized("Arriving and leaving are not noticed: Precise Location is off for Puck in the iOS settings.")
        case .noRefresh: return AppLocalized("Nothing comes while Puck is closed: Background App Refresh is off for Puck. Turn it on in the iOS settings; in Low Power Mode it is off until that ends.")
        }
    }

    private func settings() {
        if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
    }
}

/// The places with a name. No map: a place is where the iPhone is when it gets its name.
struct PuckPlacesView: View {
    @ObservedObject private var places = PuckPlaces.shared
    @State private var name = ""
    @State private var said = ""
    @State private var busy = false
    @State private var asked: PuckNamedPlace?

    private var usual: [String] {
        [AppLocalized("My home"), AppLocalized("At work")].filter { word in !places.kept.places.contains { $0.name.compare(word, options: .caseInsensitive) == .orderedSame } }
    }

    var body: some View {
        Form {
            Section {
                ForEach(usual, id: \.self) { word in
                    Button(String(format: AppLocalized("I am here now: %@"), word)) { remember(word) }.disabled(busy)
                }
                TextField(AppLocalized("Another name"), text: $name).submitLabel(.done).onSubmit { remember(name) }
                Button(AppLocalized("Remember this place")) { remember(name) }.disabled(busy)
                if !said.isEmpty { Text(said) }
            } footer: {
                Text(AppLocalized("The name is given to the place where the iPhone is now. A routine can wait until you come to it or leave it. You can also say it in the chat while Puck is open here: remember this place as Gym."))
            }
            Section(AppLocalized("Places")) {
                if places.kept.places.isEmpty { Text(AppLocalized("No place has a name yet.")) }
                ForEach(places.kept.places) { place in
                    Button(role: .destructive) { asked = place } label: {
                        HStack {
                            Text(place.name).foregroundStyle(Color.primary)
                            Spacer()
                            Image(systemName: "trash").accessibilityHidden(true)
                        }
                    }
                    .accessibilityLabel(String(format: AppLocalized("Delete place: %@"), place.name))
                }
            }
        }
        .navigationTitle(AppLocalized("Places"))
        .navigationBarTitleDisplayMode(.inline)
        .alert(AppLocalized("Delete this place?"), isPresented: Binding(get: { asked != nil }, set: { if !$0 { asked = nil } }), presenting: asked) { place in
            Button(AppLocalized("Delete"), role: .destructive) {
                try? places.forget(place.name)
                say(AppLocalized("Deleted"))
            }
            Button(AppLocalized("Cancel"), role: .cancel) {}
        } message: { place in Text(String(format: AppLocalized("A routine that waits for %@ hears nothing more then."), place.name)) }
    }

    private func remember(_ word: String) {
        busy = true
        Task { @MainActor in
            defer { busy = false }
            do {
                let place = try await places.remember(word)
                name = ""
                say(String(format: AppLocalized("Remembered: %@"), place.name))
            } catch {
                say((error as? PuckPlaceProblem)?.words ?? error.localizedDescription)
            }
        }
    }

    private func say(_ words: String) {
        said = words
        UIAccessibility.post(notification: .announcement, argument: words)
    }
}
