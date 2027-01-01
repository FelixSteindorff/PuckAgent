//
//  PuckChatLocks.swift
//  Puck
//
//  Tells the server which chats are locked on this iPhone, by their ids alone, so that a search
//  there leaves them out. The whole list goes each time: when it changes, and when the app comes to
//  the front, because the server may be a new one that has heard nothing yet.
//

import Combine
import Foundation
import UIKit

@MainActor
final class PuckChatLocks {
    static let shared = PuckChatLocks()

    /// The sign-in, and its chats that are locked; nil while these are not known.
    var state: @MainActor () -> (key: String, chats: [String])? = {
        let locks = SessionLockStore.shared
        guard let key = NanoMuseCloud.apiKey, !key.isEmpty,
              let chats = NanoMuseSync.shared.cids(of: locks.globalEnabled ? locks.lockedSessionIds : []) else { return nil }
        return (key, chats)
    }
    var send: @MainActor ([String: Any]) async throws -> Void = { _ = try await NanoMuseCloud.changePlan($0) }
    /// Seconds until the next try.
    var pauses: [Double] = [5, 30, 120, 600]

    private var watching: Set<AnyCancellable> = []
    private var told: (key: String, chats: [String])?
    private var sending: Task<Void, Never>?

    func start() {
        guard watching.isEmpty else { return }
        // both announce a change before it is made: looked at a moment later, once for many
        SessionLockStore.shared.objectWillChange.merge(with: NanoMuseSync.shared.objectWillChange)
            .debounce(for: .seconds(1), scheduler: RunLoop.main)
            .sink { [weak self] in self?.tell() }
            .store(in: &watching)
        NotificationCenter.default.publisher(for: UIApplication.didBecomeActiveNotification)
            .sink { [weak self] _ in self?.tell(again: true) }
            .store(in: &watching)
        tell(again: true)
    }

    func tell(again: Bool = false) {
        guard let (key, chats) = state() else { return }
        if !again, let told, told.key == key, told.chats == chats { return }
        let before = sending
        before?.cancel() // the newest list counts, and arrives last
        told = (key, chats)
        let body = Self.body(chats: chats, phone: NanoMuseInstallation.deviceId, key: key)
        sending = Task { [weak self] in
            await before?.value
            guard let self, !Task.isCancelled else { return }
            for pause in pauses + [nil] {
                do {
                    try await send(body)
                    return
                } catch {
                    if Task.isCancelled { return }
                    guard Self.worthAnotherTry(error), let pause else { break }
                    try? await Task.sleep(nanoseconds: UInt64(pause * 1_000_000_000))
                    if Task.isCancelled { return }
                }
            }
            told = nil
        }
    }

    nonisolated static func body(chats: [String], phone: String, key: String) -> [String: Any] {
        ["op": "locks", "phone": phone, "sign_in": String(key.prefix(10)), "chats": chats]
    }

    /// A server that does not know this, or a relay with none behind it, is asked again at the next start.
    nonisolated static func worthAnotherTry(_ error: Error) -> Bool {
        guard let status = (error as? NanoMuseCloudError)?.status else { return true }
        return !(400..<500).contains(status) || status == 408 || status == 429
    }
}
