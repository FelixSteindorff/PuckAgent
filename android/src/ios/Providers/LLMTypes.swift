import Foundation

// MARK: - Model Capability Metadata

struct ModelModality: OptionSet, Sendable, Codable, Hashable {
    let rawValue: Int
    // Input
    static let textInput      = ModelModality(rawValue: 1 << 0)
    static let imageInput     = ModelModality(rawValue: 1 << 2)
    static let pdfInput       = ModelModality(rawValue: 1 << 3)
    static let audioInput     = ModelModality(rawValue: 1 << 4)
    static let videoInput     = ModelModality(rawValue: 1 << 5)
    // Output
    static let textOutput     = ModelModality(rawValue: 1 << 1)
    static let imageOutput    = ModelModality(rawValue: 1 << 6)
    static let audioOutput    = ModelModality(rawValue: 1 << 7)
    static let videoOutput    = ModelModality(rawValue: 1 << 8)
}

// MARK: - LLMModel

struct LLMModel: Equatable, Hashable, Identifiable, Sendable, Codable {
    let id: String
    let displayName: String
    let provider: String
    /// Per-model modality override. When set, takes precedence over provider-level capabilities.
    var modalityOverride: ModelModality?
    /// Context window size in tokens (from models.dev or provider API). nil = use fallback heuristic.
    var contextWindow: Int?
    /// Maximum output tokens the model supports. nil = unknown.
    var maxOutputTokens: Int?
    /// Whether this model supports reasoning/thinking mode (from models.dev `reasoning` field).
    var supportsReasoning: Bool?
    /// Field name for interleaved reasoning content in streaming (e.g. "reasoning_content" for DeepSeek/Kimi).
    /// nil means the provider uses native thinking blocks (Anthropic) or thought parts (Gemini).
    var interleavedReasoningField: String?

    /// [T-reasoning-effort-data-driven] Effort tiers this model accepts on the
    /// wire, from the models.dev `reasoning_options` entry of type `effort`
    /// (e.g. `["high","max"]` for zhipuai glm-5.2). Lowercased.
    ///
    /// Two distinct jobs, both previously done by hardcoded id substring lists:
    ///   1. Presence (non-nil, non-empty) = "this model is controlled by
    ///      `reasoning_effort`" — the signal that replaces the
    ///      deepseek/glm/kimi/minimax family skip-list.
    ///   2. Contents = the ALLOWED tiers. The sets vary wildly across the
    ///      catalog (`["low","medium","high"]`, `["high","max"]`,
    ///      `["high","xhigh"]`, …), so the user's chosen level must be clamped
    ///      onto this set — sending "xhigh" to a `["high","max"]` model is the
    ///      same class of 400 the MiMo/Agnes clamp already guards against.
    ///
    /// nil = catalog says nothing; fall back to the legacy heuristics.
    var reasoningEffortValues: [String]?

    /// [OpenMinis#163] The catalog affirmatively declares NO effort tiers for
    /// this model — it reasons, but takes no `reasoning_effort` parameter.
    ///
    /// Distinct from `reasoningEffortValues == nil`, which also covers "the
    /// catalog has never heard of this model". Only the affirmative case may
    /// suppress the field; the unknown case stays permissive so third-party
    /// relays keep working.
    ///
    /// Optional (not a plain Bool) so decoding a model persisted before this
    /// field existed yields nil — "unknown", the pre-existing behaviour —
    /// rather than a synthesized `false` that would look like a real answer.
    var declaresNoEffortTiers: Bool?

    init(id: String, displayName: String, provider: String, modalityOverride: ModelModality? = nil,
         contextWindow: Int? = nil, maxOutputTokens: Int? = nil,
         supportsReasoning: Bool? = nil, interleavedReasoningField: String? = nil,
         reasoningEffortValues: [String]? = nil, declaresNoEffortTiers: Bool? = nil) {
        self.id = id
        self.displayName = displayName
        self.provider = provider
        self.modalityOverride = modalityOverride
        self.contextWindow = contextWindow
        self.maxOutputTokens = maxOutputTokens
        self.supportsReasoning = supportsReasoning
        self.interleavedReasoningField = interleavedReasoningField
        self.reasoningEffortValues = reasoningEffortValues
        self.declaresNoEffortTiers = declaresNoEffortTiers
    }

    static let claudeHaiku45 = LLMModel(
        id: "claude-haiku-4-5",
        displayName: "Claude Haiku 4.5",
        provider: "Anthropic",
        contextWindow: 200_000,
        maxOutputTokens: 64_000
    )
}

// MARK: - Session Model Binding

