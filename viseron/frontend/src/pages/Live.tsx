import {
  ArrowsVertical,
  CenterSquare,
  ChevronRight,
  Compare,
  DataBase,
  Grid,
  Maximize,
  Minimize,
  Video,
  VideoAdd,
  WifiBridgeAlt,
} from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Fab from "@mui/material/Fab";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import useMediaQuery from "@mui/material/useMediaQuery";
import {
  createContext,
  createRef,
  memo,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useSearchParams } from "react-router-dom";
import { useGridLayoutStore } from "stores/GridLayoutStore";
import {
  countCamerasBySource,
  filterCamerasBySource,
  getCameraSourceType,
  useSourceFilterStore,
} from "stores/SourceFilterStore";
import {
  type GridLayoutType,
  NUMERIC_GRID_LAYOUT_TYPES,
  getNumericGridSlotCount,
  isNumericGridLayout,
} from "types/GridLayoutTypes";
import { useShallow } from "zustand/react/shallow";

import { CameraPickerDialog } from "components/camera/CameraPickerDialog";
import { NoCamerasConfigured } from "components/camera/NoCamerasConfigured";
import { SourceFilterToggle } from "components/camera/SourceFilterToggle";
import { VideoLossBanner } from "components/camera/VideoLossBanner";
import {
  useCameraStore,
  useFilteredCameras,
} from "components/camera/useCameraStore";
import { Loading } from "components/loading/Loading";
import { PlayerMenu, PlayerMenuItems } from "components/player/PlayerMenu";
import { usePlayerSettingsStore } from "components/player/UsePlayerSettingsStore";
import CustomGridLayout, {
  type CustomGridPlayerSlotMeta,
  getCustomLayoutSlotCount,
} from "components/player/grid/CustomGridLayout";
import { GridLayoutSelectorDialog } from "components/player/grid/GridLayoutSelectorDialog";
import { PlayerGrid } from "components/player/grid/PlayerGrid";
import { SurveillanceGridMatrix } from "components/player/grid/SurveillanceGridMatrix";
import { LivePlayer } from "components/player/liveplayer/LivePlayer";
import { VideoRTC } from "components/player/liveplayer/video-rtc";
import { MjpegPlayer } from "components/player/mjpegplayer/MjpegPlayer";
import { ViewSpeedDial } from "components/player/view/ViewSpeedDial";
import { useAuthContext } from "context/AuthContext";
import { useFullscreen } from "context/FullscreenContext";
import { useHasCamerasConfigured } from "hooks/UseHasCamerasConfigured";
import { useTitle } from "hooks/UseTitle";
import { useToast } from "hooks/UseToast";
import { useCameras, useRetryCamera } from "lib/api/cameras";
import { BASE_PATH } from "lib/api/client";
import { objHasValues, removeURLParameter } from "lib/helpers";
import {
  type LiveStreamQualityMode,
  type LiveStreamTier,
  computeGridConnectDelayMs,
  exceedsHdDecoderBudget,
  makeSubstreamId,
  resolveAutoLiveStreamTier,
  resolveLiveStreamMode,
} from "lib/streamUtils";
import * as types from "lib/types";

// Context for managing menu state across players
interface MenuContextType {
  openMenu: (
    camera: types.Camera | types.FailedCamera,
    anchorEl: HTMLElement,
  ) => void;
  closeMenu: () => void;
  isMenuOpenForCamera: (camera: types.Camera | types.FailedCamera) => boolean;
  setPlayerFullscreen: (isPlayerFullscreen: boolean) => void;
  openContextMenu: (
    camera: types.Camera | types.FailedCamera,
    event: React.MouseEvent,
  ) => void;
  closeContextMenu: () => void;
  reconnectCamera: (camera: types.Camera | types.FailedCamera) => void;
  getPlayerKey: (cameraId: string) => number;
  isFullscreen: boolean;
  isPlayerFullscreen: boolean;
}

