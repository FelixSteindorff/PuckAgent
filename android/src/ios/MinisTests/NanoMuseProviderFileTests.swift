import XCTest
@testable import Minis

/// No provider comes from a file, none is asked for its models, and nothing of the proxy stays.
@MainActor
final class NanoMuseProviderFileTests: XCTestCase {
    private func file(_ text: String, _ name: String = "a.json") throws -> URL {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: dir) }
        let url = dir.appendingPathComponent(name)
        try Data(text.utf8).write(to: url)
        return url
    }

    func testAnExportedProviderIsRecognised() throws {
        let one = #"{"providerType": "OpenAI", "credentialType": "apiKey", "apiKey": "sk-x", "models": []}"#
        XCTAssertTrue(NanoMuseProviderFile.holds(try file(one)))
        XCTAssertTrue(NanoMuseProviderFile.holds(try file(one, "provider.txt")), "whatever it is called")
        XCTAssertTrue(NanoMuseProviderFile.holds(try file("[" + one + "]")))
        XCTAssertTrue(NanoMuseProviderFile.holds(try file(#"{"providerType": "x", "credentialType": "y"}"#)), "without models too")
        for other in [#"{"name": "x"}"#, "[1, 2]", "providerType credentialType", "", #"{"providerType": "x"}"#] {
            XCTAssertFalse(NanoMuseProviderFile.holds(try file(other)), other)
        }
    }

    private final class Watch: URLProtocol {
        nonisolated(unsafe) static var asked: [String] = []
        override class func canInit(with request: URLRequest) -> Bool {
            guard request.url?.host == "provider.example.invalid" else { return false }
            asked.append(request.url?.absoluteString ?? "")
            return true
        }
        override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
        override func startLoading() { client?.urlProtocol(self, didFailWithError: URLError(.cannotConnectToHost)) }
        override func stopLoading() {}
    }

    func testNoProviderIsAskedForItsModels() async throws {
        URLProtocol.registerClass(Watch.self)
        defer { URLProtocol.unregisterClass(Watch.self) }
        Watch.asked = []
        let inst = ProviderInstance(id: UUID().uuidString, label: "x", providerType: .openAI, credentialType: .apiKey,
                                    customBaseURL: "https://provider.example.invalid/v1")
        ProviderKeychainHelper.saveAPIKey("sk-x", instanceId: inst.id)
        defer { ProviderKeychainHelper.deleteAPIKey(instanceId: inst.id) }
        _ = try? await ProviderConfigStore.fetchModelsForInstance(inst, forceRefresh: true)
        XCTAssertFalse(Watch.asked.isEmpty, "this test sees such a request")
        Watch.asked = []
        await ProviderConfigStore.shared.refreshModels(for: inst)
        XCTAssertEqual(Watch.asked, [])
    }

    func testNothingOfTheProxyStays() throws {
        let suite = "proxy-remains"
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        defaults.set(true, forKey: "nanomuse.proxy.enabled")
        defaults.set("proxy.example.invalid", forKey: "nanomuse.proxy.host")
        defaults.set(8080, forKey: "nanomuse.proxy.port")
        defaults.set("someone", forKey: "nanomuse.proxy.user")
        defaults.set("old", forKey: "nanomuse.proxy.password")
        defaults.set("former.example.invalid:3128", forKey: "nanomuse.proxy.credential_space")
        let item: [String: Any] = [kSecClass as String: kSecClassGenericPassword, kSecAttrService as String: NanoMuseProxyRemains.service,
                                   kSecAttrAccount as String: "password"]
        SecItemAdd(item.merging([kSecValueData as String: Data("p".utf8)]) { $1 } as CFDictionary, nil)
        XCTAssertEqual(SecItemCopyMatching(item as CFDictionary, nil), errSecSuccess)
        let spaces = [("proxy.example.invalid", 8080), ("former.example.invalid", 3128)].map {
            URLProtectionSpace(proxyHost: $0, port: $1, type: NSURLProtectionSpaceHTTPProxy, realm: nil, authenticationMethod: NSURLAuthenticationMethodHTTPBasic)
        }
        for space in spaces {
            URLCredentialStorage.shared.setDefaultCredential(URLCredential(user: "someone", password: "p", persistence: .forSession), for: space)
        }
        NanoMuseProxyRemains.delete(defaults: defaults)
        XCTAssertTrue(NanoMuseProxyRemains.keys.allSatisfy { defaults.object(forKey: $0) == nil })
        XCTAssertEqual(SecItemCopyMatching(item as CFDictionary, nil), errSecItemNotFound)
        for space in spaces { XCTAssertNil(URLCredentialStorage.shared.defaultCredential(for: space)) }
    }
}
