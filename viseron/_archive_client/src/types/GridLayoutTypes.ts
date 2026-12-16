export type GridLayoutType =
  | "auto" // No Grid - default adaptive layout
  | "4" // 4 slots (2x2)
  | "8" // 8 slots (4x2)
  | "16" // 16 slots (4x4)
  | "32" // 32 slots (8x4)
  | "48" // 48 slots (8x6)
  | "64" // 64 slots (8x8)
  | "3plus1" // 3 Grid + 1 Slot
  | "lshape" // L shape + 1 main slot
  | "square_center" // Square + 1 main slot in center
  | "2plus1"; // 2 large on top + 1 large on bottom

export const NUMERIC_GRID_LAYOUTS = [4, 8, 16, 32, 48, 64] as const;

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

export const GRID_LAYOUT_NAMES: Record<GridLayoutType, string> = {
  auto: "Auto Layout",
  "4": "4 Grid (2×2)",
  "8": "8 Grid (4×2)",
  "16": "16 Grid (4×4)",
  "32": "32 Grid (8×4)",
  "48": "48 Grid (8×6)",
  "64": "64 Grid (8×8)",
  "3plus1": "3 + 1 Layout",
  lshape: "L-Shape Layout",
  square_center: "Square + Center",
  "2plus1": "2 + 1 Layout",
};
