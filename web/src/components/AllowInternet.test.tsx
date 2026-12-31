// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { expect, it, vi } from "vitest";
import { Notice } from "./Cards";
import type { NoticeEvent } from "../types";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

it("is text with two buttons, and the focus stays on the one pressed", async () => {
  const host = document.body.appendChild(document.createElement("div"));
  const root = createRoot(host);
  const once = vi.fn(async () => {});
  const always = vi.fn(async () => {
    throw new Error("offline");
  });
  const event = {
    id: "n", ts: "", thread: "main", type: "notice", level: "error", code: "home_only", vars: { model: "box", other: "far" },
    text: "{model} at home does not answer right now. {other} on the internet could answer, but was not asked: you have not allowed that.",
  } as NoticeEvent;
  await act(async () => root.render(<Notice event={event} allow={{ once, always }} />));
  expect(host.textContent).toContain("box at home does not answer right now. far on the internet");
  expect(host.querySelector("[role=alert],[autofocus]")).toBeNull();
  expect(document.activeElement).toBe(document.body);
  const [first, second] = Array.from(host.querySelectorAll("button"));
  expect([first?.textContent, second?.textContent]).toEqual(["Allow this time", "Always allow"]);
  second!.focus();
  await act(async () => second!.click());
  expect(host.querySelector("[role=status]")?.textContent).toBe("That did not work: offline");
  first!.focus();
  await act(async () => first!.click());
  await act(async () => first!.click());
  expect(once).toHaveBeenCalledTimes(1);
  expect(document.activeElement).toBe(first);
  expect(host.querySelector("[role=status]")?.textContent).toBe("Sent again.");
  await act(async () => root.unmount());
  host.remove();
});
