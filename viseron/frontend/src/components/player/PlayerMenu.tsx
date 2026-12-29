import { GlobalFilters } from "@carbon/icons-react";
import Checkbox from "@mui/material/Checkbox";
import Divider from "@mui/material/Divider";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import MenuItem from "@mui/material/MenuItem";
import Radio from "@mui/material/Radio";
import React from "react";
import { useShallow } from "zustand/react/shallow";

import { OnvifPtzController } from "components/actions/ptz/OnvifPtzController";
import { OperatorPtzController } from "components/actions/ptz/OperatorPtzController";
import { CustomFab } from "components/player/CustomControls";
import { usePlayerSettingsStore } from "components/player/UsePlayerSettingsStore";
import { usePermissions } from "hooks/usePermissions";
import { PERMISSIONS } from "lib/permissions";
import type { LiveStreamQualityMode } from "lib/streamUtils";
import * as types from "lib/types";

interface PlayerMenuProps {
  onMenuOpen: (event: React.MouseEvent<HTMLElement>) => void;
  camera: types.Camera | types.FailedCamera;
}

export function PlayerMenu({ onMenuOpen, camera }: PlayerMenuProps) {
  const { isAdmin, can } = usePermissions();

  // Super Admin gets the full controller (preset editing, patrols); operators
  // with PTZ permission get move/zoom/home/go-to-preset only.
  const renderPtzController = () => {
    if (!("ptz_support" in camera) || !camera.ptz_support) {
      return null;
    }

    if (camera.ptz_support.startsWith("onvif")) {
      if (!isAdmin) {
        return can(PERMISSIONS.livePtz) ? (
          <OperatorPtzController
            cameraIdentifier={camera.identifier}
            zoomOnly={camera.ptz_support.includes("zoom_only")}
          />
        ) : null;
      }
      return (
        <OnvifPtzController
          cameraIdentifier={camera.identifier}
          ptzSupport={camera.ptz_support}
        />
      );
    }
    // Future PTZ controller types can be added here
    // if (camera.ptz_support.startsWith("other_ptz_type")) {
    //   return <OtherPtzController cameraIdentifier={camera.identifier} />;
    // }
    return null;
  };

  return (
    <>
      <CustomFab onClick={onMenuOpen} title="Player settings">
        <GlobalFilters />
      </CustomFab>
      {renderPtzController()}
    </>
  );
}

interface PlayerMenuItemsProps {
  camera: types.Camera | types.FailedCamera;
}

const STREAM_QUALITY_OPTIONS: ReadonlyArray<{
  value: LiveStreamQualityMode;
  label: string;
  secondary: string;
}> = [
  {
    value: "auto",
    label: "Stream: Auto",
    secondary:
      "HD with 1–4 cameras, in fullscreen and zoomed in; SD with 5 or more",
  },
  {
    value: "main",
    label: "Stream: HD",
    secondary: "Full resolution, high impact on system with many cameras",
  },
];

