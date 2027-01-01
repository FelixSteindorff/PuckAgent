// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HowToUpdate } from "./components/PuckVersion";
import { LOCALES, setLocaleSetting, t } from "./i18n";
import { EmailCard } from "./screens/ConnectionsScreen";
import type { ConnectionsData } from "./types";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

vi.mock("./store", () => ({ useStore: () => ({ toast: vi.fn(), state: {} }) }));
const tested = vi.hoisted(() => ({ ok: false }));
vi.mock("./api", async (real) => {
  const { api, ...rest } = await real<typeof import("./api")>();
  return { ...rest, api: { ...api, contextWatch: async () => ({ revision: "", on_connect: null }), setEmail: async () => ({}), testEmail: async () => ({ ok: tested.ok, error: "refused" }) } };
});

let host: HTMLDivElement;
let root: Root;
const email = { enabled: false, configured: false, address: "", imap_host: "", imap_port: 993, smtp_host: "", smtp_port: 587, smtp_starttls: true, password_set: false, more: [] };
const card = (over = {}, compact = true) => act(async () => root.render(<EmailCard data={{ email: { ...email, ...over } } as unknown as ConnectionsData} onChange={() => {}} compact={compact} />));
const buttons = (name: string) => [...host.querySelectorAll("button")].filter((b) => b.textContent?.trim() === name);
const press = (name: string, nth = 0) => act(async () => buttons(name)[nth].click());
const notes = () => [...host.querySelectorAll("[role=status]")].map((n) => n.textContent).filter((x) => x?.includes("Microsoft"));

beforeEach(() => {
  setLocaleSetting("en");
  tested.ok = false;
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  setLocaleSetting("en");
});

describe("how to update the server", () => {
  const show = (container?: boolean) => act(async () => root.render(<HowToUpdate container={container} />));

  it("names the backup, git pull and install.sh in a container", async () => {
    await show(true);
    expect(host.textContent).toMatch(/backup.*git pull.*sudo bash server\/install\.sh.*Compose file/);
    expect(host.querySelector("a")!.href).toContain("server/README.md#install-and-update");
  });

  it("does not send a server without a container to install.sh", async () => {
    await show(false);
    expect(host.textContent).toMatch(/backup.*git pull.*install it again/);
    expect(host.textContent).not.toContain("sudo bash");
    expect(host.querySelector("a")!.href).toContain("docs/deployment.md#updating");
  });

  it("no longer names pip or the former desktop app, in any language", async () => {
    for (const l of LOCALES) {
      setLocaleSetting(l.value);
      for (const container of [true, false]) {
        await show(container);
        expect(host.textContent).toContain("git pull");
        expect(host.textContent).not.toMatch(/pip|Desktop|桌面|デスクトップ/);
      }
    }
  });
});

describe("Outlook as the provider of a mailbox", () => {
  it("says at once that the password is refused, and only there", async () => {
    await card();
    expect(notes()).toEqual([]);
    await press("Outlook");
    expect(notes()).toHaveLength(1);
    expect(buttons("Outlook")[0].getAttribute("aria-pressed")).toBe("true");
    // before the first field, and the preset still fills the servers in
    const note = [...host.querySelectorAll("[role=status]")].find((n) => n.textContent)!;
    const address = host.querySelector("input")!;
    expect(note.compareDocumentPosition(address) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect([...host.querySelectorAll("input")].map((i) => i.value)).toContain("smtp.office365.com");
    await press("GMX");
    expect(notes()).toEqual([]);
  });

  it("says it for a further mailbox too", async () => {
    await card({ enabled: true, configured: true, address: "me@example.org", imap_host: "imap.gmx.net", password_set: true }, false);
    await act(async () => host.querySelector("button")!.click());
    await press("Add a mailbox");
    await press("Outlook", 1);
    expect(notes()).toHaveLength(1);
  });

  it("is not said for a mailbox that works, but again when its test fails", async () => {
    await card({ enabled: true, configured: true, address: "me@example.org", imap_host: "outlook.office365.com", smtp_host: "smtp.office365.com", password_set: true });
    expect(notes()).toEqual([]);
    await press("Save & test");
    expect(notes()).toHaveLength(1);
    tested.ok = true;
    await press("Save & test");
    expect(notes()).toEqual([]);
  });

  it("is translated", async () => {
    const key = "Microsoft refuses the password, for Outlook.com, Hotmail and Live as well as for company and school accounts with Microsoft 365: it wants a sign-in on its own page, which Puck cannot do yet. A company's own Exchange server may work: enter its servers by hand.";
    for (const l of LOCALES.filter((x) => x.value !== "en" && x.value !== "auto")) {
      setLocaleSetting(l.value);
      expect(t(key)).not.toBe(key);
    }
  });
});
