//
//  PuckLinks.swift
//  nanoMuse
//
//  Where a link in the chat goes, for the finger and for VoiceOver alike, and what a message
//  carries besides its words: links, pictures, sound, video, files. The app's own links
//  (`minis://`, and `nanomuse://` as the system knows them) are not registered with the system, so
//  handing them to it opens nothing: they go to the chat, which shows the file or the space.
//

import SwiftUI
import UIKit

struct PuckLink: Equatable {
    enum Kind: Equatable { case link, image, audio, video, file }
    let kind: Kind
    let title: String
    let url: URL
    /// Shown in the message itself, `![…](…)`, and as it is written there.
    var source: String?

    /// "Open link: the page", "Open image: a cat".
    var action: String {
        let form: String
        switch kind {
        case .link: form = AppLocalized("Open link: %@")
        case .image: form = AppLocalized("Open image: %@")
        case .audio: form = AppLocalized("Open audio: %@")
        case .video: form = AppLocalized("Open video: %@")
        case .file: form = AppLocalized("Open file: %@")
        }
        return String(format: form, title)
    }

    /// "Image: a cat", for what stands among the words or beside them.
    static func spoken(_ kind: Kind, _ title: String) -> String {
        let word: String
        switch kind {
        case .link: return title
        case .image: word = AppLocalized("Image")
        case .audio: word = AppLocalized("Audio")
        case .video: word = AppLocalized("Video")
        case .file: word = AppLocalized("File")
        }
        return title.isEmpty ? word : word + ": " + title
    }

    /// The whole address, as a person reads it: without the scheme, umlauts as umlauts.
    var address: String {
        let text = url.absoluteString.removingPercentEncoding ?? url.absoluteString
        guard let range = text.range(of: "://") else { return text }
        var rest = String(text[range.upperBound...])
        if rest.hasSuffix("/") { rest.removeLast() }
        return rest
    }
}

enum PuckLinks {
    /// What a file is, by its ending. A page on the web is a link whatever it ends in, unless the
    /// message shows it.
    static func kind(_ url: URL, embedded: Bool = false) -> PuckLink.Kind {
        guard embedded || NanoMuseOwnScheme.isOwn(url.scheme) else { return .link }
        let ending = url.pathExtension.lowercased()
        if minisAudioExtensions.contains(ending) { return .audio }
        if minisVideoExtensions.contains(ending) { return .video }
        if embedded || minisImageExtensions.contains(ending) || ending == "heic" { return .image }
        return ending.isEmpty || url.path.contains("/spaces/") ? .link : .file
    }

    /// The address as the message's own text opens it: a name with umlauts or spaces, or one
    /// encoded twice, still finds its file.
    static func url(_ address: String) -> URL? {
        guard address.hasPrefix("minis://") else { return URL(string: address) }
        guard let url = URL(string: address) else { return encodeRawMinisURL(address) }
        guard url.path.contains("%"), let once = address.removingPercentEncoding, let fixed = encodeRawMinisURL(once) else { return url }
        return fixed
    }

