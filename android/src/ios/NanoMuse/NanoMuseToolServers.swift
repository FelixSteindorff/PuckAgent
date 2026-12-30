//
//  NanoMuseToolServers.swift
//  nanoMuse
//
//  The app answers `minis-mcp-cli list|tools|refresh|info|ping|call` itself for tool servers that
//  speak HTTP. The Python client in the guest first installs Python and a package, which takes
//  minutes on a phone, needs the guest's own network, and fails without saying why. This path works
//  in a freshly installed app, uses the phone's own network, and names the reason when it fails.
//  A line that is only such a call is answered without starting a shell at all.
//  What it does not handle (a server started as a command, `$VARIABLES`, a sign-in that has to be
//  renewed) it hands back with exit code 75, and the wrapper goes on to the Python client.
//

import Foundation

@objc(NanoMuseToolServersBridge)
final class NanoMuseToolServersBridge: NSObject {
    /// Runs one command line (without the program's name). `output` is empty when `code` is 75.
    @objc static func run(_ arguments: [String]) -> NSDictionary {
        let done = DispatchSemaphore(value: 0)
        var answer = NanoMuseToolServers.Answer.notMine
        Task.detached {
            answer = await NanoMuseToolServers.shared.run(arguments)
            done.signal()
        }
        done.wait()
        return ["code": answer.code, "output": answer.output]
    }
}