/// How a session resolves its model.
///
/// [T-provider-entry-composite-key] `directEntry` is DUAL-WRITTEN for downgrade
/// safety:
///   - `modelEntryId`: the value an OLDER build reads. To keep a downgraded old
///     build resolving the binding, this stays a value the old build can match
///     against `ModelEntry.id` — i.e. the random uuid. (Old builds had
///     id == uuid.)
///   - `compositeKey`: the new stable identity ("{instanceId}/{modelId}") that
///     the current build reads first. Cross-device consistent.
/// New build resolves via `compositeKey` when present, falling back to
/// `modelEntryId`. An old build only sees `modelEntryId` (uuid) and resolves
/// fine. group sources are NOT dual-written (group has fallback; downgrade
/// re-select accepted) — `resolvedEntryId` carries the composite key.
enum SessionModelSource: Codable, Hashable {
    case directEntry(modelEntryId: String, compositeKey: String? = nil)
    case group(groupId: String, resolvedEntryId: String)

    // Encoding format = Swift's auto-synthesized NESTED enum shape, so an OLD
    // build's auto-synthesized decoder reads it without changes (downgrade
    // safety). We just add an extra `compositeKey` key inside the directEntry
    // payload that the old decoder ignores and the new decoder prefers:
    //   {"directEntry":{"modelEntryId":"<uuid>","compositeKey":"<inst/model>"}}
    //   {"group":{"groupId":"...","resolvedEntryId":"..."}}
    private enum OuterKeys: String, CodingKey { case directEntry, group }
    private enum DirectKeys: String, CodingKey { case modelEntryId, compositeKey }
    private enum GroupKeys: String, CodingKey { case groupId, resolvedEntryId }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: OuterKeys.self)
        if let dc = try? c.nestedContainer(keyedBy: DirectKeys.self, forKey: .directEntry) {
            self = .directEntry(
                modelEntryId: try dc.decodeIfPresent(String.self, forKey: .modelEntryId) ?? "",
                compositeKey: try dc.decodeIfPresent(String.self, forKey: .compositeKey)
            )
        } else if let gc = try? c.nestedContainer(keyedBy: GroupKeys.self, forKey: .group) {
            self = .group(
                groupId: try gc.decode(String.self, forKey: .groupId),
                resolvedEntryId: try gc.decode(String.self, forKey: .resolvedEntryId)
            )
        } else {
            throw DecodingError.dataCorrupted(.init(codingPath: decoder.codingPath, debugDescription: "Unrecognized SessionModelSource encoding"))
        }
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: OuterKeys.self)
        switch self {
        case .directEntry(let modelEntryId, let compositeKey):
            var dc = c.nestedContainer(keyedBy: DirectKeys.self, forKey: .directEntry)
            try dc.encode(modelEntryId, forKey: .modelEntryId)
            try dc.encodeIfPresent(compositeKey, forKey: .compositeKey)
        case .group(let groupId, let resolvedEntryId):
            var gc = c.nestedContainer(keyedBy: GroupKeys.self, forKey: .group)
            try gc.encode(groupId, forKey: .groupId)
            try gc.encode(resolvedEntryId, forKey: .resolvedEntryId)
        }
    }
}

/// Binding between a session and its model selection.
struct SessionModelBinding: Codable, Hashable {
    let sessionId: String
    var primarySource: SessionModelSource
    var subModelSource: SessionModelSource?
}

// MARK: - Session Inference Config

/// Thinking intensity level.
enum ThinkingLevel: String, Codable, Hashable, CaseIterable, Comparable {
    case off
    case low
    case medium
    case high
    case xhigh
    case max
    case ultra

    static func < (lhs: ThinkingLevel, rhs: ThinkingLevel) -> Bool {
        allCases.firstIndex(of: lhs)! < allCases.firstIndex(of: rhs)!
    }

    var isEnabled: Bool { self != .off }

    static func decoded(_ raw: String) -> ThinkingLevel {
        ThinkingLevel(rawValue: raw) ?? .xhigh
    }
}

/// Per-session inference settings (thinking toggle, etc.).
struct SessionInferenceConfig: Codable, Hashable {
    var thinkingLevel: ThinkingLevel = .off

    // Backward-compatible decode: handle both old `thinkingEnabled: Bool` and new `thinkingLevel` key.
    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        if let raw = try container.decodeIfPresent(String.self, forKey: .thinkingLevel) {
            thinkingLevel = ThinkingLevel.decoded(raw)
        } else if let enabled = try container.decodeIfPresent(Bool.self, forKey: .thinkingEnabled) {
            thinkingLevel = enabled ? .medium : .off
        } else {
            thinkingLevel = .off
        }
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(thinkingLevel, forKey: .thinkingLevel)
    }

    private enum CodingKeys: String, CodingKey {
        case thinkingLevel, thinkingEnabled
    }
}
