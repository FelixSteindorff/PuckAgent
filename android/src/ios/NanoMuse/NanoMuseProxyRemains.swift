//
//  NanoMuseProxyRemains.swift
//  nanoMuse
//
//  Up to 1.1.0 the app could send its own requests to providers through an HTTP proxy. It makes
//  no such requests any more: the server does. What that setting kept on the phone is deleted at
//  every launch, so a device restored from an old backup is clean as well: the address, the user
//  name, the password in the Keychain and the sign-in iOS kept for the proxy.
//

import Foundation
import Security

enum NanoMuseProxyRemains {
    static let keys = ["enabled", "host", "port", "user", "password", "credential_space"].map { "nanomuse.proxy." + $0 }
    static let service = "\(AppIdentity.id).proxy"

    static func delete(defaults: UserDefaults = .standard, storage: URLCredentialStorage = .shared) {
        var places = [(defaults.string(forKey: "nanomuse.proxy.host") ?? "", defaults.integer(forKey: "nanomuse.proxy.port"))]
        // "host:port", where the credentials were stored last
        if let space = defaults.string(forKey: "nanomuse.proxy.credential_space"), let colon = space.lastIndex(of: ":") {
            places.append((String(space[..<colon]), Int(space[space.index(after: colon)...]) ?? 0))
        }
        for (host, port) in places where !host.isEmpty && port > 0 {
            for type in [NSURLProtectionSpaceHTTPSProxy, NSURLProtectionSpaceHTTPProxy] {
                let space = URLProtectionSpace(proxyHost: host, port: port, type: type, realm: nil,
                                               authenticationMethod: NSURLAuthenticationMethodHTTPBasic)
                for credential in (storage.credentials(for: space) ?? [:]).values { storage.remove(credential, for: space) }
            }
        }
        keys.forEach(defaults.removeObject(forKey:))
        SecItemDelete([kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: service,
                       kSecAttrSynchronizable as String: kSecAttrSynchronizableAny] as CFDictionary)
    }
}
