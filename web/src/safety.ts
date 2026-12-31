/** How often Puck asks: one setting for every device, kept by the server (docs/sentinel.md). */

export type SafetyMode = "strict" | "ask" | "auto";

export const SAFETY_LEVELS: Array<{ mode: SafetyMode; title: string; text: string }> = [
  {
    mode: "strict",
    title: "Cautious",
    text: "Asks before it changes anything or gives something out. Reading and searching is free.",
  },
  {
    mode: "ask",
    title: "Balanced",
    text: "Reads and creates on its own. Asks before commands, before changing what was already there and before using a screen, at most once for each task and kind.",
  },
  {
    mode: "auto",
    title: "Independent",
    text: "Decides for itself and tells you briefly afterwards.",
  },
];

export const ALWAYS_ASKED =
  "At every level Puck asks each time before it sends or publishes something in your name, buys or books, deletes for good or uses a login from your password vault. Before it passes private data on to a place you did not choose, it asks once in a task.";
