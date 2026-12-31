// @vitest-environment jsdom
import { act, useState, type ReactNode } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApprovalCard } from "./components/Cards";
import { ConfirmSettings } from "./components/ConfirmSettings";
import { ConfirmStep } from "./components/ConfirmStep";
import { confirmByHand, type ConfirmView } from "./confirm";
import { setLocaleSetting } from "./i18n";
import { historyText } from "./tresor";
import type { ApprovalEvent } from "./types";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const store = vi.hoisted(() => ({ state: { confirm: { stamp: 0 } as { stamp: number; over?: { id: string; state: string } } } }));
const said = vi.hoisted(() => vi.fn());
vi.mock("./announce", () => ({ announce: said }));
vi.mock("./store", () => ({ useStore: () => store }));
// the sealing has its own tests (tresor.test.ts, tests/test_confirm.py): here the server reads along
vi.mock("./sealed", async (real) => ({
  ...(await real<typeof import("./sealed")>()),
  canSeal: () => window.isSecureContext,
  canPasskey: () => passkeys,
  provePasskey: async () => null,
  seal: async (_key: unknown, body: unknown) => ({ message: { key: "", nonce: "", data: body }, open: async (answer: unknown) => answer }),
}));

const NONE: ConfirmView = { id: "s", key: "", active: false, pin: false, pin_locked: false, passkeys: [], devices: [] };
const WITH_PIN: ConfirmView = { ...NONE, active: true, pin: true };
let view: ConfirmView;
let summary: string;
let calls: Array<Record<string, unknown>>;
let answers: Record<string, (body: Record<string, unknown>) => unknown>;
let texts = 0;
let passkeys = false;
let guard: Record<string, unknown> = { available: false };
const text = () => ({ nonce: `n${++texts}`, seconds: 300, details: JSON.stringify({ nonce: `n${texts}`, until: String(texts), kind: "buy", summary, amount: "49.90 €" }) });

let host: HTMLDivElement;
let root: Root;
const show = (node: ReactNode) => act(async () => root.render(node));
const button = (name: string) => [...document.querySelectorAll("button")].find((b) => b.textContent === name || b.getAttribute("aria-label") === name)!;
const press = (name: string) => act(async () => button(name).click());
const type = (input: HTMLInputElement, value: string) =>
  act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
const field = (name = "") => document.querySelector<HTMLInputElement>(`[role=dialog] input${name}`)!;
const alert = () => document.querySelector("[role=dialog] [role=alert]")!.textContent;

beforeEach(() => {
  setLocaleSetting("en");
  [view, summary, calls] = [WITH_PIN, "press “Order” (shop.example)", []];
  passkeys = false;
  guard = { available: false };
  localStorage.clear();
  store.state.confirm = { stamp: 0 };
  said.mockClear();
  answers = { step: text, begin: text, confirm: () => ({ confirmed: true }), change: () => view };
  Object.defineProperty(window, "isSecureContext", { value: true, configurable: true });
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    if (url.includes("/api/tresor")) return Response.json(guard);
    if (init?.method !== "POST") return Response.json(view);
    const body = (JSON.parse(String(init.body)) as { data: Record<string, unknown> }).data;
    calls.push(body);
    return Response.json(answers[String(body.call)](body));
  });
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  delete window.nanomuseDesktop;
});

const CARD = { id: "c1", type: "approval", ts: "2026-10-14T08:00:00Z", tool: "browser", summary: "press “Order”", risk: "sensitive", status: "pending", args: {}, reasons: [], warnings: [], by_hand: true } as unknown as ApprovalEvent;
function Chat() {
  const [card, setCard] = useState(CARD);
  return (
    <>
      <ApprovalCard event={card} onDecide={async () => void ((await confirmByHand("c1")) === "confirmed" && setCard({ ...CARD, status: "approved", confirmed: true }))} />
      <ConfirmStep />
    </>
  );
}

