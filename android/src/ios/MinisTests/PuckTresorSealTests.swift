import CryptoKit
import XCTest
@testable import Minis

final class PuckTresorSealTests: XCTestCase {
    // MARK: The bytes, the same as in the guard and in the web app

    private struct Examples: Decodable {
        struct Guard: Decodable { let key: String }
        struct Message: Decodable { let key, nonce, data: String; let pair: Bool }
        struct Answer: Decodable { let nonce, data: String }
        struct Seal: Decodable { let name, typed, code, `private`, body, answer_text: String; let message: Message; let answer: Answer }
        struct Approval: Decodable { let request: String; let minutes: Int; let signed, `private`, key, signature: String }
        let `guard`: Guard
        let seals: [Seal]
        let approval: Approval
    }

    /// tresor/tests/examples.json of the repository: a simulator reads the Mac's files.
    private func examples() throws -> Examples {
        var root = URL(fileURLWithPath: #filePath)
        for _ in 0..<5 { root.deleteLastPathComponent() }
        guard let data = try? Data(contentsOf: root.appendingPathComponent("tresor/tests/examples.json")) else { throw XCTSkip("no repository here") }
        return try JSONDecoder().decode(Examples.self, from: data)
    }

    private func bytes(_ text: String) throws -> Data { try XCTUnwrap(PuckTresorSeal.unb64(text)) }

    func testTheExamplesGiveTheSameBytes() throws {
        let all = try examples()
        XCTAssertEqual(all.seals.count, 2)
        for one in all.seals {
            XCTAssertEqual(PuckTresorSeal.tidy(one.typed), one.code)
            let sealed = try PuckTresorSeal.seal(Data(one.body.utf8), for: bytes(all.guard.key), code: one.code,
                                                 with: .init(rawRepresentation: bytes(one.private)), nonce: .init(data: bytes(one.message.nonce)))
            XCTAssertEqual(sealed.message["key"] as? String, one.message.key, one.name)
            XCTAssertEqual(sealed.message["nonce"] as? String, one.message.nonce)
            XCTAssertEqual(sealed.message["data"] as? String, one.message.data, one.name)
            XCTAssertEqual(sealed.message["pair"] as? Bool, one.message.pair)
            let answer = ["nonce": one.answer.nonce, "data": one.answer.data]
            XCTAssertEqual(try String(decoding: sealed.open(answer), as: UTF8.self), one.answer_text)
            // the answer to another message, or from somebody else
            let other = try PuckTresorSeal.seal(Data(one.body.utf8), for: bytes(all.guard.key), code: one.code)
            XCTAssertNotEqual(other.message["key"] as? String, one.message.key, "new for every message")
            XCTAssertThrowsError(try other.open(answer))
            XCTAssertThrowsError(try sealed.open(["nonce": one.answer.nonce]))
        }
    }

    func testTheSignedTextIsTheGuards() throws {
        let one = try examples().approval
        let text = PuckTresorSeal.approval(one.request, minutes: one.minutes)
        XCTAssertEqual(PuckTresorSeal.b64(text), one.signed)
        let key = try P256.Signing.PrivateKey(rawRepresentation: bytes(one.private)).publicKey
        XCTAssertEqual(PuckTresorSeal.b64(key.derRepresentation), one.key)
        XCTAssertTrue(try key.isValidSignature(.init(derRepresentation: bytes(one.signature)), for: text))
    }
}
