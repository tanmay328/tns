import Box from "@mui/material/Box";
import { useMemo, useRef } from "react";
import { useGridLayoutStore } from "stores/GridLayoutStore";
import {
  type GridLayoutType,
  type NumericGridLayoutType,
} from "types/GridLayoutTypes";

import { useCameraStore } from "components/camera/useCameraStore";
import * as types from "lib/types";

type AnyCamera = types.Camera | types.FailedCamera;

export interface CustomGridPlayerSlotMeta {
  isMainSlot?: boolean;
  isSideSlot?: boolean;
  slotIndex?: number;
}

type RenderPlayer = (
  camera: AnyCamera,
  playerRef: React.RefObject<any>,
  slotMeta?: CustomGridPlayerSlotMeta,
) => React.ReactElement;

interface CustomGridLayoutProps {
  cameras: types.CamerasOrFailedCameras;
  renderPlayer: RenderPlayer;
}

/** Grid lines, counted from 1, `end` is the line after the last cell. */
interface SlotArea {
  column: [start: number, end: number];
  row: [start: number, end: number];
}

interface CustomLayoutSpec {
  /** Relative widths and heights. */
  columns: number[];
  rows: number[];
  main: SlotArea;
  sides: SlotArea[];
}

const cell = (column: number, row: number): SlotArea => ({
  column: [column, column + 1],
  row: [row, row + 1],
});

// Live pictures fill their slot, so every slot has to be about as wide as a
// camera picture when the grid covers a wide screen.
export const CUSTOM_LAYOUT_SPECS: Record<
  Exclude<GridLayoutType, "auto" | NumericGridLayoutType>,
  CustomLayoutSpec
> = {
  "3plus1": {
    columns: [1, 3],
    rows: [1, 1, 1],
    main: { column: [2, 3], row: [1, 4] },
    sides: [cell(1, 1), cell(1, 2), cell(1, 3)],
  },
  lshape: {
    columns: [1, 1, 1],
    rows: [1, 1, 1],
    main: { column: [1, 3], row: [1, 3] },
    sides: [cell(3, 1), cell(3, 2), cell(1, 3), cell(2, 3), cell(3, 3)],
  },
  square_center: {
    columns: [1, 1, 1],
    rows: [1, 1, 1],
    main: cell(2, 2),
    sides: [
      cell(1, 1),
      cell(2, 1),
      cell(3, 1),
      cell(1, 2),
      cell(3, 2),
      cell(1, 3),
      cell(2, 3),
      cell(3, 3),
    ],
  },
  "2plus1": {
    columns: [2, 1],
    rows: [1, 1],
    main: { column: [1, 2], row: [1, 3] },
    sides: [cell(2, 1), cell(2, 2)],
  },
};

/** Return how many cameras a layout shows at once, null if there is no limit. */
export function getCustomLayoutSlotCount(
  layout: GridLayoutType,
): number | null {
  const spec = CUSTOM_LAYOUT_SPECS[layout as keyof typeof CUSTOM_LAYOUT_SPECS];
  return spec ? spec.sides.length + 1 : null;
}

const tracks = (sizes: number[]) =>
  sizes.map((size) => `minmax(0, ${size}fr)`).join(" ");

function CameraPlayerItem({
  camera,
  area,
  renderPlayer,
  slotMeta,
}: {
  camera: AnyCamera;
  area: SlotArea;
  renderPlayer: RenderPlayer;
  slotMeta: CustomGridPlayerSlotMeta;
}) {
  // Each camera gets its own ref - this prevents stale ref issues
  const playerRef = useRef<any>(null);

  return (
    <Box
      data-testid={`custom-slot-${slotMeta.slotIndex}`}
      sx={{
        gridColumn: area.column.join(" / "),
        gridRow: area.row.join(" / "),
        position: "relative",
        overflow: "hidden",
        backgroundColor: "#000000",
        minHeight: 0,
        minWidth: 0,
      }}
    >
      {renderPlayer(camera, playerRef, slotMeta)}
    </Box>
  );
}

export default function CustomGridLayout({
  cameras,
  renderPlayer,
}: CustomGridLayoutProps) {
  const { currentLayout, layoutConfig } = useGridLayoutStore();
  const { selectionOrder } = useCameraStore();
  const spec =
    CUSTOM_LAYOUT_SPECS[currentLayout as keyof typeof CUSTOM_LAYOUT_SPECS];

  const { main, sides } = useMemo(() => {
    const ordered = selectionOrder
      .map((identifier: string) => cameras[identifier])
      .filter((camera): camera is AnyCamera => Boolean(camera));
    // The chosen main camera may not be selected any more
    const mainCamera =
      ordered.find(({ identifier }) => identifier === layoutConfig.mainSlot) ??
      ordered[0];
    return {
      main: mainCamera,
      sides: ordered.filter((camera) => camera !== mainCamera),
    };
  }, [cameras, layoutConfig.mainSlot, selectionOrder]);

  if (!spec) {
    return null;
  }

  return (
    <Box
      sx={{
        width: "100%",
        height: "100%",
        display: "grid",
        gridTemplateColumns: tracks(spec.columns),
        gridTemplateRows: tracks(spec.rows),
        overflow: "hidden",
      }}
    >
      {main && (
        <CameraPlayerItem
          key={`main-${main.identifier}`}
          camera={main}
          area={spec.main}
          renderPlayer={renderPlayer}
          slotMeta={{ isMainSlot: true, isSideSlot: false, slotIndex: 0 }}
        />
      )}
      {sides.slice(0, spec.sides.length).map((camera, index) => (
        <CameraPlayerItem
          key={`side-${camera.identifier}`}
          camera={camera}
          area={spec.sides[index]}
          renderPlayer={renderPlayer}
          slotMeta={{
            isMainSlot: false,
            isSideSlot: true,
            slotIndex: index + 1,
          }}
        />
      ))}
    </Box>
  );
}