actor NanoMuseToolServers {
    static let shared = NanoMuseToolServers()

    struct Answer: Equatable {
        var code: Int
        var output: String
        /// The Python client in the guest takes this one.
        static let notMine = Answer(code: 75, output: "")
    }

    struct Failure: Error, Equatable {
        let code: String
        let message: String
    }

    struct Command: Equatable {
        var name = ""
        var server = ""
        var tool = ""
        var pretty = false
        var all = false
        var refresh = false
        var arguments = Data("{}".utf8)
    }

    private struct Session {
        var target: String
        var id: String?
        var version: String?
    }

    private var sessions: [String: Session] = [:]
    private var nextId = 0
    private let configFile: URL
    private let web: URLSession

    init(configFile: URL = MCPStore.syncFileURL, protocolClasses: [AnyClass]? = nil) {
        self.configFile = configFile
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.timeoutIntervalForResource = 600
        if let protocolClasses { config.protocolClasses = protocolClasses }
        web = URLSession(configuration: config, delegate: NoRedirects(), delegateQueue: nil)
    }

    // MARK: - Command line

    /// nil: not a command answered here.
    static func parse(_ raw: [String]) throws -> Command? {
        var words = raw
        var command = Command()
        func flag(_ name: String) -> Bool {
            guard let at = words.firstIndex(of: name) else { return false }
            words.remove(at: at)
            return true
        }
        guard let name = words.first(where: { !$0.hasPrefix("-") }), words.first == name || words.first == "--pretty",
              ["list", "tools", "refresh", "info", "ping", "call"].contains(name) else { return nil }
        // everything after --input is the person's data, not a flag
        var input: String?
        if name == "call", let at = words.firstIndex(of: "--input") {
            guard at + 1 < words.count else { throw Failure(code: "PARSE_ERROR", message: "--input needs a JSON object") }
            input = words[at + 1]
            words.removeSubrange(at...(at + 1))
        }
        command.pretty = flag("--pretty")
        words.removeFirst()
        command.name = name == "refresh" ? "tools" : name
        if name == "list" { command.all = flag("--all"); return command }
        command.refresh = flag("--refresh") || name == "refresh"
        guard let server = words.first else { throw Failure(code: "PARSE_ERROR", message: "usage: \(name) <server>") }
        command.server = server
        guard name == "call" else { return command }
        guard words.count > 1 else {
            throw Failure(code: "PARSE_ERROR", message: "usage: call <server> <tool> [--input '{}'] [key=value ...]")
        }
        command.tool = words[1]
        var arguments: [String: Any] = [:]
        if let input {
            guard let parsed = try? JSONSerialization.jsonObject(with: Data(input.utf8)) as? [String: Any] else {
                throw Failure(code: "PARSE_ERROR", message: "invalid --input JSON: a JSON object is needed")
            }
            arguments = parsed
        }
        for word in words.dropFirst(2) {
            guard let at = word.firstIndex(of: "=") else {
                throw Failure(code: "PARSE_ERROR", message: "unexpected argument: \(word)")
            }
            arguments[String(word[..<at])] = String(word[word.index(after: at)...])
        }
        command.arguments = (try? JSONSerialization.data(withJSONObject: arguments)) ?? Data("{}".utf8)
        return command
    }

    /// The words of a shell line that is nothing but one call of `minis-mcp-cli`; nil for anything a
    /// shell has to work out (pipes, variables, several commands).
    nonisolated static func words(shell line: String) -> [String]? {
        var words: [String] = [], word = "", open = false
        var rest = Substring(line.trimmingCharacters(in: .whitespacesAndNewlines))
        for end in ["2>&1", "2>/dev/null"] where rest.hasSuffix(" " + end) { rest = rest.dropLast(end.count + 1) }
        while let c = rest.popFirst() {
            switch c {
            case "'":
                guard let end = rest.firstIndex(of: "'") else { return nil }
                word += rest[..<end]
                rest = rest[rest.index(after: end)...]
                open = true
            case "\"":
                open = true
                while true {
                    guard let d = rest.popFirst(), d != "$", d != "`" else { return nil }
                    if d == "\"" { break }
                    guard d == "\\" else { word.append(d); continue }
                    guard let e = rest.popFirst() else { return nil }
                    if "\"\\$`".contains(e) { word.append(e) } else if e != "\n" { word += "\\" + String(e) }
                }
            case "\\":
                guard let d = rest.popFirst() else { return nil }
                if d != "\n" { word.append(d); open = true }
            case " ", "\t":
                if open || !word.isEmpty { words.append(word) }
                word = ""
                open = false
            case "|", "&", ";", "<", ">", "(", ")", "$", "`", "\n", "\r\n", "*", "?", "[", "{", "#", "~", "!":
                return nil
            default:
                word.append(c)
            }
        }
        if open || !word.isEmpty { words.append(word) }
        guard let program = words.first, program == "minis-mcp-cli" || program == "/usr/local/bin/minis-mcp-cli" else { return nil }
        return Array(words.dropFirst())
    }

    /// Answers a shell line without a shell, or nil when it needs one.
    func answer(shell line: String, stopped: @escaping @Sendable () async -> Bool) async -> Answer? {
        guard let words = Self.words(shell: line) else { return nil }
        let work = Task { await run(words) }
        let watch = Task {
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 200_000_000)
                if await stopped() { work.cancel() }
            }
        }
        let answer = await withTaskCancellationHandler { await work.value } onCancel: { work.cancel() }
        watch.cancel()
        return answer == .notMine ? nil : answer
    }

    func run(_ arguments: [String]) async -> Answer {
        var command = Command()
        do {
            guard let parsed = try Self.parse(arguments) else { return .notMine }
            command = parsed
            guard let result = try await perform(command) else { return .notMine }
            return Answer(code: 0, output: Self.json(result, pretty: command.pretty))
        } catch let failure as Failure {
            let row: [String: Any] = ["error": failure.message, "code": failure.code,
                                      "server": command.server.isEmpty ? NSNull() : command.server as Any]
            return Answer(code: 1, output: Self.json(row, pretty: command.pretty))
        } catch {
            return Answer(code: 1, output: Self.json(["error": error.localizedDescription, "code": "MCP_ERROR", "server": command.server], pretty: false))
        }
    }

    private static func json(_ value: Any, pretty: Bool) -> String {
        var options: JSONSerialization.WritingOptions = [.withoutEscapingSlashes, .sortedKeys]
        if pretty { options.insert(.prettyPrinted) }
        let data = (try? JSONSerialization.data(withJSONObject: value, options: options)) ?? Data("{}".utf8)
        return String(decoding: data, as: UTF8.self)
    }

    // MARK: - Commands

    private func perform(_ command: Command) async throws -> [String: Any]? {
        let servers = configured()
        if command.name == "list" {
            let rows: [[String: Any]] = servers.sorted { $0.key < $1.key }.compactMap { name, config in
                let enabled = config["enabled"] as? Bool ?? true
                guard enabled || command.all else { return nil }
                let url = config["url"] as? String
                return ["name": name, "enabled": enabled, "transport": url == nil ? "stdio" : "http",
                        "target": url ?? config["command"] ?? NSNull(), "note": config["note"] ?? NSNull(),
                        "alive": sessions[name] != nil]
            }
            return ["servers": rows, "count": rows.count]
        }
        guard let config = servers[command.server] else {
            throw Failure(code: "NOT_FOUND", message: "server not found: \(command.server)")
        }
        if command.name == "info" { return ["name": command.server, "config": config] }
        guard var request = try request(command.server, config) else { return nil }
        request.timeoutInterval = 300

        switch command.name {
        case "ping":
            let start = Date()
            sessions[command.server] = nil
            _ = try await handshake(command.server, request)
            return ["server": command.server, "ok": true, "elapsed_ms": Int(Date().timeIntervalSince(start) * 1000)]
        case "tools":
            if command.refresh { sessions[command.server] = nil }
            let result = try await send(command.server, request, "tools/list", [:])
            let tools = result["tools"] as? [Any] ?? []
            return ["server": command.server, "tools": tools, "count": tools.count]
        default:
            let arguments = (try? JSONSerialization.jsonObject(with: command.arguments)) ?? [String: Any]()
            let result = try await send(command.server, request, "tools/call", ["name": command.tool, "arguments": arguments])
            return ["server": command.server, "tool": command.tool, "result": result]
        }
    }

    private func configured() -> [String: [String: Any]] {
        guard let data = try? Data(contentsOf: configFile),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return [:] }
        return (root["mcpServers"] as? [String: Any] ?? [:]).compactMapValues { $0 as? [String: Any] }
    }

    /// nil: a server for the Python client.
    private func request(_ server: String, _ config: [String: Any]) throws -> URLRequest? {
        guard let address = config["url"] as? String, !address.isEmpty else { return nil }
        let headers = config["headers"] as? [String: String] ?? [:]
        guard !address.contains("$"), !headers.values.contains(where: { $0.contains("$") }) else { return nil }
        guard let url = URL(string: address), ["http", "https"].contains(url.scheme?.lowercased() ?? ""), url.host != nil else {
            throw Failure(code: "CONNECTION_ERROR", message: "'\(address)' is not a web address")
        }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        for (key, value) in headers { request.setValue(value, forHTTPHeaderField: key) }
        if config["oauth"] is [String: Any] {
            guard let data = try? Data(contentsOf: configFile.deletingLastPathComponent().appendingPathComponent("oauth/\(server).json")),
                  let saved = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let token = saved["access_token"] as? String, !token.isEmpty else { return nil }
            let until = (saved["expires_at"] as? NSNumber)?.doubleValue ?? 0
            guard until <= 0 || until > Date().timeIntervalSince1970 + 60 else { return nil }
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("application/json, text/event-stream", forHTTPHeaderField: "Accept")
        return request
    }

    // MARK: - Protocol

    private func handshake(_ server: String, _ request: URLRequest) async throws -> Session {
        var first = request
        first.timeoutInterval = 25
        var session = Session(target: Self.target(request))
        let (result, id) = try await exchange(first, "initialize", [
            "protocolVersion": "2025-06-18", "capabilities": [String: Any](),
            "clientInfo": ["name": "puck", "version": "1.0"],
        ], session: session)
        session.id = id
        session.version = result["protocolVersion"] as? String
        _ = try? await exchange(first, "notifications/initialized", nil, session: session)
        sessions[server] = session
        return session
    }

    private static func target(_ request: URLRequest) -> String {
        "\(request.url?.absoluteString ?? "") \(request.value(forHTTPHeaderField: "Authorization") ?? "")"
    }

    private func send(_ server: String, _ request: URLRequest, _ method: String, _ params: [String: Any]) async throws -> [String: Any] {
        var session = sessions[server]
        if session?.target != Self.target(request) { session = nil }
        guard let known = session else {
            return try await exchange(request, method, params, session: handshake(server, request)).0
        }
        do {
            return try await exchange(request, method, params, session: known).0
        } catch let failure as Failure where Self.sessionLost(failure) {
            // the server restarted: it did not run the call, so asking again is safe
            sessions[server] = nil
            return try await exchange(request, method, params, session: handshake(server, request)).0
        }
    }

    static func sessionLost(_ failure: Failure) -> Bool {
        guard failure.code == "CONNECTION_ERROR" else { return false }
        return failure.message.hasPrefix("HTTP 404") || (failure.message.hasPrefix("HTTP 400") && failure.message.lowercased().contains("session"))
    }

    private func exchange(_ base: URLRequest, _ method: String, _ params: [String: Any]?, session: Session) async throws -> ([String: Any], String?) {
        var body: [String: Any] = ["jsonrpc": "2.0", "method": method]
        if let params { body["params"] = params }
        let notification = method.hasPrefix("notifications/")
        nextId += 1
        let id = nextId
        if !notification { body["id"] = id }
        var request = base
        request.httpBody = try JSONSerialization.data(withJSONObject: body)
        if let known = session.id { request.setValue(known, forHTTPHeaderField: "Mcp-Session-Id") }
        if let version = session.version { request.setValue(version, forHTTPHeaderField: "MCP-Protocol-Version") }
        do {
            let (bytes, raw) = try await web.bytes(for: request)
            guard let response = raw as? HTTPURLResponse else { throw Failure(code: "CONNECTION_ERROR", message: "no HTTP answer") }
            let given = response.value(forHTTPHeaderField: "Mcp-Session-Id")
            guard (200..<300).contains(response.statusCode) else {
                var text = Data()
                for try await byte in bytes { text.append(byte); if text.count >= 300 { break } }
                throw Self.refused(response.statusCode, String(decoding: text, as: UTF8.self))
            }
            if notification { return ([:], given) }
            let stream = response.value(forHTTPHeaderField: "Content-Type")?.lowercased().contains("text/event-stream") == true
            if stream {
                // the server may keep the stream open: the answer to this request ends it
                for try await line in bytes.lines where line.hasPrefix("data:") {
                    let data = Data(line.dropFirst(5).utf8)
                    guard let row = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                          (row["id"] as? NSNumber)?.intValue == id else { continue }
                    return (try Self.result(row), given)
                }
                throw Failure(code: "PARSE_ERROR", message: "the server closed the stream without an answer")
            }
            var data = Data()
            for try await byte in bytes { data.append(byte) }
            guard let row = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else {
                throw Failure(code: "PARSE_ERROR", message: "the answer is not JSON")
            }
            return (try Self.result(row), given)
        } catch let error as URLError {
            throw Self.unreachable(error, host: base.url?.host ?? "")
        }
    }

    private static func result(_ row: [String: Any]) throws -> [String: Any] {
        if let error = row["error"] as? [String: Any] {
            let message = error["message"] as? String ?? json(error, pretty: false)
            throw Failure(code: message.lowercased().contains("not found") ? "TOOL_NOT_FOUND" : "MCP_ERROR", message: message)
        }
        return row["result"] as? [String: Any] ?? [:]
    }

    // MARK: - What went wrong, in words

    static func refused(_ status: Int, _ text: String) -> Failure {
        if status == 401 || status == 403 {
            return Failure(code: "AUTH_REQUIRED", message: "HTTP \(status): the server does not accept the saved key or sign-in. "
                + "The connection has to be renewed in Settings under MCP Integrations.")
        }
        return Failure(code: "CONNECTION_ERROR", message: "HTTP \(status): \(text.prefix(200))")
    }

    static func unreachable(_ error: URLError, host: String) -> Failure {
        // the system says why only in the description of the network path
        let path = (error.userInfo["_NSURLErrorNWPathKey"]).map { String(describing: $0) } ?? ""
        if path.lowercased().contains("local network prohibited") {
            return Failure(code: "LOCAL_NETWORK_DENIED", message: "This phone does not let Puck reach devices in the home network, so \(host) could not be asked. "
                + "The user can allow it in the phone's Settings under Privacy & Security, Local Network.")
        }
        switch error.code {
        case .timedOut:
            return Failure(code: "TIMEOUT", message: "\(host) did not answer in time. If it is in the home network, this phone may be outside of it without a VPN.")
        case .notConnectedToInternet, .networkConnectionLost, .cannotConnectToHost, .cannotFindHost, .dnsLookupFailed:
            return Failure(code: "CONNECTION_ERROR", message: "\(host) cannot be reached from this phone (\(error.localizedDescription)) "
                + "If it is in the home network, this phone may be outside of it without a VPN.")
        default:
            return Failure(code: "CONNECTION_ERROR", message: "\(host): \(error.localizedDescription)")
        }
    }

    /// A key must not follow a redirect to another server.
    private final class NoRedirects: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                        newRequest request: URLRequest) async -> URLRequest? { nil }
    }
}