const MenuContext = createContext<MenuContextType | null>(null);
function MenuProvider({ children }: { children: React.ReactNode }) {
  const { isFullscreen } = useFullscreen();
  const [isPlayerFullscreen, setPlayerFullscreen] = useState(false);
  const { swapCameraPositions } = useCameraStore();
  const { currentLayout, layoutConfig, setMainSlot } = useGridLayoutStore();
  const { setFlipView } = usePlayerSettingsStore(
    useShallow((state) => ({
      setFlipView: state.setFlipView,
    })),
  );
  const filteredCameras = useFilteredCameras();

  const [playerKeyMap, setPlayerKeyMap] = useState<Record<string, number>>({});

  const [menuState, setMenuState] = useState<{
    open: boolean;
    camera: types.Camera | types.FailedCamera | null;
    anchorEl: HTMLElement | null;
  }>({
    open: false,
    camera: null,
    anchorEl: null,
  });

  const [contextMenuState, setContextMenuState] = useState<{
    open: boolean;
    camera: types.Camera | types.FailedCamera | null;
    anchorEl: HTMLElement | null;
    mouseX: number;
    mouseY: number;
  }>({
    open: false,
    camera: null,
    anchorEl: null,
    mouseX: 0,
    mouseY: 0,
  });

  const [slotMenuState, setSlotMenuState] = useState<{
    open: boolean;
    anchorEl: HTMLElement | null;
  }>({
    open: false,
    anchorEl: null,
  });

  const openMenu = useCallback(
    (camera: types.Camera | types.FailedCamera, anchorEl: HTMLElement) => {
      setMenuState({ open: true, camera, anchorEl });
    },
    [],
  );

  const closeMenu = useCallback(() => {
    setMenuState({ open: false, camera: null, anchorEl: null });
  }, []);

  const openContextMenu = useCallback(
    (camera: types.Camera | types.FailedCamera, event: React.MouseEvent) => {
      event.preventDefault();
      setContextMenuState({
        open: true,
        camera,
        anchorEl: null,
        mouseX: event.clientX - 2,
        mouseY: event.clientY - 4,
      });
    },
    [],
  );

  const closeContextMenu = useCallback(() => {
    setContextMenuState({
      open: false,
      camera: null,
      anchorEl: null,
      mouseX: 0,
      mouseY: 0,
    });
    setSlotMenuState({
      open: false,
      anchorEl: null,
    });
  }, []);

  const handleSlotMenuOpen = useCallback(
    (event: React.MouseEvent<HTMLElement>) => {
      setSlotMenuState({
        open: true,
        anchorEl: event.currentTarget,
      });
    },
    [],
  );

  const handleSlotMenuClose = useCallback(() => {
    setSlotMenuState({
      open: false,
      anchorEl: null,
    });
  }, []);

  const isCustomLayout =
    currentLayout !== "auto" && !isNumericGridLayout(currentLayout);

  const handleSetAsMain = useCallback(() => {
    if (contextMenuState.camera && isCustomLayout) {
      setMainSlot(contextMenuState.camera.identifier);
    }
    closeContextMenu();
  }, [contextMenuState.camera, isCustomLayout, setMainSlot, closeContextMenu]);

  const handleFlipView = useCallback(() => {
    if (contextMenuState.camera) {
      // Get current flip state and toggle it
      const currentFlipState =
        usePlayerSettingsStore.getState().flipViewMap[
          contextMenuState.camera.identifier
        ] ?? false;
      setFlipView(contextMenuState.camera.identifier, !currentFlipState);
    }
    closeContextMenu();
  }, [contextMenuState.camera, setFlipView, closeContextMenu]);

  const reconnectCamera = useCallback(
    (camera: types.Camera | types.FailedCamera) => {
      setPlayerKeyMap((prev) => ({
        ...prev,
        [camera.identifier]: (prev[camera.identifier] || 0) + 1,
      }));
    },
    [],
  );

  const getPlayerKey = useCallback(
    (cameraId: string) => playerKeyMap[cameraId] || 0,
    [playerKeyMap],
  );

  const handleReconnect = useCallback(() => {
    if (contextMenuState.camera) {
      reconnectCamera(contextMenuState.camera);
    }
    closeContextMenu();
  }, [contextMenuState.camera, reconnectCamera, closeContextMenu]);

  const handleSlotChange = useCallback(
    (targetCamera: types.Camera | types.FailedCamera) => {
      if (contextMenuState.camera && targetCamera) {
        const sourceId = contextMenuState.camera.identifier;
        const targetId = targetCamera.identifier;

        // Swap camera positions using the store function
        swapCameraPositions(sourceId, targetId);

        // If we're using a custom grid layout, update mainSlot if needed
        if (isCustomLayout && layoutConfig.mainSlot) {
          if (layoutConfig.mainSlot === sourceId) {
            // If the main slot camera is being swapped, update mainSlot to target
            setMainSlot(targetId);
          } else if (layoutConfig.mainSlot === targetId) {
            // If target was the main slot, update mainSlot to source
            setMainSlot(sourceId);
          }
        }
      }
      closeContextMenu();
    },
    [
      contextMenuState.camera,
      swapCameraPositions,
      closeContextMenu,
      isCustomLayout,
      layoutConfig.mainSlot,
      setMainSlot,
    ],
  );

  const isMenuOpenForCamera = useCallback(
    (camera: types.Camera | types.FailedCamera) =>
      menuState.open && menuState.camera?.identifier === camera.identifier,
    [menuState.open, menuState.camera],
  );

  const contextValue = useMemo(
    () => ({
      openMenu,
      closeMenu,
      isMenuOpenForCamera,
      setPlayerFullscreen,
      openContextMenu,
      closeContextMenu,
      reconnectCamera,
      getPlayerKey,
      isFullscreen,
      isPlayerFullscreen,
    }),
    [
      openMenu,
      closeMenu,
      isMenuOpenForCamera,
      setPlayerFullscreen,
      openContextMenu,
      closeContextMenu,
      reconnectCamera,
      getPlayerKey,
      isFullscreen,
      isPlayerFullscreen,
    ],
  );

  // Add global right-click listener to close context menu when right-clicking elsewhere
  useEffect(() => {
    const handleGlobalContextMenu = (event: MouseEvent) => {
      if (contextMenuState.open) {
        // Check if the right-click is outside any camera player
        const target = event.target as Element;
        const isInsideCameraPlayer = target?.closest("[data-camera-player]");

        if (!isInsideCameraPlayer) {
          closeContextMenu();
          // Allow default browser context menu only if our context menu was open
          // and the click was outside camera players
        }
      }
    };

    const handleGlobalClick = (event: MouseEvent) => {
      if (contextMenuState.open || slotMenuState.open) {
        // Check if click is outside the menu elements
        const target = event.target as Element;
        const isInsideMenu =
          target?.closest('[role="menu"]') ||
          target?.closest("[data-camera-player]");

        if (!isInsideMenu) {
          closeContextMenu();
        }
      }
    };

    document.addEventListener("contextmenu", handleGlobalContextMenu);
    document.addEventListener("click", handleGlobalClick);

    return () => {
      document.removeEventListener("contextmenu", handleGlobalContextMenu);
      document.removeEventListener("click", handleGlobalClick);
    };
  }, [contextMenuState.open, slotMenuState.open, closeContextMenu]);

  return (
    <MenuContext.Provider value={contextValue}>
      {children}
      {menuState.open && menuState.camera && (
        <Menu
          anchorEl={menuState.anchorEl}
          open={menuState.open}
          onClose={closeMenu}
          anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
          transformOrigin={{ vertical: "top", horizontal: "right" }}
          disablePortal={false}
          container={() => document.body}
          slotProps={{
            paper: {
              sx: {
                minWidth: 220,
                zIndex: isFullscreen ? 9004 : isPlayerFullscreen ? 8100 : 1001,
              },
            },
          }}
          BackdropProps={{
            style: {
              zIndex: isFullscreen ? 9003 : isPlayerFullscreen ? 8099 : 1000,
            },
          }}
          style={{
            zIndex: isFullscreen ? 9004 : isPlayerFullscreen ? 8100 : 1001,
          }}
        >
          <PlayerMenuItems camera={menuState.camera} />
        </Menu>
      )}
      {contextMenuState.open && contextMenuState.camera && (
        <Menu
          open={contextMenuState.open}
          onClose={closeContextMenu}
          anchorReference="anchorPosition"
          anchorPosition={
            contextMenuState.mouseY !== null && contextMenuState.mouseX !== null
              ? { top: contextMenuState.mouseY, left: contextMenuState.mouseX }
              : undefined
          }
          disablePortal={false}
          container={() => document.body}
          slotProps={{
            paper: {
              "data-testid": "live-player-context-menu-paper",
              sx: {
                minWidth: 200,
                zIndex: isFullscreen ? 9004 : isPlayerFullscreen ? 8100 : 1001,
              },
            },
          }}
          BackdropProps={{
            style: {
              zIndex: isFullscreen ? 9003 : isPlayerFullscreen ? 8099 : 1000,
            },
          }}
          style={{
            zIndex: isFullscreen ? 9004 : isPlayerFullscreen ? 8100 : 1001,
          }}
        >
          <MenuItem
            onClick={handleSlotMenuOpen}
            disabled={Object.values(filteredCameras).length <= 1}
          >
            <ListItemIcon sx={{ minWidth: "auto" }}>
              <Compare size={16} />
            </ListItemIcon>
            <ListItemText primary="Change Slot" />
            <ListItemIcon sx={{ minWidth: "auto", ml: 1 }}>
              <ChevronRight size={16} />
            </ListItemIcon>
          </MenuItem>
          {isCustomLayout && (
            <MenuItem
              onClick={handleSetAsMain}
              disabled={
                layoutConfig.mainSlot === contextMenuState.camera?.identifier
              }
            >
              <ListItemIcon sx={{ minWidth: "auto" }}>
                <CenterSquare size={16} />
              </ListItemIcon>
              <ListItemText
                primary="Set as Main Camera"
                secondary={
                  layoutConfig.mainSlot === contextMenuState.camera?.identifier
                    ? "Already main camera"
                    : undefined
                }
              />
            </MenuItem>
          )}
          <MenuItem onClick={handleFlipView}>
            <ListItemIcon sx={{ minWidth: "auto" }}>
              <ArrowsVertical size={16} />
            </ListItemIcon>
            <ListItemText primary="Flip View 180°" />
          </MenuItem>
          <MenuItem onClick={handleReconnect}>
            <ListItemIcon sx={{ minWidth: "auto" }}>
              <WifiBridgeAlt size={16} />
            </ListItemIcon>
            <ListItemText primary="Reconnect" />
          </MenuItem>
        </Menu>
      )}
      {slotMenuState.open && contextMenuState.camera && (
        <Menu
          open={slotMenuState.open}
          onClose={handleSlotMenuClose}
          anchorEl={slotMenuState.anchorEl}
          anchorOrigin={{ vertical: "top", horizontal: "right" }}
          transformOrigin={{ vertical: "top", horizontal: "left" }}
          disablePortal={false}
          container={() => document.body}
          slotProps={{
            paper: {
              sx: {
                minWidth: 180,
                zIndex: isFullscreen ? 9005 : isPlayerFullscreen ? 8101 : 1002,
              },
            },
          }}
          BackdropProps={{
            style: {
              zIndex: isFullscreen ? 9004 : isPlayerFullscreen ? 8100 : 1001,
            },
          }}
          style={{
            zIndex: isFullscreen ? 9005 : isPlayerFullscreen ? 8101 : 1002,
          }}
        >
          {Object.values(filteredCameras)
            .filter(
              (camera) =>
                camera.identifier !== contextMenuState.camera?.identifier,
            )
            .map((camera) => (
              <MenuItem
                key={camera.identifier}
                onClick={() => handleSlotChange(camera)}
              >
                <ListItemText primary={`${camera.name}`} />
              </MenuItem>
            ))}
          {Object.values(filteredCameras).length <= 1 && (
            <MenuItem disabled>
              <ListItemText
                primary="No other cameras available"
                secondary="Add more cameras to enable slot swapping"
              />
            </MenuItem>
          )}
        </Menu>
      )}
    </MenuContext.Provider>
  );
}

