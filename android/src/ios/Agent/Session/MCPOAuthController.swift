//
//  MCPOAuthController.swift
//  MinisApp
//
//  nanoMuse: the sign-ins of tool connections from the time when the agent ran on this phone.
//  Nobody signs in here any more. What is in the keychain is read for a backup and for the page of
//  old connections (PuckOldSecrets.swift), written by a restored backup, and deleted with its connection.
//

import Foundation
import Security

/// Non-secret OAuth config stored inside servers.json (syncs with the server).
struct MCPOAuthConfig: Codable, Hashable {
    /// "static" = user-supplied client credentials (this implementation);
    /// "dynamic" reserved for discovery+DCR (design-only for now).
    var mode: String = "static"
    var clientId: String = ""
    var authorizationEndpoint: String = ""
    var tokenEndpoint: String = ""
    /// Space-separated scopes, e.g. "openid email https://www.googleapis.com/auth/calendar".
    var scopes: String?
    /// Custom redirect URI. Default minis-mcp://oauth/callback; Google installed
    /// apps need the reversed-client-id scheme (com.googleusercontent.apps.X:/oauth2redirect).
    var redirectURI: String?
}

enum MCPOAuthController {
    nonisolated private static let keychainService = "\(AppIdentity.id).mcp-oauth"

    nonisolated private static func keychainSet(_ data: Data, account: String) {
        let match: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: account,
        ]
        let attrs: [String: Any] = [
            kSecValueData as String: data,
            kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlock,
        ]
        var status = SecItemUpdate(match as CFDictionary, attrs as CFDictionary)
        if status == errSecItemNotFound {
            var add = match
            add.merge(attrs) { _, new in new }
            status = SecItemAdd(add as CFDictionary, nil)
        }
        if status != errSecSuccess {
            AppLogger(category: "MCPOAuth").error("[Keychain] save failed account=\(account) status=\(status)")
        }
    }

    nonisolated private static func keychainGet(account: String) -> Data? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: account,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var result: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess else { return nil }
        return result as? Data
    }

    nonisolated private static func keychainDelete(account: String) {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: account,
        ]
        SecItemDelete(query as CFDictionary)
    }

    static func setClientSecret(_ secret: String, server: String) {
        let account = "\(server)#secret"
        let trimmed = secret.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty {
            keychainDelete(account: account)
        } else {
            keychainSet(Data(trimmed.utf8), account: account)
        }
    }

    static func clientSecret(server: String) -> String? {
        keychainGet(account: "\(server)#secret").flatMap { String(data: $0, encoding: .utf8) }
    }

    struct StoredTokens: Codable {
        var accessToken: String
        var refreshToken: String?
        /// Epoch seconds; 0 = unknown.
        var expiresAt: TimeInterval
    }

    static func restoreTokens(_ tokens: StoredTokens, server: String) {
        guard let data = try? JSONEncoder().encode(tokens) else { return }
        keychainSet(data, account: "\(server)#tokens")
    }

    static func tokens(server: String) -> StoredTokens? {
        guard let data = keychainGet(account: "\(server)#tokens") else { return nil }
        return try? JSONDecoder().decode(StoredTokens.self, from: data)
    }

    /// Secret, tokens and the files the Linux system read them from.
    static func purge(server: String) {
        keychainDelete(account: "\(server)#secret")
        keychainDelete(account: "\(server)#tokens")
        let folder = AIChatViewModel.minisMcpServersPersistentDir.appendingPathComponent("oauth", isDirectory: true)
        for end in ["json", "secret"] { try? FileManager.default.removeItem(at: folder.appendingPathComponent("\(server).\(end)")) }
    }
}
