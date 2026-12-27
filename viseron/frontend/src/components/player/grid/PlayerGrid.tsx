import Box from "@mui/material/Box";
import { useTheme } from "@mui/material/styles";
import useMediaQuery from "@mui/material/useMediaQuery";
import { type JSX, useCallback, useMemo, useRef, useState } from "react";

import { type CustomGridPlayerSlotMeta } from "components/player/grid/CustomGridLayout";
import {
  calculateAutoGrid,
  typicalAspectRatio,
} from "components/player/grid/utils";
import { useResizeObserver } from "hooks/UseResizeObserver";
import * as types from "lib/types";

type RenderPlayer = (
  camera: types.Camera | types.FailedCamera,
  playerRef: React.RefObject<any>,
  slotMeta?: CustomGridPlayerSlotMeta,
) => JSX.Element;

function PlayerItem({
  camera,
  slotIndex,
  sx,
  renderPlayer,
}: {
  camera: types.Camera | types.FailedCamera;
  slotIndex: number;
  sx: object;
  renderPlayer: RenderPlayer;
}) {
  const playerRef = useRef<any>(null);
  return (
    <Box
      data-testid={`auto-slot-${slotIndex}`}
      sx={{
        ...sx,
        flexShrink: 0,
        position: "relative",
        overflow: "hidden",
        backgroundColor: "#000000",
      }}
    >
      {renderPlayer(camera, playerRef, { slotIndex })}
    </Box>
  );
}

/** Auto layout: boxes of one size that share the whole area. */
export function PlayerGrid({
  cameras,
  renderPlayer,
}: {
  cameras: types.CamerasOrFailedCameras;
  renderPlayer: RenderPlayer;
}) {
  const theme = useTheme();
  const isPhone = useMediaQuery(theme.breakpoints.down("sm"));
  const containerRef = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });

  const measure = useCallback(() => {
    const width = containerRef.current?.clientWidth ?? 0;
    const height = containerRef.current?.clientHeight ?? 0;
    setSize((previous) =>
      previous.width === width && previous.height === height
        ? previous
        : { width, height },
    );
  }, []);
  useResizeObserver(containerRef, measure);

  const cameraList = Object.values(cameras);
  const aspectRatio = typicalAspectRatio(cameraList);
  const { columns, rows, box } = useMemo(
    () =>
      calculateAutoGrid(
        size.width,
        size.height,
        cameraList.length,
        aspectRatio,
      ),
    [size, cameraList.length, aspectRatio],
  );

  let itemSize: object = box ?? {
    width: `${100 / columns}%`,
    height: `${100 / rows}%`,
  };
  if (isPhone) {
    itemSize = { width: "100%", aspectRatio };
  }

  return (
    <Box
      ref={containerRef}
      sx={{
        width: "100%",
        height: "100%",
        display: "flex",
        flexWrap: "wrap",
        justifyContent: "center",
        alignContent: isPhone ? "flex-start" : "center",
        overflowX: "hidden",
        overflowY: isPhone ? "auto" : "hidden",
      }}
    >
      {cameraList.map((camera, index) => (
        <PlayerItem
          key={camera.identifier}
          camera={camera}
          slotIndex={index}
          sx={itemSize}
          renderPlayer={renderPlayer}
        />
      ))}
    </Box>
  );
}
