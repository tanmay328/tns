import { Add, Camera, ChevronLeft, ChevronRight } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { memo, useMemo, useRef, useState } from "react";
import {
  NUMERIC_GRID_TIERS,
  type NumericGridTier,
} from "types/GridLayoutTypes";

import { type CustomGridPlayerSlotMeta } from "components/player/grid/CustomGridLayout";
import * as types from "lib/types";

export interface SurveillanceGridMatrixProps {
  slotCount: number; // any tier in NUMERIC_GRID_TIERS (4 … 1024)
  cameras: types.CamerasOrFailedCameras;
  renderPlayer: (
    camera: types.Camera | types.FailedCamera,
    playerRef: React.RefObject<any>,
    slotMeta?: CustomGridPlayerSlotMeta,
  ) => React.ReactElement;
  onEmptySlotClick?: (slotIndex: number) => void;
  onAddCamera?: () => void;
}

export const MATRIX_LAYOUT_SPECS: Record<number, NumericGridTier> =
  Object.fromEntries(NUMERIC_GRID_TIERS.map((tier) => [tier.count, tier]));

/** Below this width there are one or two columns, and the grid scrolls. */
const SMALL_WINDOW_TILE = {
  height: { xs: "auto", md: "100%" },
  aspectRatio: { xs: "16 / 9", md: "auto" },
};

/**
 * Above this per-page tile count the grid scrolls vertically with a per-tile
 * height floor, since 128+ tiles cannot all fit a single viewport legibly.
 */
const DENSE_SCROLL_SLOT_COUNT = 64;

const MatrixSlotItem = memo(
  ({
    slotIndex,
    span,
    camera,
    renderPlayer,
    onEmptySlotClick,
    onAddCamera,
  }: {
    slotIndex: number;
    /** Cells this tile covers in both directions. */
    span: number;
    camera?: types.Camera | types.FailedCamera;
    renderPlayer: (
      camera: types.Camera | types.FailedCamera,
      playerRef: React.RefObject<any>,
      slotMeta?: CustomGridPlayerSlotMeta,
    ) => React.ReactElement;
    onEmptySlotClick?: (slotIndex: number) => void;
    onAddCamera?: () => void;
  }) => {
    const theme = useTheme();
    const playerRef = useRef<any>(null);
    const isDark = theme.palette.mode === "dark";
    const gridArea =
      span > 1
        ? {
            gridColumn: { md: `span ${span}` },
            gridRow: { md: `span ${span}` },
          }
        : {};

    if (camera) {
      return (
        <Box
          data-testid={`matrix-slot-${slotIndex}`}
          data-slot-empty="false"
          sx={{
            ...gridArea,
            ...SMALL_WINDOW_TILE,
            position: "relative",
            width: "100%",
            minHeight: 0,
            minWidth: 0,
            overflow: "hidden",
            backgroundColor: "#000000",
            border: `1px solid ${isDark ? "rgba(255,255,255,0.08)" : "rgba(0,0,0,0.1)"}`,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            "& > *": {
              width: "100%",
              height: "100%",
            },
          }}
        >
          {renderPlayer(camera, playerRef, {
            slotIndex,
            isMainSlot: span > 1,
          })}
        </Box>
      );
    }

    const handleEmptyClick = () => {
      onEmptySlotClick?.(slotIndex);
      onAddCamera?.();
    };

    return (
      <Box
        data-testid={`matrix-slot-${slotIndex}`}
        data-slot-empty="true"
        onClick={handleEmptyClick}
        sx={{
          ...gridArea,
          ...SMALL_WINDOW_TILE,
          position: "relative",
          width: "100%",
          minHeight: { xs: 80, md: 0 },
          minWidth: 0,
          overflow: "hidden",
          backgroundColor: isDark
            ? "rgba(15, 23, 42, 0.45)"
            : "rgba(241, 245, 249, 0.6)",
          border: `1px dashed ${isDark ? "rgba(255,255,255,0.12)" : "rgba(0,0,0,0.15)"}`,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          p: 1,
          cursor: "pointer",
          transition: "all 0.15s ease",
          "&:hover": {
            borderColor: theme.palette.primary.main,
            backgroundColor: isDark
              ? "rgba(2, 132, 199, 0.08)"
              : "rgba(2, 132, 199, 0.04)",
          },
        }}
      >
        <Typography
          variant="caption"
          sx={{
            position: "absolute",
            top: 4,
            left: 6,
            fontSize: 10,
            fontWeight: 700,
            color: "text.secondary",
            opacity: 0.7,
            letterSpacing: 0.5,
            userSelect: "none",
          }}
        >
          CAM {String(slotIndex + 1).padStart(2, "0")}
        </Typography>

        <Tooltip title="Configure / Select Camera">
          <IconButton
            size="small"
            aria-label={`Configure slot ${slotIndex + 1}`}
            onClick={(e) => {
              e.stopPropagation();
              handleEmptyClick();
            }}
            sx={{
              position: "absolute",
              top: 2,
              right: 2,
              p: 0.5,
              color: "primary.main",
              "&:hover": {
                backgroundColor: "action.hover",
              },
            }}
          >
            <Add size={16} />
          </IconButton>
        </Tooltip>

        <Camera size={22} style={{ opacity: 0.35, marginBottom: 4 }} />
        <Typography
          variant="caption"
          sx={{
            color: "text.secondary",
            fontSize: 11,
            fontWeight: 500,
            userSelect: "none",
          }}
        >
          Empty Slot
        </Typography>
      </Box>
    );
  },
);

