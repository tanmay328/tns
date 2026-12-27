import { describe, expect, it } from "vitest";

import { cameraPasswordProblem } from "lib/cameraPassword";
import { isIpv4, nextAddresses } from "lib/ipv4";

describe("cameraPasswordProblem", () => {
  it.each(["abc12345", "Abc@1234!", "a1".repeat(8)])("accepts %s", (value) => {
    expect(cameraPasswordProblem(value)).toBeNull();
  });

  it.each([
    "abc1234",
    "a1".repeat(9),
    "abcdefgh",
    "12345678",
    "abc 1234",
    "a'b12345",
  ])("refuses %s", (value) => {
    expect(cameraPasswordProblem(value)).not.toBeNull();
  });
});

describe("nextAddresses", () => {
  it("skips taken, network and broadcast addresses", () => {
    expect(nextAddresses("192.0.2.253", 3, new Set(["192.0.2.254"]))).toEqual([
      "192.0.2.253",
      "192.0.3.1",
      "192.0.3.2",
    ]);
  });

  it("returns nothing for an unfinished address or no cameras", () => {
    expect(nextAddresses("192.0.2", 3, new Set())).toEqual([]);
    expect(nextAddresses("192.0.2.5", 0, new Set())).toEqual([]);
  });

  it("recognises addresses", () => {
    expect(isIpv4("192.0.2.10")).toBe(true);
    expect(["", "1.2.3", "1.2.3.4.", "256.1.1.1", "a.b.c.d"].some(isIpv4)).toBe(
      false,
    );
  });
});
