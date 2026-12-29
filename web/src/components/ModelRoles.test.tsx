import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ModelRoles } from "./ModelRoles";

describe("ModelRoles", () => {
  it("shows nothing until the runtime says it serves the devices", () => {
    expect(renderToStaticMarkup(<ModelRoles />)).toBe("");
  });
});
