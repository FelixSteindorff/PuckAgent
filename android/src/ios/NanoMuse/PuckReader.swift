//
//  PuckReader.swift
//  nanoMuse
//
//  With VoiceOver a message is one element, however many blocks, bubbles and steps it is drawn in,
//  and the same element for as long as it exists: it does not start anew when the reply grows, when
//  its cell is reused or when it is longer than the screen and scrolled with three fingers. A finger
//  anywhere on the reply finds it; a card in it is found by itself. The message list's cells come
//  and go with the scrolling and cannot promise that, so the view around the list answers for it.
//
//  Without VoiceOver none of this takes part. `on` = false gives the reading back to the cells,
//  which still have what they need for it (NanoMuseSpokenMessage, PuckStepSilence).
//

import SwiftUI
import UIKit

/// What the list tells about itself.
@MainActor
protocol PuckReaderSource: AnyObject {
    var nmList: UICollectionView? { get }
    var nmRows: [PuckRow] { get }
    func nmBridge(_ message: ChatMessage) -> CellStateBridgeV2
    /// In the list's own coordinates, also for what is not on the screen.
    func nmFrame(_ item: MessageListItem) -> CGRect?
    func nmCell(_ item: MessageListItem) -> UIView?
    /// Someone reads up in the conversation: what comes in below does not move it.
    /// `mine`: the own message being read.
    func nmReadsBack(at mine: UUID?)
    /// That is over, the list goes along again.
    func nmReadsOn()
    func nmShows(_ chat: AIChatViewModel) -> Bool
}

// MARK: - One element

final class PuckReadElement: UIAccessibilityElement {
    fileprivate(set) var row: PuckRow
    private weak var reader: PuckReaderView?
    private var heard: (written: String, spoken: String)?

    init(_ row: PuckRow, in reader: PuckReaderView) {
        self.row = row
        self.reader = reader
        super.init(accessibilityContainer: reader)
        isAccessibilityElement = true
    }

    private var speaker: String {
        guard let message = row.message else { return "" }
        if case .mine = row { return NanoMuseSpeaker.from(message.nmFromDevice, NanoMuseSpeaker.person) }
        return NanoMuseSpeaker.from(message.nmFromDevice, NanoMuseSpeaker.agent)
    }

    /// What was written, to tell the same message again when its blocks were stored and read anew.
    var written: String {
        switch row {
        case .mine(let message, _): return message.content
        case .reply(_, let blocks, _): return blocks.map(\.content).joined(separator: "\n")
        case .view, .working: return ""
        }
    }

    override var accessibilityLabel: String? {
        get {
            switch row {
            case .mine(let message, _):
                // What a routine asked is not the person's voice.
                return message.nmRoutine != nil ? PuckWords.mine(message) : speaker + ": " + PuckWords.mine(message)
            case .reply(_, let blocks, _):
                let now = written
                if heard?.written != now { heard = (now, PuckWords.reply(blocks)) }
                return speaker + ": " + (heard?.spoken ?? "")
            case .view(_, let name): return name
            case .working: return String(format: AppLocalized("%@ is on it"), NanoMuseSpeaker.agent)
            }
        }
        set {}
    }

    override var accessibilityValue: String? {
        get {
            switch row {
            case .mine(let message, _):
                if message.nmVoice != nil { return NanoMuseVoiceBubble.value(message) }
                return message.isQueued ? AppLocalized("Queued") : message.nmWorkingDevice ?? ""
            case .reply(let message, let blocks, _):
                guard !(reader?.source?.nmBridge(message).isActiveMessage ?? false) else { return "" }
                let rated = NanoMuseReplyRating.value(mid.flatMap { NanoMuseFeedback.shared.votes[$0] })
                return [rated, PuckSteps.failed(blocks)].filter { !$0.isEmpty }.joined(separator: ", ")
            case .working(let message, _, _): return PuckWorking.words(message)
            case .view: return ""
            }
        }
        set {}
    }

    override var accessibilityTraits: UIAccessibilityTraits {
        get {
            switch row {
            case .mine(let message, _): return message.nmVoice.map { $0.gone ? .staticText : [.button, .startsMediaSession] } ?? .staticText
            case .working: return [.staticText, .updatesFrequently]
            case .reply, .view: return .staticText
            }
        }
        set {}
    }

