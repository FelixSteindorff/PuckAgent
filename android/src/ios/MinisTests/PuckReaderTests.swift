import SwiftUI
import XCTest
@testable import Minis

/// The conversation as VoiceOver walks through it, in the real list: one element per message, the
/// same one for as long as the message exists, found by a finger wherever the message is drawn.
@MainActor
final class PuckReaderTests: XCTestCase {
    private var window: UIWindow!
    private var vm: AIChatViewModel!

    override func setUp() async throws {
        XCTAssertTrue(AccessibilityOn.ready)
        NanoMuseVoiceOver.shared.running = true
        vm = AIChatViewModel()
    }

    override func tearDown() async throws {
        window?.isHidden = true
        window = nil
        NanoMuseVoiceOver.shared.running = UIAccessibility.isVoiceOverRunning
    }

    private func text(_ words: String, mid: String? = nil) -> AssistantBlock {
        let block = AssistantBlock(kind: .text, content: words)
        block.nmMid = mid
        return block
    }

    private func step(_ name: String, _ status: ToolBlockStatus = .success) -> AssistantBlock {
        AssistantBlock(kind: .shellTool(command: name), content: "", toolStatus: status, toolUseId: name)
    }

    private func mine(_ words: String) -> ChatMessage { ChatMessage(role: .user, content: words) }
    private func reply(_ blocks: AssistantBlock...) -> ChatMessage { ChatMessage(role: .assistant, content: "", blocks: blocks) }

    /// The list on the screen with these messages.
    private func show(_ messages: [ChatMessage]) async throws -> PuckReaderView {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        vm.messages = messages
        let list = CollectionViewMessageListV3(vm: vm, inputFocused: false, onRetryMessage: { _ in }, onEdit: { _ in }, onDeleteFrom: { _ in }, onCompact: nil,
                                               onForceSync: nil, onScreenshotImage: { _ in },
                                               maxContentWidth: 0, floatingBarHeight: 0, inputBarHeight: 60)
        window = UIWindow(windowScene: scene)
        window.rootViewController = UIHostingController(rootView: list)
        window.isHidden = false
        try await settle()
        return try XCTUnwrap(find(PuckReaderView.self, in: window))
    }

    private func settle() async throws {
        for _ in 0..<6 {
            try await Task.sleep(nanoseconds: 60_000_000)
            window.layoutIfNeeded()
        }
    }

    private func find<V: UIView>(_ type: V.Type, in view: UIView) -> V? {
        if let found = view as? V { return found }
        for child in view.subviews { if let found = find(type, in: child) { return found } }
        return nil
    }

    private func labels(_ reader: PuckReaderView) -> [String] {
        (reader.accessibilityElements ?? []).compactMap { ($0 as? PuckReadElement)?.accessibilityLabel }
    }

    private func center(_ frame: CGRect, in view: UIView) -> CGPoint {
        let window = view.window!
        let point = window.convert(CGPoint(x: frame.midX, y: frame.midY), from: window.screen.coordinateSpace)
        return view.convert(point, from: nil)
    }

    private func leaves(_ object: NSObject, _ depth: Int = 0) -> [NSObject] {
        if depth > 60 || object.accessibilityElementsHidden { return [] }
        if object.isAccessibilityElement { return [object] }
        var children = object.accessibilityElements?.compactMap { $0 as? NSObject } ?? []
        let count = object.accessibilityElementCount()
        if children.isEmpty, count != NSNotFound, count > 0 { children = (0..<count).compactMap { object.accessibilityElement(at: $0) as? NSObject } }
        if children.isEmpty { children = (object as? UIView)?.subviews ?? [] }
        return children.flatMap { leaves($0, depth + 1) }
    }

    // MARK: One element

