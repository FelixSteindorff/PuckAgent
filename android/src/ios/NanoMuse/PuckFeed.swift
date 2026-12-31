//
//  PuckFeed.swift
//  nanoMuse
//
//  Where a post of the Feed has its news from, to be opened: a list in the post for everyone, and
//  actions of the card with VoiceOver. How the person marked a post is the card's value.
//

import SwiftUI

@MainActor
enum PuckFeed {
    /// The links of a post, those in its text first. Pictures from the web are under the words of the
    /// post (PuckPostPictures) and no source.
    static func links(_ text: String, sources: [String] = []) -> [PuckLink] {
        PuckLinks.all(([text] + sources).joined(separator: "\n")).filter { $0.source == nil || NanoMuseOwnScheme.isOwn($0.url.scheme) }
    }

    /// "Liked, Saved", or nothing.
    static func state(liked: Bool, saved: Bool) -> String {
        [liked ? AppLocalized("Liked") : "", saved ? AppLocalized("Saved") : ""].filter { !$0.isEmpty }.joined(separator: ", ")
    }

    static func said(liked: Bool) { NanoMuseVoiceOver.say(liked ? AppLocalized("Liked") : AppLocalized("Like removed")) }
}

/// The state and the links of a card.
struct PuckFeedCard: ViewModifier {
    let title: String
    let links: [PuckLink]
    let liked: Bool
    let saved: Bool

    func body(content: Content) -> some View {
        content
            .accessibilityValue(Text(verbatim: PuckFeed.state(liked: liked, saved: saved)))
            .nanoMuseRotorActions(PuckLinks.actions(links, speaker: title))
    }
}

/// The links under a post, one line each.
struct PuckFeedSources: View {
    let links: [PuckLink]
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        if !links.isEmpty {
            VStack(alignment: .leading, spacing: 10) {
                Text(AppLocalized("Sources")).font(.footnote.weight(.semibold)).foregroundStyle(.secondary).accessibilityAddTraits(.isHeader)
                ForEach(links, id: \.url) { link in
                    Button { open(link) } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(link.title).font(.subheadline).foregroundStyle(NanoMuseTones.action)
                            Text(link.address).font(.caption).foregroundStyle(.secondary).lineLimit(2)
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(Text(verbatim: link.title == link.address ? link.title : link.title + ", " + link.address))
                    .accessibilityAddTraits(.isLink)
                    .accessibilityAction { open(link) }
                }
            }
        }
    }

    /// What the chat opens itself needs this sheet out of the way.
    private func open(_ link: PuckLink) {
        guard NanoMuseOwnScheme.isOwn(link.url.scheme) else { PuckLinks.open(link); return }
        dismiss()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { PuckLinks.open(link) }
    }
}