    /// The answer's id on every device; what is rated is the reply, not one of its blocks.
    private var mid: String? {
        if case .reply(_, let blocks, _) = row { return blocks.last { $0.kind == .text && $0.nmMid != nil }?.nmMid }
        return nil
    }

    var actions: [NanoMuseMessageAction] {
        guard let source = reader?.source, let message = row.message else { return [] }
        let bridge = source.nmBridge(message)
        let steps = { PuckSteps.action(for: message, around: $0) { bridge.toolSnapshots } }
        switch row {
        case .mine:
            guard message.nmRoutine == nil else { return [] }
            let delete = bridge.onDeleteFrom.map { delete in { [weak reader] in PuckMessageActions.confirmDelete(over: reader, delete) } }
            let own = PuckMessageActions.mine(message, withdraw: bridge.onWithdraw, edit: bridge.onEdit, retry: bridge.onRetry,
                                              screenshot: bridge.onCopyScreenshot, delete: delete)
            if message.nmVoice != nil { return NanoMuseVoiceBubble.rotor(message, own) }
            let text = PuckWords.text(message)
            return PuckMessageActions.arrange(own, markdown: text, links: message.attachments.compactMap(\.nmLink) + PuckLinks.all(text),
                                              speaker: speaker, steps: nil, message: message.id)
        case .reply(_, let blocks, _):
            let text = PuckWords.markdown(blocks)
            return PuckMessageActions.arrange(PuckMessageActions.reply(mid, bridge: bridge), markdown: text, links: PuckLinks.all(text),
                                              speaker: speaker, steps: steps(blocks.first), message: message.id)
        case .working: return [steps(nil)].compactMap { $0 }
        case .view: return []
        }
    }

    override var accessibilityCustomActions: [UIAccessibilityCustomAction]? {
        get { actions.map { action in UIAccessibilityCustomAction(name: action.title) { _ in action.run(); return true } } }
        set {}
    }

    override var accessibilityFrame: CGRect {
        get { reader?.shown(row.items) ?? .zero }
        set {}
    }

    override func accessibilityActivate() -> Bool {
        guard let message = row.message else { return false }
        switch row {
        case .mine:
            guard message.nmRoutine == nil else { return false }
            if message.nmVoice != nil { NanoMuseVoiceBubble.play(message); return true }
            let text = PuckWords.text(message)
            // Only a picture or a file: that is what it opens.
            if text.isEmpty, let link = message.attachments.first?.nmLink { PuckLinks.open(link); return true }
            guard !text.isEmpty else { return false }
            PuckMessageActions.read(text, links: PuckLinks.all(text), speaker: speaker, message: message.id)
            return true
        case .reply(_, let blocks, _):
            let text = PuckWords.markdown(blocks)
            guard !text.isEmpty else {
                guard let steps = PuckSteps.action(for: message, around: blocks.first, snapshots: { [weak self] in
                    self?.reader?.source?.nmBridge(message).toolSnapshots ?? []
                }) else { return false }
                steps.run()
                return true
            }
            PuckMessageActions.read(text, links: PuckLinks.all(text), speaker: speaker, message: message.id)
            return true
        case .view, .working: return false
        }
    }

    override func accessibilityElementDidBecomeFocused() {
        super.accessibilityElementDidBecomeFocused()
        reader?.focused(self)
    }

    override func accessibilityElementDidLoseFocus() {
        super.accessibilityElementDidLoseFocus()
        reader?.left(self)
    }

    override func accessibilityScroll(_ direction: UIAccessibilityScrollDirection) -> Bool {
        reader?.scroll(direction) ?? false
    }
}

// MARK: - The view around the list

final class PuckReaderView: UIView {
    /// The switch: false gives the reading back to the cells. For the test it is in the settings too.
    static var on: Bool {
        get { PuckReaderSwitch.shared.on }
        set { PuckReaderSwitch.shared.on = newValue }
    }

    /// The switch was used, also with a chat open: whoever asks next gets the other answer.
    static func switched() {
        for reader in readers.allObjects {
            reader.answered = nil
            reader.place = nil
        }
        UIAccessibility.post(notification: .layoutChanged, argument: nil)
    }

