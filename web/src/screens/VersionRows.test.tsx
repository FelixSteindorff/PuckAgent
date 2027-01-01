// @vitest-environment jsdom
import { act, create } from "react-test-renderer";
import { beforeEach, expect, it } from "vitest";
import { setLocaleSetting } from "../i18n";
import type { UpdateView } from "../types";
import { VersionRows } from "./SettingsScreen";

const words = (over: Partial<UpdateView>) => {
  const release: UpdateView = { current: "1.3.0", enabled: true, latest: "1.2.0", newer: false, url: "https://example.invalid/r", ...over };
  let drawn!: ReturnType<typeof create>;
  act(() => { drawn = create(<VersionRows installed="Puck 1.3.0" release={release} checking={false} onCheck={() => undefined} />); });
  return JSON.stringify(drawn.toJSON());
};

beforeEach(() => setLocaleSetting("en"));

it("says that a test version is ahead of what is published", () => {
  expect(words({ ahead: true })).toContain("You have a test version; 1.2.0 is published");
  expect(words({ ahead: true })).not.toContain("you have it");
});

it("says when the newest one is installed, and when there is a newer one", () => {
  expect(words({ latest: "1.3.0", ahead: false })).toContain("Latest 1.3.0; you have it");
  expect(words({ latest: "1.4.0", newer: true })).toContain("1.4.0 is out");
});