export function PlayerMenuItems({ camera }: PlayerMenuItemsProps) {
  const {
    effectiveStreamQuality,
    setStreamQuality,
    mjpegPlayer,
    setMjpegPlayer,
    drawObjects,
    setDrawObjects,
    drawMotion,
    setDrawMotion,
    drawObjectMask,
    setDrawObjectMask,
    drawMotionMask,
    setDrawMotionMask,
    drawZones,
    setDrawZones,
    drawPostProcessorMask,
    setDrawPostProcessorMask,
    tripwirePopup,
    setTripwirePopup,
  } = usePlayerSettingsStore(
    useShallow((state) => ({
      effectiveStreamQuality:
        state.streamQualityMap[camera.identifier] ?? state.globalStreamQuality,
      setStreamQuality: state.setStreamQuality,
      // mjpegPlayer defaults to true if live_stream_available is false, otherwise false
      mjpegPlayer: !camera.live_stream_available
        ? true
        : (state.mjpegPlayerMap[camera.identifier] ?? false),
      setMjpegPlayer: state.setMjpegPlayer,
      drawObjects: state.drawObjectsMap[camera.identifier] ?? false,
      setDrawObjects: state.setDrawObjects,
      drawMotion: state.drawMotionMap[camera.identifier] ?? false,
      setDrawMotion: state.setDrawMotion,
      drawObjectMask: state.drawObjectMaskMap[camera.identifier] ?? false,
      setDrawObjectMask: state.setDrawObjectMask,
      drawMotionMask: state.drawMotionMaskMap[camera.identifier] ?? false,
      setDrawMotionMask: state.setDrawMotionMask,
      drawZones: state.drawZonesMap[camera.identifier] ?? false,
      setDrawZones: state.setDrawZones,
      drawPostProcessorMask:
        state.drawPostProcessorMaskMap[camera.identifier] ?? false,
      setDrawPostProcessorMask: state.setDrawPostProcessorMask,
      tripwirePopup: state.tripwirePopupMap[camera.identifier] ?? true,
      setTripwirePopup: state.setTripwirePopup,
    })),
  );
  const canAlerts = usePermissions().can(PERMISSIONS.liveAlerts);

  const showDualStreamSelector =
    camera.live_stream_available &&
    !mjpegPlayer &&
    camera.live_substream_available !== false;

  return (
    <>
      {showDualStreamSelector && (
        <>
          {STREAM_QUALITY_OPTIONS.map((option) => {
            const selected = effectiveStreamQuality === option.value;
            return (
              <MenuItem
                key={option.value}
                onClick={() =>
                  setStreamQuality(camera.identifier, option.value)
                }
                sx={{
                  backgroundColor: selected ? "action.selected" : "transparent",
                  minHeight: "auto",
                  py: 0.25,
                }}
              >
                <ListItemIcon>
                  <Radio checked={selected} size="small" />
                </ListItemIcon>
                <ListItemText
                  primary={option.label}
                  secondary={option.secondary}
                  slotProps={{
                    primary: { sx: { fontSize: "0.85rem", fontWeight: 600 } },
                    secondary: { sx: { fontSize: "0.7rem" } },
                  }}
                />
              </MenuItem>
            );
          })}
          <Divider sx={{ my: 0.5 }} />
        </>
      )}
      {canAlerts && (
        <MenuItem
          onClick={() => setTripwirePopup(camera.identifier, !tripwirePopup)}
          sx={{ minHeight: "auto", py: 0 }}
        >
          <ListItemIcon>
            <Checkbox checked={tripwirePopup} />
          </ListItemIcon>
          <ListItemText
            id="toggle-tripwire-popups"
            primary="Tripwire snapshot pop-ups"
          />
        </MenuItem>
      )}
      {/* Parent MenuItem - Use MJPEG Player */}
      <MenuItem
        onClick={() => {
          setMjpegPlayer(camera.identifier, !mjpegPlayer);
        }}
        disabled={!camera.live_stream_available}
        sx={{
          fontWeight: "bold",
          backgroundColor: mjpegPlayer ? "action.selected" : "transparent",
          minHeight: "auto",
          py: 0,
        }}
      >
        <ListItemIcon>
          <Checkbox checked={mjpegPlayer} />
        </ListItemIcon>
        <ListItemText id="toggle-player-type" primary="Use MJPEG Player" />
      </MenuItem>

      {/* Sub MenuItems - only show when MJPEG Player is enabled */}
      {mjpegPlayer && (
        <>
          <MenuItem
            onClick={() => {
              setDrawObjects(camera.identifier, !drawObjects);
              if (!drawObjects) {
                setMjpegPlayer(camera.identifier, true);
              }
            }}
            disabled={!mjpegPlayer}
            sx={{
              ml: 3,
              borderLeft: "2px solid",
              borderLeftColor: "divider",
              backgroundColor: drawObjects ? "action.hover" : "transparent",
              minHeight: "auto",
              py: 0,
              pl: 0,
            }}
          >
            <ListItemIcon sx={{ minWidth: 0, mr: 0 }}>
              <Checkbox checked={drawObjects} size="small" />
            </ListItemIcon>
            <ListItemText id="draw-objects" primary="Draw objects" />
          </MenuItem>
          <MenuItem
            onClick={() => {
              setDrawMotion(camera.identifier, !drawMotion);
              if (!drawMotion) {
                setMjpegPlayer(camera.identifier, true);
              }
            }}
            disabled={!mjpegPlayer}
            sx={{
              ml: 3,
              borderLeft: "2px solid",
              borderLeftColor: "divider",
              backgroundColor: drawMotion ? "action.hover" : "transparent",
              minHeight: "auto",
              py: 0,
              pl: 0,
            }}
          >
            <ListItemIcon sx={{ minWidth: 0, mr: 0 }}>
              <Checkbox checked={drawMotion} size="small" />
            </ListItemIcon>
            <ListItemText id="draw-motion" primary="Draw motion" />
          </MenuItem>
          <MenuItem
            onClick={() => {
              setDrawObjectMask(camera.identifier, !drawObjectMask);
              if (!drawObjectMask) {
                setMjpegPlayer(camera.identifier, true);
              }
            }}
            disabled={!mjpegPlayer}
            sx={{
              ml: 3,
              borderLeft: "2px solid",
              borderLeftColor: "divider",
              backgroundColor: drawObjectMask ? "action.hover" : "transparent",
              minHeight: "auto",
              py: 0,
              pl: 0,
            }}
          >
            <ListItemIcon sx={{ minWidth: 0, mr: 0 }}>
              <Checkbox checked={drawObjectMask} size="small" />
            </ListItemIcon>
            <ListItemText id="draw-object-mask" primary="Draw object mask" />
          </MenuItem>
          <MenuItem
            onClick={() => {
              setDrawMotionMask(camera.identifier, !drawMotionMask);
              if (!drawMotionMask) {
                setMjpegPlayer(camera.identifier, true);
              }
            }}
            disabled={!mjpegPlayer}
            sx={{
              ml: 3,
              borderLeft: "2px solid",
              borderLeftColor: "divider",
              backgroundColor: drawMotionMask ? "action.hover" : "transparent",
              minHeight: "auto",
              py: 0,
              pl: 0,
            }}
          >
            <ListItemIcon sx={{ minWidth: 0, mr: 0 }}>
              <Checkbox checked={drawMotionMask} size="small" />
            </ListItemIcon>
            <ListItemText id="draw-motion-mask" primary="Draw motion mask" />
          </MenuItem>
          <MenuItem
            onClick={() => {
              setDrawZones(camera.identifier, !drawZones);
              if (!drawZones) {
                setMjpegPlayer(camera.identifier, true);
              }
            }}
            disabled={!mjpegPlayer}
            sx={{
              ml: 3,
              borderLeft: "2px solid",
              borderLeftColor: "divider",
              backgroundColor: drawZones ? "action.hover" : "transparent",
              minHeight: "auto",
              py: 0,
              pl: 0,
            }}
          >
            <ListItemIcon sx={{ minWidth: 0, mr: 0 }}>
              <Checkbox checked={drawZones} size="small" />
            </ListItemIcon>
            <ListItemText id="draw-zones" primary="Draw zones" />
          </MenuItem>
          <MenuItem
            onClick={() => {
              setDrawPostProcessorMask(
                camera.identifier,
                !drawPostProcessorMask,
              );
              if (!drawPostProcessorMask) {
                setMjpegPlayer(camera.identifier, true);
              }
            }}
            disabled={!mjpegPlayer}
            sx={{
              ml: 3,
              borderLeft: "2px solid",
              borderLeftColor: "divider",
              backgroundColor: drawPostProcessorMask
                ? "action.hover"
                : "transparent",
              minHeight: "auto",
              py: 0,
              pl: 0,
            }}
          >
            <ListItemIcon sx={{ minWidth: 0, ml: 0 }}>
              <Checkbox checked={drawPostProcessorMask} size="small" />
            </ListItemIcon>
            <ListItemText
              id="draw-post-processor-mask"
              primary="Draw post processor mask"
            />
          </MenuItem>
        </>
      )}
    </>
  );
}
