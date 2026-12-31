import { act } from "react";
import { create, type ReactTestRenderer } from "react-test-renderer";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setLocaleSetting } from "../i18n";
import type { SentinelReviewUpdate, SentinelReviewView } from "../types";
import { SentinelReviewSettings } from "./SentinelReviewSettings";

(globalThis as Record<string, unknown>).IS_REACT_ACT_ENVIRONMENT = true;

const off: SentinelReviewView = { mode: "off", provider: "", model: "", base_url: "", has_api_key: false };
const custom: SentinelReviewView = { mode: "observe", provider: "openai", model: "review-model", base_url: "https://example.org/v1", has_api_key: true };
const mounted: ReactTestRenderer[] = [];

function mount(value: SentinelReviewView, onSave: (update: SentinelReviewUpdate) => Promise<SentinelReviewView> = vi.fn(async () => value)) {
  const onModels = vi.fn();
  let r!: ReactTestRenderer;
  act(() => { r = create(<SentinelReviewSettings value={value} onSave={onSave} onModels={onModels} />); });
  mounted.push(r);
  return { r, onSave, onModels };
}

const box = (r: ReactTestRenderer) => r.root.findByProps({ type: "checkbox" });

beforeEach(() => setLocaleSetting("en"));
afterEach(() => { act(() => mounted.splice(0).forEach((r) => r.unmount())); });

describe("observe-only review settings", () => {
  it("switches the observation and nothing else", async () => {
    const { r, onSave } = mount(off);
    expect(box(r).props.checked).toBe(false);
    expect(r.root.findAllByType("button")).toHaveLength(0);
    await act(async () => box(r).props.onChange({ target: { checked: true } }));
    expect(onSave).toHaveBeenCalledExactlyOnceWith({ mode: "observe" });
  });

  it("leaves the chosen model and its key alone when switched off", async () => {
    const { r, onSave } = mount(custom);
    await act(async () => box(r).props.onChange({ target: { checked: false } }));
    expect(onSave).toHaveBeenCalledExactlyOnceWith({ mode: "off" });
  });

  it("asks for no provider, model or key here and leads to the page Models", () => {
    const { r, onModels } = mount(custom);
    expect(r.root.findAllByType("input")).toHaveLength(1);
    expect(r.root.findAllByType("select")).toHaveLength(0);
    act(() => r.root.findByType("button").props.onClick());
    expect(onModels).toHaveBeenCalledOnce();
  });

  it("says why when saving fails", async () => {
    const { r } = mount(custom, vi.fn(async () => { throw new Error("Could not save settings"); }));
    await act(async () => box(r).props.onChange({ target: { checked: false } }));
    expect(r.root.findByProps({ role: "alert" }).props.children).toBe("Could not save settings");
    expect(box(r).props.checked).toBe(true);
  });
});