    func testEveryMessageIsOneElementInTheirOrder() async throws {
        let reader = try await show([
            mine("What is in the post?"),
            reply(text("I look."), step("mail"), text("Two letters."), step("open", .failed(message: "no")), text("One is a bill.")),
            mine("Thanks"),
            reply(step("a"), step("b")),
        ])
        let said = labels(reader)
        XCTAssertEqual(said.count, 4, "\(said)")
        XCTAssertEqual(reader.accessibilityElementCount(), 4)
        XCTAssertTrue(said[0].hasSuffix(": What is in the post?"))
        for words in ["I look.", "Two letters.", "One is a bill."] { XCTAssertTrue(said[1].contains(words), said[1]) }
        XCTAssertTrue(said[3].contains(AppLocalized("No answer in words, only steps")))
        let reply = try XCTUnwrap(reader.accessibilityElement(at: 1) as? PuckReadElement)
        XCTAssertEqual(reply.accessibilityValue, AppLocalized("1 step failed"))
        XCTAssertEqual(reader.index(ofAccessibilityElement: reply), 1)
        XCTAssertTrue(reply.accessibilityContainer as AnyObject === reader)
    }

    func testAFingerFindsTheSameReplyOnEveryBlock() async throws {
        let reader = try await show([mine("Go"), reply(text("First."), step("x"), text("Second."), step("y"), text("Third."))])
        let list = try XCTUnwrap(reader.source?.nmList)
        let element = try XCTUnwrap(reader.accessibilityElement(at: 1) as? PuckReadElement)
        XCTAssertEqual(element.row.items.count, 5)
        for item in element.row.items {
            let frame = try XCTUnwrap(reader.source?.nmFrame(item))
            let point = reader.convert(CGPoint(x: 40, y: frame.midY), from: list)
            XCTAssertTrue(reader.found(at: point) === element, "\(item)")
            let screen = PuckReaderView.screen(CGRect(x: 40, y: frame.midY, width: 1, height: 1), in: list)
            XCTAssertTrue(element.accessibilityFrame.contains(screen.origin), "the frame spans every block")
            guard #available(iOS 18.0, *) else { continue }
            XCTAssertTrue(reader.accessibilityHitTest(point, event: nil) as AnyObject === element)
        }
        let user = try XCTUnwrap(reader.accessibilityElement(at: 0) as? PuckReadElement)
        XCTAssertTrue(reader.found(at: center(user.accessibilityFrame, in: reader)) === user)
    }

    /// *A model at home did not answer*: text, then the buttons, each a stop of its own.
    func testTheWaysToTheInternetAreTextAndButtons() async throws {
        let held = reply()
        held.nmHeld = true
        held.error = "small at home does not answer right now."
        let found = leaves(try await show([mine("Hello"), held]))
        let heard = found.map { $0.accessibilityLabel ?? "" }
        let start = try XCTUnwrap(heard.firstIndex(of: held.error!), "\(heard)")
        let ways = ["Allow this time", "Always allow", "Retry"].map { AppLocalized(String.LocalizationValue($0)) }
        XCTAssertEqual(Array(heard[(start + 1)...].prefix(3)), ways, "\(heard)")
        XCTAssertEqual(heard.filter { $0.contains(held.error!) }.count, 1, "\(heard)")
        XCTAssertFalse(found[start].accessibilityTraits.contains(.button))
        for index in 1...3 { XCTAssertTrue(found[start + index].accessibilityTraits.contains(.button)) }

        // Something was written since: the message stays, and offers nothing that would do nothing.
        let later = leaves(try await show([mine("Hello"), held, mine("And now?"), reply(text("Yes."))])).map { $0.accessibilityLabel ?? "" }
        XCTAssertTrue(later.contains(held.error!), "\(later)")
        XCTAssertTrue(Set(later).isDisjoint(with: ways), "\(later)")
    }

    func testAnAnswerOfAnotherModelEndsWithWhoGaveIt() async throws {
        let mid = UUID().uuidString.lowercased()
        NanoMuseSync.shared.learnStoodIn(["model": "big", "instead": "small"], of: mid)
        let reader = try await show([mine("Hello"), reply(text("Hi.", mid: mid)), mine("And you?"), reply(text("Fine.", mid: UUID().uuidString))])
        let line = PuckStandIn.line(["model": "big", "instead": "small"])
        let elements = (0..<reader.accessibilityElementCount()).compactMap { reader.accessibilityElement(at: $0) as? NSObject }
        let heard = elements.map { ($0.accessibilityLabel ?? "") + "|" + ($0.accessibilityValue ?? "") }
        XCTAssertEqual(heard.count, 4, "\(heard)")
        XCTAssertTrue(heard[1].hasSuffix(line), "\(heard)")
        XCTAssertEqual(heard.filter { $0.contains(line) }.count, 1, "\(heard)")
    }

