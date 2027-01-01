import Foundation
import UIKit

// MARK: - Prompt Queue + Minis paths

extension AIChatViewModel {

    // MARK: - Prompt Queue
    /// nanoMuse: what is written while an answer runs; the server takes it into the running work.
    func enqueuePrompt() {
        let text = inputText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty || !attachments.isEmpty, isProcessing else { return }
        guard sessionId != nil else { return }
        UIImpactFeedbackGenerator(style: .light).impactOccurred()
        let files = attachments
        inputText = ""
        attachments = []
        NanoMuseServerChat.shared.interject(text, attachments: files, about: PuckReplies.shared.take(nmSessionKey), in: self)
    }

    // MARK: - /var/minis/ Shared Directory
    //
    // The files of a chat, by the names they had in the Linux system (PuckPhonePaths.swift):
    //   /var/minis/attachments/  — screenshots, images, media
    //   /var/minis/offloads/     — large tool outputs (migrated from /var/offloads/)
    //   /var/minis/workspace/    — general session working area
    //
    // Persistent storage: Library/MinisChat/minis/<sessionId>/{attachments,offloads,workspace}/
    //
    // On session load/switch the links in PuckPhonePaths.minis point to the current session's files.

    nonisolated static let minisAttachmentsLinuxDir = "/var/minis/attachments"
    nonisolated static let minisOffloadsLinuxDir = "/var/minis/offloads"
    nonisolated static let minisWorkspaceLinuxDir = "/var/minis/workspace"
    nonisolated static let minisBrowserLinuxDir = "/var/minis/browser"
    nonisolated static let minisMemoryLinuxDir = "/var/minis/memory"
    nonisolated static let minisSkillsLinuxDir = "/var/minis/skills"
    nonisolated static let minisSharedLinuxDir = "/var/minis/shared"
    nonisolated static let minisMcpServersLinuxDir = "/var/minis/mcp-servers"
    nonisolated static let minisMountsLinuxDir = "/var/minis/mounts"

