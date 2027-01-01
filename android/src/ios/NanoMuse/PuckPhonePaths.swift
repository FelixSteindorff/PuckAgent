//
//  PuckPhonePaths.swift
//  Puck
//
//  Chats name files by the paths the Linux system in earlier versions gave them: `/var/minis/workspace/…`
//  and the like. Those folders lie in the app; links to them stand together in one place, which the
//  file browser and the phone's own commands (NativeOffloadUtils.m) go through.
//

import Foundation

enum PuckPhonePaths {
    /// Library/MinisChat/root, what `/` stands for. NativeOffloadUtils.m names the same folder.
    static var root: URL {
        FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask)[0].appendingPathComponent("MinisChat/root", isDirectory: true)
    }

    /// The folder with the links to a chat's files and to the shared ones.
    static var minis: URL { root.appendingPathComponent("var/minis", isDirectory: true) }

    /// Where a file named in an old chat lies: under `/var/minis` here, everything else in the old Linux system.
    static func host(_ path: String) -> URL {
        let base = path == "/var/minis" || path.hasPrefix("/var/minis/") ? root : PuckOldLinux.system.appendingPathComponent("data", isDirectory: true)
        return base.appendingPathComponent(String(path.drop { $0 == "/" }))
    }
}
