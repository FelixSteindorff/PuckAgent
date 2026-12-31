//
//  NanoMuseAvatarStudio.swift
//  nanoMuse
//
//  Describe a face → four candidates → pick one → the moods are posed
//  from it → worn here and on every device of the account. The server
//  draws (nanomuse/avatar/studio.py, through `/v1/me/avatar`) with the
//  model chosen on its page *Models*; the phone shows how far it is and
//  sends the choices, so it may be closed meanwhile. The finished look
//  comes with the account's profile (NanoMuseProfileSync).
//  The chat-driven flow (NanoMuseAvatarFlow) drives this same model.
//

import SwiftUI
import UIKit

// MARK: - Styles and prompts

enum NanoMuseAvatarStyle: String, CaseIterable, Identifiable {
    case muse, flat, clay, watercolor, pixel, line, sticker
    var id: String { rawValue }

    var label: String {
        switch self {
        case .muse: return AppLocalized("3D toy (Muse)")
        case .flat: return AppLocalized("Flat")
        case .clay: return AppLocalized("3D clay")
        case .watercolor: return AppLocalized("Watercolour")
        case .pixel: return AppLocalized("Pixel")
        case .line: return AppLocalized("Line")
        case .sticker: return AppLocalized("Sticker")
        }
    }

    var phrase: String {
        switch self {
        case .muse: return "cute 3D character render in the style of a collectible vinyl toy, soft matte materials with subtle sheen, rounded simplified forms, big friendly eyes, soft studio lighting with gentle shadows, pastel accents"
        case .flat: return "flat vector illustration, soft pastel colours, clean simple shapes, subtle shading"
        case .clay: return "3D clay render, soft studio lighting, matte rounded forms, gentle colours"
        case .watercolor: return "gentle watercolour painting, soft edges, light paper texture"
        case .pixel: return "crisp pixel art, limited palette, clean silhouette"
        case .line: return "minimal line drawing with two accent colours on cream, confident strokes"
        case .sticker: return "glossy sticker style, thick white outline, bold saturated colours"
        }
    }
}

private struct NanoMuseAvatarPreset: Identifiable {
    let id: String
    let nameKey: String.LocalizationValue
    let descriptionKey: String.LocalizationValue
    let style: NanoMuseAvatarStyle

    var name: String { AppLocalized(nameKey) }
    var description: String { AppLocalized(descriptionKey) }

    static let all = [
        NanoMuseAvatarPreset(id: "moss-courier", nameKey: "Moss Courier", descriptionKey: "a tiny moss-covered courier with leaf ears and an unmarked canvas satchel", style: .muse),
        NanoMuseAvatarPreset(id: "tide-tinker", nameKey: "Tide Tinker", descriptionKey: "a seafoam axolotl tinkerer with coral frills and a plain tool pouch", style: .clay),
        NanoMuseAvatarPreset(id: "dusk-moth", nameKey: "Dusk Moth", descriptionKey: "a thoughtful indigo moth with peach wing spots, a cream collar and round glasses", style: .watercolor),
        NanoMuseAvatarPreset(id: "copper-acorn", nameKey: "Copper Acorn", descriptionKey: "a small acorn-shaped copper automaton with sage panels and a muted-blue scarf", style: .line),
    ]
}

// MARK: - What the server says

/// The studio on the account's server (`/v1/me/avatar`, relay 0.40).
struct NanoMuseAvatarServer: Equatable {
    /// What a new face takes, before anything is drawn.
    struct Cost: Equatable {
        var pictures = 0
        var clips = 0
        var model = ""
        /// Drawn with the models of the Puck Server: there is a limit to compare with.
        var cloud = false
        var affordable = true
        var error = ""
    }

    struct Session: Equatable {
        var id = ""
        var stage = ""
        var description = ""
        var style = ""
        var cost = Cost()
        var candidates: [Bool] = []
        var errors: [String] = []
        var moods = 0
        var clips = 0
        var moodsFailed = 0
        var clipsFailed = 0
        var message = ""

        /// The server is at work: the phone looks on, and need not be there.
        var busy: Bool { ["drawing", "posing", "animating"].contains(stage) }
    }

    var available = false
    var makesClips = false
    /// The server wears a drawn face of which it has the pictures.
    var worn = false
    var session: Session?
    /// Why a step was not taken: `no_model`, `no_video`, `no_face`, `busy`, `over`.
    var error = ""