    func testACardInAReplyIsItsOwn() async throws {
        let card = NanoMuseFences.fence(NanoMuseGoalFlow.blockGoal, ["title": "Learn to swim", "why": "Summer"])
        let reader = try await show([mine("A goal"), reply(text("Here it is.\n\n" + card))])
        let stops = reader.accessibilityElements as? [NSObject] ?? []
        XCTAssertEqual(stops.count, 3)
        let element = try XCTUnwrap(stops[1] as? PuckReadElement)
        XCTAssertTrue(element.accessibilityLabel?.hasSuffix("Here it is.") ?? false, element.accessibilityLabel ?? "")
        XCTAssertTrue(stops[2] is UICollectionViewCell, "the card brings its own elements")
        XCTAssertEqual(PuckWords.card("Hi\n" + card), "Learn to swim")
        XCTAssertNil(PuckWords.card("Only words"))
    }

    func testTheElementStaysWhileTheReplyGrowsAndIsStored() async throws {
        let answer = reply(text("One"))
        let reader = try await show([mine("Go"), answer])
        let element = try XCTUnwrap(reader.accessibilityElement(at: 1) as? PuckReadElement)
        answer.blocks[0].content = "One and two"
        answer.blocks += [step("more"), text("Three")]
        vm.messages = vm.messages
        try await settle()
        XCTAssertTrue(reader.accessibilityElement(at: 1) as AnyObject === element)
        XCTAssertTrue(element.accessibilityLabel?.contains("Three") ?? false)
        // read anew from the store: new ids, the same words
        vm.messages = [mine("Go"), reply(text("One and two"), step("more"), text("Three"))]
        try await settle()
        XCTAssertTrue(reader.accessibilityElement(at: 1) as AnyObject === element)
        XCTAssertEqual(reader.accessibilityElementCount(), 2)
    }

    /// From the app's outermost view down, as VoiceOver does: the messages, and nothing of the cells.
    func testFromTheOutsideThereAreOnlyTheMessages() async throws {
        let reader = try await show([mine("Go"), reply(text("First."), step("x"), text("Second."))])
        let all = leaves(try XCTUnwrap(window.rootViewController?.view))
        XCTAssertEqual(all.count, 2, "\(all.map { $0.accessibilityLabel ?? "?" })")
        XCTAssertTrue(all.elementsEqual(reader.stops) { $0 === $1 })
    }

    // MARK: Long and far away

    func testScrollingInsideALongReplyKeepsItsElement() async throws {
        let long = (1...120).map { "Paragraph \($0) of a long answer." }.joined(separator: "\n\n")
        let reader = try await show([mine("Tell me all"), reply(text(long)), mine("And now?")])
        let list = try XCTUnwrap(reader.source?.nmList)
        let element = try XCTUnwrap(reader.accessibilityElement(at: 1) as? PuckReadElement)
        element.accessibilityElementDidBecomeFocused()
        let before = list.contentOffset.y
        XCTAssertTrue(element.accessibilityScroll(.up), "it is shown at its end")
        XCTAssertLessThan(list.contentOffset.y, before)
        reader.changed()
        XCTAssertTrue(reader.accessibilityElement(at: 1) as AnyObject === element)
        XCTAssertTrue(reader.found(at: CGPoint(x: reader.bounds.midX, y: reader.bounds.midY)) === element)
        XCTAssertLessThanOrEqual(element.accessibilityFrame.height, window.bounds.height + 1, "the part that shows")
        // its end was read, a new round of tokens elsewhere does not move the page
        let place = list.contentOffset.y
        vm.scrollToBottomSignal.send()
        try await settle()
        XCTAssertEqual(list.contentOffset.y, place, accuracy: 1)
    }

    private final class Plain: NSObject, UICollectionViewDataSource {
        func collectionView(_ view: UICollectionView, numberOfItemsInSection section: Int) -> Int { 60 }
        func collectionView(_ view: UICollectionView, cellForItemAt path: IndexPath) -> UICollectionViewCell { view.dequeueReusableCell(withReuseIdentifier: "c", for: path) }
    }

