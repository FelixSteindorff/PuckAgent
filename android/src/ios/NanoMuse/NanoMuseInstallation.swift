//
//  NanoMuseInstallation.swift
//  nanoMuse
//
//  The id this phone has on the account's hub and in its synced chats. It lives in the Keychain,
//  on this device only, so that the app installed again is the same device: with a new id its own
//  older messages would come back as another iPhone's. The preferences keep a copy. A backup
//  carries the preferences to a new phone but not the Keychain item, and that phone is another
//  device: the mark beside the copy tells the two apart.
//

import Foundation
import Security

enum NanoMuseInstallation {
    static let idKey = "nanomuse.hub.device_id"
    /// The copy in the preferences was put into this phone's Keychain.
    static let keptKey = "nanomuse.hub.device_id_kept"

    enum Found: Equatable {
        case id(String)
        case none
        /// Not to be read right now (the phone was not unlocked since its start).
        case locked
    }

    /// Which id to go by, and whether it has to be written to the Keychain.
    static func choose(keychain: Found, copy: String?, kept: Bool, new: () -> String) -> (id: String, write: Bool) {
        let copy = copy.flatMap { $0.isEmpty ? nil : $0 }
        switch keychain {
        case .id(let id): return (id, false)
        case .locked: return (copy ?? new(), false)
        case .none:
            // A copy from before the Keychain is this phone's own; a marked one came with a backup.
            if let copy, !kept { return (copy, true) }
            return (new(), true)
        }
    }

    private static var known: String?

    @MainActor
    static var deviceId: String {
        if let known { return known }
        let defaults = UserDefaults.standard
        let found = read()
        let (id, write) = choose(keychain: found, copy: defaults.string(forKey: idKey), kept: defaults.bool(forKey: keptKey), new: mint)
        if defaults.string(forKey: idKey) != id { defaults.set(id, forKey: idKey) }
        guard found != .locked else { return id }
        // Without the Keychain the id stands as it did before: in the preferences, unmarked.
        defaults.set(!write || save(id), forKey: keptKey)
        known = id
        return id
    }

    private static func mint() -> String {
        "phone-" + UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased().prefix(12)
    }

    // The service of DeviceIdentity: what a fresh installation clears out (NanoMuseAccountData) leaves it alone.
    private static let item: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "\(AppIdentity.id).device",
        kSecAttrAccount as String: "hubId",
    ]

    private static func read() -> Found {
        var query = item
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: AnyObject?
        switch SecItemCopyMatching(query as CFDictionary, &result) {
        case errSecSuccess:
            guard let data = result as? Data, let id = String(data: data, encoding: .utf8), id.hasPrefix("phone-") else { return .none }
            return .id(id)
        case errSecItemNotFound: return .none
        default: return .locked
        }
    }

    private static func save(_ id: String) -> Bool {
        SecItemDelete(item as CFDictionary)
        var add = item
        add[kSecValueData as String] = Data(id.utf8)
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        return SecItemAdd(add as CFDictionary, nil) == errSecSuccess
    }
}
