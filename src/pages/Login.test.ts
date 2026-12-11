import { describe, expect, it } from "vitest";
import { safeLoginRedirect } from "./Login";

describe("safeLoginRedirect", () => {
  it("keeps internal route state", () => {
    expect(safeLoginRedirect({ pathname: "/reports", search: "?days=30", hash: "#summary" }))
      .toBe("/reports?days=30#summary");
  });

  it.each([
    undefined,
    { pathname: "/login" },
    { pathname: "https://example.invalid" },
    { pathname: "//example.invalid" },
    { pathname: "/\\example.invalid" },
    { pathname: "/%5cexample.invalid" },
    { pathname: "/%E0%A4%A" },
  ])("rejects an unsafe redirect state", (from) => {
    expect(safeLoginRedirect(from)).toBe("/");
  });
});