    /// Three fingers up go on to what is later, as in every list of the system. A list nobody has
    /// changed is asked with the names UIKit has for it, and says which way is which.
    func testThreeFingersGoTheWayOfAnyList() async throws {
        let scene = try XCTUnwrap(UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.first)
        window = UIWindow(windowScene: scene)
        let layout = UICollectionViewFlowLayout()
        layout.itemSize = CGSize(width: 300, height: 80)
        let plain = Plain(), list = UICollectionView(frame: window.bounds, collectionViewLayout: layout)
        list.register(UICollectionViewCell.self, forCellWithReuseIdentifier: "c")
        list.dataSource = plain
        window.rootViewController = UIViewController()
        window.rootViewController?.view.addSubview(list)
        window.isHidden = false
        try await settle()
        for (page, later) in [("accessibilityScrollDownPage", true), ("accessibilityScrollUpPage", false)] where list.responds(to: NSSelectorFromString(page)) {
            list.contentOffset.y = 1500
            try await settle()
            list.perform(NSSelectorFromString(page))
            try await settle()
            try await settle()
            XCTAssertGreaterThan(abs(list.contentOffset.y - 1500), 100, page)
            XCTAssertEqual(list.contentOffset.y > 1500, later, page)
        }
        // the conversation
        let reader = try await show((1...40).flatMap { [mine("Question \($0)"), reply(text("Answer \($0)\n\nwith a second line"))] })
        let chat = try XCTUnwrap(reader.source?.nmList)
        let middle = try XCTUnwrap(reader.accessibilityElement(at: 40) as? PuckReadElement)
        for (direction, later) in [(UIAccessibilityScrollDirection.down, true), (.up, false), (.next, true), (.previous, false)] {
            middle.accessibilityElementDidBecomeFocused()
            let before = chat.contentOffset.y
            XCTAssertTrue(middle.accessibilityScroll(direction))
            XCTAssertEqual(chat.contentOffset.y > before, later, "\(direction.rawValue)")
        }
        XCTAssertFalse(middle.accessibilityScroll(.left))
        // the end is the end
        for _ in 0..<60 where middle.accessibilityScroll(.down) {}
        XCTAssertEqual(chat.contentOffset.y, chat.contentSize.height - chat.bounds.height + chat.adjustedContentInset.bottom, accuracy: 1)
        XCTAssertFalse(middle.accessibilityScroll(.down))
    }

    /// One finger from message to message: the list never goes back, however long they are.
    func testGoingOnNeverScrollsBack() async throws {
        let long = (1...60).map { "Paragraph \($0) of a long answer with a few more words so that it takes more than one line." }.joined(separator: "\n\n")
        let table = "| A | B |\n|---|---|\n" + (1...12).map { "| \($0) | value \($0) |" }.joined(separator: "\n")
        let reader = try await show((1...4).flatMap { n in
            [mine("Question \(n)"), reply(text("Short.")), mine("More"), reply(text("Before."), step("s\(n)"), text(n % 2 == 0 ? long : "Look:\n\n" + table))]
        })
        let list = try XCTUnwrap(reader.source?.nmList)
        let all = reader.stops.compactMap { $0 as? PuckReadElement }
        XCTAssertEqual(all.count, 16)
        all[0].accessibilityElementDidBecomeFocused()
        try await settle()
        var before = list.contentOffset.y
        for (index, element) in all.enumerated() {
            element.accessibilityElementDidBecomeFocused()
            let at = list.contentOffset.y
            try await settle()
            XCTAssertGreaterThanOrEqual(at, before - 1, "\(index)")
            XCTAssertEqual(list.contentOffset.y, at, accuracy: 1, "\(index)")
            before = list.contentOffset.y
        }
    }

    func testAMessageFarUpIsThereAndComesIntoView() async throws {
        let messages = (1...40).flatMap { [mine("Question \($0)"), reply(text("Answer \($0)\n\nwith a second line"))] }
        let reader = try await show(messages)
        XCTAssertEqual(reader.accessibilityElementCount(), 80)
        let first = try XCTUnwrap(reader.accessibilityElement(at: 0) as? PuckReadElement)
        XCTAssertTrue(first.accessibilityLabel?.hasSuffix("Question 1") ?? false)
        first.accessibilityElementDidBecomeFocused()
        try await settle()
        let onScreen = window.screen.bounds.intersection(first.accessibilityFrame)
        XCTAssertGreaterThan(onScreen.height, 10)
        XCTAssertTrue(reader.found(at: center(first.accessibilityFrame, in: reader)) === first)
    }

