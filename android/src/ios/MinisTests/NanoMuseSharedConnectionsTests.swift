import XCTest
@testable import Minis

/// Tool connections the account's devices share: NanoMuseAccountConnectors, NanoMuseSharedConnections.
@MainActor
final class NanoMuseSharedConnectionsTests: XCTestCase {
    private var before: [MCPServerConfig] = []

    override func setUp() async throws {
        before = MCPStore.shared.servers
        UserDefaults.standard.removeObject(forKey: "nanomuse.account.connectors")
    }

    override func tearDown() async throws {
        for server in MCPStore.shared.servers { MCPStore.shared.delete(id: server.id) }
        for server in before { MCPStore.shared.add(server) }
        UserDefaults.standard.removeObject(forKey: "nanomuse.account.connectors")
        NanoMuseSharedConnections.shared.forget()
    }

    private func row(_ name: String, _ url: String, key: String = "k1") -> [String: Any] {
        ["name": name, "url": url, "headers": ["Authorization": "Bearer \(key)"], "shared": true, "device": "laptop"]
    }

    private func here(_ name: String) -> MCPServerConfig? { MCPStore.shared.servers.first { $0.id == name } }

    func testTakesFollowsAndDropsASharedServer() {
        NanoMuseAccountConnectors.take([row("t-mail", "https://t.example.org/mcp")])
        XCTAssertEqual(here("t-mail")?.headers?["Authorization"], "Bearer k1")
        NanoMuseAccountConnectors.take([row("t-mail", "https://t.example.org/mcp", key: "k2")])
        XCTAssertEqual(here("t-mail")?.headers?["Authorization"], "Bearer k2")
        // removed here by the person: it stays away until it is shared anew
        MCPStore.shared.delete(id: "t-mail")
        NanoMuseAccountConnectors.take([row("t-mail", "https://t.example.org/mcp", key: "k2")])
        XCTAssertNil(here("t-mail"))
        NanoMuseAccountConnectors.take([row("t-mail", "https://t.example.org/mcp", key: "k3")])
        XCTAssertNotNil(here("t-mail"))
        NanoMuseAccountConnectors.take([])
        XCTAssertNil(here("t-mail"))
    }

    func testThePersonsOwnServerStaysTheirs() {
        MCPStore.shared.add(MCPServerConfig(id: "t-own", enabled: true, url: "https://t.example.org/mcp/"))
        NanoMuseAccountConnectors.take([row("t-own", "https://other.example.org/mcp"), row("t-other", "https://T.example.org/mcp?x=1")])
        XCTAssertEqual(here("t-own")?.url, "https://t.example.org/mcp/")
        XCTAssertNil(here("t-other"), "the same address under another name")
        NanoMuseAccountConnectors.take([])
        XCTAssertNotNil(here("t-own"))
    }

    func testAReferenceIsNotFilledInFromThisPhone() {
        NanoMuseAccountConnectors.take([row("t-ref", "https://t.example.org/mcp", key: "$$SECRET")])
        XCTAssertNil(here("t-ref"))
    }

    func testWhatCanBeShared() {
        func can(_ url: String?, _ headers: [String: String]? = nil) -> Bool {
            NanoMuseSharedConnections.shareable(MCPServerConfig(id: "x", enabled: true, url: url, headers: headers))
        }
        XCTAssertTrue(can("http://192.0.2.7:8080/mcp", ["Authorization": "Bearer a$1"]))
        XCTAssertFalse(can(nil))
        XCTAssertFalse(can("http://localhost:3000/mcp"))
        XCTAssertFalse(can("http://[::1]:3000/mcp"))
        XCTAssertFalse(can("https://t.example.org/mcp", ["Authorization": "$$TOKEN"]))
        XCTAssertEqual(NanoMuseSharedConnections.freeName("My mail!", taken: ["My-mail"]), "My-mail-2")
    }

    func testTheSwitchIsNotOfferedForWhatTheRelayHandedOut() throws {
        let known = NanoMuseSharedConnections.shared
        let server = MCPServerConfig(id: "x", enabled: true, url: "https://t.example.org/mcp")
        XCTAssertFalse(known.offers(server), "no relay that can share")
        known.canShare = true
        XCTAssertTrue(known.offers(server))
        known.rows = [try XCTUnwrap(NanoMuseSharedConnections.Row(["name": "x", "url": "https://t.example.org/mcp"]))]
        XCTAssertFalse(known.offers(server))
        known.rows[0].shared = true
        XCTAssertTrue(known.offers(server) && known.isShared(server))
    }
}
