//
//  PuckTresorKey.swift
//  Puck
//
//  What this phone approves with: a key in the Secure Enclave, which lets none out. Every use of
//  it takes the face or finger that is set up right now, never the passcode, and another face
//  makes it useless. What belongs to it lies in the keychain, on this device only: in no backup,
//  gone without a passcode, never in UserDefaults or a log.
//

import CryptoKit
import Foundation
import LocalAuthentication

/// Why something at the vault did not work: the guard's own word, the hub's or one of this phone's.
struct PuckTresorError: Error, Equatable {
    let code: String
    /// With `code_needed`: whether the guard still knows this phone.
    var paired: Bool?
    /// With `wrong_pin`: how many tries are left.
    var left: Int?

    init(_ code: String, paired: Bool? = nil, left: Int? = nil) {
        (self.code, self.paired, self.left) = (code, paired, left)
    }
}

/// Something this phone keeps in the keychain, one entry for each account.
protocol PuckKept: Codable {
    static var place: String { get }
}

extension PuckKept {
    private static func item(_ account: String) -> [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: "\(AppIdentity.id).\(place)",
            kSecAttrAccount as String: account,
            kSecAttrSynchronizable as String: false,
        ]
    }

    static func load(_ account: String) -> Self? {
        var query = item(account)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess, let data = result as? Data else { return nil }
        return try? JSONDecoder().decode(Self.self, from: data)
    }

    func save(_ account: String) throws {
        let data = try JSONEncoder().encode(self)
        Self.delete(account)
        var add = Self.item(account)
        add[kSecValueData as String] = data
        add[kSecAttrAccessible as String] = PuckTresorKey.locked
        guard SecItemAdd(add as CFDictionary, nil) == errSecSuccess else { throw PuckTresorError("keychain") }
    }

    static func delete(_ account: String) { SecItemDelete(item(account) as CFDictionary) }
}

/// What this phone keeps of its pairing.
struct PuckTresorPairing: PuckKept, Equatable {
    static let place = "tresor"

    /// The guard's id and public key as they were when the code was typed. Never taken from Puck again.
    var guardId: String
    var guardKey: String
    /// The word that lets this phone see requests. It cannot approve.
    var client: String
    /// The guard's id for the key, and the Secure Enclave's handle on it; nil when the pairing broke off halfway.
    var device: String?
    var handle: Data?
    /// Which faces or fingers were set up then, as an opaque value: to say why, not to decide.
    var faces: Data?

    var complete: Bool { device != nil && handle != nil }
}

enum PuckTresorKey {
    struct Made {
        let handle: Data
        /// The public half as the guard wants it.
        let key: String
    }

    // A simulator has no passcode, and its Secure Enclave refuses a key that hangs on a face. There
    // the app asks for the face itself, so that the rest can be tried; a phone never takes this way.
    #if targetEnvironment(simulator)
    fileprivate static let locked = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
    private static let use: SecAccessControlCreateFlags = [.privateKeyUsage]
    #else
    fileprivate static let locked = kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly
    private static let use: SecAccessControlCreateFlags = [.privateKeyUsage, .biometryCurrentSet]
    #endif

    /// A new key. Does not ask for the face yet.
    static func make() throws -> Made {
        if let why = faces().why { throw PuckTresorError(why) }
        guard SecureEnclave.isAvailable, let access = SecAccessControlCreateWithFlags(
            nil, locked, use, nil),
            let key = try? SecureEnclave.P256.Signing.PrivateKey(accessControl: access) else { throw PuckTresorError("no_enclave") }
        return Made(handle: key.dataRepresentation, key: PuckTresorSeal.b64(key.publicKey.derRepresentation))
    }

    /// Signs after one look. The context is new each time, so that one look approves one request.
    static func sign(_ data: Data, handle: Data, faces known: Data?, reason: String) async throws -> Data {
        let now = faces()
        if let why = now.why { throw PuckTresorError(why) }
        if let known, let set = now.set, known != set { throw PuckTresorError("face_changed") }
        // The question for the face holds its thread until it is answered.
        return try await withCheckedThrowingContinuation { done in
            DispatchQueue.global(qos: .userInitiated).async {
                let context = LAContext()
                context.localizedReason = reason
                context.localizedFallbackTitle = ""
                context.touchIDAuthenticationAllowableReuseDuration = 0
                do {
                    #if targetEnvironment(simulator)
                    try ask(context, reason)
                    #endif
                    let key = try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: handle, authenticationContext: context)
                    done.resume(returning: try key.signature(for: data).derRepresentation)
                } catch {
                    done.resume(throwing: PuckTresorError(why(error, faces().why)))
                }
                context.invalidate()
            }
        }
    }

    #if targetEnvironment(simulator)
    private static func ask(_ context: LAContext, _ reason: String) throws {
        let done = DispatchSemaphore(value: 0)
        var wrong: Error?
        context.evaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, localizedReason: reason) { _, error in
            wrong = error
            done.signal()
        }
        done.wait()
        if let wrong { throw wrong }
    }
    #endif

    /// Whether a face or finger can be asked for, and which set of them there is.
    static func faces() -> (why: String?, set: Data?) {
        let context = LAContext()
        var error: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: &error) else {
            return (word(error?.code ?? 0) ?? "face_off", nil)
        }
        return (nil, context.evaluatedPolicyDomainState)
    }

    /// `after` is what the phone says about its faces once it went wrong: the enclave's own error
    /// does not always tell a wrong face from too many wrong ones.
    static func why(_ error: Error, _ after: String?) -> String {
        var next: NSError? = error as NSError
        while let one = next {
            if one.domain == LAErrorDomain, let word = word(one.code) { return word }
            next = one.userInfo[NSUnderlyingErrorKey] as? NSError
        }
        return after ?? "face_failed"
    }

    private static func word(_ code: Int) -> String? {
        switch LAError.Code(rawValue: code) {
        case .userCancel, .systemCancel, .appCancel, .userFallback: return "face_cancelled"
        case .biometryLockout: return "face_locked"
        case .biometryNotEnrolled, .passcodeNotSet: return "no_face"
        case .biometryNotAvailable: return "face_off"
        case .authenticationFailed: return "face_failed"
        default: return nil
        }
    }
}