    static func parse(_ json: [String: Any]) -> NanoMuseAvatarServer {
        func text(_ row: [String: Any], _ key: String) -> String { row[key] as? String ?? "" }
        func count(_ row: [String: Any], _ key: String) -> Int { (row[key] as? NSNumber)?.intValue ?? 0 }
        var out = NanoMuseAvatarServer()
        out.available = json["available"] as? Bool ?? false
        out.makesClips = !text(json, "video_model").isEmpty
        out.worn = json["worn"] as? Bool ?? false
        out.error = text(json, "error")
        if let row = json["current"] as? [String: Any] {
            let cost = row["cost"] as? [String: Any] ?? [:]
            out.session = Session(
                id: text(row, "session"), stage: text(row, "stage"), description: text(row, "description"), style: text(row, "style"),
                cost: Cost(pictures: count(cost, "pictures"), clips: count(cost, "clips"), model: text(cost, "model"),
                           cloud: cost["cloud"] as? Bool ?? false, affordable: cost["affordable"] as? Bool ?? true, error: text(cost, "error")),
                candidates: row["candidates"] as? [Bool] ?? [], errors: row["errors"] as? [String] ?? [],
                moods: count(row, "moods"), clips: count(row, "clips"),
                moodsFailed: count(row, "moods_failed"), clipsFailed: count(row, "clips_failed"), message: text(row, "message")
            )
        }
        return out
    }
}

// MARK: - Model

@MainActor
final class NanoMuseAvatarStudioModel: ObservableObject {
    static let shared = NanoMuseAvatarStudioModel()

    typealias Ask = @MainActor ([String: Any]?) async throws -> [String: Any]
    typealias Picture = @MainActor (String, Int) async throws -> UIImage

    struct Candidate: Identifiable, Equatable {
        let id = UUID()
        var image: UIImage?
        var error: String?
        var drawing = true
        /// Where the picture is kept, so a persisted options card can show it again.
        var file: URL?

        /// What VoiceOver says of one without a picture.
        var words: String {
            image != nil ? "" : drawing ? AppLocalized("Being drawn") : AppLocalized("Did not come through")
        }
    }

    enum Phase: Equatable {
        case describe
        case drawing
        case pick
        case posing(done: Int, total: Int)
        case moving(done: Int, total: Int)
        case finished(drawn: Int, total: Int)
    }

    /// Why nothing can be drawn right now.
    enum Obstacle: Equatable {
        case signedOut, tooOld, noModel, unreachable

        var words: String {
            switch self {
            case .signedOut: return AppLocalized("Sign in to your Puck Server first. It draws the pictures.")
            case .tooOld: return AppLocalized("Your Puck Server is too old for this. Update it, then avatars are drawn there.")
            case .noModel: return AppLocalized("No image model is chosen on your server. Choose one under Settings › Models.")
            case .unreachable: return AppLocalized("Your server cannot be reached right now.")
            }
        }
    }

    static let poses = 4
    static let clips = 4

    @Published var description: String = ""
    @Published var style: NanoMuseAvatarStyle = .muse
    @Published private(set) var phase: Phase = .describe
    @Published private(set) var candidates: [Candidate] = []
    @Published var selected: Int?
    @Published private(set) var cost: NanoMuseAvatarServer.Cost?
    /// The server is being asked what a face takes.
    @Published private(set) var estimating = false
    @Published private(set) var lastError: String?
    @Published private(set) var obstacle: Obstacle?
    @Published private(set) var makesClips = false
    /// The server has the drawn face, so its poses and clips can be made again.
    @Published private(set) var worn = false

    private let ask: Ask
    private let picture: Picture
    private let takeFace: @MainActor () async -> Void
    private let speak: @MainActor (String) -> Void
    private let pause: UInt64
    /// The server's session this phone follows, whoever began it.
    private var session = ""
    /// Which round of candidates is up; files are named after it.
    private var round = 0
    private var following: Task<Void, Never>?
    /// What another step overtook says something old.
    private var turn = 0