    private static let forms = try? NSRegularExpression(
        pattern: #"(!?)\[((?:[^\[\]\n]|\[[^\[\]\n]*\])*)\]\((?:<([^>\n]+)>|((?:[^()\s<>]|\([^()\s]*\))+))[^)\n]*\)|https?://(?:[^\s<>()\[\]"'`*|]|\([^\s<>()\[\]"'`*|]*\))+"#)

    /// What the message links to and what it shows, each once, in their order.
    static func all(_ markdown: String) -> [PuckLink] {
        guard let forms else { return [] }
        var found: [PuckLink] = []
        let ns = markdown as NSString
        for match in forms.matches(in: markdown, range: NSRange(location: 0, length: ns.length)) {
            func part(_ index: Int) -> String? {
                let range = match.range(at: index)
                return range.location == NSNotFound ? nil : ns.substring(with: range)
            }
            let named = part(3) ?? part(4)
            let embedded = named != nil && part(1) == "!"
            let address = named ?? ns.substring(with: match.range).trimmingCharacters(in: CharacterSet(charactersIn: ".,;:!?"))
            guard let url = url(address), let scheme = url.scheme?.lowercased(), !["javascript", "data", "file", "about"].contains(scheme),
                  !found.contains(where: { $0.url == url }) else { continue }
            var title = NanoMuseSpoken.plain(part(2) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            let kind = kind(url, embedded: embedded)
            // A picture that is a link: its name is the name of the link.
            if title.isEmpty || title.hasPrefix("![") { title = name(url, kind) }
            found.append(PuckLink(kind: kind, title: title, url: url, source: embedded ? address : nil))
        }
        return found
    }

    private static func name(_ url: URL, _ kind: PuckLink.Kind) -> String {
        let last = url.lastPathComponent
        if kind != .link || NanoMuseOwnScheme.isOwn(url.scheme), !last.isEmpty, last != "/" { return last }
        return url.host ?? url.absoluteString
    }

    /// `![a cat](…)` as "Image: a cat", so that it is not read as if it were a sentence.
    static func naming(_ line: String) -> String {
        guard line.contains("!["), let forms else { return line }
        let ns = line as NSString
        var out = line
        for match in forms.matches(in: line, range: NSRange(location: 0, length: ns.length)).reversed() where match.range(at: 1).length > 0 {
            let place = match.range(at: 3).location == NSNotFound ? match.range(at: 4) : match.range(at: 3)
            guard place.location != NSNotFound, let url = url(ns.substring(with: place)), let range = Range(match.range, in: out) else { continue }
            let title = ns.substring(with: match.range(at: 2))
            out.replaceSubrange(range, with: PuckLink.spoken(kind(url, embedded: true), title.isEmpty ? url.lastPathComponent : title))
        }
        return out
    }

    // MARK: Opening

    /// True for a link the chat itself opens.
    @MainActor
    @discardableResult
    static func openOwn(_ url: URL) -> Bool {
        guard NanoMuseOwnScheme.isOwn(url.scheme) else { return false }
        let own = NanoMuseOwnScheme.internalURL(url)
        if ["session", "sessions", "open", "share"].contains(own.host ?? "") {
            NanoMuseOwnScheme.open(own.absoluteString)
        } else {
            MinisOpenURLBroker.shared.offer(own)
        }
        return true
    }

    /// Opens it as a tap in the message does: a picture in the chat's own viewer, a file or a space
    /// in the chat, everything else in the app it belongs to.
    @MainActor
    static func open(_ link: PuckLink, in message: UUID? = nil) {
        if let offer = link.offer(in: message) {
            if offer.button { offer.load() }
        } else if link.kind == .image, let message, let source = link.source {
            MarkdownImageTapRouter.postTap(messageId: message, sourceURL: source)
        } else if !openOwn(link.url) {
            UIApplication.shared.open(link.url)
        }
    }

    /// The pictures of a message, from a cell: it stands outside the chat view's environment and has
    /// no viewer of its own.
    @MainActor
    static func show(_ pictures: GalleryPresentation) {
        guard var top = UIApplication.shared.connectedScenes.compactMap({ $0 as? UIWindowScene })
            .first(where: { $0.activationState == .foregroundActive })?.keyWindow?.rootViewController else { return }
        while let next = top.presentedViewController { top = next }
        let host = UIHostingController(rootView: MessageImageGallery(items: pictures.items, startIndex: pictures.startIndex))
        host.modalPresentationStyle = .fullScreen
        host.view.backgroundColor = .clear
        top.present(host, animated: true)
    }

    /// Links and what the message shows, as actions; what does not fit is in one list.
    @MainActor
    static func actions(_ links: [PuckLink], speaker: String, message: UUID? = nil, most: Int = 6) -> [NanoMuseMessageAction] {
        // A picture that is not loaded is loaded with its action; while the text is still being written it has none.
        let links = links.filter { $0.offer(in: message)?.button ?? true }
        var all = links.prefix(most).map { link in NanoMuseMessageAction(title: link.offer(in: message)?.action ?? link.action) { open(link, in: message) } }
        if links.count > most {
            all.append(NanoMuseMessageAction(title: String(format: AppLocalized("Show all links (%lld)"), links.count)) {
                NanoMuseMessageReader.present(speaker: speaker, markdown: "", links: links, message: message)
            })
        }
        return all
    }
}

extension AttachmentMeta {
    /// What the person sent with a message, as the message's actions open it.
    var nmLink: PuckLink? {
        guard let url = PuckLinks.url(minisURL) else { return nil }
        return PuckLink(kind: isImage ? .image : isVideo ? .video : PuckLinks.kind(url) == .audio ? .audio : .file, title: fileName, url: url)
    }

    var nmSpoken: String { PuckLink.spoken(nmLink?.kind ?? .file, fileName) }
}