MatrixSlotItem.displayName = "MatrixSlotItem";

export const SurveillanceGridMatrix = memo(
  ({
    slotCount,
    cameras,
    renderPlayer,
    onEmptySlotClick,
    onAddCamera,
  }: SurveillanceGridMatrixProps) => {
    const spec = MATRIX_LAYOUT_SPECS[slotCount] || MATRIX_LAYOUT_SPECS[4];
    const [pageState, setPageState] = useState<{
      page: number;
      slotCount: number;
    }>({
      page: 0,
      slotCount,
    });

    const cameraList = useMemo(() => Object.values(cameras), [cameras]);
    const totalPages = Math.max(1, Math.ceil(cameraList.length / slotCount));
    const activePage = pageState.slotCount === slotCount ? pageState.page : 0;
    const safePage = Math.max(0, Math.min(activePage, totalPages - 1));
    const startIndex = safePage * slotCount;

    const slots = useMemo(() => {
      const items: Array<{
        slotIndex: number;
        camera?: types.Camera | types.FailedCamera;
      }> = [];
      for (let i = 0; i < slotCount; i++) {
        const globalIndex = startIndex + i;
        items.push({
          slotIndex: globalIndex,
          camera: cameraList[globalIndex] || undefined,
        });
      }
      return items;
    }, [slotCount, startIndex, cameraList]);

    return (
      <Box
        data-testid="surveillance-grid-matrix"
        data-slot-count={slotCount}
        sx={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          overflow: "hidden",
        }}
      >
        <Box
          sx={{
            width: "100%",
            flex: 1,
            minHeight: 0,
            display: "grid",
            gridTemplateColumns: {
              xs: "minmax(0, 1fr)",
              sm: `repeat(${Math.min(2, spec.cols)}, minmax(0, 1fr))`,
              md: `repeat(${spec.cols}, minmax(0, 1fr))`,
            },
            gridTemplateRows: {
              xs: "none",
              md: `repeat(${spec.rows}, minmax(${
                slotCount > DENSE_SCROLL_SLOT_COUNT ? spec.minHeight : 0
              }px, 1fr))`,
            },
            gap: 0.5,
            p: 0.5,
            boxSizing: "border-box",
            overflowY: {
              xs: "auto",
              md: slotCount > DENSE_SCROLL_SLOT_COUNT ? "auto" : "hidden",
            },
            maxHeight: "100%",
          }}
        >
          {slots.map((item, index) => (
            <MatrixSlotItem
              // A camera that moves to another place keeps its video
              key={item.camera?.identifier ?? `slot-${item.slotIndex}`}
              slotIndex={item.slotIndex}
              span={index === 0 ? (spec.largeSpan ?? 1) : 1}
              camera={item.camera}
              renderPlayer={renderPlayer}
              onEmptySlotClick={onEmptySlotClick}
              onAddCamera={onAddCamera}
            />
          ))}
        </Box>

        {totalPages > 1 && (
          <Stack
            direction="row"
            alignItems="center"
            justifyContent="center"
            spacing={1.5}
            sx={{
              py: 0.5,
              px: 2,
              borderTop: "1px solid",
              borderColor: "divider",
              bgcolor: "background.paper",
              flexShrink: 0,
            }}
          >
            <IconButton
              size="small"
              disabled={safePage === 0}
              onClick={() =>
                setPageState({ page: Math.max(0, safePage - 1), slotCount })
              }
              aria-label="Previous camera page"
            >
              <ChevronLeft size={16} />
            </IconButton>
            <Typography variant="caption" sx={{ fontWeight: 700 }}>
              Page {safePage + 1} of {totalPages} ({cameraList.length} cameras)
            </Typography>
            <IconButton
              size="small"
              disabled={safePage >= totalPages - 1}
              onClick={() =>
                setPageState({
                  page: Math.min(totalPages - 1, safePage + 1),
                  slotCount,
                })
              }
              aria-label="Next camera page"
            >
              <ChevronRight size={16} />
            </IconButton>
          </Stack>
        )}
      </Box>
    );
  },
);

SurveillanceGridMatrix.displayName = "SurveillanceGridMatrix";
