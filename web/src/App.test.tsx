// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { setLocaleSetting } from "./i18n";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const store = vi.hoisted(() => ({ state: {} as Record<string, unknown>, setTab: () => undefined, openFile: () => undefined, toast: () => undefined }));
vi.mock("./store", () => ({ useStore: () => store, waitingCount: () => 0, namedTab: () => null }));
vi.mock("./screens/ChatScreen", () => ({ ChatScreen: () => <h1>Chat with Puck</h1>, ThreadList: () => null }));
vi.mock("./screens/FeedScreen", () => ({ FeedScreen: () => <h1>Feed</h1> }));
vi.mock("./components/TresorApproval", () => ({ TresorApproval: () => null }));
vi.mock("./components/FirstSignInSteps", () => ({ FirstSignInSteps: () => null, useFirstSignIn: () => false }));

it("names the page in the title, takes the focus to its heading, and has one name for the navigation", async () => {
  setLocaleSetting("en");
  const { default: App } = await import("./App");
  store.state = {
    loaded: true, connected: true, tab: "chat", activeThread: "main", threads: [{ id: "main", title: "Main chat" }, { id: "t1", title: "Trip to Kyoto" }],
    profile: { name: "Robin" }, status: { state: "idle", detail: "", thread: "main" }, settings: { onboarded: true, sentinel: { mode: "ask" } }, hub: null,
    events: {}, holds: [], pendingApprovals: [], unsent: [], tresor: { stamp: 0 }, confirm: { stamp: 0 }, viewer: null, toast: null,
  };
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  const go = async (more: object) => {
    store.state = { ...store.state, ...more };
    await act(async () => root.render(<App />));
  };
  await go({});
  expect(document.title).toBe("Chat · Robin · Puck");
  await go({ tab: "feed" });
  expect(document.title).toBe("Feed · Robin · Puck");
  expect(document.activeElement?.textContent).toBe("Feed");
  await go({ tab: "chat", activeThread: "t1" });
  expect(document.title).toBe("Trip to Kyoto · Robin · Puck");
  expect(document.activeElement?.textContent).toBe("Chat with Puck");
  const names = Array.from(host.querySelectorAll("nav")).map((n) => n.getAttribute("aria-label"));
  expect(names.length).toBeGreaterThan(0);
  expect(new Set(names)).toEqual(new Set(["Main navigation"]));
  act(() => root.unmount());
}, 30_000);
