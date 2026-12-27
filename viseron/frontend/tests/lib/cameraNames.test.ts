import { describe, expect, it } from "vitest";

import { joinNames, namedCameras } from "lib/helpers/cameraNames";

describe("namedCameras", () => {
  it("always says which cameras are meant", () => {
    expect(namedCameras(["Gate"])).toBe("1 camera (Gate)");
    expect(namedCameras(["Gate", "Yard"])).toBe("2 cameras (Gate and Yard)");
    expect(namedCameras(["A", "B", "C", "D"], 2)).toBe(
      "4 cameras (A, B and 2 more)",
    );
    expect(joinNames(["A", "B", "C"])).toBe("A, B and C");
    expect(joinNames([])).toBe("");
  });
});