    init(ask: @escaping Ask = { try await NanoMuseCloud.avatarStudio($0) },
         picture: @escaping Picture = { try await NanoMuseCloud.avatarPicture(session: $0, index: $1) },
         takeFace: @escaping @MainActor () async -> Void = { await NanoMuseProfileSync.shared.takeFace() },
         speak: @escaping @MainActor (String) -> Void = { UIAccessibility.post(notification: .announcement, argument: NSAttributedString(string: $0, attributes: [.accessibilitySpeechQueueAnnouncement: true])) },
         pause: UInt64 = 2_000_000_000) {
        self.ask = ask
        self.picture = picture
        self.takeFace = takeFace
        self.speak = speak
        self.pause = pause
        description = AppLocalized("A chubby pale-yellow baby dragon with tiny orange horns and small folded wings")
    }

    var isBusy: Bool {
        switch phase {
        case .drawing, .posing, .moving: return true
        default: return false
        }
    }

    /// What the header says while the studio is at work (contract C3: "Animating 2/4…").
    var headerStatus: String? {
        switch phase {
        case .drawing: return AppLocalized("Generating options")
        case .posing: return AppLocalized("Finalizing avatar")
        case .moving(let done, let total): return String(format: AppLocalized("Animating %d/%d…"), min(done + 1, total), total)
        default: return nil
        }
    }

    /// "A new face is 8 pictures" / "… and 4 short clips": the cost sheet's first line (Android `nm_face_cost_what`).
    var costWhat: String {
        guard let cost, cost.pictures > 0 else { return "" }
        return cost.clips > 0
            ? String(format: AppLocalized("A new face is %d pictures and %d short clips"), cost.pictures, cost.clips)
            : String(format: AppLocalized("A new face is %d pictures"), cost.pictures)
    }

    /// The whole line of the cost sheet.
    var costLine: String {
        guard let cost else { return "" }
        if !cost.cloud { return String(format: AppLocalized("%@, drawn with %@ at your provider's prices."), costWhat, cost.model) }
        if !cost.error.isEmpty { return String(format: AppLocalized("%@. The usage limit could not be checked right now."), costWhat) }
        return String(format: cost.affordable
            ? AppLocalized("%@, made with the models of your Puck Server.")
            : AppLocalized("%@: more than what is left of the limit the operator of this server set."), costWhat)
    }

    var cannotDrawReason: String? { obstacle?.words }

    /// Files of the candidates on screen, in order ("" where one failed).
    var candidateFiles: [String] { candidates.map { $0.file?.path ?? "" } }

