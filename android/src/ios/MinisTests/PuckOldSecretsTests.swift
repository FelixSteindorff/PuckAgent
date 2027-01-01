import XCTest
@testable import Minis

/// Variables and connections from the time of the agent on the phone. Names and keys are invented.
@MainActor
final class PuckOldSecretsTests: XCTestCase {
    private let names = ["old-mail", "old-files", "old-shared"]
    private var bridge: URL { AIChatViewModel.minisMcpServersPersistentDir.appendingPathComponent("oauth") }

    override func setUp() async throws { clear() }
    override func tearDown() async throws { clear() }

    private func clear() {
        for name in names { MCPStore.shared.delete(id: name) }
        for entry in EnvVarStore.shared.entries where entry.key.hasPrefix("OLD_TEST") { EnvVarStore.shared.delete(id: entry.id) }
        UserDefaults.standard.removeObject(forKey: PuckOldSecret.sharedKey)
    }

    private func server(_ id: String, url: String? = nil, headers: [String: String]? = nil, command: String? = nil, args: [String]? = nil, env: [String: String]? = nil) -> MCPServerConfig {
        MCPServerConfig(id: id, note: "a note", enabled: true, createdAt: 1, updatedAt: 1, url: url, headers: headers, command: command, args: args, env: env)
    }

    /// The file as versions before 1.2.0 wrote it.
    private func write(_ json: String) throws {
        try FileManager.default.createDirectory(at: MCPStore.syncFileURL.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("{\"mcpServers\": {\(json)}}".utf8).write(to: MCPStore.syncFileURL)
        MCPStore.shared.load()
    }

    func testNoKeyStandsInTheOpen() {
        let http = PuckOldSecret.connection(server("old-mail", url: "https://me:pw@mail.example.org/mcp?key=k-1", headers: ["Authorization": "Bearer k-2"]))
        XCTAssertEqual(http.address, "mail.example.org")
        XCTAssertEqual(http.values.map(\.name), [AppLocalized("Whole address"), "Authorization"])
        XCTAssertEqual(http.values.map(\.text), ["https://me:pw@mail.example.org/mcp?key=k-1", "Bearer k-2"])
        let command = PuckOldSecret.connection(server("old-files", command: "npx", args: ["files", "--token", "k-3"], env: ["FILES_KEY": "k-4", "EMPTY": ""]))
        XCTAssertEqual(command.address, "npx")
        XCTAssertEqual(command.values.map(\.text), ["files --token k-3", "k-4"])
        XCTAssertEqual(PuckOldSecret.connection(server("old-mail", url: "https://mail.example.org/s/k-6/mcp")).address, "mail.example.org")
        XCTAssertEqual(PuckOldSecret.connection(server("old-mail", url: "not an address k-5")).address, "")
    }

    func testAConnectionGoesWithEverythingItHad() throws {
        try write(#""old-mail": {"url": "https://mail.example.org/mcp", "createdAt": 1}, "old-files": {"command": "npx", "enabled": false, "createdAt": 2}"#)
        for name in ["old-mail", "old-files"] {
            MCPOAuthController.setClientSecret("secret " + name, server: name)
            MCPOAuthController.restoreTokens(.init(accessToken: "access " + name, refreshToken: "refresh", expiresAt: 0), server: name)
            try FileManager.default.createDirectory(at: bridge, withIntermediateDirectories: true)
            for end in ["json", "secret"] { try Data("x".utf8).write(to: bridge.appendingPathComponent("\(name).\(end)")) }
        }
        let mail = try XCTUnwrap(PuckOldSecret.all.first { $0.name == "old-mail" })
        XCTAssertEqual(mail.values.map(\.text), ["https://mail.example.org/mcp", "secret old-mail", "access old-mail", "refresh"])
        mail.delete()
        XCTAssertNil(PuckOldSecret.all.first { $0.name == "old-mail" })
        XCTAssertNil(MCPOAuthController.clientSecret(server: "old-mail"))
        XCTAssertNil(MCPOAuthController.tokens(server: "old-mail"))
        XCTAssertEqual(MCPOAuthController.clientSecret(server: "old-files"), "secret old-files")
        XCTAssertEqual(MCPOAuthController.tokens(server: "old-files")?.accessToken, "access old-files")
        let left = try FileManager.default.contentsOfDirectory(atPath: bridge.path).filter { $0.hasPrefix("old-") }.sorted()
        XCTAssertEqual(left, ["old-files.json", "old-files.secret"])
    }

    func testAVariableGoesWithItsValue() throws {
        EnvVarStore.shared.add(key: "OLD_TEST_A", value: "k-1", note: "for the house")
        EnvVarStore.shared.add(key: "OLD_TEST_B", value: "k-2")
        let row = try XCTUnwrap(PuckOldSecret.all.first { $0.name == "OLD_TEST_A" })
        XCTAssertEqual(row.values.map(\.text), ["k-1"])
        XCTAssertEqual(row.note, "for the house")
        row.delete()
        XCTAssertNil(EnvVarStore.loadValueSync(forKey: "OLD_TEST_A"))
        XCTAssertEqual(EnvVarStore.loadValueSync(forKey: "OLD_TEST_B"), "k-2")
    }

    func testSigningOutTakesOnlyWhatTheAccountPutHere() throws {
        try write(#""old-shared": {"url": "https://shared.example.org/mcp", "headers": {"X-Key": "k"}}, "old-mail": {"url": "https://mail.example.org/mcp"}"#)
        UserDefaults.standard.set(["old-shared": "mark"], forKey: PuckOldSecret.sharedKey)
        PuckOldSecret.forgetShared()
        let here = MCPStore.shared.servers.map(\.id)
        XCTAssertFalse(here.contains("old-shared"))
        XCTAssertTrue(here.contains("old-mail"))
        PuckOldSecret.forgetShared()
        XCTAssertTrue(MCPStore.shared.servers.map(\.id).contains("old-mail"))
    }
}