    weak var source: PuckReaderSource?
    private var kept: [String: PuckReadElement] = [:]
    /// Their keys as they stood in the conversation.
    private var order: [String] = []
    /// The answer for this turn of the run loop; VoiceOver asks many times in a row.
    private var answered: [NSObject]?

    var takesOver: Bool { Self.on && NanoMuseVoiceOver.shared.running && source != nil }

    // MARK: The stops

    /// The conversation's stops in their order: an element per message, the cells of the rest.
    var stops: [NSObject] {
        if let answered { return answered }
        guard let source else { return [] }
        let rows = source.nmRows
        let known = found(again: rows)
        var next: [String: PuckReadElement] = [:]
        let all: [NSObject] = rows.enumerated().map { index, row in
            if case .view(let item, _) = row, let cell = source.nmCell(item) { return cell }
            let element = known[index] ?? PuckReadElement(row, in: self)
            element.row = row
            next[row.key] = element
            return element
        }
        order = rows.map(\.key).filter { next[$0] != nil }
        kept = next
        answered = all
        DispatchQueue.main.async { [weak self] in self?.answered = nil }
        return all
    }

    /// The elements the rows had before, by the row's place. A chat read anew from the store has new
    /// ids for the same words: the element, and with it the place someone is at, stays. The same
    /// words may stand there many times ("yes", "yes"), so they are matched in the conversation's
    /// order and never across each other: from the end the two have most in common at, then the rest.
    private func found(again rows: [PuckRow]) -> [Int: PuckReadElement] {
        var found: [Int: PuckReadElement] = [:]
        for (index, row) in rows.enumerated() { found[index] = kept[row.key] }
        let keys = Set(rows.map(\.key))
        let old = order.compactMap { key in kept[key].map { (key: key, element: $0) } }
        guard found.count < rows.count, old.contains(where: { !keys.contains($0.key) && Self.words($0.element.row) != nil }) else { return found }
        // Who kept the id is a fixed point, everybody else goes by the words.
        let before = old.map { keys.contains($0.key) ? $0.key : Self.words($0.element.row) }
        let now = rows.map { kept[$0.key] != nil ? $0.key : Self.words($0) }
        func same(_ one: Int, _ other: Int) -> Bool { before[one] != nil && before[one] == now[other] }
        let most = min(before.count, now.count)
        var head = 0, tail = 0
        while head < most, same(head, head) { head += 1 }
        while tail < most, same(before.count - 1 - tail, now.count - 1 - tail) { tail += 1 }
        if head >= tail { tail = min(tail, most - head) } else { head = min(head, most - tail) }
        for index in 0..<head { found[index] = old[index].element }
        for back in 0..<tail { found[now.count - 1 - back] = old[before.count - 1 - back].element }
        var places: [String: [Int]] = [:]
        for index in (head..<(before.count - tail)).reversed() { if let words = before[index] { places[words, default: []].append(index) } }
        var least = head
        for index in head..<(now.count - tail) {
            guard let words = now[index] else { continue }
            while let place = places[words]?.last, place < least { places[words]?.removeLast() }
            guard let place = places[words]?.popLast() else { continue }
            found[index] = old[place].element
            least = place + 1
        }
        return found
    }

    /// Whose words and which; nil for what is no message.
    private static func words(_ row: PuckRow) -> String? {
        switch row {
        case .mine(let message, _): return message.content.isEmpty ? nil : "m" + message.content
        case .reply(_, let blocks, _):
            // The words alone: what a step brought is stored differently from how it came in.
            let words = PuckWords.markdown(blocks)
            let all = words.isEmpty ? blocks.map(\.content).joined(separator: "\n") : words
            return all.isEmpty ? nil : "r" + all
        case .view, .working: return nil
        }
    }

    /// Forgets the answer at once, when the list has just changed.
    func changed() { answered = nil }

    override var accessibilityElements: [Any]? {
        get { takesOver ? stops : super.accessibilityElements }
        set { super.accessibilityElements = newValue }
    }

    override func accessibilityElementCount() -> Int { takesOver ? stops.count : super.accessibilityElementCount() }

    override func accessibilityElement(at index: Int) -> Any? {
        guard takesOver else { return super.accessibilityElement(at: index) }
        return stops.indices.contains(index) ? stops[index] : nil
    }

