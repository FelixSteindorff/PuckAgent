//
//  PuckPictures.swift
//  nanoMuse
//
//  Pictures in a text the agent wrote. A picture is requested as soon as it is drawn, and its
//  address goes out with the request, so a page the agent read could have it write one that carries
//  private things. The server names the addresses that did not come from the model (`pictures` on an
//  answer or a post); any other picture is its description with a button that names the site and
//  loads it. A video is held back the same way, because its first frame is fetched like a picture.
//  Files on the phone and what the person's own relay hands out load as ever. The web app's side of
//  this is web/src/components/Picture.tsx, and docs/sentinel.md says why.
//

import SwiftUI
import UIKit

/// Asked from the main thread and from wherever text is measured, hence the lock.
final class PuckPictures: @unchecked Sendable {
    static let shared = PuckPictures()

    /// Something may load now, could not be loaded, or its text is finished.
    static let changed = Notification.Name("puck.pictures.changed")

    enum Kind: Equatable { case picture, video }

    /// What stands in the place of a picture that is not loaded.
    struct Offer: Equatable {
        let source: String
        let kind: Kind
        let name: String
        let host: String
        /// Not while the text is still being written, and not without a site to name.
        let button: Bool
        let failed: Bool

        var words: String {
            guard failed else { return name }
            return name + ": " + PuckPictures.failure(kind)
        }

        /// On the button.
        var title: String {
            String(format: kind == .video ? AppLocalized("Load video from %@") : AppLocalized("Load picture from %@"), host)
        }

        /// Among the actions of a message, where several pictures are told apart by their names.
        var action: String {
            String(format: kind == .video ? AppLocalized("Load video: %1$@, from %2$@") : AppLocalized("Load picture: %1$@, from %2$@"), name, host)
        }

        @MainActor func load() { PuckPictures.shared.ask(self) }
    }

    private let lock = NSLock()
    /// What the person had loaded since the app started; the address went out already.
    private var asked = Set<String>()
    /// Asked for and not there yet: these are spoken when they arrive or fail.
    private var pressed: [String: Offer] = [:]
    /// The chat's bubble → the addresses its answers may load.
    private var known: [UUID: Set<String>] = [:]
    private var writing: [UUID: Date] = [:]
    /// A text nobody writes on for this long is finished, even if its end was never told.
    static let pause: TimeInterval = 5
    /// The last thing told about a picture the person asked for.
    @MainActor private(set) var said = ""

    // MARK: Addresses

    /// One spelling per request, as `canonical` in nanomuse/links.py: scheme and host in lower case,
    /// other letters in the host as Punycode, no default port, no fragment, `/` for an empty path,
    /// escapes in capitals. Nothing is dropped that a server would see. Nil for what is no plain
    /// address on the web.
    static func address(_ source: String) -> String? {
        let text = source.trimmingCharacters(in: .whitespacesAndNewlines)
        guard text.utf8.count <= 4000, let mark = text.range(of: "://"),
              !text.unicodeScalars.contains(where: { $0.properties.isWhitespace || $0.value < 0x20 || $0.value == 0x7F || $0 == "\\" }) else { return nil }
        let scheme = text[..<mark.lowerBound].lowercased()
        guard let usual = ["http": 80, "https": 443][scheme] else { return nil }
        let whole = text[mark.upperBound...].unicodeScalars.prefix { $0 != "#" }
        let place = whole.prefix { $0 != "/" && $0 != "?" }
        let rest = whole[place.endIndex...]
        let path = rest.prefix { $0 != "?" }
        let query = rest[path.endIndex...].dropFirst()
        guard let (name, port) = split(String(place)), let host = host(name) else { return nil }
        return scheme + "://" + host + (port == nil || port == usual ? "" : ":\(port ?? 0)")
            + (path.isEmpty ? "/" : escaped(String(path))) + (query.isEmpty ? "" : "?" + escaped(String(query)))
    }

    private static func split(_ place: String) -> (host: String, port: Int?)? {
        guard !place.contains("@") else { return nil }
        let colon = place.hasPrefix("[") ? place.range(of: "]:").map { place.index(after: $0.lowerBound) } : place.firstIndex(of: ":")
        guard let colon else { return (place, nil) }
        let number = place[place.index(after: colon)...]
        if number.isEmpty { return (String(place[..<colon]), nil) }
        guard number.utf8.allSatisfy({ (48...57).contains($0) }), let port = Int(number), port <= 65535 else { return nil }
        return (String(place[..<colon]), port)
    }

