import Foundation

// nanoMuse: the sign-ins this phone kept while it spoke to providers itself. It signs in
// nowhere any more; the shapes stay so that an old setup is told apart from an empty one
// and a backup keeps what it holds.

struct ClaudeTokenStorage: Codable {
    let accessToken: String
    let refreshToken: String?
    let expireDate: Date?
    let lastRefresh: Date?
}

struct GeminiTokenStorage: Codable {
    let accessToken: String
    let refreshToken: String?
    let expireDate: Date?
    let lastRefresh: Date?
}

struct CodexTokenStorage: Codable {
    let accessToken: String
    let refreshToken: String?
    let idToken: String?
    let expireDate: Date?
    let lastRefresh: Date?
    let accountId: String?
    let planType: String?
}

struct XAITokenStorage: Codable {
    let accessToken: String
    let refreshToken: String?
    let idToken: String?
    let expireDate: Date?
    let lastRefresh: Date?
    /// Cached from OIDC discovery so refresh doesn't have to re-fetch each time.
    let tokenEndpoint: String?
    let email: String?
    let displayName: String?
    let accountId: String?
}

struct KimiTokenStorage: Codable {
    let accessToken: String
    let refreshToken: String?
    let expireDate: Date?
    /// Persisted device ID from the device-authorization step (RFC 8628).
    let deviceId: String
    let lastRefresh: Date?
}