    /// iOS persistent base for all minis data (Library/MinisChat/minis/).
    nonisolated static var minisPersistentBase: URL {
        let lib = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask).first!
        return lib.appendingPathComponent("MinisChat/minis", isDirectory: true)
    }

    /// Persistent storage directory for a specific session's offloads.
    nonisolated static func minisOffloadsPersistentDir(for sid: String) -> URL {
        minisPersistentBase.appendingPathComponent(sid, isDirectory: true)
            .appendingPathComponent("offloads", isDirectory: true)
    }

    /// Persistent storage directory for a specific session's attachments.
    nonisolated static func minisAttachmentsPersistentDir(for sid: String) -> URL {
        minisPersistentBase.appendingPathComponent(sid, isDirectory: true)
            .appendingPathComponent("attachments", isDirectory: true)
    }

    /// Persistent storage directory for a specific session's uploaded attachments.
    static func minisUploadsDir(for sid: String) -> URL {
        minisAttachmentsPersistentDir(for: sid)
            .appendingPathComponent("uploads", isDirectory: true)
    }

    /// Downsample a freshly-captured `UIImage` (e.g. from the built-in camera)
    /// and encode it as JPEG. Unlike `resizedImageData(_:maxLongEdge:)` this
    /// ALWAYS re-encodes — the camera hands us a full-resolution UIImage
    /// (~12MP on recent iPhones), and saving it via `pngData()` /
    /// `jpegData(compressionQuality: 1.0)` produced 15–25 MB files
    /// (GH#33 / #565). Capping the long edge and using a normal JPEG quality
    /// brings a single photo down to ~1–3 MB while keeping it legible, matching
    /// what photo-library / screenshot attachments already weigh. If the image
    /// is already at/under `maxLongEdge` we skip the resize but still JPEG-encode.
    /// Returns nil only if the image has no backing `cgImage`.
    static func downsampledCameraJPEG(_ image: UIImage,
                                      maxLongEdge: CGFloat = 2560,
                                      quality: CGFloat = 0.82) -> Data? {
        guard image.cgImage != nil else {
            // No pixel buffer to measure — fall back to a plain JPEG encode so
            // we never silently drop the capture.
            return image.jpegData(compressionQuality: quality)
        }
        let pixelW = image.size.width * image.scale
        let pixelH = image.size.height * image.scale
        let longest = max(pixelW, pixelH)
        guard longest > maxLongEdge else {
            // Already small enough — just compress, don't upscale.
            return image.jpegData(compressionQuality: quality)
        }
        let scale = maxLongEdge / longest
        let newSize = CGSize(width: (pixelW * scale).rounded(), height: (pixelH * scale).rounded())
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1.0
        let renderer = UIGraphicsImageRenderer(size: newSize, format: format)
        let resized = renderer.image { _ in image.draw(in: CGRect(origin: .zero, size: newSize)) }
        return resized.jpegData(compressionQuality: quality)
    }

    /// Resize image so its longest edge is at most `maxLongEdge` pixels.
    /// Returns nil if the image is already within bounds.
    nonisolated static func resizedImageData(_ data: Data, maxLongEdge: CGFloat = 2000) -> Data? {
        guard let image = UIImage(data: data), image.cgImage != nil else { return nil }
        let pixelW = image.size.width * image.scale
        let pixelH = image.size.height * image.scale
        let longest = max(pixelW, pixelH)
        guard longest > maxLongEdge else { return nil }
        let scale = maxLongEdge / longest
        let newSize = CGSize(width: pixelW * scale, height: pixelH * scale)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1.0
        let renderer = UIGraphicsImageRenderer(size: newSize, format: format)
        let resized = renderer.image { _ in image.draw(in: CGRect(origin: .zero, size: newSize)) }
        return resized.jpegData(compressionQuality: 0.85)
    }

    /// Encode an image into a JPEG that fits under `targetMaxBytes`, falling
    /// back through progressively smaller max-edges and lower JPEG qualities.
    nonisolated static func compressedImageDataUnderBudget(
        _ data: Data,
        targetMaxBytes: Int
    ) -> (data: Data, didCompress: Bool) {
        guard data.count > targetMaxBytes else { return (data, false) }
        let passes: [(maxEdge: CGFloat, quality: CGFloat)] = [
            (2000, 0.80),
            (1600, 0.75),
            (1280, 0.70),
            (1024, 0.65),
            (800,  0.55),
            (640,  0.45),
            (512,  0.40),
        ]
        var best: Data = data
        for (edge, q) in passes {
            guard let encoded = jpegEncode(data, maxLongEdge: edge, quality: q) else { continue }
            if encoded.count < best.count { best = encoded }
            if encoded.count <= targetMaxBytes { return (encoded, true) }
        }
        return (best, true)
    }

    /// Unified off-main-thread image upload preparation: always transcodes HEIC/HEIF and
    /// oversized lossless PNGs (>1 MB) to JPEG, resizes to 2000px max edge, and runs the
    /// progressive quality ladder until under `targetMaxBytes`.
    nonisolated static func prepareImageForUpload(
        _ data: Data,
        fileExtension: String,
        targetMaxBytes: Int
    ) -> (data: Data, mimeType: String) {
        // nanoMuse: the picker may derive a type from an incorrect extension.
        let ext = detectImageType(from: data) ?? fileExtension.lowercased()
        let isHeic = ext == "heic" || ext == "heif"
        let isOversizedPng = ext == "png" && data.count > 1024 * 1024
        let working: Data
        var reencodedToJpeg = false

        if let resized = resizedImageData(data, maxLongEdge: 2000) {
            working = resized
            reencodedToJpeg = true
        } else if isHeic || isOversizedPng,
                  let encoded = jpegEncode(data, maxLongEdge: 2000, quality: 0.82) {
            working = encoded
            reencodedToJpeg = true
        } else {
            working = data
        }

        let compressed = compressedImageDataUnderBudget(working, targetMaxBytes: targetMaxBytes)
        // nanoMuse: a compression attempt can still return the original bytes.
        if let format = NanoMuseChatImageFormat(compressed.data) {
            return (compressed.data, format.mimeType)
        }
        if reencodedToJpeg || compressed.didCompress {
            return (compressed.data, "image/jpeg")
        }
        let mime: String
        switch ext {
        case "png":  mime = "image/png"
        case "gif":  mime = "image/gif"
        case "webp": mime = "image/webp"
        default:     mime = "image/jpeg"
        }
        return (compressed.data, mime)
    }
}