    override func index(ofAccessibilityElement element: Any) -> Int {
        guard takesOver else { return super.index(ofAccessibilityElement: element) }
        return stops.firstIndex { $0 === element as AnyObject } ?? NSNotFound
    }

    // MARK: Rotors

    /// One's own messages and the replies, each with a way through of its own.
    override var accessibilityCustomRotors: [UIAccessibilityCustomRotor]? {
        get {
            guard takesOver else { return super.accessibilityCustomRotors }
            return [
                rotor(AppLocalized("My messages")) { if case .mine(let message, _) = $0 { return message.nmRoutine == nil } else { return false } },
                rotor(String(format: AppLocalized("Replies from %@"), NanoMuseSpeaker.agent)) { if case .reply = $0 { return true } else { return false } },
            ]
        }
        set { super.accessibilityCustomRotors = newValue }
    }

    private func rotor(_ name: String, _ wanted: @escaping (PuckRow) -> Bool) -> UIAccessibilityCustomRotor {
        UIAccessibilityCustomRotor(name: name) { [weak self] ask in
            guard let self else { return nil }
            let all = stops, forward = ask.searchDirection == .next
            let from = position(of: ask.currentItem.targetElement as? NSObject, in: all) ?? (forward ? -1 : all.count)
            let way = forward ? Array(all.indices.filter { $0 > from }) : all.indices.filter { $0 < from }.reversed()
            let next = way.lazy.compactMap { all[$0] as? PuckReadElement }.first { wanted($0.row) }
            return next.map { UIAccessibilityCustomRotorItemResult(targetElement: $0, targetRange: nil) }
        }
    }

    /// Also for what is inside a card: the card's place.
    private func position(of element: NSObject?, in all: [NSObject]) -> Int? {
        var now = element
        for _ in 0..<60 {
            guard let here = now else { return nil }
            if let found = all.firstIndex(where: { $0 === here }) { return found }
            now = (here as? UIView)?.superview ?? (here as? UIAccessibilityElement)?.accessibilityContainer as? NSObject
        }
        return nil
    }

    // MARK: Where they are

    /// The part of the list nothing stands in front of.
    private var open: CGRect {
        guard let list = source?.nmList else { return .zero }
        return list.bounds.inset(by: list.adjustedContentInset)
    }

    private func whole(_ items: [MessageListItem]) -> CGRect {
        items.compactMap { source?.nmFrame($0) }.reduce(CGRect.null) { $0.union($1) }
    }

    /// `UIAccessibility.convertToScreenCoordinates` leaves out where the view stands in its window
    /// when nobody has asked for accessibility yet (seen on iOS 27); this does not.
    static func screen(_ rect: CGRect, in view: UIView) -> CGRect {
        guard let window = view.window else { return rect }
        return window.convert(view.convert(rect, to: nil), to: window.screen.coordinateSpace)
    }

    /// On the screen, from the first block to the last; what is scrolled away does not count while
    /// some of it shows.
    func shown(_ items: [MessageListItem]) -> CGRect {
        guard let list = source?.nmList else { return .zero }
        let all = whole(items)
        guard !all.isNull else { return .zero }
        let seen = all.intersection(open)
        return Self.screen(seen.isNull || seen.height < 1 ? all : seen, in: list)
    }

    /// What a finger finds at a point of this view.
    func found(at point: CGPoint) -> NSObject? {
        guard takesOver, let source, let list = source.nmList else { return nil }
        let place = convert(point, to: list)
        guard open.contains(place) else { return nil }
        let all = stops
        // A card stands in the middle of its reply and is found by itself.
        for case let cell as UIView in all where cell.frame.contains(place) {
            if let inside = PuckFront.last(at: Self.screen(CGRect(origin: place, size: .zero), in: list).origin, in: cell, depth: 0) { return inside }
        }
        return all.first { stop in
            guard let element = stop as? PuckReadElement else { return false }
            return whole(element.row.touched).contains(place)
        }
    }

    @available(iOS 18.0, *)
    override func accessibilityHitTest(_ point: CGPoint, event: UIEvent?) -> Any? {
        found(at: point) ?? super.accessibilityHitTest(point, event: event)
    }