    /// The host as it is asked for. The server makes "ss" of an "ß", this phone asks for the letter
    /// itself: such a picture waits for its button.
    private static func host(_ name: String) -> String? {
        if name.hasPrefix("[") { return name.hasSuffix("]") ? name.lowercased() : nil }
        let plain = name.precomposedStringWithCompatibilityMapping.lowercased().precomposedStringWithCompatibilityMapping
            .replacingOccurrences(of: "\u{3002}", with: ".")
        var labels = plain.components(separatedBy: ".")
        let dot = labels.count > 1 && labels.last == ""
        if dot { labels.removeLast() }
        var out: [String] = []
        for label in labels {
            guard let label = punycode(label), (1...63).contains(label.utf8.count), !label.contains("%") else { return nil }
            out.append(label)
        }
        return out.joined(separator: ".") + (dot ? "." : "")
    }

    /// RFC 3492. `URL` does this only since iOS 17.
    private static func punycode(_ label: String) -> String? {
        let signs = label.unicodeScalars.map { Int($0.value) }
        let basic = label.unicodeScalars.filter(\.isASCII)
        guard basic.count < signs.count else { return label }
        guard signs.count <= 63 else { return nil }
        var out = String(String.UnicodeScalarView(basic)) + (basic.isEmpty ? "" : "-")
        var (n, delta, bias, done) = (128, 0, 72, basic.count)
        while done < signs.count {
            let next = signs.filter { $0 >= n }.min() ?? n
            delta += (next - n) * (done + 1)
            n = next
            for sign in signs {
                if sign < n { delta += 1 }
                guard sign == n else { continue }
                var (q, k) = (delta, 36)
                while true {
                    let t = min(max(k - bias, 1), 26)
                    let digit = q < t ? q : t + (q - t) % (36 - t)
                    out.unicodeScalars.append(Unicode.Scalar(UInt8(digit < 26 ? digit + 97 : digit + 22)))
                    if q < t { break }
                    q = (q - t) / (36 - t)
                    k += 36
                }
                var step = done == basic.count ? delta / 700 : delta / 2
                step += step / (done + 1)
                bias = 0
                while step > 455 { step /= 35; bias += 36 }
                bias += 36 * step / (step + 38)
                (delta, done) = (0, done + 1)
            }
            (delta, n) = (delta + 1, n + 1)
        }
        return "xn--" + out
    }

    private static let plain = Set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789/%:@!$&'()*+,;=?~-._[]|{}^".utf8)

    private static func escaped(_ text: String) -> String {
        var bytes: [UInt8] = text.utf8.flatMap { plain.contains($0) ? [$0] : Array(String(format: "%%%02X", $0).utf8) }
        func hex(_ byte: UInt8) -> Bool { (48...57).contains(byte) || (65...70).contains(byte) || (97...102).contains(byte) }
        for at in bytes.indices.dropLast(2) where bytes[at] == 37 && hex(bytes[at + 1]) && hex(bytes[at + 2]) {
            for one in [at + 1, at + 2] where bytes[one] > 96 { bytes[one] -= 32 }
        }
        return String(decoding: bytes, as: UTF8.self)
    }

    private static func origin(_ address: String) -> String? {
        guard let parts = URLComponents(string: address), let scheme = parts.scheme, let host = parts.host else { return nil }
        return "\(scheme)://\(host):\(parts.port ?? 0)"
    }

    /// Whether loading it asks a computer that is neither this phone nor the person's own relay.
    static func isForeign(_ source: String) -> Bool {
        // A bare path is a file in the chat's folder.
        guard let colon = source.firstIndex(of: ":") else { return false }
        let scheme = source[..<colon].trimmingCharacters(in: .whitespaces).lowercased()
        if ["minis", "nanomuse", "file", "data"].contains(scheme) || scheme.contains("/") { return false }
        guard let address = address(source), let own = origin(address) else { return true }
        let relay = UserDefaults.standard.string(forKey: NanoMuseCloud.relayPreference)?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        return own != Self.address(relay.isEmpty ? NanoMuseCloud.defaultBase : relay).flatMap(origin)
    }

