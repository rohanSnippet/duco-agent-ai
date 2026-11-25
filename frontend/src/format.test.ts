import { describe, expect, it } from "vitest";
import { inr, safePercent } from "./format";

describe("Indian rupee formatting", () => {
  it("uses Indian grouping", () => {
    expect(inr("450000")).toBe("₹4,50,000");
    expect(inr("4000")).toBe("₹4,000");
  });
  it("keeps Sankey proportions bounded", () => {
    expect(safePercent("396000", "450000")).toBeCloseTo(88);
    expect(safePercent("2", "0")).toBe(0);
    expect(safePercent("500", "100")).toBe(100);
  });
});
