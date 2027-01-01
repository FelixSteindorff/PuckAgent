import XCTest
@testable import Minis

final class NanoMuseServerConnectorsTests: XCTestCase {
    /// The server answers with this file of the repository.
    private func github() throws -> NanoMuseServerService {
        var url = URL(fileURLWithPath: #filePath)
        for _ in 0..<5 { url.deleteLastPathComponent() }
        url.appendPathComponent("nanomuse/connectors.json")
        let json = try XCTUnwrap(JSONSerialization.jsonObject(with: Data(contentsOf: url)) as? [String: Any])
        let catalogue = NanoMuseServerCatalogue.parse(json)
        XCTAssertGreaterThan(catalogue.services.count, 50)
        return try XCTUnwrap(catalogue.services.first { $0.id == "github" })
    }

    func testTheAppPageIsFilledIn() throws {
        let setup = try XCTUnwrap(github().setup)
        XCTAssertFalse(setup.steps.isEmpty)
        XCTAssertTrue(setup.secretRequired)
        let page = try XCTUnwrap(NanoMuseServerService.link(setup.read, name: "Puck 1a2b"))
        let items = try XCTUnwrap(URLComponents(url: page, resolvingAgainstBaseURL: false)?.queryItems)
        XCTAssertEqual(items.first { $0.name == "callback_urls[]" }?.value, NanoMuseSignInReturn.callback)
        XCTAssertEqual(items.first { $0.name == "name" }?.value, "Puck 1a2b")
        XCTAssertEqual(items.first { $0.name == "contents" }?.value, "read")
        XCTAssertTrue(setup.write.contains("contents=write"))
    }

    func testWhatTheServerHas() throws {
        let catalogue = NanoMuseServerCatalogue.parse([
            "selfHosted": [["id": "paperless", "name": "Paperless-ngx", "hint": ["en": "My Profile"], "example": "http://192.168.1.10:8000",
                            "about": ["en": "Documents"], "npm": ["package": "paperless-mcp", "version": "1.2.3"]]],
            "connectors": [["id": "x", "name": "X", "category": "work", "about": ["en": "Notes"], "auth": ["kind": "oauth"]],
                           ["name": "no id"]],
            "added": ["x"], "reading_only": ["x"],
        ])
        XCTAssertEqual(catalogue.services.map(\.id), ["paperless", "x"])
        XCTAssertEqual(catalogue.services[0].way, .home(example: "http://192.168.1.10:8000"))
        XCTAssertEqual(catalogue.services[0].program, "paperless-mcp 1.2.3")
        XCTAssertEqual(catalogue.services[0].hint, "My Profile")
        XCTAssertEqual(catalogue.services[1].way, .signIn)
        XCTAssertNil(catalogue.services[1].account)
        XCTAssertEqual(catalogue.readingOnly, ["x"])
        XCTAssertEqual(catalogue.matching("docu").map(\.id), ["paperless"])
    }

    func testAServiceTheServerSpeaksToItself() throws {
        let catalogue = NanoMuseServerCatalogue.parse([
            "builtIn": [["id": "bluesky", "name": "Bluesky", "category": "talk", "about": ["en": "Posts"], "hint": ["en": "How to"],
                         "auth": ["kind": "oauth", "account": ["label": ["en": "Your name"], "example": "name.bsky.social", "required": true],
                                  "password": ["label": ["en": "App password"]]]]],
        ])
        let service = try XCTUnwrap(catalogue.services.first)
        XCTAssertEqual(service.way, .signIn)
        XCTAssertEqual(service.category, "talk")
        XCTAssertEqual(service.hint, "How to")
        XCTAssertEqual(service.account, .init(label: "Your name", example: "name.bsky.social", password: "App password"))
    }

    func testOneAppForSeveralServices() throws {
        let read = ["contacts.readonly"]
        func entry(_ id: String, write: [String]) -> [String: Any] {
            ["id": id, "name": id, "auth": ["kind": "oauth", "clientIdRequired": true, "provider": ["id": "google", "name": "Google"],
                                            "scopes": ["read": read, "write": write]]]
        }
        let catalogue = NanoMuseServerCatalogue.parse(["connectors": [entry("contacts", write: read), entry("mail", write: ["mail"])]])
        XCTAssertEqual(catalogue.services.map(\.vendor), ["Google", "Google"])
        XCTAssertEqual(catalogue.services.map(\.readsOnly), [true, false])
        XCTAssertEqual(try github().vendor, "GitHub")
        XCTAssertFalse(try github().readsOnly)
    }

    func testOnlyTheWayBackIsTaken() {
        func target(_ line: String) -> String? { NanoMuseSignInReturn.target(of: Data("\(line) HTTP/1.1\r\nHost: localhost\r\n\r\n".utf8)) }
        XCTAssertEqual(target("GET /api/connectors/oauth/callback?code=a&state=b&iss=c"), "/api/connectors/oauth/callback?code=a&state=b&iss=c")
        XCTAssertNotNil(target("GET /api/connectors/oauth/0f3a/callback?error=access_denied"))
        XCTAssertNil(target("GET /favicon.ico"))
        XCTAssertNil(target("GET /api/connectors/oauth/callback"))
        XCTAssertNil(target("POST /api/connectors/oauth/callback?code=a"))
    }

    @MainActor
    func testEveryFailedConnectionHasWords() {
        for why in ["unreachable", "certificate", "key", "missing", "trouble", "tools"] {
            XCTAssertNotEqual(NanoMuseServerServices.words(HubError(code: "connect_\(why)", message: "raw")), "raw")
        }
    }

    @MainActor
    func testEveryReasonHasWords() {
        for why in ["cancelled", "expired", "session", "address", "credentials", "permission", "unavailable", "refused", "account", "password", "public", "other"] {
            let words = NanoMuseServerServices.words(HubError(code: "sign_in_\(why)", message: "raw"))
            XCTAssertFalse(words.isEmpty)
            XCTAssertNotEqual(words, "raw")
        }
    }
}
