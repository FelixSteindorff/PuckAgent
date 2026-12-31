import XCTest
@testable import Minis

/// The avatar studio on the account's server (`/v1/me/avatar`): the phone shows it and sends the choices.
@MainActor
final class NanoMuseAvatarServerTests: XCTestCase {
    typealias Studio = NanoMuseAvatarStudioModel

    /// A server that answers from a list; the last answer stays.
    @MainActor
    private final class Server {
        var answers: [[String: Any]] = []
        var steps: [[String: Any]] = []
        var fetched: [Int] = []
        var faces = 0
        var spoken: [String] = []
        var failure: Error?

        func answer(_ step: [String: Any]?) throws -> [String: Any] {
            if let step { steps.append(step) }
            if let failure { throw failure }
            return answers.count > 1 ? answers.removeFirst() : answers.first ?? ["available": true]
        }
    }

    private func studio(_ server: Server) -> Studio {
        Studio(ask: { try server.answer($0) },
               picture: { _, index in
                   server.fetched.append(index)
                   return UIGraphicsImageRenderer(size: CGSize(width: 8, height: 8)).image { UIColor.red.setFill(); $0.fill(CGRect(x: 0, y: 0, width: 8, height: 8)) }
               },
               takeFace: { server.faces += 1 },
               speak: { server.spoken.append($0) },
               pause: 2_000_000)
    }

    private func view(_ stage: String, id: String = "s1", error: String = "", _ more: [String: Any] = [:]) -> [String: Any] {
        ["available": true, "image_model": "draw-1", "video_model": "", "worn": true, "error": error,
         "current": ["session": id, "stage": stage, "description": "a robot owl", "style": "pixel",
                     "cost": ["pictures": 8, "clips": 0, "model": "draw-1", "cloud": false],
                     "candidates": [false, false, false, false]].merging(more) { $1 }]
    }

    private func wait(_ what: String, _ done: () -> Bool) async throws {
        for _ in 0..<500 where !done() { try await Task.sleep(nanoseconds: 5_000_000) }
        XCTAssertTrue(done(), what)
    }

    func testANewFaceFromTheWordsToTheLook() async throws {
        let server = Server()
        let studio = studio(server)
        studio.description = "a robot owl"
        studio.style = .pixel
        server.answers = [view("estimate")]
        let ready = await studio.prepare()
        XCTAssertTrue(ready)
        XCTAssertEqual(server.steps.last?["op"] as? String, "begin")
        XCTAssertEqual(server.steps.last?["style"] as? String, "pixel")
        XCTAssertEqual(studio.phase, .describe, "nothing is drawn before the yes")
        XCTAssertTrue(studio.costLine.contains("draw-1"), studio.costLine)

        server.answers = [view("drawing"), view("drawing", ["candidates": [true, false, false, false]]), view("choose", ["candidates": [true, true, false, true], "errors": ["busy"]])]
        studio.draw()
        XCTAssertEqual(studio.phase, .drawing)
        try await wait("the takes") { studio.phase == .pick }
        XCTAssertEqual(server.fetched.sorted(), [0, 1, 3], "each picture is fetched once")
        XCTAssertEqual(studio.candidates.map { $0.image != nil }, [true, true, false, true])
        XCTAssertFalse(studio.candidates[2].words.isEmpty)
        XCTAssertEqual(server.spoken, [AppLocalized("Four takes are ready. Pick one.")])
        XCTAssertFalse(studio.adopt(index: 2), "one that is not there cannot be picked")

        server.answers = [view("posing"), view("animating", ["moods": 4]), view("done", ["moods": 4, "moods_failed": 1])]
        XCTAssertTrue(studio.adopt(index: 1))
        try await wait("the look") { if case .finished = studio.phase { return true } else { return false } }
        XCTAssertEqual(server.steps.last?["index"] as? Int, 1)
        XCTAssertEqual(studio.phase, .finished(drawn: 3, total: 4))
        XCTAssertEqual(server.faces, 2, "the stills first, the clips when they are there")
        XCTAssertEqual(server.spoken.count, 2)

        // Opened again: a session that is over is neither shown nor said once more.
        let asked = server.spoken
        await studio.load()
        XCTAssertEqual(server.spoken, asked)
    }

    func testASessionUnderWayIsJoined() async throws {
        let server = Server()
        let studio = studio(server)
        server.answers = [view("choose", id: "web", ["candidates": [true, true, true, true]])]
        await studio.load()
        XCTAssertEqual(studio.phase, .pick)
        XCTAssertEqual(studio.description, "a robot owl")
        XCTAssertEqual(studio.style, .pixel)
        server.answers = [view("cancelled", id: "web")]
        studio.backToDescribe()
        try await wait("the cancel") { server.steps.last?["op"] as? String == "cancel" }
        XCTAssertEqual(server.steps.last?["session"] as? String, "web")
        XCTAssertEqual(studio.phase, .describe)

        let other = Server()
        let idle = self.studio(other)
        other.answers = [view("done")]
        await idle.load()
        XCTAssertEqual(idle.phase, .describe)
        XCTAssertEqual(other.faces, 0)
    }

    func testWhyNothingCanBeDrawn() async {
        for (status, why) in [(401, Studio.Obstacle.signedOut), (404, .tooOld), (502, .unreachable), (0, .unreachable)] {
            let server = Server()
            server.failure = NanoMuseCloudError(code: "x", message: "", status: status)
            let studio = studio(server)
            await studio.load()
            XCTAssertEqual(studio.obstacle, why, "\(status)")
            let ready = await studio.prepare()
            XCTAssertFalse(ready)
            XCTAssertEqual(studio.lastError, why.words)
        }
        let server = Server()
        server.answers = [["available": false, "error": "no_model"]]
        let studio = studio(server)
        let ready = await studio.prepare()
        XCTAssertFalse(ready)
        XCTAssertEqual(studio.obstacle, .noModel)
        XCTAssertEqual(studio.lastError, Studio.Obstacle.noModel.words)
    }

    func testAStepThatIsNotTakenGoesBack() async throws {
        let server = Server()
        let studio = studio(server)
        server.answers = [["available": true, "worn": false, "error": "no_face"]]
        studio.redrawMoods()
        XCTAssertTrue(studio.isBusy)
        try await wait("the refusal") { !studio.isBusy }
        XCTAssertEqual(studio.phase, .describe)
        XCTAssertEqual(server.spoken.count, 1)
        XCTAssertNotNil(studio.lastError)
        // While the server works, a look that is not answered is no news.
        server.answers = [view("posing")]
        studio.redrawMoods()
        try await wait("posing") { studio.worn }
        server.failure = NanoMuseCloudError(code: "x", message: "", status: 0)
        try await Task.sleep(nanoseconds: 50_000_000)
        XCTAssertTrue(studio.isBusy)
        server.failure = nil
        server.answers = [view("done")]
        try await wait("the end") { !studio.isBusy }
        XCTAssertNil(studio.obstacle)
    }
}
