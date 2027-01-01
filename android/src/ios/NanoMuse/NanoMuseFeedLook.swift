//
//  NanoMuseFeedLook.swift
//  nanoMuse
//
//  The server's look around for new finds, as the Feed on this iPhone shows it: when the next one
//  comes or why none does, a button to look now, how often each proactivity level looks, and the
//  words for VoiceOver when posts come in. All of it only with a server that sends `feed` with
//  its rooms (nanomuse/server/discovery.py); without one the Feed is as it was.
//

import SwiftUI
import UIKit

struct NanoMuseFeedLook: Decodable, Equatable {
    var running: Bool?
    /// switched_off, off, strict, no_model, nothing_known; "" when a round will start by itself.
    var paused_by: String?
    /// off, low, default, high; nil from a server that does not take a change of it from here.
    var level: String?
    var next_at: String?
    var last_at: String?
    /// posted, nothing, failed; "" before the first round.
    var last_result: String?
    /// What the Feed is to be about; nil from a server that does not say it here.
    var wishes: String?

    static let levels = ["off", "low", "default", "high"]

    static func levelName(_ level: String) -> String {
        switch level {
        case "off": return AppLocalized("Off")
        case "low": return AppLocalized("Low")
        case "high": return AppLocalized("High")
        default: return AppLocalized("Default")
        }
    }

    /// The same sentences as in the web app's settings.
    static func pace(_ level: String) -> String {
        switch level {
        case "off": return AppLocalized("The Feed looks for new finds only when you press the button there.")
        case "low": return AppLocalized("The Feed looks for new finds once a day.")
        case "high": return AppLocalized("The Feed looks for new finds every hour.")
        default: return AppLocalized("The Feed looks for new finds every three hours.")
        }
    }

    /// The server writes the time to the minute, without seconds.
    static func date(_ iso: String?) -> Date? {
        guard let iso, !iso.isEmpty else { return nil }
        for options: ISO8601DateFormatter.Options in [.withInternetDateTime, [.withInternetDateTime, .withFractionalSeconds]] {
            let full = ISO8601DateFormatter()
            full.formatOptions = options
            if let date = full.date(from: iso) { return date }
        }
        let minutes = DateFormatter()
        minutes.locale = Locale(identifier: "en_US_POSIX")
        minutes.dateFormat = "yyyy-MM-dd'T'HH:mmXXXXX"
        return minutes.date(from: iso)
    }

    /// The time alone for today, with the weekday for another day.
    static func clock(_ date: Date, now: Date = Date()) -> String {
        Calendar.current.isDate(date, inSameDayAs: now) ? date.formatted(date: .omitted, time: .shortened)
            : date.formatted(.dateTime.weekday(.wide).hour().minute())
    }

    /// When the next look comes, or why none does.
    func next(now: Date = Date()) -> String {
        if running == true { return AppLocalized("Looking for new finds…") }
        switch paused_by ?? "" {
        case "": break
        case "off": return AppLocalized("Proactivity is off: the Feed looks for new finds only when you ask.")
        case "strict": return AppLocalized("In strict mode the Feed looks for new finds only when you ask.")
        case "no_model": return AppLocalized("Add a model on your server first; it writes the feed.")
        case "nothing_known": return AppLocalized("Say what interests you, and the Feed looks for news about it.")
        default: return AppLocalized("Looking for new finds is switched off in the web app’s Feed settings.")
        }
        guard let date = Self.date(next_at) else { return "" }
        if date.timeIntervalSince(now) < 60 { return AppLocalized("The next look for new finds starts in a moment.") }
        return String(format: AppLocalized("Next look for new finds: %@"), Self.clock(date, now: now))
    }

    /// What the last look brought, when that is not to be seen in the Feed itself.
    func last(now: Date = Date()) -> String {
        guard running != true, let date = Self.date(last_at) else { return "" }
        switch last_result ?? "" {
        case "failed": return String(format: AppLocalized("The last look at %@ did not work."), Self.clock(date, now: now))
        case "nothing": return String(format: AppLocalized("Nothing new at %@."), Self.clock(date, now: now))
        default: return ""
        }
    }