describe("confirming a step", () => {
  it("asks for nothing where nothing is set up", async () => {
    view = NONE;
    await show(<ConfirmStep />);
    expect(await confirmByHand("c1")).toBe("plain");
    expect(calls).toEqual([]);
  });

  it("reads the step first, says what is wrong with the tries left, and comes back to the card", async () => {
    await show(<Chat />);
    act(() => button("Yes").focus());
    await press("Yes");
    expect(document.activeElement?.textContent).toContain("press “Order” (shop.example)Amount on the page: 49.90 €");
    answers.confirm = () => ({ error: "wrong_pin", left: 4 });
    await type(field(), "wrong-1");
    await press("Confirm with PIN");
    expect(alert()).toBe("That PIN is wrong. Tries left: 4.");
    expect(document.activeElement).toBe(field());
    expect(field().value).toBe("");
    answers.confirm = () => ({ confirmed: true });
    await type(field(), "83-tulip");
    await press("Confirm with PIN");
    expect(calls[calls.length - 1]).toMatchObject({ call: "confirm", id: "c1", nonce: "n1", proof: { kind: "pin", pin: "83-tulip" } });
    expect(document.querySelector("[role=dialog]")).toBeNull();
    expect(document.activeElement?.textContent).toContain("Approved · with a passkey, PIN or Face ID");
  });

  it("says when a command is shown only in part", async () => {
    answers.step = () => ({ ...text(), details: JSON.stringify({ kind: "destroy", summary: "rm", command: "rm -rf a…", command_cut: true }) });
    await show(<Chat />);
    await press("Yes");
    expect(document.querySelector("[role=dialog]")!.textContent).toContain("This is not the whole command");
  });

  it("answers nothing when it is closed, and gives the focus back to the button", async () => {
    await show(<Chat />);
    act(() => button("Yes").focus());
    await press("Yes");
    await press("Not now");
    expect(calls.map((c) => c.call)).toEqual(["step"]);
    expect(document.activeElement).toBe(button("Yes"));
  });

  it("fetches a new text without a word or a move, and says it when the step has changed", async () => {
    vi.useFakeTimers();
    texts = 0;
    await show(<Chat />);
    await press("Yes");
    await type(field(), "83-tul");
    act(() => field().focus());
    const before = document.body.innerHTML;
    await act(() => vi.advanceTimersByTimeAsync(290_000));
    expect(calls.map((c) => c.call)).toEqual(["step", "step"]);
    expect([document.activeElement, field().value, document.body.innerHTML]).toEqual([field(), "83-tul", before]);
    summary = "press “Order” (other.example)";
    await act(() => vi.advanceTimersByTimeAsync(290_000));
    expect(alert()).toContain("The step has changed");
    await press("Confirm with PIN");
    expect(calls.some((c) => c.call === "confirm")).toBe(false);
  });

  it("names a device that can when this page came over http", async () => {
    Object.defineProperty(window, "isSecureContext", { value: false, configurable: true });
    view = { ...WITH_PIN, devices: [{ id: "d", name: "Phone", added: 1 }] };
    await show(<Chat />);
    await press("Yes");
    const said = document.querySelector("[role=dialog]")!;
    expect(said.textContent).toContain("came over http");
    expect(said.textContent).toContain("Set up: Phone.");
    expect(said.querySelector("input")).toBeNull();
    expect(button("Confirm with PIN")).toBeUndefined();
  });

  it("says that a damaged setup needs the server", async () => {
    view = { ...NONE, active: true, damaged: true };
    await show(<Chat />);
    await press("Yes");
    expect(document.querySelector("[role=dialog]")!.textContent).toContain("nanomuse confirm reset");
  });
});

describe("what ends it", () => {
  const elsewhere = async (state: string) => {
    store.state.confirm = { stamp: 0, over: { id: "c1", state } };
    await show(<Chat key="same" />);
  };
  it.each([
    ["confirmed", "Confirmed on another device.", "Approved"],
    ["refused", "Declined on another device. Nothing was done.", ""],
    ["expired", "The time is up. Nothing was done.", ""],
  ])("closes when it was %s elsewhere, says so and goes back to the card", async (state, words, line) => {
    await show(<Chat key="same" />);
    act(() => button("Yes").focus());
    await press("Yes");
    await elsewhere(state);
    expect(document.querySelector("[role=dialog]")).toBeNull();
    expect(said).toHaveBeenCalledWith(words);
    if (line) expect(document.activeElement?.textContent).toContain(line);
    else expect(document.activeElement).toBe(button("Yes"));
  });

  it("lets the proof of this browser say how it ended", async () => {
    let go = (_: unknown) => {};
    await show(<Chat key="same" />);
    await press("Yes");
    await type(field(), "83-tulip");
    const real = fetch;
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      const answer = await real(url, init);
      await new Promise((done) => (go = done));
      return answer;
    });
    await press("Confirm with PIN");
    await elsewhere("confirmed");
    expect(document.querySelector("[role=dialog]")).not.toBeNull();
    await act(async () => go(null));
    expect(document.querySelector("[role=dialog]")).toBeNull();
    expect(said).not.toHaveBeenCalled();
  });

  it.each([true, false])("keeps the focus in the dialog when the PIN is locked (passkey: %s)", async (withPasskey) => {
    passkeys = withPasskey;
    if (withPasskey) view = { ...WITH_PIN, passkeys: [{ id: "p", name: "Laptop", added: 1, host: window.location.hostname, credential: "AA" }] };
    await show(<Chat />);
    await press("Yes");
    answers.confirm = () => ({ error: "pin_locked" });
    act(() => field().focus());
    await type(field(), "wrong-5");
    await press("Confirm with PIN");
    expect(field()).toBeNull();
    expect(document.activeElement).toBe(withPasskey ? button("Confirm with passkey") : document.querySelector("[role=dialog] [role=alert]"));
    expect(alert()).toContain("The PIN is blocked");
  });
});

