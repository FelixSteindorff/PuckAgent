// @vitest-environment jsdom
import { act, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ConnectorsCard } from "./components/ConnectorsCard";
import { setLocaleSetting } from "./i18n";
import { SignInReturn } from "./screens/SignInReturn";
import { signInReturn } from "./sign-in-return";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const store = vi.hoisted(() => ({ state: {} as Record<string, unknown>, toast: vi.fn(), setTab: vi.fn() }));
vi.mock("./store", () => ({ useStore: () => store, waitingCount: () => 0 }));
const calls = vi.hoisted(() => ({ connectors: vi.fn(), connect: vi.fn(), connectorCode: vi.fn() }));
vi.mock("./api", async (original) => {
  const real = await original<typeof import("./api")>();
  return { ...real, api: { ...real.api, ...calls } };
});

let host: HTMLDivElement;
let root: Root;
const show = (node: ReactNode) => act(async () => root.render(node));
const button = (name: string) => Array.from(host.querySelectorAll("button")).find((b) => (b.getAttribute("aria-label") ?? b.textContent)!.trim() === name)!;
const click = (name: string) => act(async () => button(name).click());

beforeEach(() => {
  setLocaleSetting("en");
  localStorage.clear();
  Object.values(calls).forEach((f) => f.mockReset());
  store.toast.mockReset();
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  delete window.nanomuseDesktop;
});

describe("signing in to a service from the window", () => {
  const vendor = { id: "v", name: "Vendor", category: "work", about: { en: "Notes", zh: "" }, auth: { kind: "oauth" }, docs: "https://v.example" };
  const list = { categories: ["work"], connectors: [vendor], builtIn: [], selfHosted: [], added: [], sign_in: true };
  const begin = async () => {
    calls.connectors.mockResolvedValue(list);
    calls.connect.mockResolvedValue({ sign_in: "https://v.example/authorize" });
    await show(<ConnectorsCard added={[]} onChange={() => undefined} />);
    await act(async () => host.querySelector<HTMLElement>("[aria-expanded]")!.click());
    await click("Connect Vendor");
    await act(async () => host.querySelector("form")!.requestSubmit());
  };

  it("opens the browser, takes the code and says how it went", async () => {
    window.nanomuseDesktop = { platform: "linux", version: "1.1.0" };
    await begin();
    expect(calls.connect.mock.lastCall![1]).toMatchObject({ window: true });
    const link = document.activeElement as HTMLAnchorElement;
    expect([link.textContent, link.target]).toEqual(["Continue at Vendor (opens the browser)", "_blank"]);
    const field = host.querySelector<HTMLInputElement>('input[autocomplete="one-time-code"]')!;
    expect(field.closest("label")!.textContent).toBe("Code from the browser");
    calls.connectorCode.mockRejectedValueOnce(new Error("Too many wrong codes. Please start the sign-in again.")).mockResolvedValue({ connected: "v" });
    const enter = async (code: string) => {
      await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(field, code);
        field.dispatchEvent(new Event("input", { bubbles: true }));
      });
      await act(async () => host.querySelector("form")!.requestSubmit());
    };
    await enter("1111 1111");
    expect(host.querySelector('[role="alert"]')!.textContent).toContain("Too many wrong codes");
    expect(document.activeElement).toBe(field);
    await enter("1234 5678");
    expect(calls.connectorCode).toHaveBeenLastCalledWith("1234 5678");
    expect(calls.connect).toHaveBeenCalledTimes(1);
    expect(store.toast).toHaveBeenCalledWith("Connected: Vendor");
    expect(document.activeElement).toBe(button("Connect Vendor"));
  });

  it("stays as it was in a browser", async () => {
    await begin();
    expect(calls.connect.mock.lastCall![1]).toMatchObject({ window: false });
    expect((document.activeElement as HTMLAnchorElement).target).toBe("");
    expect(host.querySelector('input[autocomplete="one-time-code"]')).toBeNull();
  });

  it("takes from the address eight digits and known words, nothing else", () => {
    expect(signInReturn("#sign-in-code=12345678")).toEqual({ code: "12345678" });
    expect(signInReturn("#sign-in-failed=cancelled")).toEqual({ failed: "The sign-in was cancelled at the service. Nothing was connected." });
    for (const odd of ["#sign-in-code=call-me", "#sign-in-code=123456789", "#sign-in-failed=constructor", "#sign-in-failed=<b>"]) {
      expect(signInReturn(odd)).toEqual({ failed: "The sign-in did not work. Please try again." });
    }
    for (const other of ["", "#connections", "#token=abc"]) expect(signInReturn(other)).toBeNull();
  });

  it("shows the browser a page with a heading, the code digit by digit, and a warning", async () => {
    await show(<SignInReturn back={{ code: "12345678" }} />);
    expect(document.activeElement).toBe(host.querySelector("h1"));
    expect(document.title).toBe("Almost done · Puck");
    expect(host.querySelector(".sr-only")!.textContent).toBe("1 2 3 4 5 6 7 8");
    expect(host.textContent).toContain("Give it to nobody");
    await click("Copy the code");
    expect(host.querySelector('[role="status"]')!.textContent).toContain("Type the code");
  });
});