    func words(now: Date = Date()) -> String {
        [last(now: now), next(now: now)].filter { !$0.isEmpty }.joined(separator: " ")
    }

    /// What to say once the look the person asked for is over; nil while it is not, "" when the
    /// posts speak for themselves. `before` is `last_at` at the time of asking.
    func outcome(since before: String?) -> String? {
        guard running != true, last_at != before else { return nil }
        switch last_result ?? "" {
        case "failed": return AppLocalized("The look for new finds did not work.")
        case "nothing": return AppLocalized("Nothing new found.")
        default: return ""
        }
    }
}

extension NanoMuseRemotePost {
    /// The personal post of the day (`area` is the server's mark for it), not one of the finds.
    var dayWords: String? { area == "day" ? AppLocalized("Your day") : nil }

    /// The whole card in one go: "Your day, <title>, <text>, From <device>, <time>".
    func spoken(origin: String, time: String) -> String {
        [dayWords, title, NanoMuseSpoken.plain(text), origin, time].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: ", ")
    }

    /// Those that came in after what was there; an older one that is only now sent does not count.
    static func arrived(_ now: [NanoMuseRemotePost], after before: [NanoMuseRemotePost]) -> [NanoMuseRemotePost] {
        let known = Set(before.map(\.id))
        let newest = before.map(\.createdAt).max() ?? Date().addingTimeInterval(-86_400)
        return now.filter { !known.contains($0.id) && $0.createdAt >= newest }
    }
}

enum NanoMuseQuietly {
    /// Said after what VoiceOver is reading, not over it; its cursor stays where it is.
    static func say(_ text: String) {
        guard !text.isEmpty else { return }
        UIAccessibility.post(notification: .announcement,
                             argument: NSAttributedString(string: text, attributes: [.accessibilitySpeechQueueAnnouncement: true]))
    }
}

/// The line above the posts, and the button.
struct NanoMuseFeedLookBar: View {
    var look: NanoMuseFeedLook
    @State private var asked = false
    @State private var before: String?
    /// What came of the last press, on screen as VoiceOver says it.
    @State private var note = ""
    @State private var writing = false

    private var unknown: Bool { look.paused_by == "nothing_known" }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            TimelineView(.periodic(from: .now, by: 30)) { context in
                Text(look.words(now: context.date)).font(.footnote).foregroundStyle(.secondary)
            }
            NanoMuseLookButton(running: look.running == true || asked, press: press)
            if !note.isEmpty { Text(note).font(.footnote) }
            if unknown, look.wishes != nil {
                Button { writing = true } label: {
                    Text(AppLocalized("What the feed is about")).frame(minHeight: 44).contentShape(Rectangle())
                }
                    .font(.subheadline.weight(.medium))
                    .tint(NanoMuseTones.action)
            }
        }
        .sheet(isPresented: $writing) {
            NavigationStack {
                NanoMuseFeedWishesView()
                    .toolbar {
                        ToolbarItem(placement: .confirmationAction) { Button(AppLocalized("Done")) { writing = false } }
                    }
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 4)
        .nmOnChange(of: look) { now in
            if now.paused_by != "nothing_known", note == Self.nothing { note = "" }
            guard asked, let said = now.outcome(since: before) else { return }
            asked = false
            note = said
            NanoMuseQuietly.say(said)
            NanoMuseFeedSync.shared.sync()
        }
    }

    private static var nothing: String { AppLocalized("There is nothing to look for yet. Say first what the feed is about.") }

    private func tell(_ words: String) {
        note = words
        UIAccessibility.post(notification: .announcement, argument: words)
    }

    private func press() {
        guard !asked, look.running != true else { return }
        guard !unknown else { tell(Self.nothing); return }
        asked = true
        note = ""
        before = look.last_at
        NanoMuseServerRooms.run(["op": "feed_look"], said: AppLocalized("Looking for new finds…")) { reason in
            asked = false
            tell(reason)
        }
    }
}

/// Not `disabled` while it runs: VoiceOver stays on it and hears that it is busy.
struct NanoMuseLookButton: View {
    var running: Bool
    var press: () -> Void