export const FloatingMenu = memo(
  ({
    containerRef,
    isFullscreen,
  }: {
    containerRef: React.RefObject<HTMLDivElement | null>;
    isFullscreen: boolean;
  }) => {
    const [cameraDialogOpen, setCameraDialogOpen] = useState(false);
    const [gridLayoutDialogOpen, setGridLayoutDialogOpen] = useState(false);
    const { toggleFullscreen } = useFullscreen();
    const cameras = useCameras({});
    const sourceFilter = useSourceFilterStore((state) => state.sourceFilter);
    const sourceFilteredCameras = useMemo(
      () => filterCamerasBySource(cameras.data, sourceFilter),
      [cameras.data, sourceFilter],
    );
    const menuBoxRef = useRef<HTMLDivElement>(null);

    // State for auto-hide functionality - reset when isFullscreen prop changes
    const [hideState, setHideState] = useState({
      shouldHide: false,
      fullscreenKey: isFullscreen,
    });

    // Auto-reset state when fullscreen changes (derived state pattern)
    const currentShouldHide =
      hideState.fullscreenKey !== isFullscreen ? false : hideState.shouldHide;

    // Update state if fullscreen key is stale
    if (hideState.fullscreenKey !== isFullscreen) {
      setHideState({ shouldHide: false, fullscreenKey: isFullscreen });
    }

    // Calculate final visibility
    const isMenuVisible = !isFullscreen || !currentShouldHide;

    const handleFullscreenToggle = useCallback(async () => {
      if (containerRef.current) {
        await toggleFullscreen(containerRef.current);
      }
    }, [toggleFullscreen, containerRef]);

    // Auto-hide functionality for fullscreen mode
    useEffect(() => {
      if (!isFullscreen) {
        return undefined;
      }

      let hideTimeout: NodeJS.Timeout;
      const containerElement = containerRef.current;

      const handleMouseMove = (event: MouseEvent) => {
        if (!menuBoxRef.current) return;

        const rect = menuBoxRef.current.getBoundingClientRect();
        const buffer = 50; // Additional area around the menu box

        const isNearMenu =
          event.clientX >= rect.left - buffer &&
          event.clientX <= rect.right + buffer &&
          event.clientY >= rect.top - buffer &&
          event.clientY <= rect.bottom + buffer;

        if (isNearMenu) {
          setHideState((prev) => ({ ...prev, shouldHide: false }));
          clearTimeout(hideTimeout);
        } else {
          clearTimeout(hideTimeout);
          hideTimeout = setTimeout(() => {
            setHideState((prev) => ({ ...prev, shouldHide: true }));
          }, 2000); // Hide after 2 seconds of no mouse activity near menu
        }
      };

      const handleMouseLeave = () => {
        clearTimeout(hideTimeout);
        hideTimeout = setTimeout(() => {
          setHideState((prev) => ({ ...prev, shouldHide: true }));
        }, 1000); // Hide after 1 second when mouse leaves the container
      };

      // Show menu initially for 3 seconds when entering fullscreen
      hideTimeout = setTimeout(() => {
        setHideState((prev) => ({ ...prev, shouldHide: true }));
      }, 3000);

      document.addEventListener("mousemove", handleMouseMove);
      if (containerElement) {
        containerElement.addEventListener("mouseleave", handleMouseLeave);
      }

      return () => {
        clearTimeout(hideTimeout);
        document.removeEventListener("mousemove", handleMouseMove);
        if (containerElement) {
          containerElement.removeEventListener("mouseleave", handleMouseLeave);
        }
      };
    }, [isFullscreen, containerRef]);

    return (
      <>
        <CameraPickerDialog
          open={cameraDialogOpen}
          setOpen={setCameraDialogOpen}
        />
        <GridLayoutSelectorDialog
          open={gridLayoutDialogOpen}
          onClose={() => setGridLayoutDialogOpen(false)}
          cameras={sourceFilteredCameras}
        />
        <Box
          ref={menuBoxRef}
          sx={{
            position: "absolute",
            bottom: isFullscreen ? 9 : 16,
            left: isFullscreen ? 9 : 25,
            zIndex: 1000,
            opacity: isFullscreen && !isMenuVisible ? 0 : 1,
            transition: "opacity 0.3s ease-in-out",
            pointerEvents: isFullscreen && !isMenuVisible ? "none" : "auto",
          }}
          aria-hidden={isFullscreen && !isMenuVisible}
        >
          <Tooltip
            title="Select Cameras"
            PopperProps={{
              style: { zIndex: isFullscreen ? 9003 : 999 },
            }}
          >
            <Fab
              size="small"
              color="primary"
              onClick={() => setCameraDialogOpen(true)}
              sx={{ mr: 1 }}
            >
              <VideoAdd size={20} />
            </Fab>
          </Tooltip>
          <Tooltip
            title="Grid Layout"
            PopperProps={{
              style: { zIndex: isFullscreen ? 9003 : 999 },
            }}
          >
            <Fab
              size="small"
              color="primary"
              onClick={() => setGridLayoutDialogOpen(true)}
              sx={{ mr: 1 }}
            >
              <Grid size={20} />
            </Fab>
          </Tooltip>
          <Tooltip
            title={isFullscreen ? "Exit Fullscreen" : "Enter Fullscreen"}
            PopperProps={{
              style: { zIndex: isFullscreen ? 9003 : 999 },
            }}
          >
            <Fab size="small" color="primary" onClick={handleFullscreenToggle}>
              {isFullscreen ? <Minimize size={20} /> : <Maximize size={20} />}
            </Fab>
          </Tooltip>
          <Box sx={{ display: "inline-block", verticalAlign: "bottom" }}>
            <ViewSpeedDial inline size="small" />
          </Box>
        </Box>
      </>
    );
  },
);