    /// The same, asked by the app's outermost view (PuckFront), for a point of the window.
    static func found(at point: CGPoint, under root: UIView) -> NSObject? {
        guard on, NanoMuseVoiceOver.shared.running else { return nil }
        for reader in readers.allObjects where reader.window != nil && reader.window === root.window && reader.isDescendant(of: root) && reader.reachable {
            if let found = reader.found(at: reader.convert(point, from: nil)) { return found }
        }
        return nil
    }

    // MARK: Where VoiceOver is

    /// The stop VoiceOver is at, nil when it is somewhere else.
    private(set) weak var place: PuckReadElement?

    /// VoiceOver is at the line that says what the agent does. When that is over, the answer is
    /// read, so nothing else needs to say that it is there.
    static var followsTheWork: Bool {
        on && readers.allObjects.contains { if case .working = $0.place?.row { return true } else { return false } }
    }

    func left(_ element: PuckReadElement) {
        if place === element { place = nil }
        wayBack.left(element)
    }

    private lazy var wayBack = PuckWayBack(self)

    /// A stop of the conversation, or something inside one.
    func holds(_ element: NSObject) -> Bool { position(of: element, in: stops) != nil }

    @objc private func voiceOverWent(_ note: Notification) {
        guard takesOver, window != nil else { return }
        wayBack.went(from: note.userInfo?[UIAccessibility.unfocusedElementUserInfoKey] as? NSObject,
                     to: note.userInfo?[UIAccessibility.focusedElementUserInfoKey] as? NSObject)
    }

    /// The list has been scrolled to somewhere on request, by a button that may be gone now: the
    /// place goes along, to that message or to the latest.
    func goes(to message: UUID?) {
        guard takesOver else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.45) { [weak self] in
            guard let self, takesOver else { return }
            answered = nil
            let all = stops.compactMap { $0 as? PuckReadElement }
            let target = message.map { id in all.first { $0.row.message?.id == id } } ?? all.last { $0.row.message != nil }
            if let target { move(target) }
        }
    }

    static func goesToLatest(in chat: AIChatViewModel) {
        for reader in readers.allObjects where reader.source?.nmShows(chat) == true && reader.window != nil { reader.goes(to: nil) }
    }

    /// VoiceOver is at the message field: nobody reads further up any more.
    static func readsOn() {
        for reader in readers.allObjects where reader.takesOver && reader.window != nil && reader.reachable { reader.source?.nmReadsOn() }
    }

    /// The conversation may have changed. Someone who waited at the line that says what the agent
    /// does is taken to what came of it once that line is gone; everybody else stays.
    func turned() {
        answered = nil
        guard takesOver, let waited = place, case .working = waited.row, !moving else { return }
        guard !stops.contains(where: { $0 === waited }) else { return }
        moving = true
        // The last words and their cell come in the same moment.
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.3) { [weak self] in
            guard let self else { return }
            moving = false
            answered = nil
            guard place === waited, let last = stops.last, last !== waited else { return }
            place = nil
            move(last)
        }
    }

    private var moving = false
    /// How the place is moved; the tests listen here.
    var move: (NSObject) -> Void = { UIAccessibility.post(notification: .layoutChanged, argument: $0) }

    private static let readers = NSHashTable<PuckReaderView>.weakObjects()

    override func didMoveToWindow() {
        super.didMoveToWindow()
        guard window != nil, !Self.readers.contains(self) else { return }
        Self.readers.add(self)
        NotificationCenter.default.addObserver(self, selector: #selector(voiceOverWent), name: UIAccessibility.elementFocusedNotification, object: nil)
    }

    /// Not behind the menu or another room.
    var reachable: Bool {
        var view: UIView? = self
        while let now = view {
            if now.isHidden || now.alpha < 0.01 || now.accessibilityElementsHidden { return false }
            view = now.superview
        }
        return true
    }

    // MARK: Moving with them

    /// Brings what VoiceOver has just come to onto the screen.
    func focused(_ element: PuckReadElement) {
        place = element
        guard let source, let list = source.nmList else { return }
        let all = stops
        if let last = all.last(where: { ($0 as? PuckReadElement)?.row.message != nil }), last !== element, all.last !== element {
            if case .mine(let message, _) = element.row { source.nmReadsBack(at: message.id) } else { source.nmReadsBack(at: nil) }
        } else {
            source.nmReadsOn()
        }
        let items = element.row.items
        // Heights above are estimates until their cells were there once, so it may take a second look.
        for _ in 0..<3 {
            let frame = whole(items), open = open
            let seen = frame.intersection(open)
            if frame.isNull || !seen.isNull && seen.height >= min(44, frame.height) - 0.5 { break }
            let top = frame.minY - list.adjustedContentInset.top
            let bottom = frame.maxY - list.bounds.height + list.adjustedContentInset.bottom
            let wanted = frame.minY < open.minY || frame.height > open.height ? top : bottom
            let least = -list.adjustedContentInset.top
            let most = max(least, list.contentSize.height - list.bounds.height + list.adjustedContentInset.bottom)
            list.setContentOffset(CGPoint(x: list.contentOffset.x, y: min(max(wanted, least), most)), animated: false)
            list.layoutIfNeeded()
        }
        // A card that was off the screen has its cell now.
        guard case .view(let item, _) = element.row else { return }
        DispatchQueue.main.async { [weak self] in
            self?.changed()
            if let cell = self?.source?.nmCell(item) { UIAccessibility.post(notification: .layoutChanged, argument: cell) }
        }
    }

    /// Three fingers: a screen up or down, the place in the conversation stays. `.down` is the way down the
    /// page, to what is later: iOS passes it when the fingers go up.
    func scroll(_ direction: UIAccessibilityScrollDirection) -> Bool {
        guard let list = source?.nmList else { return false }
        let step = max(open.height - 40, 80)
        let least = -list.adjustedContentInset.top
        let most = max(least, list.contentSize.height - list.bounds.height + list.adjustedContentInset.bottom)
        let wanted: CGFloat
        switch direction {
        case .down, .next: wanted = list.contentOffset.y + step
        case .up, .previous: wanted = list.contentOffset.y - step
        default: return false
        }
        let target = min(max(wanted, least), most)
        guard abs(target - list.contentOffset.y) > 1 else { return false }
        source?.nmReadsBack(at: nil)
        list.setContentOffset(CGPoint(x: list.contentOffset.x, y: target), animated: false)
        list.layoutIfNeeded()
        let page = Int(((target - least) / step).rounded(.up)) + 1, pages = Int(((most - least) / step).rounded(.up)) + 1
        UIAccessibility.post(notification: .pageScrolled, argument: String(format: AppLocalized("Page %1$lld of %2$lld"), page, max(page, pages)))
        return true
    }

    override func accessibilityScroll(_ direction: UIAccessibilityScrollDirection) -> Bool {
        takesOver ? scroll(direction) : super.accessibilityScroll(direction)
    }
}