    var body: some View {
        Button(action: press) {
            HStack(spacing: 8) {
                if running { ProgressView().controlSize(.small) } else { Image(systemName: "magnifyingglass") }
                Text(AppLocalized("Look now"))
            }
            .font(.subheadline.weight(.medium))
            .padding(.horizontal, 16).padding(.vertical, 9)
            .background(NanoMuseTones.surface, in: Capsule())
        }
        .buttonStyle(.plain)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(Text(AppLocalized("Look now")))
        .accessibilityValue(Text(running ? AppLocalized("Looking for new finds…") : ""))
        .accessibilityAddTraits(.isButton)
        .accessibilityAction(.default, press)
    }
}

/// Tells VoiceOver, without moving it, that posts came in while the Feed is open.
struct NanoMuseNewPostsSaid: ViewModifier {
    var entries: [NanoMuseRemotePost]
    var on: Bool
    @State private var known: [NanoMuseRemotePost] = []

    func body(content: Content) -> some View {
        content
            .onAppear { known = entries }
            .nmOnChange(of: entries) { now in
                let fresh = NanoMuseRemotePost.arrived(now, after: known).count
                known = now
                if on, fresh > 0 { NanoMuseQuietly.say(String(format: AppLocalized("New posts in the Feed: %lld"), fresh)) }
            }
    }
}

/// The card being read stays where it is when posts come in above it. On iOS 16 the list moves.
struct NanoMuseReadingPlace: ViewModifier {
    var on: Bool
    @State private var place: String?

    func body(content: Content) -> some View {
        if #available(iOS 17.0, *) {
            content.scrollPosition(id: Binding(get: { on ? place : nil }, set: { if on { place = $0 } }), anchor: .top)
        } else {
            content
        }
    }

    struct Targets: ViewModifier {
        func body(content: Content) -> some View {
            if #available(iOS 17.0, *) { content.scrollTargetLayout() } else { content }
        }
    }
}

/// How much the server does by itself, one sentence for every level, in the Feed settings.
struct NanoMuseServerLevelSection: View {
    var look: NanoMuseFeedLook
    /// The choice until the server's rooms say the same.
    @State private var chosen: String?

    var body: some View {
        Section {
            Text(look.words()).font(.footnote).foregroundStyle(.secondary)
            if look.wishes != nil {
                NavigationLink(AppLocalized("What the feed is about")) { NanoMuseFeedWishesView() }
            }
            Text(look.wishes == nil
                ? AppLocalized("Your server writes the feed for all your devices. What it is about is set in the web app.")
                : AppLocalized("Your server writes the feed for all your devices."))
                .font(.footnote).foregroundStyle(.secondary)
            if look.wishes != nil {
                Text(AppLocalized("At the level Independent, Puck may go on searching the web after it has asked your private sources, and bring both together. At Balanced and Cautious it searches no more after that."))
                    .font(.footnote).foregroundStyle(.secondary)
            }
        } header: {
            Text(AppLocalized("Feed"))
        }
        if let level = look.level {
            Section {
                Picker(AppLocalized("Proactivity"), selection: Binding(get: { chosen ?? level }, set: choose)) {
                    ForEach(NanoMuseFeedLook.levels, id: \.self) { id in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(NanoMuseFeedLook.levelName(id))
                            Text(NanoMuseFeedLook.pace(id)).font(.footnote).foregroundStyle(.secondary)
                        }
                        .accessibilityElement(children: .combine)
                        .tag(id)
                    }
                }
                .pickerStyle(.inline)
                .labelsHidden()
                .nmOnChange(of: level) { _ in chosen = nil }
            } header: {
                Text(AppLocalized("Proactivity"))
            } footer: {
                Text(AppLocalized("How much your server does by itself. It also sets the pace of goals there. A change counts at once, on every device."))
            }
        }
    }

    private func choose(_ level: String) {
        guard level != (chosen ?? look.level) else { return }
        chosen = level
        NanoMuseServerRooms.run(["op": "proactivity_set", "level": level], said: AppLocalized("Saved for all devices")) { reason in
            chosen = nil
            UIAccessibility.post(notification: .announcement, argument: reason)
        }
    }
}
