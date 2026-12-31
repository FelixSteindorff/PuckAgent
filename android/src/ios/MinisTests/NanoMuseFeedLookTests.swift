import SwiftUI
import XCTest
@testable import Minis

final class NanoMuseFeedLookTests: XCTestCase {
    /// The rooms as every server sends them, those before the look around too.
    private let rooms: [String: Any] = [
        "stamp": "s", "tasks": ["waiting": [], "running": [], "planned": [], "done": []],
        "ideas": ["ideas": [], "answered": []], "triggers": ["items": []], "posts": [],
    ]

    private func look(_ feed: [String: Any]) throws -> NanoMuseFeedLook {
        try XCTUnwrap(NanoMuseServerRoomsData.parse(rooms.merging(["feed": feed]) { $1 })?.feed)
    }

    private func post(_ id: String, _ title: String, area: String = "research", at: Int = 1_800_000_000) throws -> NanoMuseRemotePost {
        try XCTUnwrap(NanoMuseRemotePost(row: ["id": id, "kind": "post", "title": title, "text": "See [the page](https://news.example/a).", "area": area,
                                               "created_at": at, "device_name": "Server"]))
    }

    func testAnOlderServerHasNoLook() throws {
        let data = try XCTUnwrap(NanoMuseServerRoomsData.parse(rooms), "its rooms are read as before")
        XCTAssertNil(data.feed)
    }

    func testTheNextLookIsNamed() throws {
        let now = try XCTUnwrap(NanoMuseFeedLook.date("2026-12-30T12:00+00:00"), "the server leaves the seconds out")
        XCTAssertEqual(NanoMuseFeedLook.date("2026-12-30T12:00:00.250+00:00")?.timeIntervalSince(now) ?? 0, 0.25, accuracy: 0.01)
        let soon = try look(["paused_by": "", "next_at": "2026-12-30T12:00+00:00"])
        XCTAssertEqual(soon.next(now: now), AppLocalized("The next look for new finds starts in a moment."))
        let later = try look(["paused_by": "", "next_at": "2026-12-31T15:20+00:00"])
        let tomorrow = try XCTUnwrap(NanoMuseFeedLook.date("2026-12-31T15:20+00:00"))
        XCTAssertTrue(later.next(now: now).contains(tomorrow.formatted(.dateTime.weekday(.wide))))
        XCTAssertFalse(later.next(now: tomorrow.addingTimeInterval(-120)).contains(tomorrow.formatted(.dateTime.weekday(.wide))))
    }

    func testEveryReasonForNoLookHasItsWords() throws {
        let reasons = ["switched_off", "off", "strict", "no_model", "nothing_known"]
        let words = try reasons.map { try look(["paused_by": $0]).next() }
        XCTAssertEqual(Set(words).count, reasons.count)
        XCTAssertFalse(words.contains(""))
        XCTAssertEqual(try look(["paused_by": "", "running": true]).next(), AppLocalized("Looking for new finds…"))
        XCTAssertEqual(Set(NanoMuseFeedLook.levels.map(NanoMuseFeedLook.pace)).count, 4)
    }

    func testALookThatWasAskedForSaysHowItEnded() throws {
        let before = "2026-12-30T10:00:00.000+00:00", after = "2026-12-30T12:00:00.000+00:00"
        XCTAssertNil(try look(["running": true, "last_at": before]).outcome(since: before))
        XCTAssertNil(try look(["running": false, "last_at": before, "last_result": "failed"]).outcome(since: before), "that was the one before")
        XCTAssertEqual(try look(["last_at": after, "last_result": "nothing"]).outcome(since: before), AppLocalized("Nothing new found."))
        XCTAssertEqual(try look(["last_at": after, "last_result": "failed"]).outcome(since: nil), AppLocalized("The look for new finds did not work."))
        XCTAssertEqual(try look(["last_at": after, "last_result": "posted"]).outcome(since: before), "", "the posts speak for themselves")
    }

    func testThePostOfTheDaySaysSoFirst() throws {
        let day = try post("a", "Two appointments", area: "day").spoken(origin: "From Server", time: "08:00")
        XCTAssertEqual(day, AppLocalized("Your day") + ", Two appointments, See the page., From Server, 08:00")
        XCTAssertTrue(try post("b", "Night train").spoken(origin: "From Server", time: "08:00").hasPrefix("Night train"))
    }

    func testOnlyWhatCameInCountsAsNew() throws {
        let old = try post("a", "A"), new = try post("b", "B", at: 1_800_000_100), late = try post("c", "C", at: 1_700_000_000)
        XCTAssertEqual(NanoMuseRemotePost.arrived([new, old, late], after: [old]).map(\.id), ["b"])
        XCTAssertEqual(NanoMuseRemotePost.arrived([old], after: [old, new]).map(\.id), [], "one was removed")
        XCTAssertEqual(NanoMuseRemotePost.arrived([late], after: []).map(\.id), [], "the first sync brings old ones")
    }

    /// Posts that come in above leave the one being read where it is; at the very top they show.
    @MainActor
    func testTheReadingPlaceHolds() async throws {
        guard #available(iOS 17.0, *) else { throw XCTSkip("the list moves on iOS 16") }
        final class Model: ObservableObject { @Published var ids = (0..<40).map { "p\($0)" } }
        struct Page: View {
            @ObservedObject var model: Model
            var body: some View {
                ScrollView {
                    LazyVStack(spacing: 14) {
                        Text("top")
                        ForEach(["today"], id: \.self) { _ in
                            ForEach(model.ids, id: \.self) { id in Text(id).frame(maxWidth: .infinity).frame(height: 120) }
                        }
                    }
                    .modifier(NanoMuseReadingPlace.Targets())
                }
                .modifier(NanoMuseReadingPlace(on: true))
            }
        }
        for (start, moves) in [(1500.0, true), (0.0, false)] {
            let model = Model()
            let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
            let window = UIWindow(windowScene: scene)
            window.frame = CGRect(x: 0, y: 0, width: 390, height: 800)
            window.rootViewController = UIHostingController(rootView: Page(model: model))
            window.makeKeyAndVisible()
            defer { window.isHidden = true }
            func settle() async { try? await Task.sleep(nanoseconds: 700_000_000); window.layoutIfNeeded() }
            await settle()
            var views: [UIView] = [window], scroll: UIScrollView?
            while !views.isEmpty, scroll == nil { let v = views.removeFirst(); scroll = v as? UIScrollView; views += v.subviews }
            let list = try XCTUnwrap(scroll)
            let rest = list.contentOffset.y
            if start > 0 { list.setContentOffset(CGPoint(x: 0, y: start), animated: false) }
            await settle()
            let before = list.contentOffset.y
            model.ids = ["new1", "new2"] + model.ids
            await settle()
            let moved = list.contentOffset.y - before
            if moves { XCTAssertEqual(moved, 268, accuracy: 30) } else { XCTAssertEqual(list.contentOffset.y, rest, accuracy: 30) }
        }
    }
}
