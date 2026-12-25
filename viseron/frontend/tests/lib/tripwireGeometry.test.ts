import { describe, expect, it } from "vitest";

import {
  effectiveTripwireLine,
  tripwireExtensionSegments,
} from "lib/tripwireGeometry";

// Same fixtures as tests/domains/object_detector/test_tripwire.py
// (test_effective_line_extends_to_frame_edges) so UI and detector agree.
const CASES: [
  [[number, number], [number, number]],
  [[number, number], [number, number]],
][] = [
  [
    [
      [0.2, 0.5],
      [0.8, 0.5],
    ],
    [
      [0.0, 0.5],
      [1.0, 0.5],
    ],
  ],
  [
    [
      [0.3, 0.2],
      [0.3, 0.6],
    ],
    [
      [0.3, 0.0],
      [0.3, 1.0],
    ],
  ],
  [
    [
      [0.25, 0.25],
      [0.5, 0.5],
    ],
    [
      [0.0, 0.0],
      [1.0, 1.0],
    ],
  ],
];

const pt = ([x, y]: [number, number]) => ({ x, y });

describe("effectiveTripwireLine", () => {
  it.each(CASES)("extends %j to the frame edges", (line, expected) => {
    const ext = effectiveTripwireLine(line.map(pt), "extended");
    expect(ext).toHaveLength(2);
    ext.forEach((p, i) => {
      expect(p.x).toBeCloseTo(expected[i][0], 9);
      expect(p.y).toBeCloseTo(expected[i][1], 9);
    });
  });

  it("returns the drawn line unchanged in segment mode", () => {
    const line = CASES[0][0].map(pt);
    expect(effectiveTripwireLine(line, "segment")).toBe(line);
    expect(effectiveTripwireLine(line, undefined)).toBe(line);
  });
});

describe("tripwireExtensionSegments", () => {
  it("is empty in segment mode", () => {
    expect(tripwireExtensionSegments(CASES[0][0].map(pt), "segment")).toEqual(
      [],
    );
  });

  it("returns one piece per side from drawn endpoint to frame edge", () => {
    const pieces = tripwireExtensionSegments(CASES[0][0].map(pt), "extended");
    expect(pieces).toHaveLength(2);
    expect(pieces[0][0]).toEqual({ x: 0.2, y: 0.5 });
    expect(pieces[0][1].x).toBeCloseTo(0);
    expect(pieces[1][0]).toEqual({ x: 0.8, y: 0.5 });
    expect(pieces[1][1].x).toBeCloseTo(1);
  });

  it("skips a side whose drawn endpoint already touches the edge", () => {
    const pieces = tripwireExtensionSegments(
      [
        { x: 0, y: 0.5 },
        { x: 0.6, y: 0.5 },
      ],
      "extended",
    );
    expect(pieces).toHaveLength(1);
    expect(pieces[0][1].x).toBeCloseTo(1);
  });
});
