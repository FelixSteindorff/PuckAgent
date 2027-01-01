import Foundation

// MARK: - Slash Commands

extension AIChatViewModel {

    struct SlashCommand: Identifiable {
        let id: String
        let icon: String
        let title: String
        let subtitle: String
    }

    static let availableSlashCommands: [SlashCommand] = [
        SlashCommand(id: "clear", icon: "trash", title: "Clear", subtitle: "Clear all messages in this session"),
        SlashCommand(id: "memory", icon: "brain.head.profile", title: "Memory", subtitle: "Toggle memory writes on/off (reads unaffected)"),
        // nanoMuse: no "thinking": how much a model thinks is set on the server, under Models
    ]

    /// Show slash menu without replacing existing input text.
    ///
    /// Two modes:
    /// 1. Input is empty → set text to "/" so the existing
    ///    `updateSlashMenuState()` text-driven path opens the menu naturally.
    /// 2. Input already has text → save text + caret, then PREPEND "/ "
    ///    (slash + space) to the front so the visible composer looks like
    ///    the user just typed `/` at the start, then place the caret right
    ///    after the slash so the slash menu's text-driven filter sees an
    ///    empty filter. On dismiss / execute we strip the "/ " back off
    ///    and restore the saved caret (see dismissSlashMenu /
    ///    executeSlashCommand).
    func showSlashMenuOverInput() {
        let trimmed = inputText.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty {
            inputText = "/"
            // updateSlashMenuState() in inputText didSet flips showSlashMenu
        } else {
            // Save original state.
            savedInputBeforeSlash = inputText
            savedCaretBeforeSlash = inputCaret
            // Prepend "/ " so the cursor visually anchors at start and the
            // composer reads "/<user’s text>" with a single space separator.
            inputText = "/ " + inputText
            // Caret right after the slash so the user types in the menu's
            // filter slot (and the standard text-driven menu logic kicks in
            // — same as if they had typed `/` at the start themselves).
            pendingCaret = 1
            showSlashMenu = true
            slashFilter = ""
            slashMenuSelectedIndex = -1
        }
    }

    /// Dismiss slash menu, restoring saved input + caret if any. Strips the
    /// "/ " prefix that `showSlashMenuOverInput` injected.
    func dismissSlashMenu() {
        if let saved = savedInputBeforeSlash {
            inputText = saved
            if let caret = savedCaretBeforeSlash {
                pendingCaret = caret
            }
            savedInputBeforeSlash = nil
            savedCaretBeforeSlash = nil
        } else {
            inputText = ""
        }
        showSlashMenu = false
        slashMenuSelectedIndex = -1
    }

    /// Update slash menu state based on current input text.
    func updateSlashMenuState() {
        let text = inputText
        // Over-input mode: composer reads `/<typed-filter> <saved-text>`
        // (see showSlashMenuOverInput). Filter is the token between the
        // leading "/" and the first whitespace — anything after that
        // belongs to the user's saved prompt and must NOT participate in
        // the filter or the menu would search "/<filter> <saved-text>"
        // verbatim and never match.
        if savedInputBeforeSlash != nil {
            guard text.hasPrefix("/") else {
                // The "/" got deleted — close the menu without restoring.
                showSlashMenu = false
                slashMenuSelectedIndex = -1
                return
            }
            let afterSlash = text.dropFirst()
            // First whitespace marks the end of the filter token. If the
            // user typed nothing yet the composer is exactly "/ <saved>",
            // so afterSlash starts with a space → filter is "".
            let filterEnd = afterSlash.firstIndex(where: { $0.isWhitespace }) ?? afterSlash.endIndex
            slashFilter = String(afterSlash[..<filterEnd])
            showSlashMenu = true
            return
        }
        if text.hasPrefix("/") && !text.contains("\n") && text.count < 30 {
            showSlashMenu = true
            slashFilter = String(text.dropFirst())
            slashMenuSelectedIndex = -1
        } else {
            showSlashMenu = false
            slashMenuSelectedIndex = -1
        }
    }

    /// Move slash menu selection up.
    func slashMenuUp() {
        let count = filteredSlashCommands.count
        guard count > 0 else { return }
        if slashMenuSelectedIndex <= 0 {
            slashMenuSelectedIndex = count - 1
        } else {
            slashMenuSelectedIndex -= 1
        }
    }

    /// Move slash menu selection down.
    func slashMenuDown() {
        let count = filteredSlashCommands.count
        guard count > 0 else { return }
        if slashMenuSelectedIndex >= count - 1 {
            slashMenuSelectedIndex = 0
        } else {
            slashMenuSelectedIndex += 1
        }
    }