describe("in the app for the desktop", () => {
  const app = (answer: unknown) => {
    const bridge = { platform: "linux", version: "1.1.0", confirmStep: vi.fn(async () => answer as { how?: string }), confirmChange: vi.fn(async () => answer as { how?: string }), confirmOver: vi.fn() };
    window.nanomuseDesktop = bridge;
    return bridge;
  };
  it("leaves the PIN to its window, also over http", async () => {
    Object.defineProperty(window, "isSecureContext", { value: false, configurable: true });
    const bridge = app({ how: "confirmed" });
    await show(<Chat />);
    await press("Yes");
    expect(bridge.confirmStep).toHaveBeenCalledWith("c1", undefined);
    expect(calls).toEqual([]);
    expect(host.textContent).toContain("Approved · with a passkey, PIN or Face ID");
  });

  it("closes that window when it was answered elsewhere", async () => {
    const bridge = app({ how: "over" });
    await show(<Chat key="same" />);
    store.state.confirm = { stamp: 0, over: { id: "c1", state: "refused" } };
    await show(<Chat key="same" />);
    expect(bridge.confirmOver).toHaveBeenCalledWith("c1");
    await press("Yes");
    expect(said).toHaveBeenCalledWith("Declined on another device. Nothing was done.");
  });

  it("names the other devices when there is no PIN", async () => {
    view = { ...NONE, active: true, devices: [{ id: "d", name: "Phone", added: 1 }] };
    const bridge = app({ how: "confirmed" });
    await show(<Chat />);
    await press("Yes");
    expect(bridge.confirmStep).not.toHaveBeenCalled();
    expect(document.querySelector("[role=dialog]")!.textContent).toContain("Use one of these: Phone.");
  });

  it("changes the setup there, with no field in the page", async () => {
    const bridge = app({ how: "changed" });
    await show(<ConfirmSettings />);
    expect(host.querySelector("input")).toBeNull();
    await press("Replace the PIN…");
    await press("Remove: PIN");
    expect(bridge.confirmChange.mock.calls).toEqual([
      [{ what: "pin" }, undefined],
      [{ what: "remove", kind: "pin", id: "" }, undefined],
    ]);
  });
});

describe("the setup", () => {
  const fill = async (one: string, two: string) => {
    await type(document.querySelector<HTMLInputElement>("[name=pin]")!, one);
    await type(document.querySelector<HTMLInputElement>("[name=pin2]")!, two);
    await press("Save PIN");
  };
  it("takes the first PIN typed twice, and nothing else", async () => {
    view = NONE;
    await show(<ConfirmSettings />);
    await fill("83-tulip", "83-tulpe");
    expect(host.querySelector("[role=alert]")!.textContent).toBe("The two PINs differ.");
    expect(calls).toEqual([]);
    answers.change = () => WITH_PIN;
    await fill("83-tulip", "83-tulip");
    expect(calls.map((c) => c.call)).toEqual(["begin", "change"]);
    expect(calls[1]).toMatchObject({ what: "pin", pin: "83-tulip" });
    expect(host.textContent).toContain("On. Set up are:");
  });

  it("wants a proof for every change after that", async () => {
    await show(<ConfirmSettings />);
    await press("Remove: PIN");
    expect(document.querySelector("[role=dialog]")!.textContent).toContain("Nothing is left then");
    expect(calls.map((c) => c.call)).toEqual(["begin"]);
    answers.change = () => NONE;
    await type(field(), "83-tulip");
    await press("Confirm with PIN");
    expect(calls[1]).toMatchObject({ call: "change", what: "remove", kind: "pin", proof: { kind: "pin", pin: "83-tulip" } });
    expect(host.textContent).toContain("Off.");
    expect(document.activeElement?.textContent).toBe("Confirm buying and deleting");
  });

  it("offers no field over http", async () => {
    Object.defineProperty(window, "isSecureContext", { value: false, configurable: true });
    view = NONE;
    await show(<ConfirmSettings />);
    expect(host.textContent).toContain("came over http");
    expect(host.querySelector("input, button")).toBeNull();
  });
});