    // MARK: What can be done with it

    func testActionsAndTheirOrder() async throws {
        let reader = try await show([
            mine("See [this](https://a.example/x)"),
            reply(text("Here ![roof](minis://attachments/roof.png)", mid: "m-1"), step("s"), text("and [there](https://b.example)", mid: "m-1")),
        ])
        let own = try XCTUnwrap(reader.accessibilityElement(at: 0) as? PuckReadElement), answer = try XCTUnwrap(reader.accessibilityElement(at: 1) as? PuckReadElement)
        XCTAssertEqual(own.accessibilityCustomActions?.map(\.name), [
            AppLocalized("Copy"), AppLocalized("Edit"), AppLocalized("Retry"), String(format: AppLocalized("Open link: %@"), "this"),
            AppLocalized("Delete From Here"), AppLocalized("Copy Screenshot"),
        ])
        XCTAssertEqual(answer.accessibilityCustomActions?.map(\.name), [
            AppLocalized("Copy"), AppLocalized("Reply"), AppLocalized("Read from Start"), String(format: AppLocalized("Open image: %@"), "roof"), String(format: AppLocalized("Open link: %@"), "there"),
            AppLocalized("Read in parts"), String(format: AppLocalized("Show steps (%lld)"), 1), AppLocalized("Good reply"), AppLocalized("Bad reply"),
            AppLocalized("Copy Screenshot"),
        ])
        _ = answer.accessibilityCustomActions?.first?.actionHandler?(answer.accessibilityCustomActions!.first!)
        XCTAssertEqual(UIPasteboard.general.string, "Here ![roof](minis://attachments/roof.png)\n\nand [there](https://b.example)")
    }

    func testAPictureAloneIsAMessage() async throws {
        let sent = mine("<user-attached-files>x</user-attached-files>")
        sent.attachments = [AttachmentMeta(path: "/var/minis/attachments/uploads/roof.jpg", size: 1, modified: Date())]
        let reader = try await show([sent])
        let element = try XCTUnwrap(reader.accessibilityElement(at: 0) as? PuckReadElement)
        XCTAssertTrue(element.accessibilityLabel?.hasSuffix(PuckLink.spoken(.image, "roof.jpg")) ?? false, element.accessibilityLabel ?? "")
        XCTAssertTrue(element.accessibilityCustomActions?.contains { $0.name == String(format: AppLocalized("Open image: %@"), "roof.jpg") } ?? false)
    }

    // MARK: Rotors

    func testARotorForOnesOwnMessagesAndOneForTheReplies() async throws {
        let card = NanoMuseFences.fence(NanoMuseGoalFlow.blockGoal, ["title": "Swim"])
        let reader = try await show([mine("One"), reply(text("First"), step("x"), text("again")), reply(text("Second\n\n" + card)), mine("Two"), reply(text("Third"))])
        let rotors = try XCTUnwrap(reader.accessibilityCustomRotors)
        XCTAssertEqual(rotors.map(\.name), [AppLocalized("My messages"), String(format: AppLocalized("Replies from %@"), NanoMuseSpeaker.agent)])
        func walk(_ rotor: UIAccessibilityCustomRotor, from start: NSObject?, _ direction: UIAccessibilityCustomRotor.Direction) -> [String] {
            var said: [String] = []
            var at = start
            while said.count < 10 {
                let ask = UIAccessibilityCustomRotorSearchPredicate()
                ask.searchDirection = direction
                if let at { ask.currentItem = UIAccessibilityCustomRotorItemResult(targetElement: at, targetRange: nil) }
                guard let next = rotor.itemSearchBlock(ask)?.targetElement as? PuckReadElement else { break }
                said.append(String(next.accessibilityLabel?.split(separator: " ").last ?? ""))
                at = next
            }
            return said
        }
        XCTAssertEqual(walk(rotors[0], from: nil, .next), ["One", "Two"])
        XCTAssertEqual(walk(rotors[1], from: nil, .next).count, 3)
        XCTAssertEqual(walk(rotors[0], from: reader.accessibilityElement(at: reader.accessibilityElementCount() - 1) as? NSObject, .previous), ["Two", "One"])
        let stops = try XCTUnwrap(reader.accessibilityElements as? [NSObject])
        let cell = try XCTUnwrap(stops.first { $0 is UICollectionViewCell } as? UICollectionViewCell)
        XCTAssertEqual(walk(rotors[0], from: cell.contentView, .next), ["Two"], "from inside a card")
    }