    static func failure(_ kind: Kind) -> String {
        kind == .video ? AppLocalized("The video could not be loaded.") : AppLocalized("The picture could not be loaded.")
    }

    // MARK: What stands there

    /// Nil when it may be drawn; otherwise what stands in its place.
    func offer(_ source: String, _ kind: Kind = .picture, name: String, in message: UUID?) -> Offer? {
        guard Self.isForeign(source) else { return nil }
        lock.lock()
        let list = message.flatMap { known[$0] } ?? [], busy = message.map { writing[$0] != nil } ?? false
        lock.unlock()
        return offer(source, kind, name: name, known: list, writing: busy)
    }

    /// The same for a text that brings its list itself: a post.
    func offer(_ source: String, _ kind: Kind = .picture, name: String, known list: Set<String>, writing: Bool = false) -> Offer? {
        guard Self.isForeign(source) else { return nil }
        let address = Self.address(source)
        lock.lock()
        let free = address.map { list.contains($0) || asked.contains($0) } ?? false
        lock.unlock()
        // The record of failures is the loader's own; after a minute it tries again by itself.
        let failed = free && NativeMediaImageCache.shared.isRecentlyFailed(source)
        guard !free || failed else { return nil }
        let host = address.flatMap { URLComponents(string: $0) }.map { ($0.host ?? "") + ($0.port.map { ":\($0)" } ?? "") } ?? ""
        let words = name.trimmingCharacters(in: .whitespacesAndNewlines)
        return Offer(source: source, kind: kind, name: words.isEmpty ? (kind == .video ? AppLocalized("Video") : AppLocalized("Image")) : words,
                     host: host, button: !host.isEmpty && (!writing || failed), failed: failed)
    }

    // MARK: What changes it

    /// The addresses the server named for an answer in this bubble; a bubble can hold several answers.
    func learn(_ addresses: [String], in message: UUID) {
        let new = Self.set(addresses)
        guard !new.isEmpty else { return }
        lock.lock()
        let before = known[message] ?? []
        known[message] = before.union(new)
        lock.unlock()
        if !new.isSubset(of: before) { tell() }
    }

    static func set(_ addresses: [String]?) -> Set<String> { Set((addresses ?? []).compactMap(address)) }

    /// The chat puts words into a bubble; `done` with the last ones.
    func wrote(_ message: UUID, done: Bool) {
        lock.lock()
        let before = writing[message] != nil
        writing[message] = done ? nil : Date()
        lock.unlock()
        if done {
            if before { tell() }
        } else if !before {
            wait(message, Self.pause)
        }
    }

    private func wait(_ message: UUID, _ time: TimeInterval) {
        DispatchQueue.main.asyncAfter(deadline: .now() + time) { [weak self] in
            guard let self else { return }
            self.lock.lock()
            let last = self.writing[message]
            self.lock.unlock()
            guard let last else { return }
            let left = Self.pause - Date().timeIntervalSince(last)
            if left > 0.05 { self.wait(message, left) } else { self.wrote(message, done: true) }
        }
    }

    /// The person wants to see it.
    @MainActor
    func ask(_ offer: Offer) {
        guard let address = Self.address(offer.source) else { return }
        lock.lock()
        asked.insert(address)
        pressed[address] = offer
        lock.unlock()
        NativeMediaImageCache.shared.clearFailure(offer.source)
        NanoMuseVoiceOver.say(AppLocalized("Loading…"))
        tell()
    }

    /// From the loader: it is there, or it is not. Said only to a person who asked for it; the
    /// cursor stays where it is.
    func ended(_ source: String, loaded: Bool) {
        guard let address = Self.address(source) else { return }
        lock.lock()
        let offer = pressed.removeValue(forKey: address)
        lock.unlock()
        guard let offer else { return }
        let words = loaded ? PuckLink.spoken(offer.kind == .video ? .video : .image, offer.name) : offer.name + ": " + Self.failure(offer.kind)
        Task { @MainActor in
            self.said = words
            NanoMuseVoiceOver.say(words)
        }
    }