// MARK: - Back to where someone was

/// Something was opened over the conversation, from a message or a card in it: the steps, a file, a
/// picture, a question. When it is closed, VoiceOver is back at that message, not at the top.
@MainActor
final class PuckWayBack {
    private unowned let reader: PuckReaderView
    private(set) weak var from: NSObject?

    init(_ reader: PuckReaderView) { self.reader = reader }

    /// Something is presented over the conversation and not on its way out.
    var covered: Bool {
        var next: UIResponder? = reader
        while let now = next, !(now is UIViewController) { next = now.next }
        var controller = next as? UIViewController
        while let now = controller {
            if let over = now.presentedViewController, !over.isBeingDismissed { return true }
            controller = now.parent
        }
        return false
    }

    func left(_ element: NSObject) { if from == nil, covered { from = element } }

    func went(from old: NSObject?, to new: NSObject?) {
        if covered {
            if from == nil, let old, reader.holds(old) { from = old }
            return
        }
        guard let was = from else { return }
        from = nil
        // It is there already, or was and has gone on.
        guard new !== was, old !== was, reader.reachable, reader.holds(was) else { return }
        reader.move(was)
    }
}

/// What the reader says for a cell, silent in the cell itself: the words beside a card.
struct PuckSaidElsewhere: ViewModifier {
    @ObservedObject private var voiceOver = NanoMuseVoiceOver.shared
    @ObservedObject private var isOn = PuckReaderSwitch.shared
    func body(content: Content) -> some View { content.accessibilityHidden(voiceOver.running && isOn.on) }
}
