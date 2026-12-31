// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import page from "../index.html?raw";
import { DesktopRemoteHint } from "./components/DesktopRemoteHint";
import type { DesktopBridge } from "./desktop";
import { setLocaleSetting } from "./i18n";
import { DesktopAppSettings, DesktopNotifications } from "./screens/SettingsScreen";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const store = vi.hoisted(() => ({ state: {} as Record<string, unknown>, toast: vi.fn(), setTab: vi.fn() }));
vi.mock("./store", () => ({ useStore: () => store, waitingCount: () => 0 }));

let host: HTMLDivElement;
let root: Root;
const show = (node: ReactNode) => act(async () => root.render(node));
const bridge = (more: Partial<DesktopBridge> = {}) => {
  window.nanomuseDesktop = { platform: "linux", version: "1.1.0", build: 23, ...more };
};

beforeEach(() => {
  setLocaleSetting("en");
  localStorage.clear();
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  delete window.nanomuseDesktop;
});

describe("the window", () => {
  it("is told apart from the server", async () => {
    bridge();
    store.state = { hub: { state: "connected", remote_control: true, account: { signed_in: true }, device: { name: "attic" } } };
    await show(<DesktopRemoteHint />);
    expect(host.textContent).toContain("your server “attic”");
    expect(host.textContent).not.toContain("this computer");
  });

  it("lists what the bridge has and nothing more", async () => {
    bridge();
    await show(<DesktopAppSettings />);
    expect(host.textContent).toBe("This windowPuck 1.1.0, build 23SystemLinux");
    bridge({ onQuickChat: () => undefined, loginItem: async () => true, setLoginItem: vi.fn() });
    await show(<DesktopAppSettings key="2" />);
    expect(host.textContent).toContain("Ctrl+Shift+Space");
    await act(async () => host.querySelector<HTMLElement>('[role="switch"], input')!.click());
    expect(window.nanomuseDesktop!.setLoginItem).toHaveBeenCalledWith(false);
  });

  it("shows the app's own switch for notifications and follows it", async () => {
    let on = true;
    let tell: (on: boolean) => void = () => undefined;
    const notifications = vi.fn(async (next?: boolean) => (on = next ?? on));
    bridge({ notifications, onNotifications: (cb) => { tell = cb; return () => undefined; } });
    await show(<DesktopNotifications name="Puck" />);
    const at = host.querySelector<HTMLElement>('[role="switch"]')!;
    expect(at.getAttribute("aria-checked")).toBe("true");
    at.focus();
    await act(async () => at.click());
    expect(notifications).toHaveBeenLastCalledWith(false);
    expect(at.getAttribute("aria-checked")).toBe("false");
    expect(document.activeElement).toBe(at);
    await act(async () => tell(true));
    expect(at.getAttribute("aria-checked")).toBe("true");
  });

  it("says where the switch is when an older app does not hand it out", async () => {
    bridge();
    await show(<DesktopNotifications name="Puck" />);
    expect(host.querySelector('[role="switch"]')).toBeNull();
    expect(host.textContent).toContain("in the menu Puck");
  });

  it("is called Puck before anything has loaded", () => {
    expect(page).toContain("<title>Puck</title>");
  });
});