    private func tell() {
        DispatchQueue.main.async { NotificationCenter.default.post(name: Self.changed, object: nil) }
    }

    /// For the tests.
    func forget() {
        lock.lock()
        asked = []
        pressed = [:]
        known = [:]
        writing = [:]
        lock.unlock()
    }
}

extension ChatMessage {
    /// The answer with this id stands in this bubble, and brings the addresses it may load.
    @MainActor
    func nmPictures(of mid: String) {
        PuckPictures.shared.learn(NanoMuseSync.shared.pictures(of: mid), in: id)
    }
}

extension PuckLink {
    /// The address as Markdown reads it, which is the one that would be requested: entities and
    /// escaped signs are the signs themselves.
    var picture: String? {
        source?.replacingOccurrences(of: "&amp;", with: "&").replacingOccurrences(of: #"\\([!-/:-@\[-`{-~])"#, with: "$1", options: .regularExpression)
    }

    /// Nil when it can be opened; a picture that is not loaded is loaded first.
    func offer(in message: UUID?) -> PuckPictures.Offer? {
        guard let source = picture, kind == .image || kind == .video else { return nil }
        return PuckPictures.shared.offer(source, kind == .video ? .video : .picture, name: title == url.lastPathComponent ? "" : title, in: message)
    }
}

// MARK: - In the text of an answer

/// Description and button. The size is worked out from the words alone, because TextKit asks for it
/// long before there is a view.
final class PuckOfferView: UIView {
    private static let gap: CGFloat = 6, inset = UIEdgeInsets(top: 10, left: 14, bottom: 10, right: 14)
    private static let most: CGFloat = 400
    let offer: PuckPictures.Offer

    private static func fonts() -> (UIFont, UIFont) { (.preferredFont(forTextStyle: .body), .preferredFont(forTextStyle: .subheadline)) }

    private static func measure(_ text: String, _ font: UIFont, _ width: CGFloat) -> CGSize {
        let box = (text as NSString).boundingRect(with: CGSize(width: max(width, 40), height: .greatestFiniteMagnitude),
                                                  options: [.usesLineFragmentOrigin, .usesFontLeading], attributes: [.font: font], context: nil)
        return CGSize(width: ceil(box.width), height: ceil(box.height))
    }

    private static func layout(_ offer: PuckPictures.Offer, width: CGFloat) -> (words: CGRect, button: CGRect?) {
        let width = min(max(width, 80), most), (body, small) = fonts()
        let words = CGRect(origin: .zero, size: CGSize(width: width, height: measure(offer.words, body, width).height))
        guard offer.button else { return (words, nil) }
        let title = measure(offer.title, small, width - inset.left - inset.right)
        return (words, CGRect(x: 0, y: words.maxY + gap, width: min(title.width + inset.left + inset.right + 1, width),
                              height: max(title.height + inset.top + inset.bottom, 44)))
    }

    static func bounds(_ offer: PuckPictures.Offer, width: CGFloat) -> CGRect {
        let places = layout(offer, width: width)
        return CGRect(x: 0, y: 0, width: min(max(width, 80), most), height: (places.button ?? places.words).maxY + gap)
    }

    init(_ offer: PuckPictures.Offer, width: CGFloat) {
        self.offer = offer
        super.init(frame: Self.bounds(offer, width: width))
        let places = Self.layout(offer, width: width), (body, small) = Self.fonts()
        let label = UILabel(frame: places.words)
        label.text = offer.words
        label.font = body
        label.textColor = .secondaryLabel
        label.numberOfLines = 0
        addSubview(label)
        guard let place = places.button else { return }
        let button = UIButton(type: .system)
        button.frame = place
        button.setTitle(offer.title, for: .normal)
        button.titleLabel?.font = small
        button.titleLabel?.numberOfLines = 0
        button.titleLabel?.textAlignment = .center
        button.backgroundColor = .secondarySystemBackground
        button.layer.cornerRadius = 12
        button.accessibilityLabel = offer.action
        button.addAction(UIAction { _ in offer.load() }, for: .touchUpInside)
        addSubview(button)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }
}

/// Keeps an eye on one picture in a text: whether it is held back, and when that changes.
final class PuckHeldBack {
    private(set) var shown: PuckPictures.Offer?
    /// It was held back once, so the view that stood there has to go when the picture comes.
    private(set) var ever = false
    private var observer: NSObjectProtocol?

