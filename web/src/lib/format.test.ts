import { describe, expect, it } from "vitest";
import { rupees } from "./format";

describe("rupees", () => {
  it("shows whole rupees without decimals and groups the Indian way", () => {
    expect(rupees(19192400).replace(/ /g, " ")).toBe("₹1,91,924");
  });
  it("shows paise when there are some", () => {
    expect(rupees(12345).replace(/ /g, " ")).toBe("₹123.45");
  });
});
