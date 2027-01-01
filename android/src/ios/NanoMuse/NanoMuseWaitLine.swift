import Combine
import SwiftUI

/// A small line under the typing dots while a step of the turn has nothing to show yet. Nothing
/// for the first ten seconds; then "Waiting for the model, 15 s so far" with a Cancel. The clock
/// starts when the dots appear, so each step of a tool-using turn counts its own wait.
/// `onCancel` is the chat's stop.
struct NanoMuseWaitLine: View {
    let onCancel: (() -> Void)?

    /// The typing dots have bounced this long before the line under them says anything.
    private static let quietSeconds = 10

    @State private var shownAt = Date()
    @State private var now = Date()
    private let tick = Timer.publish(every: 1, on: .main, in: .common).autoconnect()

    var body: some View {
        Group {
            if let text = line {
                HStack(spacing: 10) {
                    Text(text)
                    if let onCancel {
                        Button(AppLocalized("Cancel"), action: onCancel)
                            .buttonStyle(.plain)
                            .foregroundStyle(NanoMuseTones.action)
                    }
                }
                .font(.system(size: 12))
                .foregroundStyle(ChatColors.tertiaryText)
                .padding(.bottom, 4)
            }
        }
        .onReceive(tick) { now = $0 }
    }

    private var line: String? {
        let waited = max(0, Int(now.timeIntervalSince(shownAt)))
        if waited >= Self.quietSeconds { return AppLocalized("Waiting for the model, \(waited) s so far") }
        return nil
    }
}