    /// `change` runs on the main thread, when what stands there is no longer what should.
    init(_ source: String, now: @escaping () -> PuckPictures.Offer?, change: @escaping () -> Void) {
        guard PuckPictures.isForeign(source) else { return }
        observer = NotificationCenter.default.addObserver(forName: PuckPictures.changed, object: nil, queue: .main) { [weak self] _ in
            guard let self, self.ever, now() != self.shown else { return }
            change()
        }
    }

    deinit { if let observer { NotificationCenter.default.removeObserver(observer) } }

    func show(_ offer: PuckPictures.Offer?) {
        shown = offer
        if offer != nil { ever = true }
    }
}

// MARK: - In a post

/// The pictures a post shows, under its words: the words themselves are drawn without them.
struct PuckPostPictures: View {
    let text: String
    let known: [String]?

    static func links(_ text: String) -> [PuckLink] {
        PuckLinks.all(text).filter { $0.kind == .image && ["http", "https"].contains($0.url.scheme?.lowercased() ?? "") }
    }

    /// Those that are not loaded, as actions of the card that stands for the whole post.
    @MainActor
    static func actions(_ text: String, _ known: [String]?) -> [NanoMuseMessageAction] {
        links(text).compactMap { link in
            guard let source = link.picture, let offer = PuckPictures.shared.offer(source, name: name(link), known: PuckPictures.set(known)), offer.button else { return nil }
            return NanoMuseMessageAction(title: offer.action) { offer.load() }
        }
    }

    static func name(_ link: PuckLink) -> String { link.title == link.url.lastPathComponent ? "" : link.title }

    var body: some View {
        let links = Self.links(text)
        if !links.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                ForEach(links, id: \.url) { link in PuckPostPicture(source: link.picture ?? link.url.absoluteString, name: Self.name(link), known: PuckPictures.set(known)) }
            }
        }
    }
}

private struct PuckPostPicture: View {
    let source: String
    let name: String
    let known: Set<String>
    @State private var picture: UIImage?
    @State private var turn = 0

    var body: some View {
        // `turn` only makes the view look again.
        let offer = turn >= 0 ? PuckPictures.shared.offer(source, name: name, known: known) : nil
        Group {
            if let picture {
                Image(uiImage: picture).resizable().scaledToFit().frame(maxWidth: 400, maxHeight: 400, alignment: .leading)
                    .clipShape(RoundedRectangle(cornerRadius: 8))
                    .accessibilityLabel(Text(verbatim: name.isEmpty ? AppLocalized("Image") : name))
                    .accessibilityAddTraits(.isImage)
            } else if let offer {
                VStack(alignment: .leading, spacing: 6) {
                    Text(verbatim: offer.words).foregroundStyle(.secondary)
                    if offer.button {
                        Button(offer.title) { offer.load() }
                            .buttonStyle(.bordered)
                            .accessibilityLabel(Text(verbatim: offer.action))
                    }
                }
            } else {
                ProgressView().accessibilityLabel(Text(AppLocalized("Loading…")))
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: PuckPictures.changed)) { _ in turn += 1 }
        .task(id: offer == nil) {
            guard offer == nil, picture == nil else { return }
            picture = await Self.load(source)
            turn += 1
        }
    }

    private static func load(_ source: String) async -> UIImage? {
        let key = minisMediaCacheKey(for: source)
        if let there = NativeMediaImageCache.shared.image(for: key) {
            PuckPictures.shared.ended(source, loaded: true)
            return there
        }
        guard let url = URL(string: source) else { return nil }
        let data = try? await URLSession.shared.data(from: url).0
        // The page was left in the meantime: that is no failure.
        guard !Task.isCancelled else { return nil }
        let picture = data.flatMap { downsampleImageData($0, maxPixelSize: 1600) }
        if let picture { NativeMediaImageCache.shared.set(picture, for: key) } else { NativeMediaImageCache.shared.recordFailure(source) }
        PuckPictures.shared.ended(source, loaded: picture != nil)
        return picture
    }
}