const CameraPlayer = memo(
  ({
    camera,
    playerRef,
    preferredTier = "main",
    totalTiles = 1,
    isMainTile = false,
    connectDelayMs = 0,
    streamMode,
  }: {
    camera: types.Camera | types.FailedCamera;
    playerRef: React.RefObject<VideoRTC | null>;
    preferredTier?: LiveStreamTier;
    totalTiles?: number;
    isMainTile?: boolean;
    connectDelayMs?: number;
    streamMode?: string;
  }) => {
    const { auth, user } = useAuthContext();
    const retryCamera = useRetryCamera();
    const autoRetryCamera = useRetryCamera({ silent: true });
    const canManageBackendRetry = !auth.enabled || user?.role === "admin";
    const lastBackendRetryAtRef = useRef<number>(0);
    const menuContext = useContext(MenuContext);
    const playerKey = menuContext?.getPlayerKey(camera.identifier) || 0;
    const isCameraUnavailableInBackend =
      Boolean(camera.failed) || !(camera as types.Camera).connected;

    const handleCardRetry = useCallback(() => {
      if (
        isCameraUnavailableInBackend &&
        canManageBackendRetry &&
        !retryCamera.isPending
      ) {
        lastBackendRetryAtRef.current = Date.now();
        retryCamera.mutate(camera.identifier);
      }
      menuContext?.reconnectCamera(camera);
    }, [
      camera,
      canManageBackendRetry,
      isCameraUnavailableInBackend,
      menuContext,
      retryCamera,
    ]);

    const handleCardAutoRetry = useCallback(() => {
      if (!isCameraUnavailableInBackend || !canManageBackendRetry) {
        return;
      }
      const now = Date.now();
      if (
        autoRetryCamera.isPending ||
        now - lastBackendRetryAtRef.current < 10000
      ) {
        return;
      }
      lastBackendRetryAtRef.current = now;
      autoRetryCamera.mutate(camera.identifier);
    }, [
      autoRetryCamera,
      camera.identifier,
      canManageBackendRetry,
      isCameraUnavailableInBackend,
    ]);

    // Ensure we always have a valid ref - but don't use a stale fallback
    const safePlayerRef = useMemo(
      () => playerRef || createRef<VideoRTC>(),
      [playerRef],
    );

    const handleMenuOpen = useCallback(
      (event: React.MouseEvent<HTMLElement>) => {
        if (menuContext) {
          menuContext.openMenu(camera, event.currentTarget as HTMLElement);
        }
      },
      [camera, menuContext],
    );

    const handlePlayerFullscreenChange = useCallback(
      (isFullscreen: boolean) => {
        menuContext?.setPlayerFullscreen(isFullscreen);
      },
      [menuContext],
    );

    const handleContextMenu = useCallback(
      (event: React.MouseEvent) => {
        if (menuContext) {
          menuContext.openContextMenu(camera, event);
        }
      },
      [camera, menuContext],
    );

    const isMenuOpen = menuContext?.isMenuOpenForCamera(camera) ?? false;

    const {
      streamQualityMode,
      mjpegPlayer,
      drawObjects,
      drawMotion,
      drawObjectMask,
      drawMotionMask,
      drawZones,
      drawPostProcessorMask,
      flipView,
    } = usePlayerSettingsStore(
      useShallow((state) => ({
        streamQualityMode:
          state.streamQualityMap[camera.identifier] ??
          state.globalStreamQuality,
        // mjpegPlayer defaults to true if live_stream_available is false, otherwise false
        mjpegPlayer: !camera.live_stream_available
          ? true
          : (state.mjpegPlayerMap[camera.identifier] ?? false),
        drawObjects: state.drawObjectsMap[camera.identifier] ?? false,
        drawMotion: state.drawMotionMap[camera.identifier] ?? false,
        drawObjectMask: state.drawObjectMaskMap[camera.identifier] ?? false,
        drawMotionMask: state.drawMotionMaskMap[camera.identifier] ?? false,
        drawZones: state.drawZonesMap[camera.identifier] ?? false,
        drawPostProcessorMask:
          state.drawPostProcessorMaskMap[camera.identifier] ?? false,
        flipView: state.flipViewMap[camera.identifier] ?? false,
      })),
    );

    const hasSubstream = camera.live_substream_available !== false;
    const subStreamSrc = hasSubstream
      ? `${BASE_PATH}/live?src=${makeSubstreamId(camera.identifier)}`
      : undefined;

    const playerMenuButton = useMemo(
      () => <PlayerMenu onMenuOpen={handleMenuOpen} camera={camera} />,
      [handleMenuOpen, camera],
    );

    return mjpegPlayer ? (
      <div
        key={`mjpeg-${camera.identifier}-${playerKey}`}
        onContextMenu={handleContextMenu}
        style={{
          width: "100%",
          height: "100%",
        }}
        data-camera-player={camera.identifier}
      >
        <MjpegPlayer
          camera={camera}
          src={`${BASE_PATH}/${camera.identifier}/mjpeg-stream`}
          style={{
            width: "100%",
            height: "100%",
            backgroundColor: "#000000",
          }}
          drawObjects={drawObjects}
          drawMotion={drawMotion}
          drawObjectMask={drawObjectMask}
          drawMotionMask={drawMotionMask}
          drawZones={drawZones}
          drawPostProcessorMask={drawPostProcessorMask}
          flipView={flipView}
          isMenuOpen={isMenuOpen}
          extraButtons={playerMenuButton}
          onRetry={handleCardRetry}
          onAutoRetry={handleCardAutoRetry}
          retrying={retryCamera.isPending || autoRetryCamera.isPending}
          onPlayerFullscreenChange={handlePlayerFullscreenChange}
          tripwirePopups
        />
      </div>
    ) : (
      <div
        key={`live-${camera.identifier}-${playerKey}`}
        onContextMenu={handleContextMenu}
        style={{
          width: "100%",
          height: "100%",
        }}
        data-camera-player={camera.identifier}
      >
        <LivePlayer
          playerRef={safePlayerRef}
          camera={camera}
          src={`${BASE_PATH}/live?src=${camera.identifier}`}
          subSrc={subStreamSrc}
          preferredTier={preferredTier}
          streamQualityMode={streamQualityMode}
          totalTiles={totalTiles}
          isMainTile={isMainTile}
          showTierBadge
          tripwirePopups
          connectDelayMs={connectDelayMs}
          streamMode={streamMode}
          style={{
            width: "100%",
            height: "100%",
            backgroundColor: "#000000",
          }}
          flipView={flipView}
          isMenuOpen={isMenuOpen}
          extraButtons={playerMenuButton}
          onRetry={handleCardRetry}
          onAutoRetry={handleCardAutoRetry}
          retrying={retryCamera.isPending || autoRetryCamera.isPending}
          onPlayerFullscreenChange={handlePlayerFullscreenChange}
        />
      </div>
    );
  },
);