    static var optionsDirectory: URL {
        let dir = NanoMuseDirs.root.appendingPathComponent("avatar-options", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    /// Candidates older than the last two rounds go, so options do not pile up.
    private func pruneOptionFiles(keepingRound current: Int) {
        let dir = Self.optionsDirectory
        guard let names = try? FileManager.default.contentsOfDirectory(atPath: dir.path) else { return }
        for name in names {
            guard let dash = name.firstIndex(of: "-"), let r = Int(name[..<dash]), r < current - 1 else { continue }
            try? FileManager.default.removeItem(at: dir.appendingPathComponent(name))
        }
    }

    private func store(_ image: UIImage, round: Int, index: Int) -> URL? {
        let url = Self.optionsDirectory.appendingPathComponent("\(round)-\(index).png")
        guard let data = NanoMuseFaceStore.square(image, side: 768).pngData() else { return nil }
        do {
            try data.write(to: url, options: .atomic)
            return url
        } catch {
            return nil
        }
    }

    // MARK: Asking the server

    /// Looks whether the server can draw, and at a session under way: it may have been begun
    /// on another device, or before the app was closed.
    func load() async {
        _ = await step(nil)
    }

    /// One step, or a look with nil. The server's answer, nil when there was none.
    private func step(_ change: [String: Any]?) async -> NanoMuseAvatarServer? {
        if change != nil { turn += 1 }
        let mine = turn
        do {
            let next = NanoMuseAvatarServer.parse(try await ask(change))
            guard mine == turn else { return nil }
            await take(next)
            return next
        } catch let error as NanoMuseCloudError {
            guard mine == turn else { return nil }
            switch error.status {
            case 401: obstacle = .signedOut
            case 404: obstacle = .tooOld
            case 400: lastError = NanoMuseCloud.describe(error)
            default:
                // While the server works, one unanswered look is no news.
                if change != nil || !isBusy { obstacle = .unreachable }
            }
        } catch {
            guard mine == turn else { return nil }
            if change != nil || !isBusy { obstacle = .unreachable }
        }
        return nil
    }

    private func take(_ next: NanoMuseAvatarServer) async {
        obstacle = next.available ? nil : .noModel
        makesClips = next.makesClips
        worn = next.worn
        guard let now = next.session else {
            if isBusy || phase == .pick { phase = .describe }
            return
        }
        let mine = now.id == session
        // One of another device, or of before the app was closed, is joined while it runs.
        guard mine || now.busy || now.stage == "choose" else { return }
        if !mine {
            session = now.id
            candidates = []
            if !now.description.isEmpty { description = now.description }
            if let known = NanoMuseAvatarStyle(rawValue: now.style) { style = known }
        }
        cost = now.cost
        switch now.stage {
        case "drawing", "choose":
            if candidates.isEmpty {
                round = ((UserDefaults.standard.object(forKey: Self.roundKey) as? Int) ?? round) + 1
                UserDefaults.standard.set(round, forKey: Self.roundKey)
                candidates = now.candidates.map { _ in Candidate() }
                pruneOptionFiles(keepingRound: round)
            }
            await fetch(now)
            guard session == now.id else { return }
            if now.stage == "choose" {
                if phase != .pick {
                    phase = .pick
                    speak(AppLocalized("Four takes are ready. Pick one."))
                }
            } else {
                phase = .drawing
            }
        case "posing":
            phase = .posing(done: min(now.moods + now.moodsFailed, Self.poses), total: Self.poses)
        case "animating":
            // The stills are on already: worn here before the clips come.
            if case .moving = phase {} else { await takeFace() }
            phase = .moving(done: min(now.clips + now.clipsFailed, Self.clips), total: Self.clips)
        case "done":
            guard isBusy else { break }
            await takeFace()
            lastError = now.errors.first
            phase = .finished(drawn: Self.poses - min(now.moodsFailed, Self.poses), total: Self.poses)
            speak(AppLocalized("The new look is on."))
        case "failed":
            guard isBusy else { break }
            lastError = now.message.isEmpty ? AppLocalized("The pictures did not come through. Try again in a minute.") : now.message
            phase = .describe
            speak(lastError ?? "")
        case "cancelled":
            if isBusy || phase == .pick { phase = .describe }
        default:
            break
        }
        follow()
    }

    private static let roundKey = "nanomuse.avatar.round"

    /// The pictures that are there and not on this phone yet.
    private func fetch(_ now: NanoMuseAvatarServer.Session) async {
        for (index, there) in now.candidates.enumerated() where index < candidates.count {
            if there {
                guard candidates[index].image == nil else { continue }
                let image = try? await picture(now.id, index)
                guard session == now.id, index < candidates.count else { return }
                if let image {
                    candidates[index] = Candidate(image: image, error: nil, drawing: false, file: store(image, round: round, index: index))
                } else if now.stage == "choose" {
                    candidates[index] = Candidate(image: nil, error: AppLocalized("The picture could not be loaded."), drawing: false)
                }
            } else if now.stage == "choose" {
                candidates[index] = Candidate(image: nil, error: now.errors.first ?? "", drawing: false)
            } else if candidates[index].image == nil, !candidates[index].drawing {
                candidates[index] = Candidate()
            }
        }
    }

    /// Looks again while the server works, and ends with it.
    private func follow() {
        guard following == nil, isBusy else { return }
        let pause = pause
        following = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: pause)
                guard !Task.isCancelled, let self, self.isBusy else { break }
                await self.load()
            }
            self?.following = nil
        }
    }

    // MARK: Steps

    /// Asks the server what a new face takes. Nothing is drawn before `draw()`. False with the
    /// reason in `lastError` when nothing can be drawn.
    @discardableResult
    func prepare() async -> Bool {
        let desc = description.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !desc.isEmpty, !isBusy, !estimating else { return false }
        estimating = true
        defer { estimating = false }
        lastError = nil
        cost = nil
        let next = await step(["op": "begin", "description": String(desc.prefix(200)), "style": style.rawValue])
        guard let next, next.error.isEmpty, let now = next.session else {
            if next?.error == "busy" { lastError = AppLocalized("Give me a moment. I'm still drawing the last one.") } else if let reason = cannotDrawReason { lastError = reason }
            return false
        }
        session = now.id
        cost = now.cost
        return true
    }

    /// The yes to the cost: four candidates are drawn.
    func draw() {
        guard !isBusy, !session.isEmpty else { return }
        lastError = nil
        selected = nil
        candidates = []
        phase = .drawing
        Task { await sent(["op": "start", "session": session]) }
    }

    /// Draws again what did not come through; the others stay.
    func fill() {
        guard phase == .pick else { return }
        for index in candidates.indices where candidates[index].image == nil { candidates[index] = Candidate() }
        Task { await sent(["op": "fill", "session": session]) }
    }

    @discardableResult
    func adopt(index: Int) -> Bool {
        guard phase == .pick, index < candidates.count, candidates[index].image != nil else { return false }
        selected = index
        adopt()
        return true
    }

    /// The server draws the moods from the chosen picture and puts the look on.
    func adopt() {
        guard phase == .pick, let index = selected, index < candidates.count, candidates[index].image != nil else { return }
        lastError = nil
        phase = .posing(done: 0, total: Self.poses)
        Task {
            await sent(["op": "choose", "session": session, "index": index])
            candidates = []
            selected = nil
        }
    }

    /// The four poses again for the face that is worn, and its clips where the server makes them.
    func redrawMoods() { again("moods", .posing(done: 0, total: Self.poses)) }

    func redrawClips() { again("clips", .moving(done: 0, total: Self.clips)) }

    private func again(_ op: String, _ next: Phase) {
        guard !isBusy else { return }
        lastError = nil
        session = ""
        phase = next
        Task { await sent(["op": op]) }
    }

    /// A step the screen already shows; it goes back when the server did not take it.
    private func sent(_ change: [String: Any]) async {
        let mine = turn + 1
        let next = await step(change)
        guard mine == turn else { return }
        if let next, next.error.isEmpty || next.session?.busy == true { return }
        if let next {
            switch next.error {
            case "no_face": lastError = AppLocalized("Your server does not have this face, so it cannot draw its moods.")
            case "no_video": lastError = AppLocalized("No video model is chosen on your server. Choose one under Settings › Models.")
            case "over": lastError = AppLocalized("Another device began a new face. Describe yours again.")
            default: lastError = cannotDrawReason
            }
        } else if lastError == nil {
            lastError = cannotDrawReason
        }
        phase = .describe
        if let lastError { speak(lastError) }
    }

    func reset() {
        guard !isBusy else { return }
        NanoMuseFaceStore.shared.reset()
        phase = .describe
    }

    /// Back to the description; what is being drawn or waits for a choice is given up.
    func backToDescribe() {
        if case .posing = phase { return }
        if case .moving = phase { return }
        let given = phase == .drawing || phase == .pick ? session : ""
        session = ""
        candidates = []
        selected = nil
        phase = .describe
        guard !given.isEmpty else { return }
        Task { _ = await step(["op": "cancel", "session": given]) }
    }
}

