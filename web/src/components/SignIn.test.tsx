// @vitest-environment jsdom
import { act } from "react";
import { createRoot, type Root } from "react-dom/client";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { setLocaleSetting } from "../i18n";
import type { CloudConfig } from "../types";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

let host: HTMLDivElement;
let root: Root;

/** The form with what a relay says about itself; the settings are read once per page load. */
async function form(config: CloudConfig) {
  vi.resetModules();
  vi.doMock("../api", () => ({ api: { cloudConfig: () => Promise.resolve(config) } }));
  const { SignIn } = await import("./SignIn");
  await act(async () => root.render(<SignIn onSignedIn={() => undefined} autoFocus={false} />));
  const field = host.querySelector<HTMLInputElement>('input[autocomplete="username"]')!;
  return { label: host.querySelector(`label[for="${field.id}"]`)!.textContent, placeholder: field.placeholder, text: host.textContent ?? "" };
}

beforeEach(() => {
  setLocaleSetting("en");
  host = document.body.appendChild(document.createElement("div"));
  root = createRoot(host);
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.doUnmock("../api");
});

it.each([[{ sign_in: ["email"] }], [{}]])("asks for an e-mail address only when no SMS goes out: %j", async (config) => {
  const { label, placeholder, text } = await form(config);
  expect([label, placeholder]).toEqual(["E-mail address", "you@example.com"]);
  expect(text.toLowerCase()).not.toMatch(/phone|text-message|china/);
});

it("offers a phone number where the relay sends SMS, and says whom it reaches", async () => {
  const { label, text } = await form({ sign_in: ["email", "phone"] });
  expect(label).toBe("E-mail (or a mainland China phone number)");
  expect(text).toContain("mainland-China numbers only");
  expect((await form({ sign_in: ["phone"] })).label).toBe("Mainland China phone number");
});
