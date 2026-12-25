import type { TripwireLineMode, TripwirePoint } from "lib/api/recording";

const EPS = 1e-12;

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));

/**
 * Line geometry the backend detects against — mirror of
 * `tripwire.effective_line` so the preview shows exactly what is detected.
 * "segment" is the drawn line; "extended" carries it to the frame edges
 * (clipped to the 0-1 box).
 */
export function effectiveTripwireLine(
  line: TripwirePoint[],
  mode: TripwireLineMode | undefined,
): TripwirePoint[] {
  if (line.length !== 2 || mode !== "extended") return line;
  const [a, b] = line;
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  let tLo = -Infinity;
  let tHi = Infinity;
  for (const [p, d] of [
    [a.x, dx],
    [a.y, dy],
  ] as const) {
    if (Math.abs(d) < EPS) {
      if (p < 0 || p > 1) return line;
    } else {
      let t0 = (0 - p) / d;
      let t1 = (1 - p) / d;
      if (t0 > t1) [t0, t1] = [t1, t0];
      tLo = Math.max(tLo, t0);
      tHi = Math.min(tHi, t1);
    }
  }
  if (!Number.isFinite(tLo) || !Number.isFinite(tHi) || tLo >= tHi) {
    return line;
  }
  return [
    { x: clamp01(a.x + tLo * dx), y: clamp01(a.y + tLo * dy) },
    { x: clamp01(a.x + tHi * dx), y: clamp01(a.y + tHi * dy) },
  ];
}

/**
 * The two extension pieces beyond the drawn endpoints (empty in segment
 * mode), each as [drawnEndpoint, frameEdgePoint].
 */
export function tripwireExtensionSegments(
  line: TripwirePoint[],
  mode: TripwireLineMode | undefined,
): [TripwirePoint, TripwirePoint][] {
  if (line.length !== 2 || mode !== "extended") return [];
  const ext = effectiveTripwireLine(line, mode);
  const [a, b] = line;
  const dist2 = (p: TripwirePoint, q: TripwirePoint) =>
    (p.x - q.x) ** 2 + (p.y - q.y) ** 2;
  return ext
    .map((edge): [TripwirePoint, TripwirePoint] => [
      dist2(a, edge) <= dist2(b, edge) ? a : b,
      edge,
    ])
    .filter(([near, edge]) => dist2(near, edge) > 1e-8);
}
