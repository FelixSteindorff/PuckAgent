//
//  PuckHealth.swift
//  Puck
//
//  A night and each workout in a few numbers for the account's server, also while the app is closed
//  (docs/ios.md, "Health"). Health tells the app when there is something new about sleep or a workout;
//  the steps of the day before and the resting heart rate go along with the night. Nothing else is
//  read by itself. It goes sealed to the person's own server (PuckPhoneEvents).
//
//  Nothing runs until the person allows it in the background here and the source *Health* is read
//  automatically. iOS keeps Health shut while the iPhone is locked, so some of it comes later.
//

import HealthKit
import SwiftUI
import UIKit

@MainActor
final class PuckHealth: ObservableObject {
    static let shared = PuckHealth()
    nonisolated static let source = "phone.health"

    struct Kept: Codable, Equatable {
        /// *Allow in the background*.
        var background = false
        /// Workouts that ended before this are not told.
        var since = Date().timeIntervalSince1970
        /// The day of the last night that was told, and its minutes.
        var night: [Double]?
        /// Those that were told.
        var workouts: [String] = []

        /// Where reading begins: two weeks back at most, which the list of those told covers.
        func from(_ now: Date) -> Date { max(Date(timeIntervalSince1970: since), now.addingTimeInterval(-14 * 86_400)) }
    }

    struct Night: Equatable {
        let start: Date
        let end: Date
        let minutes: Double
    }

    enum Way: Equatable { case on, notAllowed, noRefresh }

    nonisolated static let file = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("puck-health.json")

    @Published private(set) var kept = Kept()
    @Published private(set) var way = Way.notAllowed

    private let url: URL
    private let tell: @MainActor (PuckPhoneEvent) async -> Void
    private let store = HKHealthStore()
    private var watching: [HKObserverQuery] = []
    private var looking = false

    private let sleep = HKCategoryType(.sleepAnalysis)
    private let steps = HKQuantityType(.stepCount)
    private let resting = HKQuantityType(.restingHeartRate)

    init(url: URL = PuckHealth.file, tell: @escaping @MainActor (PuckPhoneEvent) async -> Void = { await PuckPhoneEvents.shared.add($0) }) {
        (self.url, self.tell) = (url, tell)
        kept = read()
    }

    private func read() -> Kept {
        (try? Data(contentsOf: url)).flatMap { try? JSONDecoder().decode(Kept.self, from: $0) } ?? Kept()
    }

    private func save() {
        try? FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? JSONEncoder().encode(kept).write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }

    // MARK: When it is told

    private static let watchedFor = "puck.health.watched-for"

    /// At every launch, also the ones iOS makes for Health, and after every change of what it goes by.
    func start() {
        kept = read()
        check()
        // in Low Power Mode it goes on listening: what iOS holds back then comes afterwards
        let wanted = kept.background && NanoMuseCloud.apiKey != nil && PuckPhoneEvents.shared.reach(Self.source) == .automatic
        let account = NanoMuseAccountData.shared.current, before = UserDefaults.standard.string(forKey: Self.watchedFor)
        guard wanted || before != nil || !watching.isEmpty else { return }
        if wanted, before != account { begins() }
        UserDefaults.standard.set(wanted ? account : nil, forKey: Self.watchedFor)
        guard wanted else {
            watching.forEach(store.stop)
            watching = []
            store.disableAllBackgroundDelivery { _, _ in }
            return
        }
        guard watching.isEmpty else { return }
        for type in [sleep, HKObjectType.workoutType()] as [HKSampleType] {
            let query = HKObserverQuery(sampleType: type, predicate: nil) { [weak self] _, done, _ in
                Task { @MainActor in
                    await PuckPhoneEvents.inBackground { await self?.look() }
                    done()
                }
            }
            watching.append(query)
            store.execute(query)
            store.enableBackgroundDelivery(for: type, frequency: .hourly) { _, _ in }
        }
    }

    /// Nobody listened until now: a workout from before is no news.
    func begins(_ now: Date = Date()) {
        kept.since = now.timeIntervalSince1970
        save()
    }

    func check() {
        way = !kept.background ? .notAllowed : UIApplication.shared.backgroundRefreshStatus == .available ? .on : .noRefresh
    }

    /// The button. iOS never says what the person answered there.
    func allow() async {
        try? await store.requestAuthorization(toShare: [], read: [sleep, steps, resting, HKObjectType.workoutType()])
        kept.background = true
        save()
        start()
    }

    func stop() {
        kept.background = false
        save()
        start()
    }

    // MARK: What is told

    /// Reads what is new. What iOS keeps shut just now is read the next time.
    func look() async {
        guard !looking, UserDefaults.standard.string(forKey: Self.watchedFor) != nil else { return }
        looking = true
        defer { looking = false }
        let now = Date(), today = Calendar.current.startOfDay(for: now), before = today.addingTimeInterval(-6 * 3600)
        if let found = try? await samples(sleep, since: before) {
            let asleep = found.compactMap { $0 as? HKCategorySample }.filter {
                HKCategoryValueSleepAnalysis(rawValue: $0.value).map(HKCategoryValueSleepAnalysis.allAsleepValues.contains) ?? false
            }
            if let night = Self.night(asleep.map { ($0.startDate, $0.endDate) }), news(night, today) {
                await slept(night, today, steps: await stepsBefore(today), resting: await pulse(since: before.addingTimeInterval(-18 * 3600)))
            }
        }
        if let found = try? await samples(.workoutType(), since: kept.from(now)) {
            for case let one as HKWorkout in found where one.endDate >= kept.from(now) && !kept.workouts.contains(one.uuid.uuidString) {
                await worked(one.uuid.uuidString, nm_workout_name(one.workoutActivityType.rawValue), one.startDate, one.endDate,
                             minutes: one.duration / 60, km: one.totalDistance.map { $0.doubleValue(for: .meterUnit(with: .kilo)) })
            }
        }
    }

