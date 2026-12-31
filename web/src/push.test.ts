import { expect, test, vi } from "vitest";
import { closeAnswered, isPhone } from "./push";

test("the notification of a question goes when the question waits no longer", () => {
  const note = (tag: string) => ({ tag, close: vi.fn() }) as unknown as Notification;
  const [waits, answered] = [note("approval-ap1"), note("approval-ap2")];
  closeAnswered([waits, answered], ["ap1", "run:main"]);
  expect(waits.close).not.toHaveBeenCalled();
  expect(answered.close).toHaveBeenCalledOnce();
});

test("a phone or tablet is told apart from a computer", () => {
  const is = (userAgent: string, maxTouchPoints = 0) => isPhone({ userAgent, maxTouchPoints });
  expect(is("Mozilla/5.0 (Linux; Android 15) Chrome/140 Mobile Safari/537.36", 5)).toBe(true);
  expect(is("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605", 5)).toBe(true);
  expect(is("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605")).toBe(false);
  expect(is("Mozilla/5.0 (X11; Linux x86_64) Chrome/140 Safari/537.36", 10)).toBe(false);
});