// MARK: - View

struct NanoMuseAvatarStudioView: View {
    /// True when pushed inside another navigation stack (no own stack, no Done).
    var embedded: Bool = false

    @ObservedObject private var studio = NanoMuseAvatarStudioModel.shared
    @ObservedObject private var faces = NanoMuseFaceStore.shared
    @ObservedObject private var motion = NanoMuseAvatarMotion.shared
    @ObservedObject private var own = NanoMuseOwnClip.shared
    @StateObject private var clipPicker = NanoMuseOwnClipPicker()
    @Environment(\.dismiss) private var dismiss
    @State private var askCost = false
    @State private var confirmReset = false

    var body: some View {
        if embedded {
            content
        } else {
            NavigationStack {
                content
                    .toolbar {
                        ToolbarItem(placement: .topBarTrailing) {
                            Button(AppLocalized("Done")) { dismiss() }
                        }
                    }
            }
        }
    }

    private var content: some View {
            Form {
                currentSection
                ownClipSection
                switch studio.phase {
                case .describe:
                    describeSection
                case .drawing, .pick:
                    pickSection
                case .posing(let done, let total):
                    Section {
                        HStack(spacing: 12) {
                            ProgressView()
                            Text(String(format: AppLocalized("Posing the moods… %d/%d"), done, total))
                        }
                        .accessibilityElement(children: .combine)
                    }
                case .moving(let done, let total):
                    Section {
                        HStack(spacing: 12) {
                            ProgressView()
                            Text(String(format: AppLocalized("Animating %d/%d…"), min(done + 1, total), total))
                        }
                        .accessibilityElement(children: .combine)
                    }
                case .finished(let drawn, let total):
                    Section {
                        Label(
                            drawn == total
                                ? AppLocalized("All five moods are drawn.")
                                : String(format: AppLocalized("%d of %d moods drawn; the rest use the main picture."), drawn, total),
                            systemImage: drawn == total ? "checkmark.circle" : "exclamationmark.circle"
                        )
                        if drawn < total, studio.worn {
                            Button(AppLocalized("Retry")) { studio.redrawMoods() }
                        }
                        Button(AppLocalized("Describe a new face")) { studio.backToDescribe() }
                    }
                }
                if let error = studio.lastError {
                    Section {
                        Text(error).foregroundStyle(.red).font(.footnote)
                    }
                }
                Section {
                    Text(AppLocalized("Your server draws the pictures with the image model chosen there, and goes on when Puck is closed. Every device of your account then shows the new look."))
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                    NavigationLink(AppLocalized("Models")) { NanoMuseModelsView() }
                }
            }
            .navigationTitle(AppLocalized("Avatar"))
            .navigationBarTitleDisplayMode(.inline)
            .sheet(isPresented: $askCost) {
                NanoMuseFaceCostSheet(studio: studio) {
                    askCost = false
                    studio.draw()
                }
                .presentationDetents([.puckHalf])
            }
            .confirmationDialog(AppLocalized("Back to the built-in face"), isPresented: $confirmReset, titleVisibility: .visible) {
                Button(AppLocalized("Back to the built-in face"), role: .destructive) { studio.reset() }
                Button(AppLocalized("Cancel"), role: .cancel) {}
            }
            .nanoMuseOwnClipHost(clipPicker)
            .task { await studio.load() }
    }

