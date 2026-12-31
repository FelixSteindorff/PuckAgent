//
//  PuckTresorSeal.swift
//  Puck
//
//  The password vault's messages (tresor/README.md, "For an app that approves"): sealed on this
//  phone for the vault's guard, so that neither the relay nor Puck can read or make one. The
//  fixed examples in tresor/tests/examples.json hold this, the web app and the guard to the
//  same bytes.
//

import CryptoKit
import Foundation

enum PuckTresorSeal {
    struct Broken: Error {}

    // MARK: Text and bytes

    /// base64url without padding.
    static func b64(_ data: Data) -> String {
        data.base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "")
    }

    static func unb64(_ text: String) -> Data? {
        let plain = text.replacingOccurrences(of: "-", with: "+").replacingOccurrences(of: "_", with: "/")
        return Data(base64Encoded: plain + String(repeating: "=", count: (4 - plain.count % 4) % 4))
    }

    /// The code as it was meant: capitals, no dashes, the letters that look like digits as digits.
    static func tidy(_ code: String) -> String {
        String(code.uppercased().compactMap { sign -> Character? in
            switch sign {
            case "O": return "0"
            case "I", "L": return "1"
            case "U": return "V"
            case "0"..."9", "A"..."Z": return sign.isASCII ? sign : nil
            default: return nil
            }
        })
    }

    // MARK: Sealing

    /// A sealed message, and what opens the answer to it.
    struct Sealed {
        let message: [String: Any]
        fileprivate let back: SymmetricKey

        func open(_ answer: [String: Any]) throws -> Data {
            guard let nonce = (answer["nonce"] as? String).flatMap(PuckTresorSeal.unb64), nonce.count == 12,
                  let data = (answer["data"] as? String).flatMap(PuckTresorSeal.unb64),
                  let plain = try? AES.GCM.open(AES.GCM.SealedBox(combined: nonce + data), using: back) else { throw Broken() }
            return plain
        }
    }

    /// `code` is the tidied pairing code while the phone is introduced, otherwise empty. The key
    /// pair and the nonce are new for every message; only the tests name them.
    static func seal(_ body: Data, for guardKey: Data, code: String = "", label: String = "puck-tresor-1",
                     with mine: P256.KeyAgreement.PrivateKey = .init(), nonce: AES.GCM.Nonce = .init()) throws -> Sealed {
        let theirs = try P256.KeyAgreement.PublicKey(x963Representation: guardKey)
        let sender = mine.publicKey.x963Representation
        let both = try mine.sharedSecretFromKeyAgreement(with: theirs).hkdfDerivedSymmetricKey(
            using: SHA256.self, salt: Data(code.utf8), sharedInfo: Data(label.utf8) + sender + guardKey, outputByteCount: 64)
        let raw = both.withUnsafeBytes { Data($0) }
        let box = try AES.GCM.seal(body, using: SymmetricKey(data: raw.prefix(32)), nonce: nonce)
        return Sealed(message: ["key": b64(sender), "nonce": b64(Data(nonce)), "data": b64(box.ciphertext + box.tag), "pair": !code.isEmpty],
                      back: SymmetricKey(data: raw.suffix(32)))
    }

    /// What is signed: the request word for word as the guard wrote it, and for how long.
    static func approval(_ request: String, minutes: Int) -> Data {
        Data("puck-tresor-approve\n\(minutes)\n\(request)".utf8)
    }

    /// The same for one step of Puck, or a change of what confirms one (PuckConfirm).
    static func step(_ details: String) -> Data { Data("puck-confirm-step\n\(details)".utf8) }
}