    // MARK: The line about the work

    func testOneLineSaysWhatTheAgentDoes() async throws {
        let answer = reply(step("Look through the mails", .running))
        answer.isAwaitingModelResponse = true
        vm.isProcessing = true
        let reader = try await show([mine("Mail?"), answer])
        XCTAssertEqual(reader.accessibilityElementCount(), 2)
        let line = try XCTUnwrap(reader.accessibilityElement(at: 1) as? PuckReadElement)
        XCTAssertEqual(line.accessibilityLabel, String(format: AppLocalized("%@ is on it"), NanoMuseSpeaker.agent))
        XCTAssertEqual(line.accessibilityValue, "Look through the mails")
        XCTAssertTrue(line.accessibilityTraits.contains(.updatesFrequently))
        answer.blocks[0].toolStatus = .success
        answer.blocks.append(step("Read the letter", .running))
        vm.messages = vm.messages
        try await settle()
        XCTAssertEqual(reader.accessibilityElementCount(), 2, "a step is no stop")
        XCTAssertTrue(reader.accessibilityElement(at: 1) as AnyObject === line)
        XCTAssertEqual(line.accessibilityValue, "Read the letter")
        answer.blocks[1].toolStatus = .success
        answer.blocks.append(text("Two"))
        XCTAssertEqual(PuckWorking.words(answer, waiting: false), AppLocalized("Writing the reply"))
        XCTAssertEqual(PuckWorking.words(answer, waiting: true), AppLocalized("Waiting for you"))
    }

    func testOnlyWhoWaitedAtTheLineIsTakenToTheAnswer() async throws {
        for waits in [true, false] {
            let answer = reply(step("Look", .running))
            answer.isAwaitingModelResponse = true
            vm.isProcessing = true
            let reader = try await show([mine("Mail?"), answer])
            var moved: [NSObject] = []
            reader.move = { moved.append($0) }
            let stop = try XCTUnwrap(reader.accessibilityElement(at: waits ? 1 : 0) as? PuckReadElement)
            stop.accessibilityElementDidBecomeFocused()
            XCTAssertEqual(PuckReaderView.followsTheWork, waits)
            answer.blocks[0].toolStatus = .success
            answer.blocks.append(text("Two letters."))
            answer.isAwaitingModelResponse = false
            vm.isProcessing = false
            vm.messages = vm.messages
            try await settle()
            try await settle()
            XCTAssertEqual(moved.count, waits ? 1 : 0)
            if waits { XCTAssertTrue((moved.first as? PuckReadElement)?.accessibilityLabel?.contains("Two letters.") ?? false) }
            stop.accessibilityElementDidLoseFocus()
            XCTAssertFalse(PuckReaderView.followsTheWork)
        }
    }

    // MARK: The same words more than once

    private func again(_ messages: [ChatMessage]) -> [ChatMessage] {
        messages.map { $0.role == .user ? mine($0.content) : reply(text($0.blocks[0].content)) }
    }