    /// A clip of the person's own as the face (#324 / #1047): choose from Photos or Files, replace, or reset.
    private var ownClipSection: some View {
        Section {
            HStack(spacing: 12) {
                Text(AppLocalized("Default"))
                Spacer()
                Button(own.clip == nil ? AppLocalized("Choose a clip") : AppLocalized("Replace the clip")) {
                    clipPicker.choose()
                }
                .buttonStyle(.borderless)
                Button(AppLocalized("Files")) {
                    clipPicker.chooseFromFiles()
                }
                .buttonStyle(.borderless)
                if own.clip != nil {
                    Button(AppLocalized("Remove"), role: .destructive) {
                        own.clearDefaultOnly()
                    }
                    .buttonStyle(.borderless)
                }
            }
            if own.hasAnyClip {
                Button(AppLocalized("Default face"), role: .destructive) { own.clear() }
            }
            ForEach(NanoMuseMood.allCases, id: \.self) { mood in
                HStack(spacing: 12) {
                    Text({
                        switch mood {
                        case .idle: return AppLocalized("Idle")
                        case .working: return AppLocalized("Working")
                        case .waiting: return AppLocalized("Waiting")
                        case .happy: return AppLocalized("Done")
                        case .error: return AppLocalized("Error")
                        }
                    }())
                    Spacer()
                    Button(own.moods[mood] == nil ? AppLocalized("Choose a clip") : AppLocalized("Replace the clip")) {
                        clipPicker.choose(mood: mood)
                    }
                    .buttonStyle(.borderless)
                    Button(AppLocalized("Files")) {
                        clipPicker.chooseFromFiles(mood: mood)
                    }
                    .buttonStyle(.borderless)
                    if own.moods[mood] != nil {
                        Button(AppLocalized("Remove"), role: .destructive) { own.clear(mood: mood) }
                            .buttonStyle(.borderless)
                    }
                }
            }
        } header: {
            Text(AppLocalized("Your own clip"))
        } footer: {
            VStack(alignment: .leading, spacing: 6) {
                Text(own.hasAnyClip
                     ? AppLocalized("Your clip is on and plays for every mood; the drawn stills still show where a still is used. Default face removes it.")
                     : AppLocalized("A short video or animated GIF of yours plays as the face at rest, and the other moods fall back to it. MP4 or MOV with H.264 or HEVC video, or an animated GIF, up to 15 seconds and 30 MB; it plays muted in a loop."))
                Text(AppLocalized("The clip stays on this phone. It is not uploaded to Puck Server or synced to your other devices."))
            }
        }
    }