/** Return how many cameras Live shows at once, which can be fewer than selected. */
function useShownTileCount(): number {
  const { currentLayout } = useGridLayoutStore();
  const theme = useTheme();
  const isMobileOrSmall = useMediaQuery(theme.breakpoints.down("md"));
  const selected = Object.keys(useFilteredCameras()).length;
  // Small windows show the custom layouts as the auto layout
  const slots =
    getNumericGridSlotCount(currentLayout) ??
    (isMobileOrSmall ? null : getCustomLayoutSlotCount(currentLayout));
  return Math.min(slots ?? selected, selected);
}

export function PlayerCard({
  onOpenCameraPicker,
}: {
  onOpenCameraPicker?: () => void;
} = {}) {
  const { currentLayout } = useGridLayoutStore();
  const theme = useTheme();
  const isMobileOrSmall = useMediaQuery(theme.breakpoints.down("md"));
  const paperRef: React.MutableRefObject<HTMLDivElement | null> = useRef(null);
  const [cameraDialogOpen, setCameraDialogOpen] = useState(false);

  const filteredCameras = useFilteredCameras();
  const visibleCameraCount = useMemo(
    () => Object.keys(filteredCameras).length,
    [filteredCameras],
  );
  const numericSlotCount = getNumericGridSlotCount(currentLayout);
  const totalTiles = useShownTileCount();
  const isMatrixLayout = numericSlotCount !== null;

  const renderPlayer = useCallback(
    (
      camera: types.Camera | types.FailedCamera,
      playerRef: React.RefObject<VideoRTC | null>,
      slotMeta?: CustomGridPlayerSlotMeta,
    ) => {
      const slotIndex = slotMeta?.slotIndex ?? 0;
      const preferredTier = resolveAutoLiveStreamTier({
        slotCount: numericSlotCount,
        visibleCameraCount,
        isMainSlot: slotMeta?.isMainSlot ?? false,
        isSideSlot: slotMeta?.isSideSlot ?? false,
      });
      const connectDelayMs = computeGridConnectDelayMs(slotIndex, totalTiles);
      const streamMode = resolveLiveStreamMode({
        totalTiles,
        isFullscreen: false,
        slotIndex,
      });
      return (
        <CameraPlayer
          camera={camera}
          playerRef={playerRef}
          preferredTier={preferredTier}
          totalTiles={totalTiles}
          isMainTile={slotMeta?.isMainSlot}
          connectDelayMs={connectDelayMs}
          streamMode={streamMode}
        />
      );
    },
    [numericSlotCount, totalTiles, visibleCameraCount],
  );

  const handleEmptySlotClick = useCallback(() => {
    if (onOpenCameraPicker) {
      onOpenCameraPicker();
    } else {
      setCameraDialogOpen(true);
    }
  }, [onOpenCameraPicker]);

  // Use auto layout if:
  // 1. Current layout is 'auto', OR
  // 2. Device is mobile/small (below md breakpoint) for non-matrix layouts
  const shouldUseAutoLayout = currentLayout === "auto" || isMobileOrSmall;

  if (!isMatrixLayout && !objHasValues(filteredCameras)) {
    return (
      <>
        <CameraPickerDialog
          open={cameraDialogOpen}
          setOpen={setCameraDialogOpen}
        />
        <Paper
          variant="outlined"
          sx={{
            width: "100%",
            flex: 1,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            gap: 2,
            overflow: "hidden",
          }}
        >
          <Typography variant="h6" color="text.secondary">
            No cameras are selected
          </Typography>
          <Button
            variant="contained"
            startIcon={<VideoAdd size={18} />}
            onClick={() => setCameraDialogOpen(true)}
          >
            Select Cameras
          </Button>
        </Paper>
      </>
    );
  }

  return (
    <>
      <CameraPickerDialog
        open={cameraDialogOpen}
        setOpen={setCameraDialogOpen}
      />
      <Paper
        ref={paperRef}
        variant="outlined"
        sx={{
          width: "100%",
          flex: 1,
          display: "flex",
          flexDirection: "column",
          overflow: "hidden",
          maxHeight: "100%",
        }}
      >
        <Box
          sx={{
            flexGrow: 1,
            position: "relative",
            overflow: "hidden",
            maxHeight: "100%",
          }}
        >
          {isMatrixLayout ? (
            <SurveillanceGridMatrix
              slotCount={numericSlotCount}
              cameras={filteredCameras}
              renderPlayer={renderPlayer}
              onEmptySlotClick={handleEmptySlotClick}
              onAddCamera={handleEmptySlotClick}
            />
          ) : shouldUseAutoLayout ? (
            <PlayerGrid
              cameras={filteredCameras as types.Cameras}
              renderPlayer={renderPlayer}
            />
          ) : (
            <CustomGridLayout
              cameras={filteredCameras as types.Cameras}
              renderPlayer={renderPlayer}
            />
          )}
        </Box>
      </Paper>
    </>
  );
}

