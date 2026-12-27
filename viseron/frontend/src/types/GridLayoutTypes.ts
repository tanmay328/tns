export interface NumericGridTier {
  count: number;
  cols: number;
  rows: number;
  minHeight: number;
  largeSpan?: number;
}

const defineTiers = <const T extends readonly NumericGridTier[]>(tiers: T): T =>
  tiers;

// Numeric surveillance-matrix tiers — the single source of truth for every
// numeric grid layout. The progression doubles per step (…, 64, 128, 256, 512,
// 1024). Live pictures always fill their tile, so `cols` and `rows` must give
// tiles about as wide as a camera picture on a wide screen. Where the count does
// not allow that, `largeSpan` makes the first tile cover that many cells in both
// directions, or a few cells stay unused. `minHeight` is the per-tile floor (px)
// used when a dense grid scrolls. Add or remove a tier by editing this table alone —
// the union type, lists, names, specs and dialog descriptions all derive from
// it, so there is no per-tier hardcoding anywhere else.
export const NUMERIC_GRID_TIERS = defineTiers([
  { count: 4, cols: 2, rows: 2, minHeight: 180 },
  { count: 8, cols: 4, rows: 4, minHeight: 130, largeSpan: 3 },
  { count: 16, cols: 4, rows: 4, minHeight: 130 },
  { count: 32, cols: 7, rows: 5, minHeight: 110, largeSpan: 2 },
  { count: 48, cols: 8, rows: 6, minHeight: 95 },
  { count: 64, cols: 8, rows: 8, minHeight: 85 },
  { count: 128, cols: 13, rows: 10, minHeight: 70 },
  { count: 256, cols: 16, rows: 16, minHeight: 55 },
  { count: 512, cols: 27, rows: 19, minHeight: 28 },
  { count: 1024, cols: 32, rows: 32, minHeight: 24 },
]);

export type NumericGridSlotCount = (typeof NUMERIC_GRID_TIERS)[number]["count"];

export type NumericGridLayoutType = `${NumericGridSlotCount}`;

export type GridLayoutType =
  | "auto" // No Grid - default adaptive layout
  | NumericGridLayoutType
  | "3plus1" // 3 Grid + 1 Slot
  | "lshape" // L shape + 1 main slot
  | "square_center" // Square + 1 main slot in center
  | "2plus1"; // 1 large on the left + 2 on the right

export const NUMERIC_GRID_LAYOUTS: ReadonlyArray<NumericGridSlotCount> =
  NUMERIC_GRID_TIERS.map((tier) => tier.count);

export const NUMERIC_GRID_LAYOUT_TYPES: ReadonlyArray<NumericGridLayoutType> =
  NUMERIC_GRID_TIERS.map((tier) => String(tier.count) as NumericGridLayoutType);

const NUMERIC_GRID_TIER_BY_COUNT: ReadonlyMap<number, NumericGridTier> =
  new Map(NUMERIC_GRID_TIERS.map((tier) => [tier.count, tier]));

/** "4×4", or "1 large + 7" where the first tile is larger. */
export function describeGridTier(tier: NumericGridTier): string {
  return tier.largeSpan
    ? `1 large + ${tier.count - 1}`
    : `${tier.cols}×${tier.rows}`;
}

/** Smallest tier, used as the fallback when a count is unknown. */
export const DEFAULT_NUMERIC_GRID_TIER: NumericGridTier = NUMERIC_GRID_TIERS[0];

export function getNumericGridTier(count: number): NumericGridTier {
  return NUMERIC_GRID_TIER_BY_COUNT.get(count) ?? DEFAULT_NUMERIC_GRID_TIER;
}

export function isNumericGridLayout(
  layout: GridLayoutType | string,
): layout is NumericGridLayoutType {
  return NUMERIC_GRID_LAYOUT_TYPES.includes(layout as NumericGridLayoutType);
}

export function getNumericGridSlotCount(
  layout: GridLayoutType | string,
): NumericGridSlotCount | null {
  if (!isNumericGridLayout(layout)) {
    return null;
  }
  return Number(layout) as NumericGridSlotCount;
}

export interface GridLayoutConfig {
  type: GridLayoutType;
  mainSlot?: string; // Camera identifier for main slot
  sideSlots?: string[]; // Camera identifiers for side slots
}

export interface GridLayoutSlot {
  id: string;
  position: {
    gridColumn: string;
    gridRow: string;
  };
  isMain?: boolean;
}

const NUMERIC_GRID_LAYOUT_NAMES = Object.fromEntries(
  NUMERIC_GRID_TIERS.map((tier) => [
    String(tier.count),
    `${tier.count} Grid (${describeGridTier(tier)})`,
  ]),
) as Record<NumericGridLayoutType, string>;

export const GRID_LAYOUT_NAMES: Record<GridLayoutType, string> = {
  auto: "Auto Layout",
  ...NUMERIC_GRID_LAYOUT_NAMES,
  "3plus1": "3 + 1 Layout",
  lshape: "L-Shape Layout",
  square_center: "Square + Center",
  "2plus1": "2 + 1 Layout",
};