    /// The line beside the current face: the drawn face's description, else what an emoji
    /// look is (#435), else the dragon.
    private var currentTitle: String {
        switch faces.source {
        case .drawn: return faces.meta.description
        case .emoji: return AppLocalized("An emoji set on another device")
        case .dragon: return AppLocalized("The built-in dragon")
        }
    }

    private var currentSection: some View {
        Section {
            HStack(spacing: 16) {
                NanoMuseFaceView(mood: .idle, size: 72)
                VStack(alignment: .leading, spacing: 4) {
                    Text(currentTitle)
                        .font(.body.weight(.semibold))
                        .lineLimit(2)
                    if faces.hasCustomFace {
                        Text(NanoMuseAvatarStyle(rawValue: faces.meta.style)?.label ?? faces.meta.style)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                }
                Spacer()
            }
            .padding(.vertical, 4)
            if faces.hasCustomFace, !studio.isBusy {
                HStack(spacing: 10) {
                    ForEach(NanoMuseMood.allCases, id: \.self) { mood in
                        NanoMuseFaceView(mood: mood, size: 40, showsRing: false)
                            .opacity(faces.custom[mood] == nil ? 0.4 : 1)
                    }
                }
                if studio.worn, studio.obstacle == nil {
                    Button(AppLocalized("Redraw the moods")) { studio.redrawMoods() }
                    if studio.makesClips {
                        Button(motion.clips.isEmpty ? AppLocalized("Animate the moods") : AppLocalized("Redo the clips")) { studio.redrawClips() }
                    }
                }
                Button(AppLocalized("Back to the built-in face"), role: .destructive) { confirmReset = true }
            }
        }
    }

    private var describeSection: some View {
        Section {
            Text(AppLocalized("AI-generated inspiration"))
                .font(.caption2.weight(.semibold))
                .foregroundStyle(.secondary)
                .textCase(.uppercase)
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 10) {
                    ForEach(NanoMuseAvatarPreset.all) { preset in
                        Button {
                            studio.description = preset.description
                            studio.style = preset.style
                        } label: {
                            VStack(alignment: .leading, spacing: 3) {
                                if let image = UIImage(named: "preset-\(preset.id)") {
                                    Image(uiImage: image)
                                        .resizable()
                                        .scaledToFill()
                                        .frame(width: 112, height: 112)
                                        .clipShape(RoundedRectangle(cornerRadius: 18))
                                        .overlay {
                                            if studio.description == preset.description {
                                                RoundedRectangle(cornerRadius: 18)
                                                    .stroke(NanoMuseTones.action, lineWidth: 3)
                                            }
                                        }
                                }
                                Text(preset.name).font(.caption.weight(.semibold)).lineLimit(1)
                                Text(preset.style.label).font(.caption2).foregroundStyle(.secondary).lineLimit(1)
                            }
                            .frame(width: 112, alignment: .leading)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("\(preset.name), \(preset.style.label)")
                    }
                }
                .padding(.vertical, 2)
            }
            TextField(AppLocalized("Describe a new face"), text: $studio.description, axis: .vertical)
                .lineLimit(2...5)
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(NanoMuseAvatarStyle.allCases) { style in
                        Button {
                            studio.style = style
                        } label: {
                            Text(style.label)
                                .font(.footnote.weight(.medium))
                                .padding(.horizontal, 12)
                                .padding(.vertical, 7)
                                .background(studio.style == style ? NanoMuseTones.button : NanoMuseTones.fill, in: Capsule())
                                .foregroundStyle(studio.style == style ? Color.white : Color.primary)
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.vertical, 2)
            }
            if let obstacle = studio.obstacle {
                Text(obstacle.words)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                if obstacle == .noModel {
                    NavigationLink(AppLocalized("Choose an image model")) { NanoMuseModelsView() }
                } else if obstacle == .unreachable {
                    Button(AppLocalized("Try again")) { Task { await studio.load() } }
                }
            } else {
                Button {
                    askCost = true
                    Task { if !(await studio.prepare()) { askCost = false } }
                } label: {
                    Label(AppLocalized("Draw four"), systemImage: "paintbrush")
                }
                .disabled(studio.description.trimmingCharacters(in: .whitespaces).isEmpty || studio.estimating)
            }
        } header: {
            Text(AppLocalized("Describe a new face"))
        } footer: {
            Text(AppLocalized("One sentence is enough: what it is, what it wears, what it feels like. Pick a style, and four takes are drawn for you to choose from."))
        }
    }