    /// Execute the currently selected slash command, if any.
    /// Returns true if a command was executed.
    func executeSelectedSlashCommand() -> Bool {
        let commands = filteredSlashCommands
        guard slashMenuSelectedIndex >= 0, slashMenuSelectedIndex < commands.count else { return false }
        executeSlashCommand(commands[slashMenuSelectedIndex])
        return true
    }

    /// Filter available slash commands by current filter text, with dynamic subtitles.
    var filteredSlashCommands: [SlashCommand] {
        let filter = slashFilter.lowercased()
        let commands = Self.availableSlashCommands.map { cmd -> SlashCommand in
            if cmd.id == "memory" {
                let status = memoryEnabled ? "on" : "off"
                return SlashCommand(id: cmd.id, icon: cmd.icon, title: cmd.title, subtitle: "Writes \(status) — tap to toggle")
            }
            return cmd
        }
        guard !filter.isEmpty else { return commands }
        return commands.filter { $0.title.lowercased().contains(filter) }
    }

    /// Tab autocomplete: fill the selected (or only) command into the input
    /// field. Tab = FILL, never execute — but the insertion semantics mirror
    /// the tap path (executeSlashCommand's skill/MCP branch) exactly:
    /// trailing space so the user can type immediately, verbatim title (the
    /// send path lowercases+trims when matching built-ins), the
    /// savedInputBeforeSlash flavor preserved, and the picker dismissed.
    /// [T-ios-slash-tab-autocomplete-dismiss-space] Previously this assigned
    /// "/<title>" with no space and left showSlashMenu untouched — the new
    /// inputText still matched the filter, so updateSlashMenuState (inputText
    /// didSet) kept the panel open over the filled composer.
    func slashMenuAutocomplete() {
        let commands = filteredSlashCommands
        guard !commands.isEmpty else { return }
        // If a specific item is selected, use it; otherwise use the first match
        let idx = (slashMenuSelectedIndex >= 0 && slashMenuSelectedIndex < commands.count)
            ? slashMenuSelectedIndex : 0
        let cmd = commands[idx]
        if let saved = savedInputBeforeSlash {
            // Menu was opened over existing text: replace the injected "/ "
            // prefix with "/<name> " and land the caret right after it,
            // keeping the user's original prompt behind the caret.
            let prefix = "/\(cmd.title) "
            inputText = prefix + saved
            pendingCaret = prefix.count
            savedInputBeforeSlash = nil
            savedCaretBeforeSlash = nil
        } else {
            inputText = "/\(cmd.title) "
        }
        // AFTER the inputText assignment — its didSet re-evaluates the menu
        // state and would re-show the panel otherwise.
        showSlashMenu = false
        slashMenuSelectedIndex = -1
        requestComposerFocusSignal.send()
    }

    /// Check if the input text is a slash command and execute it instead of sending.
    /// Returns true if a command was matched and executed.
    func tryExecuteInputAsSlashCommand() -> Bool {
        let text = inputText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard text.hasPrefix("/") else { return false }
        let name = String(text.dropFirst()).lowercased()
        guard let cmd = Self.availableSlashCommands.first(where: { $0.title.lowercased() == name }) else {
            return false
        }
        executeSlashCommand(cmd)
        return true
    }

    func executeSlashCommand(_ cmd: SlashCommand) {
        // Restore saved input + caret if slash menu was opened over
        // existing text (drops the "/ " prefix injected by
        // showSlashMenuOverInput). For built-in executable commands —
        // /compact, /memory, /clear — the original text is preserved
        // exactly so the user doesn't lose their in-progress prompt.
        if let saved = savedInputBeforeSlash {
            inputText = saved
            if let caret = savedCaretBeforeSlash {
                pendingCaret = caret
            }
            savedInputBeforeSlash = nil
            savedCaretBeforeSlash = nil
        } else {
            inputText = ""
        }
        showSlashMenu = false
        slashMenuSelectedIndex = -1
        switch cmd.id {
        case "memory":
            memoryEnabled.toggle()
            if let sid = sessionId {
                Task { await ChatStore.shared.setMemoryEnabled(sessionId: sid, enabled: memoryEnabled) }
            }
            let status = memoryEnabled ? "enabled" : "disabled"
            appendSystemInfo("Memory writes \(status). Reads are unaffected.", icon: "brain.head.profile")
        case "clear":
            clearChatConfirmRequested = true
        default:
            break
        }
    }
}
