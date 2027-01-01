import Foundation

// MARK: - Clear

extension AIChatViewModel {

    func clearChat() {
        messages.removeAll()
        agentHistory.removeAll()
        toolSnapshots.removeAll()
        errorMessage = nil
        cachedLatestMarker = nil

        if let sessionId {
            BrowserTabPool.deletePersistedData(for: sessionId)
            Task {
                await ChatStore.shared.deleteMessages(sessionId: sessionId)
                await ChatStore.shared.deleteCompactMarkers(sessionId: sessionId)
            }
        }
    }

}
