import { describe, expect, it } from "vitest";
import { outdatedText } from "./components/PuckVersion";
import type { HubDevice } from "./types";
import { newerBuild, newestOf, platformOf, running } from "./versions";

const t = (s: string, vars: Record<string, string | number> = {}) => s.replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k]));
const builds = { server: 20, linux: 18, ios: 19 };
const linux = { kind: "computer", os: "Linux 7.3", version: "dsh-nanomuse 1.1.0+17" };
const iphone = { kind: "phone", os: "iOS 27.1", version: "1.1.0+19" };

describe("which Puck a device runs", () => {
  it("reads the version and the build from every form a device sends", () => {
    expect(running("1.1.0+18")).toEqual({ version: "1.1.0", build: 18 });
    expect(running("dsh-nanomuse 1.1.0+18")).toEqual({ version: "1.1.0", build: 18 });
    expect(running("1.0.12")).toEqual({ version: "1.0.12" });
    for (const none of [undefined, "", "nightly", "1.1", "1.1.0.4", "1.1.0-rc1"]) expect(running(none)).toBeUndefined();
  });

  it("knows the devices a delivery is made for, and no others", () => {
    expect(platformOf(linux)).toBe("linux");
    expect(platformOf(iphone)).toBe("ios");
    expect(platformOf({ kind: "computer", os: "Linux 6.12", version: "1.1.0+18", actions: ["info", "chat.send"] })).toBe("server");
    expect(platformOf({ kind: "computer", os: "Darwin 27", version: "dsh-nanomuse 1.1.0+1" })).toBeUndefined();
    expect(platformOf({ kind: "phone", os: "Android 16", version: "1.1.0" })).toBeUndefined();
    expect(platformOf({ kind: "web", os: "Linux", version: "1.1.0" })).toBeUndefined();
  });

  it("names a newer build only where there is one", () => {
    expect(newerBuild(linux, builds)).toBe(18);
    expect(newerBuild({ ...linux, version: "dsh-nanomuse 1.1.0+18" }, builds)).toBeUndefined(); // the server is at 20, Linux was left out
    expect(newerBuild(iphone, builds)).toBeUndefined();
    expect(newerBuild({ ...iphone, version: "1.0.12" }, builds)).toBe(19); // from before builds were counted
    expect(newerBuild({ ...iphone, version: "1.1.0" }, builds)).toBeUndefined();
    expect(newerBuild(linux, undefined)).toBeUndefined();
    expect(newestOf(builds, { ios: 21, linux: 3 })).toEqual({ server: 20, linux: 18, ios: 21 });
  });

  it("says it in one sentence and what to do", () => {
    const d = { id: "a", name: "Desk", online: true, ...linux } as HubDevice;
    expect(outdatedText(d, builds, t)).toBe("Desk is still running Puck 1.1.0, build 17. The newest is build 18. Quit Puck there and start it again. If that changes nothing, install the new build there.");
    expect(outdatedText({ ...d, online: false }, builds, t)).toMatch(/^Desk last ran /);
    expect(outdatedText({ ...d, version: "dsh-nanomuse 1.1.0+18" }, builds, t)).toBe("");
  });
});