    func testTheSameWordsReadAnewKeepTheirOrder() async throws {
        let words = ["Yes", "Do that", "Yes", "Yes", "Yes, do that", "Yes"]
        let messages = words.flatMap { [mine($0), reply(text($0 == "Do that" ? "How?" : "Done."))] }
        let reader = try await show(messages)
        let before = try XCTUnwrap(reader.accessibilityElements as? [PuckReadElement])
        XCTAssertEqual(before.count, 12)
        func stands(_ expected: ArraySlice<PuckReadElement>, in now: ArraySlice<PuckReadElement>, _ what: String) {
            XCTAssertEqual(now.count, expected.count, what)
            for (index, pair) in zip(expected, now).enumerated() { XCTAssertTrue(pair.0 === pair.1, "\(what), \(index)") }
        }
        // the whole chat with new ids
        vm.messages = again(messages)
        try await settle()
        var now = try XCTUnwrap(reader.accessibilityElements as? [PuckReadElement])
        stands(before[...], in: now[...], "read anew")
        // and with one more of the same at its end
        vm.messages = again(messages) + [mine("Yes"), reply(text("Done."))]
        try await settle()
        now = try XCTUnwrap(reader.accessibilityElements as? [PuckReadElement])
        XCTAssertEqual(now.count, 14)
        stands(before[...], in: now[..<12], "one more")
        XCTAssertFalse(before.contains { $0 === now[12] || $0 === now[13] })
        // without its beginning, the end is what stays
        let longer = now
        vm.messages = again(Array(vm.messages.dropFirst(4)))
        try await settle()
        now = try XCTUnwrap(reader.accessibilityElements as? [PuckReadElement])
        stands(longer[4...], in: now[...], "without the first")
        XCTAssertEqual(Set(now.map(ObjectIdentifier.init)).count, now.count, "none twice")
        // some keep their ids, one of the equal ones in the middle got a new one
        var some = vm.messages
        some[4] = mine(some[4].content)
        vm.messages = some
        try await settle()
        stands(now[...], in: try XCTUnwrap(reader.accessibilityElements as? [PuckReadElement])[...], "one with a new id")
    }

    // MARK: A long chat

    func testAThousandMessagesDoNotHoldUpAnything() async throws {
        let body = (1...6).map { "Paragraph \($0) with **some** words and a [link](https://a.example/\($0))." }.joined(separator: "\n\n")
        let messages = (1...500).flatMap { [mine("Question \($0)"), reply(text("Answer \($0). " + body), step("s\($0)"), text(body))] }
        let answer = try XCTUnwrap(messages.last)
        answer.isAwaitingModelResponse = true
        vm.isProcessing = true
        let reader = try await show(messages)
        func timed(_ times: Int, _ run: () -> Void) -> Double {
            let start = CFAbsoluteTimeGetCurrent()
            for _ in 0..<times { run() }
            return (CFAbsoluteTimeGetCurrent() - start) * 1000 / Double(times)
        }
        reader.changed()
        let first = timed(1) { _ = reader.stops }
        let idle = timed(20) { reader.changed(); _ = reader.stops }
        let grows = timed(20) { answer.blocks[2].content += " And more."; reader.changed(); _ = reader.stops }
        let same = timed(200) { _ = reader.stops }
        let turned = timed(200) { reader.turned() }
        let finger = timed(20) { reader.changed(); _ = reader.found(at: CGPoint(x: reader.bounds.midX, y: reader.bounds.midY)) }
        let last = try XCTUnwrap(reader.stops.compactMap { $0 as? PuckReadElement }.last { if case .reply = $0.row { return true } else { return false } })
        let label = timed(20) { answer.blocks[2].content += " And more."; _ = last.accessibilityLabel }
        XCTAssertGreaterThanOrEqual(reader.stops.count, 1000)
        vm.messages = messages.map { $0.role == .user ? mine($0.content) : reply(text($0.blocks[0].content), step($0.blocks[1].content), text($0.blocks[2].content)) }
        try await settle()
        try await settle()
        reader.changed()
        let anew = timed(1) { _ = reader.stops }
        print(String(format: "LANGER-CHAT first %.1f idle %.1f grows %.1f same %.4f turned %.4f finger %.1f label %.2f anew %.1f ms", first, idle, grows, same, turned, finger, label, anew))
        XCTAssertLessThan(idle, 200)
        XCTAssertLessThan(grows, 200)
        XCTAssertLessThan(turned, 1, "nobody waits at the line, nothing is worked out")
    }

    // MARK: Reading further up, and back

    private func mode(_ reader: PuckReaderView) -> CollectionViewMessageListV3.ScrollMode? {
        (reader.source as? CollectionViewMessageListV3.Coordinator)?.scrollMode
    }

