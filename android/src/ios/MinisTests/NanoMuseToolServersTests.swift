import XCTest
@testable import Minis

/// `minis-mcp-cli` answered by the app: NanoMuseToolServers.
final class NanoMuseToolServersTests: XCTestCase {
    private final class Server: URLProtocol {
        nonisolated(unsafe) static var answer: (URLRequest, [String: Any]) -> (Int, [String: String], String) = { _, _ in (200, [:], "") }
        nonisolated(unsafe) static var seen: [(String, URLRequest)] = []
        override class func canInit(with request: URLRequest) -> Bool { true }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func stopLoading() {}
        override func startLoading() {
            var body = Data()
            if let stream = request.httpBodyStream {
                stream.open()
                var buffer = [UInt8](repeating: 0, count: 4096)
                while case let n = stream.read(&buffer, maxLength: 4096), n > 0 { body.append(contentsOf: buffer[0..<n]) }
            }
            let row = (try? JSONSerialization.jsonObject(with: body)) as? [String: Any] ?? [:]
            Self.seen.append((row["method"] as? String ?? "", request))
            let (code, headers, text) = Self.answer(request, row)
            client?.urlProtocol(self, didReceive: HTTPURLResponse(url: request.url!, statusCode: code, httpVersion: nil, headerFields: headers)!, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(text.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    private func servers(_ config: [String: Any]) throws -> NanoMuseToolServers {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let file = folder.appendingPathComponent("servers.json")
        try JSONSerialization.data(withJSONObject: ["mcpServers": config]).write(to: file)
        Server.seen = []
        return NanoMuseToolServers(configFile: file, protocolClasses: [Server.self])
    }

    private func reply(_ row: [String: Any], _ result: [String: Any]) -> String {
        String(decoding: try! JSONSerialization.data(withJSONObject: ["jsonrpc": "2.0", "id": row["id"] ?? NSNull(), "result": result]), as: UTF8.self)
    }

    private func read(_ answer: NanoMuseToolServers.Answer) -> [String: Any] {
        (try? JSONSerialization.jsonObject(with: Data(answer.output.utf8))) as? [String: Any] ?? [:]
    }

    func testCommandLine() throws {
        let call = try XCTUnwrap(NanoMuseToolServers.parse(["call", "mail", "search", "--input", #"{"q":"a --pretty"}"#, "days=2", "--pretty"]))
        XCTAssertEqual([call.name, call.server, call.tool], ["call", "mail", "search"])
        XCTAssertTrue(call.pretty)
        XCTAssertEqual(try JSONSerialization.jsonObject(with: call.arguments) as? [String: String], ["q": "a --pretty", "days": "2"])
        XCTAssertEqual(try NanoMuseToolServers.parse(["refresh", "mail"])?.refresh, true)
        XCTAssertNil(try NanoMuseToolServers.parse(["add", "--name", "list"]))
        XCTAssertNil(try NanoMuseToolServers.parse([]))
        XCTAssertThrowsError(try NanoMuseToolServers.parse(["call", "mail"]))
        XCTAssertThrowsError(try NanoMuseToolServers.parse(["call", "mail", "search", "--input", "[1]"]))
    }

    func testShellLineWithoutShell() async throws {
        func words(_ line: String) -> [String]? { NanoMuseToolServers.words(shell: line) }
        XCTAssertEqual(words("minis-mcp-cli tools mail"), ["tools", "mail"])
        XCTAssertEqual(words(#" minis-mcp-cli call mail search --input '{"q": "a|b $x"}' days=2 2>&1"#), ["call", "mail", "search", "--input", #"{"q": "a|b $x"}"#, "days=2"])
        XCTAssertEqual(words(#"minis-mcp-cli call mail search q="Frame \"work\" ä" to='' a\ b"#), ["call", "mail", "search", #"q=Frame "work" ä"#, "to=", "a b"])
        for line in ["minis-mcp-cli tools mail | head", "minis-mcp-cli list; echo x", "minis-mcp-cli call a b q=$X", #"minis-mcp-cli call a b q="$(date)""#, "minis-mcp-cli list > f", "echo minis-mcp-cli", "minis-mcp-cli call a b 'q", "", "minis-mcp-cli list\nls"] {
            XCTAssertNil(words(line), line)
        }
        let tools = try servers(["mail": ["url": "http://box.test/mcp"]])
        Server.answer = { _, row in (200, ["Content-Type": "application/json"], self.reply(row, ["tools": [["name": "search"]]])) }
        let direct = await tools.answer(shell: "minis-mcp-cli tools mail", stopped: { false })
        XCTAssertEqual(try XCTUnwrap(direct).code, 0)
        let shell = await tools.answer(shell: "minis-mcp-cli add x", stopped: { false })
        XCTAssertNil(shell, "goes on to the Python client")
    }

    func testCallsOverOneSession() async throws {
        let tools = try servers(["mail": ["url": "http://box.test/mcp", "headers": ["Authorization": "Bearer k"]]])
        Server.answer = { _, row in
            switch row["method"] as? String {
            case "initialize": return (200, ["Mcp-Session-Id": "s1", "Content-Type": "application/json"], self.reply(row, ["protocolVersion": "2025-06-18"]))
            case "notifications/initialized": return (202, [:], "")
            default: return (200, ["Content-Type": "text/event-stream"], "event: message\ndata: {\"jsonrpc\":\"2.0\",\"method\":\"notifications/progress\"}\n\ndata: \(self.reply(row, ["content": [["type": "text", "text": "Grüße"]]]))\n\n")
            }
        }
        for _ in 0..<2 {
            let answer = await tools.run(["call", "mail", "search", "q=x"])
            XCTAssertEqual(answer.code, 0, answer.output)
            XCTAssertTrue(answer.output.contains("Grüße"))
        }
        XCTAssertEqual(Server.seen.map(\.0), ["initialize", "notifications/initialized", "tools/call", "tools/call"])
        XCTAssertEqual(Server.seen.last?.1.value(forHTTPHeaderField: "Mcp-Session-Id"), "s1")
        XCTAssertEqual(Server.seen.last?.1.value(forHTTPHeaderField: "Authorization"), "Bearer k")
    }

    func testForgottenSessionIsRenewedOnce() async throws {
        let tools = try servers(["mail": ["url": "http://box.test/mcp"]])
        var calls = 0
        Server.answer = { _, row in
            switch row["method"] as? String {
            case "initialize": return (200, ["Mcp-Session-Id": "s"], self.reply(row, [:]))
            case "tools/list":
                calls += 1
                return calls == 2 ? (404, [:], "session not found") : (200, [:], self.reply(row, ["tools": [["name": "search"]]]))
            default: return (202, [:], "")
            }
        }
        for _ in 0..<2 {
            let answer = await tools.run(["tools", "mail"])
            XCTAssertEqual(read(answer)["count"] as? Int, 1, answer.output)
        }
        XCTAssertEqual(Server.seen.filter { $0.0 == "initialize" }.count, 2)
    }

    func testWhatThePythonClientKeeps() async throws {
        let tools = try servers(["local": ["command": "npx"], "variable": ["url": "https://box.test", "headers": ["X": "$KEY"]],
                                 "signin": ["url": "https://box.test", "oauth": ["clientId": "a"]]])
        for name in ["local", "variable", "signin"] {
            let answer = await tools.run(["tools", name])
            XCTAssertEqual(answer, .notMine)
        }
        XCTAssertTrue(Server.seen.isEmpty)
        let list = await tools.run(["list"])
        XCTAssertEqual(read(list)["count"] as? Int, 3)
    }

    func testReasons() async throws {
        let tools = try servers(["mail": ["url": "http://box.test/mcp"]])
        Server.answer = { _, _ in (401, [:], "no") }
        let refused = read(await tools.run(["ping", "mail"]))
        XCTAssertEqual(refused["code"] as? String, "AUTH_REQUIRED")
        let missing = read(await tools.run(["tools", "nobody"]))
        XCTAssertEqual(missing["code"] as? String, "NOT_FOUND")
        let blocked = URLError(.notConnectedToInternet, userInfo: ["_NSURLErrorNWPathKey": "unsatisfied (Local network prohibited), interface: en0"])
        XCTAssertEqual(NanoMuseToolServers.unreachable(blocked, host: "box").code, "LOCAL_NETWORK_DENIED")
        XCTAssertEqual(NanoMuseToolServers.unreachable(URLError(.timedOut), host: "box").code, "TIMEOUT")
    }
}