    /// The longest sleep with no break of two hours in it, counted once where several devices saw it.
    nonisolated static func night(_ parts: [(start: Date, end: Date)]) -> Night? {
        var nights: [Night] = []
        for part in parts.sorted(by: { $0.start < $1.start }) {
            if let last = nights.last, part.start.timeIntervalSince(last.end) < 2 * 3600 {
                let more = max(0, part.end.timeIntervalSince(max(part.start, last.end)))
                nights[nights.count - 1] = Night(start: last.start, end: max(last.end, part.end), minutes: last.minutes + more / 60)
            } else {
                nights.append(Night(start: part.start, end: part.end, minutes: part.end.timeIntervalSince(part.start) / 60))
            }
        }
        return nights.max { $0.minutes < $1.minutes }.flatMap { $0.minutes >= 120 ? $0 : nil }
    }

    /// The watch hands a night over in parts, so a longer one is told again.
    private func news(_ night: Night, _ day: Date) -> Bool {
        guard let told = kept.night, told.count == 2, told[0] == day.timeIntervalSince1970 else { return true }
        return abs(told[1] - night.minutes) >= 10
    }

    func slept(_ night: Night, _ day: Date, steps: Double?, resting: Double?) async {
        guard news(night, day) else { return }
        kept.night = [day.timeIntervalSince1970, night.minutes]
        save()
        await tell(event("night", night.start, night.end, ["minutes": night.minutes, "steps": steps, "resting": resting]))
    }

    func worked(_ id: String, _ name: String, _ start: Date, _ end: Date, minutes: Double, km: Double?) async {
        guard !kept.workouts.contains(id) else { return }
        kept.workouts = Array((kept.workouts + [id]).suffix(100))
        save()
        var told = event("workout", start, end, ["minutes": minutes, "km": km])
        told.name = name
        await tell(told)
    }

    private func event(_ kind: String, _ start: Date, _ end: Date, _ more: [String: Double?]) -> PuckPhoneEvent {
        var event = PuckPhoneEvent(kind: kind, source: Self.source)
        event.numbers = more.compactMapValues { $0.map { ($0 * 10).rounded() / 10 } }
            .merging(["start": start.timeIntervalSince1970.rounded(), "end": end.timeIntervalSince1970.rounded()]) { $1 }
        return event
    }

    // MARK: Reading

    private func samples(_ type: HKSampleType, since: Date, newest: Int? = nil) async throws -> [HKSample] {
        try await withCheckedThrowingContinuation { done in
            store.execute(HKSampleQuery(sampleType: type, predicate: HKQuery.predicateForSamples(withStart: since, end: nil), limit: newest ?? HKObjectQueryNoLimit,
                                        sortDescriptors: [NSSortDescriptor(key: HKSampleSortIdentifierEndDate, ascending: newest == nil)]) { _, found, problem in
                if let problem { done.resume(throwing: problem) } else { done.resume(returning: found ?? []) }
            })
        }
    }

    private func stepsBefore(_ today: Date) async -> Double? {
        let yesterday = Calendar.current.date(byAdding: .day, value: -1, to: today) ?? today
        return await withCheckedContinuation { done in
            store.execute(HKStatisticsQuery(quantityType: steps, quantitySamplePredicate: HKQuery.predicateForSamples(withStart: yesterday, end: today), options: .cumulativeSum) { _, sum, _ in
                done.resume(returning: sum?.sumQuantity()?.doubleValue(for: .count()))
            })
        }
    }

    private func pulse(since: Date) async -> Double? {
        let newest = try? await samples(resting, since: since, newest: 1).first as? HKQuantitySample
        return newest?.quantity.doubleValue(for: HKUnit.count().unitDivided(by: .minute()))
    }
}

// MARK: - On the page Sources

/// Under *Health*: whether a night and a workout are told by themselves, and the button for it.
struct PuckHealthRows: View {
    /// The level of a source, as the page shows it.
    let reach: (String) -> PuckReach?
    @ObservedObject private var health = PuckHealth.shared
    @Environment(\.openURL) private var openURL

    var body: some View {
        Group {
            if HKHealthStore.isHealthDataAvailable(), reach(PuckHealth.source) == .automatic {
                Text(words).font(.footnote).foregroundStyle(.secondary)
                if health.way == .noRefresh {
                    Button(AppLocalized("Open the iOS settings")) {
                        if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                    }
                }
                if health.way == .notAllowed {
                    Button(AppLocalized("Allow in the background")) { Task { await health.allow() } }
                        .accessibilityLabel(AppLocalized("Allow in the background") + ": " + AppLocalized("Health"))
                } else {
                    Button(AppLocalized("No longer in the background")) { health.stop() }
                        .accessibilityLabel(AppLocalized("No longer in the background") + ": " + AppLocalized("Health"))
                }
            }
        }
        .onAppear { health.check() }
        .onReceive(NotificationCenter.default.publisher(for: UIApplication.didBecomeActiveNotification)) { _ in health.check() }
    }

    private var words: String {
        switch health.way {
        case .on: return AppLocalized("Each night and each workout come by themselves, in a few numbers, with your steps of the day before and your resting heart rate. If nothing comes, allow Puck to read them in the Health app.")
        case .notAllowed: return AppLocalized("Sleep and workouts do not come by themselves yet. Allow it in the background, and Puck gets each night and each workout in a few numbers, with your steps and your resting heart rate.")
        case .noRefresh: return AppLocalized("Nothing comes while Puck is closed: Background App Refresh is off for Puck. Turn it on in the iOS settings; in Low Power Mode it is off until that ends.")
        }
    }
}
