//
//  NanoMuseDeviceTools.swift
//  nanoMuse
//
//  What only the phone has, for the account's server (`phone.tool`, docs/hub.md): its photo
//  library, location, Health, HomeKit, calendar and so on, one command at a time. The command
//  runs in the app, without the built-in Linux, behind the same permissions as ever: the ones
//  iOS asks for, and the ones under Settings, Permissions. The server has judged the risk and
//  asked before the call comes; what the phone was told never to share stays here all the same.
//

import Foundation
import UIKit

enum NanoMuseDeviceTools {
    /// The hub action.
    static let action = "phone.tool"

    /// The parts of the phone the server may name, and the command each one is.
    static let areas: [String: String] = [
        "photos": "apple-photos", "location": "apple-location", "health": "apple-healthkit",
        "homekit": "apple-homekit", "calendar": "apple-calendar", "reminders": "apple-reminders",
        "weather": "apple-weather", "maps": "apple-maps", "clipboard": "apple-clipboard",
        "alarm": "apple-alarm", "notification": "apple-notification", "device": "apple-device",
        "movement": "apple-location",
    ]

    /// A hub frame holds this much of files, before base64.
    static let maxFiles = 8 * 1024 * 1024
    private static let maxWords = 60
    private static let maxWord = 4000

    struct Call: Equatable {
        let area: String
        let command: String
        var words: [String]
        var file: (name: String, data: Data)?

        static func == (a: Call, b: Call) -> Bool {
            a.area == b.area && a.words == b.words && a.file?.name == b.file?.name && a.file?.data == b.file?.data
        }
    }

    /// The call as the server wrote it, or what is wrong with it.
    static func parse(_ args: [String: Any]) throws -> Call {
        guard let area = args["area"] as? String, let command = areas[area] else {
            throw HubError(code: "usage", message: "area is one of: \(areas.keys.sorted().joined(separator: ", "))")
        }
        let words = args["args"] as? [String] ?? []
        guard words.count <= maxWords, words.allSatisfy({ $0.count <= maxWord && !$0.contains("\0") }) else {
            throw HubError(code: "usage", message: "too many or too long arguments")
        }
        var call = Call(area: area, command: command, words: words, file: nil)
        if let file = args["file"] as? [String: Any] {
            guard area == "photos", let verb = words.first, verb == "import" || verb == "save" else {
                throw HubError(code: "usage", message: "a file goes with photos import only")
            }
            guard let encoded = file["data"] as? String, let data = Data(base64Encoded: encoded), !data.isEmpty, data.count <= maxFiles else {
                throw HubError(code: "usage", message: "the file did not arrive whole")
            }
            let name = ((file["name"] as? String ?? "") as NSString).lastPathComponent
            call.file = (name.isEmpty || name.hasPrefix(".") ? "file" : name, data)
        } else if area == "photos", let verb = words.first, verb == "import" || verb == "save" {
            // A path would be one on this phone, which the server has no business naming.
            throw HubError(code: "usage", message: "photos import needs the file itself")
        }
        return call
    }

    @MainActor
    static func run(_ args: [String: Any]) async throws -> [String: Any] {
        var call = try parse(args)
        let help = call.words.contains("--help") || call.words.contains("-h")
        if !help {
            let line = ([call.command] + call.words).joined(separator: " ")
            switch await OffloadPermissionManager.shared.checkPermission(for: call.command, sessionId: nil, fullCommand: line) {
            case .allowed: break
            case .denied(let why): return ["ok": false, "output": "", "error": why]
            }
        }
        if !help, let own = await PuckPlaces.shared.answer(area: call.area, words: call.words) { return own }
        var imported: URL?
        if let file = call.file {
            let folder = FileManager.default.temporaryDirectory.appendingPathComponent("phone-tool-\(UUID().uuidString)", isDirectory: true)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let place = folder.appendingPathComponent(file.name)
            try file.data.write(to: place)
            imported = folder
            call.words += ["--path", place.path]
        }
        defer { if let imported { try? FileManager.default.removeItem(at: imported) } }
        // The app may have been left a moment ago; the command still gets to its end.
        let time = UIApplication.shared.beginBackgroundTask(withName: "puck-phone-tool")
        defer { UIApplication.shared.endBackgroundTask(time) }
        let (command, words, exports) = (call.command, call.words, call.area == "photos" && call.words.first == "export")
        return await withCheckedContinuation { done in
            // A thread of its own: a command waits for iOS, and may wait for the person.
            let work = Thread {
                done.resume(returning: answer(nanomuse_device_tool_run(command, words) as [String: Any]?, exports: exports))
            }
            work.stackSize = 2 * 1024 * 1024
            work.name = "puck.phone-tool"
            work.start()
        }
    }

    /// The command's own answer for the server: what it printed, whether it worked, the files it left.
    nonisolated static func answer(_ result: [String: Any]?, exports: Bool) -> [String: Any] {
        guard let result else { return ["ok": false, "output": "", "error": "this iPhone does not have that command"] }
        let output = (result["output"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let errors = (result["errors"] as? String ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        let object = (try? JSONSerialization.jsonObject(with: Data(output.utf8))) as? [String: Any]
        let worked = (result["code"] as? Int ?? 1) == 0 && (object?["ok"] as? Bool ?? true)
        // Help and usage come on the error stream.
        var body: [String: Any] = ["ok": worked, "output": output.isEmpty ? errors : output]
        if !worked {
            let said = (object?["error"] as? [String: Any])?["message"] as? String
            body["error"] = said ?? (errors.isEmpty ? "the command failed" : String(errors.prefix(600)))
        }
        guard worked, exports, let object else { return body }
        var files: [[String: Any]] = []
        var room = maxFiles
        for path in paths(in: object) {
            guard let host = noff_resolve_host_path(path) else { continue }
            defer { try? FileManager.default.removeItem(atPath: host) }
            guard let file = readable(host), file.data.count <= room else {
                body["ok"] = false
                body["error"] = "the file is larger than \(maxFiles / 1024 / 1024) MB; export it with --size medium"
                continue
            }
            room -= file.data.count
            files.append(["name": file.name, "mime": file.mime, "data": file.data.base64EncodedString()])
        }
        if !files.isEmpty { body["files"] = files }
        return body
    }

    /// The exported files an answer names.
    nonisolated static func paths(in value: Any) -> [String] {
        if let text = value as? String { return text.hasPrefix("/var/minis/offloads/") && !text.contains("..") ? [text] : [] }
        if let list = value as? [Any] { return list.flatMap(paths) }
        if let object = value as? [String: Any] { return object.values.flatMap(paths) }
        return []
    }

    /// An iPhone photo is HEIC, which few models and browsers read; it travels as JPEG.
    private nonisolated static func readable(_ path: String) -> (name: String, mime: String, data: Data)? {
        guard let data = FileManager.default.contents(atPath: path) else { return nil }
        let name = (path as NSString).lastPathComponent
        let ext = (name as NSString).pathExtension.lowercased()
        if ext == "heic" || ext == "heif", let jpeg = UIImage(data: data)?.jpegData(compressionQuality: 0.9) {
            return ((name as NSString).deletingPathExtension + ".jpg", "image/jpeg", jpeg)
        }
        return (name, NanoMuseSync.inferMime(name), data)
    }
}