describe("with the means of the password vault", () => {
  const MEANS = { id: "g", key: "Z3Vlc3NlZA", pin: true, pin_locked: false, passkeys: [], devices: [{ id: "d", name: "Phone", added: 1 }] };
  const WITH_VAULT: ConfirmView = { ...NONE, active: true, pin: true, devices: MEANS.devices, tresor: { id: "g", key: MEANS.key } };
  const connect = () => localStorage.setItem("puck_tresor", JSON.stringify({ guard: "g", key: "a2V5", client: "word" }));
  /** What went to the guard, which the server passes on unread. */
  const inside = (call: Record<string, unknown>) => (call.proof as { kind: string; sealed: { data: Record<string, unknown> } }).sealed.data;

  /** The text is hashed for real, which is not done when the click is. */
  const confirmed = async (count: number) => {
    await press("Confirm with PIN");
    await act(() => vi.waitFor(() => expect(calls).toHaveLength(count), 5_000));
    await act(() => vi.waitFor(() => expect(document.querySelector("[role=dialog]")).toBeNull(), 5_000));
  };

  it("seals the PIN for the guard, for this text", async () => {
    connect();
    view = WITH_VAULT;
    await show(<Chat />);
    await press("Yes");
    expect(document.querySelector("[role=dialog] form")!.textContent).toContain("PIN of the password vault");
    await type(field(), "olive-52");
    await confirmed(2);
    const sent = calls[calls.length - 1];
    expect(sent).toMatchObject({ call: "confirm", id: "c1", proof: { kind: "tresor" } });
    expect(inside(sent)).toMatchObject({ client: "word", proof: { kind: "pin", pin: "olive-52" } });
    expect(String(inside(sent).about)).toHaveLength(43);
    expect(host.textContent).toContain("Approved");
  });

  it("offers no PIN in a browser the vault does not know, and says where to connect it", async () => {
    view = WITH_VAULT;
    await show(<Chat />);
    await press("Yes");
    expect(field()).toBeNull();
    expect(document.querySelector("[role=dialog]")!.textContent).toMatch(/not connected to the password vault.*Set up: Phone\./);
  });

  it("says that the vault does not answer", async () => {
    connect();
    view = { ...WITH_VAULT, pin: false, devices: [], tresor_error: "tresor_away" };
    await show(<Chat />);
    await press("Yes");
    expect(document.querySelector("[role=dialog]")!.textContent).toContain("The password vault does not answer");
  });

  it("is used only when somebody says so, and with a proof", async () => {
    connect();
    [view, guard] = [NONE, { available: true, confirm: true, id: "g", key: MEANS.key }];
    answers.begin = () => ({ ...text(), means: MEANS });
    answers.change = () => WITH_VAULT;
    await show(<ConfirmSettings />);
    expect(host.textContent).toContain("Off.");
    await press("Use the PIN and passkeys of the password vault");
    expect(calls.map((c) => c.call)).toEqual(["begin"]);
    await type(field(), "olive-52");
    await confirmed(2);
    expect(inside(calls[1])).toMatchObject({ client: "word", proof: { pin: "olive-52" } });
    expect(host.textContent).toContain("These belong to the password vault");
    // they are changed there: no row has a button, and no PIN is asked for here
    expect(host.querySelector("input")).toBeNull();
    expect(button("Remove: PIN")).toBeUndefined();
    expect(document.activeElement?.textContent).toBe("Confirm buying and deleting");
    await press("No longer use the password vault for this");
    expect(calls[calls.length - 1]).toMatchObject({ call: "begin", what: "remove", kind: "tresor" });
  });

  it("takes what is set up here before the vault takes over", async () => {
    connect();
    guard = { available: true, confirm: true, id: "g", key: MEANS.key };
    answers.begin = () => ({ ...text(), means: MEANS });
    await show(<ConfirmSettings />);
    await press("Use the PIN and passkeys of the password vault");
    await type(field(), "83-tulip");
    await confirmed(2);
    expect(calls[1]).toMatchObject({ what: "tresor", proof: { kind: "pin", pin: "83-tulip" } });
  });

  it("is in the vault's history in words", () => {
    expect(historyText({ at: 1, what: "confirmed", by: "PIN" }, (text, vars) => text.replace("{by}", String(vars?.by)))).toContain("Buying or deleting confirmed for Puck, by PIN");
  });

  it("gives the app's window what it needs", async () => {
    connect();
    view = WITH_VAULT;
    const confirmStep = vi.fn(async () => ({ how: "confirmed" }));
    window.nanomuseDesktop = { platform: "linux", version: "1.1.0", confirmStep, confirmChange: vi.fn() } as never;
    await show(<Chat />);
    await press("Yes");
    expect(confirmStep).toHaveBeenCalledWith("c1", { id: "g", key: "a2V5", client: "word" });
  });
});