    private var pickSection: some View {
        Section {
            if studio.phase == .drawing {
                HStack(spacing: 12) {
                    ProgressView()
                    Text(String(format: AppLocalized("Drawing four takes on \"%@\"…"), NanoMuseStatus.requestBrief(studio.description) ?? ""))
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
            LazyVGrid(columns: [GridItem(.flexible(), spacing: 12), GridItem(.flexible(), spacing: 12)], spacing: 12) {
                ForEach(Array(studio.candidates.enumerated()), id: \.element.id) { index, candidate in
                    Button {
                        if candidate.image != nil { studio.selected = index }
                    } label: {
                        ZStack {
                            RoundedRectangle(cornerRadius: 16, style: .continuous)
                                .fill(NanoMuseTones.fill)
                            if let image = candidate.image {
                                Image(uiImage: image)
                                    .resizable()
                                    .scaledToFill()
                                    .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                            } else if candidate.drawing {
                                ProgressView()
                            } else {
                                VStack(spacing: 6) {
                                    Image(systemName: "exclamationmark.triangle").foregroundStyle(.secondary)
                                    Text(AppLocalized("Did not come through")).font(.footnote).foregroundStyle(.secondary)
                                }
                            }
                        }
                        .aspectRatio(1, contentMode: .fit)
                        .overlay {
                            RoundedRectangle(cornerRadius: 16, style: .continuous)
                                .strokeBorder(studio.selected == index ? NanoMuseTones.action : Color.clear, lineWidth: 3)
                        }
                    }
                    .buttonStyle(.plain)
                    .disabled(candidate.image == nil)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(Text(String(format: AppLocalized("Option %d"), index + 1)))
                    .accessibilityValue(Text(candidate.words))
                    .accessibilityAddTraits(studio.selected == index ? [.isButton, .isSelected] : .isButton)
                }
            }
            .padding(.vertical, 4)
            if studio.phase == .pick {
                Button {
                    studio.adopt()
                } label: {
                    Label(AppLocalized("Use this one"), systemImage: "checkmark")
                }
                .disabled(studio.selected == nil)
                if studio.candidates.contains(where: { $0.image == nil }) {
                    Button(AppLocalized("Draw the missing ones again")) { studio.fill() }
                }
                Button(AppLocalized("Draw four more")) { askCost = true }
                Button(AppLocalized("Keep current"), role: .cancel) { studio.backToDescribe() }
            }
        } header: {
            Text(AppLocalized("Pick one"))
        } footer: {
            Text(AppLocalized("The moods are drawn from the one you pick, in the background: working, waiting, done, oops."))
        }
    }
}

// MARK: - Cost sheet

struct NanoMuseFaceCostSheet: View {
    @ObservedObject var studio: NanoMuseAvatarStudioModel
    var onDraw: () -> Void
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(AppLocalized("Before drawing")).font(.title3.weight(.semibold))
            if studio.estimating {
                HStack(spacing: 10) {
                    ProgressView()
                    Text(AppLocalized("Asking your server…")).foregroundStyle(.secondary)
                }
                .accessibilityElement(children: .combine)
            } else {
                Text(studio.costLine).foregroundStyle(studio.cost?.affordable == false ? Color.red : Color.primary)
            }
            Spacer(minLength: 0)
            Button {
                onDraw()
            } label: {
                Text(studio.cost?.affordable == false ? AppLocalized("Try anyway") : AppLocalized("Draw it"))
                    .font(.body.weight(.semibold))
                    .frame(maxWidth: .infinity)
                    .padding(.vertical, 12)
            }
            .buttonStyle(.borderedProminent)
            .tint(NanoMuseTones.button)
            .disabled(studio.estimating || studio.cost == nil)
            Button(AppLocalized("Not now")) { dismiss() }
                .frame(maxWidth: .infinity)
        }
        .padding(22)
    }
}
