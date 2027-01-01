import XCTest
@testable import Minis

/// The refusals a chat from before 1.2.0 keeps with its failed turns, one stored line each, and
/// the relay's own list of providers. The Android twins are RelayRefusalTest and GuidanceTest.
@MainActor
final class NanoMuseRound7Tests: XCTestCase {

    private func said(_ line: String) throws -> String {
        NanoMuseCloud.describe(try XCTUnwrap(NanoMuseRelayRefusal.fromCanonical(line)).cloudError)
    }

    func testAStoredRefusalKeepsItsCardAndItsSentence() throws {
        let line = "nm_relay:busy:429:provider_busy:90:0|relay said provider_busy"
        XCTAssertEqual(NanoMuseProviderReach.classify(line)?.kind, .relay)
        XCTAssertEqual(NanoMuseRelayRefusal.fromCanonical(line), NanoMuseRelayRefusal.Refusal(
            kind: .busy, status: 429, code: "provider_busy", message: "relay said provider_busy", retryAfterS: 90))
        XCTAssertTrue(try said(line).contains(NanoMuseProviderReach.duration(90)))
        let kinds = [
            "exhausted:429:allowance_exhausted::0", "allowance_paused:429:allowance_exhausted::1", "daily_cap:429:daily_cap::0",
            "too_large:413:too_large::0", "content_rejected:400:content_rejected::0", "service_paused:503:service_paused::1",
            "sync_paused:503:sync_paused::1", "hub_paused:503:hub_paused::1", "model:404:model_not_offered::0", "relay_down:502:http_502::0",
        ]
        for kind in kinds {
            let sentence = try said("nm_relay:\(kind)|raw words of the relay")
            XCTAssertFalse(sentence.isEmpty, kind)
            XCTAssertFalse(sentence.contains("!"), kind)
        }
        XCTAssertNil(NanoMuseRelayRefusal.fromCanonical("Rate limited"))
    }

    func testAStoredFailureToReachAProviderKeepsItsCard() {
        let stored = NanoMuseProviderReach.classify("nm_reach:quota:chatgpt.com:3600|You have hit your usage limit.")
        XCTAssertEqual(stored, NanoMuseProviderReach.Reach(kind: .quota, host: "chatgpt.com", detail: "You have hit your usage limit.", retryAfterS: 3600))
        let plain = NanoMuseProviderReach.classify("Network error: Could not connect to the server. [host: api.example.invalid]")
        XCTAssertEqual(plain?.kind, .unreachable)
        XCTAssertEqual(plain?.host, "api.example.invalid")
        XCTAssertNil(NanoMuseProviderReach.classify("Invalid API key"))
    }

    func testTheRelaysListOfProvidersIsRead() throws {
        let guidance = try XCTUnwrap(NanoMuseGuidance.parse(json: """
        {"region":"global","docs":"https://example.invalid/own-key",
         "providers":[{"id":"zeta","name":"Zeta","protocol":"openai","base_url":"https://api.zeta.invalid/v1","key_url":"https://zeta.invalid/keys","auth":["key"],"regions":["global"],"covers":["chat","vision"]},
                      {"id":"openai","name":"OpenAI","protocol":"openai","base_url":"https://api.openai.com/v1","key_url":"https://platform.openai.com/api-keys","auth":["key","oauth-chatgpt"],"regions":["global"],"covers":["chat","vision","image"]}],
         "plans":[{"id":"chatgpt","provider":"openai","name":"ChatGPT","auth":"oauth-chatgpt","clients":["ios","desktop"],"covers":["chat","vision"]},
                  {"id":"desktop-only","provider":"openai","name":"Elsewhere","auth":"oauth-x","clients":["desktop"]},
                  {"id":"orphan","provider":"nobody","name":"Orphan","auth":"oauth-y"}],
         "local":[{"id":"ollama","name":"Ollama","protocol":"openai","base_url":"http://localhost:11434/v1","auth":["none"],"regions":["global"]}],
         "caveats":{"chatgpt":"Honest line.","chatgpt_zh":"诚实的一句。"}}
        """))
        XCTAssertEqual(guidance.providers.map(\.id), ["zeta", "openai"], "the relay's order, not the catalogue's")
        XCTAssertEqual(guidance.local.map(\.id), ["ollama"])
        XCTAssertEqual(guidance.docs, "https://example.invalid/own-key")
        XCTAssertEqual(guidance.caveat(chinese: false), "Honest line.")
        XCTAssertEqual(guidance.caveat(chinese: true), "诚实的一句。")
        XCTAssertNil(NanoMuseGuidance.parse(json: #"{"region":"global","providers":[]}"#), "no providers is no guidance")
    }

    func testTheRelaysSessionProvidersFollowItsList() throws {
        let guidance = try XCTUnwrap(NanoMuseGuidance.parse(json: """
        {"region":"intl","providers":[
          {"id":"openrouter","name":"OpenRouter","protocol":"openai","base_url":"https://openrouter.ai/api/v1","key_url":"https://openrouter.ai/keys","auth":["key"],"regions":["global"],"covers":["chat"]}
        ],"session_providers":[
          {"id":"opencode-go","name":"OpenCode Go","protocol":"openai","base_url":"https://opencode.ai/zen/go/v1","key_url":"https://opencode.ai/auth","auth":["key"],"regions":["global"],"covers":["chat"],"session_header":"x-opencode-session"},
          {"id":"openrouter","name":"OpenRouter twice","protocol":"openai","base_url":"https://openrouter.ai/api/v1","key_url":"","auth":["key"],"regions":["global"],"covers":["chat"]}
        ]}
        """))
        XCTAssertEqual(guidance.providers.map(\.id), ["openrouter", "opencode-go"])
        XCTAssertEqual(guidance.providers.first?.name, "OpenRouter")
    }
}