    func testReadingFurtherUpEndsAtTheLatestMessageAndAtTheField() async throws {
        let reader = try await show([mine("One"), reply(text("First")), mine("Two"), reply(text("Second"))])
        let all = try XCTUnwrap(reader.accessibilityElements as? [PuckReadElement])
        all[1].accessibilityElementDidBecomeFocused()
        XCTAssertTrue(mode(reader) == .userBrowsing)
        all[3].accessibilityElementDidBecomeFocused()
        XCTAssertTrue(mode(reader) == .autoScrolling)
        all[0].accessibilityElementDidBecomeFocused()
        XCTAssertTrue(mode(reader) == .userBrowsing)
        PuckReaderView.readsOn()
        XCTAssertTrue(mode(reader) == .autoScrolling)
    }

    func testTheButtonsBesideTheListTakeThePlaceAlong() async throws {
        let messages = (1...20).flatMap { [mine("Question \($0)"), reply(text("Answer \($0)\n\nwith a second line"))] }
        let reader = try await show(messages)
        var moved: [String] = []
        reader.move = { stop in
            moved.append((stop as? PuckReadElement)?.accessibilityLabel ?? "?")
            (stop as? PuckReadElement)?.accessibilityElementDidBecomeFocused()
        }
        for _ in 0..<2 {
            vm.forceScrollToTop.send()
            try await settle()
            try await settle()
        }
        XCTAssertEqual(moved.count, 2)
        let numbers = moved.compactMap { Int($0.split(separator: " ").last ?? "") }
        XCTAssertEqual(numbers.count, 2, "\(moved)")
        XCTAssertTrue(moved.allSatisfy { $0.contains("Question") }, "\(moved)")
        XCTAssertEqual(numbers.first.map { $0 - 1 }, numbers.last, "the second time one further up")
        vm.forceScrollToBottom.send()
        PuckReaderView.goesToLatest(in: vm)
        try await settle()
        try await settle()
        XCTAssertTrue(moved.last?.contains("Answer 20") ?? false, "\(moved)")
        XCTAssertTrue(mode(reader) == .autoScrolling)
        PuckReaderView.goesToLatest(in: AIChatViewModel())
        try await settle()
        try await settle()
        XCTAssertEqual(moved.count, 3, "another chat")
    }

    func testAfterClosingWhatAMessageOpenedItIsAtThatMessage() async throws {
        let reader = try await show([mine("One"), reply(text("First")), mine("Two")])
        var moved: [NSObject] = []
        reader.move = { moved.append($0) }
        let root = try XCTUnwrap(window.rootViewController), all = try XCTUnwrap(reader.accessibilityElements as? [PuckReadElement])
        let elsewhere = UIView()
        func went(_ from: NSObject, _ to: NSObject) {
            NotificationCenter.default.post(name: UIAccessibility.elementFocusedNotification, object: nil, userInfo: [
                UIAccessibility.unfocusedElementUserInfoKey: from, UIAccessibility.focusedElementUserInfoKey: to,
            ])
        }
        func opened() async { await withCheckedContinuation { done in root.present(UIViewController(), animated: false) { done.resume() } } }
        func closed() async { await withCheckedContinuation { done in root.dismiss(animated: false) { done.resume() } } }
        // VoiceOver lands at the top after closing
        await opened()
        all[1].accessibilityElementDidLoseFocus()
        went(all[1], elsewhere)
        XCTAssertTrue(moved.isEmpty)
        await closed()
        went(elsewhere, all[0])
        XCTAssertEqual(moved.count, 1)
        XCTAssertTrue(moved.first === all[1])
        went(all[1], all[2])
        XCTAssertEqual(moved.count, 1, "once")
        // The system found back by itself: nothing to do, now or with the next swipe.
        await opened()
        all[1].accessibilityElementDidLoseFocus()
        await closed()
        went(all[1], all[2])
        XCTAssertEqual(moved.count, 1)
        // Nothing was open.
        all[0].accessibilityElementDidLoseFocus()
        went(all[0], elsewhere)
        XCTAssertEqual(moved.count, 1)
    }

    func testWithoutVoiceOverTheListAnswersItself() async throws {
        let reader = try await show([mine("Hi"), reply(text("Hello"))])
        NanoMuseVoiceOver.shared.running = false
        XCTAssertNil(reader.accessibilityElements)
        XCTAssertNil(reader.found(at: CGPoint(x: reader.bounds.midX, y: reader.bounds.midY)))
    }
}
