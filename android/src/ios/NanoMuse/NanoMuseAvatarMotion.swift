//
//  NanoMuseAvatarMotion.swift
//  nanoMuse
//
//  The face in motion: one short looping clip per mood. They are made on the
//  account's server together with the poses (nanomuse/avatar/studio.py) and land
//  here through the profile's `clips` (relay 0.29, NanoMuseProfileSync), next to
//  the pictures (`avatar/motion/<mood>.mp4`). The face view plays whichever exists
//  for the current mood and falls back to the still.
//

import Foundation
import SwiftUI
import UIKit

@MainActor
final class NanoMuseAvatarMotion: ObservableObject {
    static let shared = NanoMuseAvatarMotion()

    /// The moods that get a clip. Not `error`.
    nonisolated static let animated: [NanoMuseMood] = [.idle, .working, .waiting, .happy]

    /// The clips on disk, by mood.
    @Published private(set) var clips: [NanoMuseMood: URL] = [:]
    /// Bumped whenever a clip file is written or removed, so a player on the same path is rebuilt.
    @Published private(set) var clipVersion = 0

    private init() {
        rescan()
    }

    // MARK: Paths

    nonisolated static var directory: URL {
        NanoMuseFaceStore.directory.appendingPathComponent("motion", isDirectory: true)
    }

    nonisolated static func clipFile(_ mood: NanoMuseMood) -> URL {
        directory.appendingPathComponent("\(mood.rawValue).mp4")
    }

    /// The bundled dragon's clip for a mood (`dragon-<mood>.mp4`), when the bundle has it.
    nonisolated static func dragonClip(_ mood: NanoMuseMood) -> URL? {
        Bundle.main.url(forResource: "dragon-\(mood.rawValue)", withExtension: "mp4")
    }

    func rescan() {
        var found: [NanoMuseMood: URL] = [:]
        for mood in NanoMuseMood.allCases {
            let url = Self.clipFile(mood)
            if let size = (try? FileManager.default.attributesOfItem(atPath: url.path))?[.size] as? NSNumber, size.intValue > 0 {
                found[mood] = url
            }
        }
        clips = found
    }

    // MARK: State

    /// A new face, or none: the old clips belonged to the old face.
    func clear() {
        try? FileManager.default.removeItem(at: Self.directory)
        clipVersion += 1
        rescan()
    }

    /// A clip another device drew arrived as a file (NanoMuseProfileSync): the players rebuild.
    func clipLanded() {
        clipVersion += 1
        rescan()
    }
}