const QUICK_LAYOUT_PRESETS: ReadonlyArray<{
  value: GridLayoutType;
  label: string;
}> = [
  { value: "auto", label: "Auto" },
  ...NUMERIC_GRID_LAYOUT_TYPES.map((value) => ({ value, label: value })),
];

const STREAM_QUALITY_PRESETS: ReadonlyArray<{
  value: LiveStreamQualityMode;
  label: string;
  tooltip: string;
}> = [
  {
    value: "auto",
    label: "AUTO",
    tooltip:
      "Auto (Default): SD Substream in multi-camera grids (5+); HD Main Stream in 1–4 view, Fullscreen, or Digital Zoom. In 2–4 view, cameras that are losing video change to SD until the connection is good again",
  },
  {
    value: "main",
    label: "HD",
    tooltip:
      "Main Stream (HD): Full resolution on every tile in 1–4 views (including side slots); larger grids use SD because the browser runs out of video decoders. Fullscreen or Digital Zoom always gives HD",
  },
  {
    value: "sub",
    label: "SD",
    tooltip: "Sub Stream (SD): Low-bandwidth substream on all tiles",
  },
];

function Live() {
  useTitle("Live");
  const theme = useTheme();
  const [searchParams] = useSearchParams();
  const { selectSingleCamera } = useCameraStore();
  const { currentLayout, setLayout, resetLayout } = useGridLayoutStore();
  const { globalStreamQuality, setGlobalStreamQuality } =
    usePlayerSettingsStore(
      useShallow((state) => ({
        globalStreamQuality: state.globalStreamQuality,
        setGlobalStreamQuality: state.setGlobalStreamQuality,
      })),
    );
  const { isFullscreen } = useFullscreen();
  const toast = useToast();
  const cameras = useCameras({});
  const hasCamerasConfigured = useHasCamerasConfigured();
  const sourceFilter = useSourceFilterStore((state) => state.sourceFilter);
  const setSourceFilter = useSourceFilterStore(
    (state) => state.setSourceFilter,
  );
  const sourceCounts = useMemo(
    () => countCamerasBySource(cameras.data),
    [cameras.data],
  );
  const sourceFilteredCameras = useMemo(
    () => filterCamerasBySource(cameras.data, sourceFilter),
    [cameras.data, sourceFilter],
  );
  const activeTileCount = useShownTileCount();
  const hdCappedToSd = exceedsHdDecoderBudget(activeTileCount);

  const notifyHdCappedToSd = useCallback(() => {
    toast.info(
      "HD plays on up to 4 tiles. Larger grids show SD, except in their large tile, so every tile stays live; open a tile fullscreen or zoom in for HD.",
      { toastId: "live-hd-capped-sd" },
    );
  }, [toast]);

  useEffect(() => {
    if (globalStreamQuality === "main" && hdCappedToSd) {
      notifyHdCappedToSd();
    }
  }, [hdCappedToSd, globalStreamQuality, notifyHdCappedToSd]);

  const containerRef = useRef<HTMLDivElement>(null);
  const [cameraDialogOpen, setCameraDialogOpen] = useState(false);
  const [gridLayoutDialogOpen, setGridLayoutDialogOpen] = useState(false);

  useEffect(() => {
    if (
      cameras.data &&
      objHasValues(cameras.data) &&
      searchParams.has("camera")
    ) {
      const cameraId = searchParams.get("camera") as string;
      if (cameras.data[cameraId]) {
        // Reset grid layout store to auto when camera query is present
        resetLayout();
        setSourceFilter(getCameraSourceType(cameras.data[cameraId]));
        selectSingleCamera(cameras.data[cameraId].identifier);
        searchParams.delete("camera");
        const newUrl = removeURLParameter(window.location.href, "camera");
        window.history.pushState({ path: newUrl }, "", newUrl);
      }
    }
  }, [cameras, searchParams, selectSingleCamera, resetLayout, setSourceFilter]);

  if (cameras.isPending) {
    return <Loading text="Loading Cameras" />;
  }

  if (!objHasValues<typeof cameras.data>(cameras.data)) {
    return hasCamerasConfigured ? (
      <Loading text="Waiting for cameras to register" />
    ) : (
      <NoCamerasConfigured />
    );
  }

  const quickPresetValue =
    currentLayout === "auto" || isNumericGridLayout(currentLayout)
      ? currentLayout
      : null;
  const hasVisibleCameras = objHasValues(sourceFilteredCameras);

  return (
    <MenuProvider>
      <CameraPickerDialog
        open={cameraDialogOpen}
        setOpen={setCameraDialogOpen}
      />
      <GridLayoutSelectorDialog
        open={gridLayoutDialogOpen}
        onClose={() => setGridLayoutDialogOpen(false)}
        cameras={sourceFilteredCameras}
      />
      <Container
        maxWidth={false}
        ref={containerRef}
        sx={{
          paddingBottom: isFullscreen ? 0 : 0.8,
          paddingX: isFullscreen ? 0 : { xs: 1, md: 2 },
          height: isFullscreen
            ? "100vh"
            : `calc(100dvh - var(--header-height, ${theme.headerHeight}px) - ${theme.headerMargin})`,
          display: "flex",
          flexDirection: "column",
          overflow: "hidden",
          maxHeight: isFullscreen
            ? "100vh"
            : `calc(100dvh - var(--header-height, ${theme.headerHeight}px) - ${theme.headerMargin})`,
        }}
      >
        {!isFullscreen && (
          <VideoLossBanner
            hint={
              globalStreamQuality === "main" &&
              activeTileCount > 1 &&
              !hdCappedToSd
                ? "Set Stream to AUTO for a smoother picture."
                : undefined
            }
            sx={{ mb: 0.75, py: 0.25 }}
          />
        )}
        {!isFullscreen && (
          <Box
            sx={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 1,
              py: 0.6,
              px: 1.25,
              mb: 0.75,
              bgcolor: "background.paper",
              borderRadius: 1.5,
              border: "1px solid",
              borderColor: "divider",
              flexShrink: 0,
            }}
          >
            <Stack
              direction="row"
              spacing={1.25}
              alignItems="center"
              flexWrap="wrap"
              useFlexGap
            >
              <SourceFilterToggle
                cameraCount={sourceCounts.camera}
                nvrCount={sourceCounts.nvr}
              />
              <Typography
                variant="caption"
                sx={{
                  fontWeight: 700,
                  letterSpacing: 0.5,
                  color: "text.secondary",
                  display: { xs: "none", sm: "block" },
                }}
              >
                Grid Layout:
              </Typography>
              <ToggleButtonGroup
                size="small"
                exclusive
                value={quickPresetValue}
                onChange={(_event, nextLayout: GridLayoutType | null) => {
                  if (nextLayout !== null) {
                    setLayout(nextLayout);
                  }
                }}
                aria-label="Live grid layout presets"
              >
                {QUICK_LAYOUT_PRESETS.map((preset) => (
                  <ToggleButton
                    key={preset.value}
                    value={preset.value}
                    sx={{ px: 1.25, py: 0.25, fontSize: "0.75rem" }}
                  >
                    {preset.label}
                  </ToggleButton>
                ))}
              </ToggleButtonGroup>

              <Typography
                variant="caption"
                sx={{
                  fontWeight: 700,
                  letterSpacing: 0.5,
                  color: "text.secondary",
                  display: { xs: "none", sm: "block" },
                }}
              >
                Stream:
              </Typography>
              <ToggleButtonGroup
                size="small"
                exclusive
                value={globalStreamQuality}
                onChange={(
                  _event,
                  nextQuality: LiveStreamQualityMode | null,
                ) => {
                  if (nextQuality === null) {
                    return;
                  }
                  setGlobalStreamQuality(nextQuality);
                }}
                aria-label="Live stream quality mode"
              >
                {STREAM_QUALITY_PRESETS.map((preset) => (
                  <ToggleButton
                    key={preset.value}
                    value={preset.value}
                    title={preset.tooltip}
                    sx={{ px: 1, py: 0.25, fontSize: "0.75rem" }}
                  >
                    {preset.label}
                  </ToggleButton>
                ))}
              </ToggleButtonGroup>
            </Stack>

            <Stack direction="row" spacing={1} alignItems="center">
              <Button
                size="small"
                variant="outlined"
                startIcon={<Grid size={16} />}
                onClick={() => setGridLayoutDialogOpen(true)}
                sx={{ textTransform: "none" }}
              >
                Layouts
              </Button>
              <Button
                size="small"
                variant="contained"
                startIcon={<VideoAdd size={16} />}
                onClick={() => setCameraDialogOpen(true)}
                sx={{ textTransform: "none" }}
              >
                Select Cameras
              </Button>
            </Stack>
          </Box>
        )}

        {hasVisibleCameras ? (
          <PlayerCard onOpenCameraPicker={() => setCameraDialogOpen(true)} />
        ) : (
          <Paper
            variant="outlined"
            data-testid="source-filter-empty-state"
            sx={{
              width: "100%",
              flex: 1,
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              gap: 1.5,
              p: 4,
              textAlign: "center",
            }}
          >
            {sourceFilter === "nvr" ? (
              <DataBase size={32} />
            ) : (
              <Video size={32} />
            )}
            <Typography variant="h6" sx={{ fontWeight: 600 }}>
              {sourceFilter === "nvr"
                ? "No NVR / DVR channels configured"
                : "No standalone cameras configured"}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {sourceFilter === "nvr"
                ? "Switch back to Show Cameras to view standalone live streams."
                : "Switch to Show NVR / DVR to view NVR / DVR channel live streams."}
            </Typography>
            <Button
              variant="outlined"
              size="small"
              onClick={() =>
                setSourceFilter(sourceFilter === "nvr" ? "camera" : "nvr")
              }
            >
              {sourceFilter === "nvr" ? "Show Cameras" : "Show NVR / DVR"}
            </Button>
          </Paper>
        )}
        <FloatingMenu containerRef={containerRef} isFullscreen={isFullscreen} />
      </Container>
    </MenuProvider>
  );
}

export default Live;
