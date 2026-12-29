import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Close,
  Draggable,
  Home,
  Move,
  ZoomIn,
  ZoomOut,
} from "@carbon/icons-react";
import {
  Box,
  Card,
  IconButton,
  MenuItem,
  Portal,
  Stack,
  TextField,
  Tooltip,
  Typography,
} from "@mui/material";
import { alpha, useTheme } from "@mui/material/styles";
import { useCallback, useEffect, useRef, useState } from "react";

import { CustomFab } from "components/player/CustomControls";
import {
  type PtzMove,
  useOperatorPtz,
  useOperatorPtzPresets,
} from "lib/api/ptz";
import { useDraggable } from "lib/helpers/draggable";

import { ZoomOnlyNote } from "./ZoomOnlyNote";

// Matches MAX_MOVE_SECONDS on the server: a held button moves for at most this
// long even if the release (stop) never arrives.
const HOLD_MOVE_SECONDS = 10;
const SPEED = 0.5;

type Direction = { label: string; icon: React.ReactNode; move: PtzMove };

const DIRECTIONS: Direction[] = [
  { label: "Up", icon: <ArrowUp size={18} />, move: { tilt: SPEED } },
  { label: "Left", icon: <ArrowLeft size={18} />, move: { pan: -SPEED } },
  { label: "Right", icon: <ArrowRight size={18} />, move: { pan: SPEED } },
  { label: "Down", icon: <ArrowDown size={18} />, move: { tilt: -SPEED } },
];

type HoldHandlers = {
  onPointerDown: (e: React.PointerEvent) => void;
  onPointerUp: () => void;
  onPointerLeave: () => void;
  onPointerCancel: () => void;
};

function HoldButton({
  label,
  icon,
  handlers,
  bordered = false,
  disabled = false,
}: {
  label: string;
  icon: React.ReactNode;
  handlers: HoldHandlers;
  bordered?: boolean;
  disabled?: boolean;
}) {
  return (
    <Tooltip title={label}>
      <span>
        <IconButton
          aria-label={label}
          disabled={disabled}
          onPointerDown={handlers.onPointerDown}
          onPointerUp={handlers.onPointerUp}
          onPointerLeave={handlers.onPointerLeave}
          onPointerCancel={handlers.onPointerCancel}
          sx={bordered ? { border: 1, borderColor: "divider" } : undefined}
        >
          {icon}
        </IconButton>
      </span>
    </Tooltip>
  );
}

interface OperatorPtzControllerProps {
  cameraIdentifier: string;
  zoomOnly?: boolean;
}

export function OperatorPtzController({
  cameraIdentifier,
  zoomOnly = false,
}: OperatorPtzControllerProps) {
  const theme = useTheme();
  const [isOpen, setIsOpen] = useState(false);
  const holding = useRef(false);
  const { move, stop, gotoPreset, home } = useOperatorPtz(cameraIdentifier);
  const presets = useOperatorPtzPresets(cameraIdentifier, isOpen);
  const {
    position,
    isDragging,
    isPositionReady,
    dragRef,
    handleMouseDown,
    handleTouchStart,
    initializePosition,
    resetPosition,
  } = useDraggable();

  useEffect(() => {
    if (isOpen) {
      requestAnimationFrame(() => initializePosition());
    }
  }, [isOpen, initializePosition]);

  const startMove = useCallback(
    (body: PtzMove) => {
      holding.current = true;
      move.mutate({ ...body, seconds: HOLD_MOVE_SECONDS });
    },
    [move],
  );

  const endMove = useCallback(() => {
    if (!holding.current) return;
    holding.current = false;
    stop.mutate();
  }, [stop]);

  const handleClose = useCallback(() => {
    endMove();
    setIsOpen(false);
    resetPosition();
  }, [endMove, resetPosition]);

  const holdProps = (body: PtzMove): HoldHandlers => ({
    onPointerDown: (e: React.PointerEvent) => {
      e.stopPropagation();
      startMove(body);
    },
    onPointerUp: endMove,
    onPointerLeave: endMove,
    onPointerCancel: endMove,
  });

  const presetList = presets.data?.presets ?? [];
  const error = move.error || stop.error || gotoPreset.error || home.error;

  return (
    <>
      <CustomFab
        onClick={() => (isOpen ? handleClose() : setIsOpen(true))}
        title="PTZ"
        data-testid="operator-ptz-button"
      >
        <Move />
      </CustomFab>
      {isOpen && (
        <Portal>
          <Card
            ref={dragRef}
            data-testid="operator-ptz-card"
            elevation={8}
            onMouseDown={(e) => {
              e.stopPropagation();
              handleMouseDown(e);
            }}
            onTouchStart={(e) => {
              e.stopPropagation();
              handleTouchStart(e);
            }}
            sx={{
              position: "fixed",
              left: position.x,
              top: position.y,
              width: 220,
              zIndex: 9004,
              userSelect: "none",
              opacity: isPositionReady ? 1 : 0,
              cursor: isDragging ? "grabbing" : "default",
            }}
          >
            <Box
              data-drag-handle
              sx={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                px: 1.5,
                py: 0.75,
                bgcolor: alpha(theme.palette.primary.main, 0.1),
                cursor: isDragging ? "grabbing" : "grab",
              }}
            >
              <Stack direction="row" alignItems="center" spacing={0.5}>
                <Draggable size={16} />
                <Typography variant="body2">PTZ</Typography>
              </Stack>
              <IconButton
                size="small"
                onClick={handleClose}
                aria-label="Close PTZ"
              >
                <Close size={16} />
              </IconButton>
            </Box>
            <Box sx={{ p: 1.5 }}>
              <Box
                sx={{
                  display: "grid",
                  gridTemplateColumns: "repeat(3, 40px)",
                  gridTemplateRows: "repeat(3, 40px)",
                  gap: 0.5,
                  justifyContent: "center",
                }}
              >
                <Box />
                <HoldButton
                  label={DIRECTIONS[0].label}
                  icon={DIRECTIONS[0].icon}
                  handlers={holdProps(DIRECTIONS[0].move)}
                  bordered
                  disabled={zoomOnly}
                />
                <Box />
                <HoldButton
                  label={DIRECTIONS[1].label}
                  icon={DIRECTIONS[1].icon}
                  handlers={holdProps(DIRECTIONS[1].move)}
                  bordered
                  disabled={zoomOnly}
                />
                <Tooltip title="Home">
                  <IconButton
                    aria-label="Home"
                    onClick={() => home.mutate()}
                    sx={{ border: 1, borderColor: "divider" }}
                  >
                    <Home size={18} />
                  </IconButton>
                </Tooltip>
                <HoldButton
                  label={DIRECTIONS[2].label}
                  icon={DIRECTIONS[2].icon}
                  handlers={holdProps(DIRECTIONS[2].move)}
                  bordered
                  disabled={zoomOnly}
                />
                <Box />
                <HoldButton
                  label={DIRECTIONS[3].label}
                  icon={DIRECTIONS[3].icon}
                  handlers={holdProps(DIRECTIONS[3].move)}
                  bordered
                  disabled={zoomOnly}
                />
                <Box />
              </Box>
              <Stack
                direction="row"
                spacing={1}
                justifyContent="center"
                sx={{ mt: 1 }}
              >
                <HoldButton
                  label="Zoom out"
                  icon={<ZoomOut size={18} />}
                  handlers={holdProps({ zoom: -SPEED })}
                />
                <HoldButton
                  label="Zoom in"
                  icon={<ZoomIn size={18} />}
                  handlers={holdProps({ zoom: SPEED })}
                />
              </Stack>
              {zoomOnly && <ZoomOnlyNote />}
              {presetList.length > 0 && (
                <TextField
                  select
                  fullWidth
                  size="small"
                  label="Go to preset"
                  value=""
                  onChange={(e) => gotoPreset.mutate(e.target.value)}
                  sx={{ mt: 1.5 }}
                >
                  {presetList.map((preset) => (
                    <MenuItem key={preset.token} value={preset.token}>
                      {preset.name || preset.token}
                    </MenuItem>
                  ))}
                </TextField>
              )}
              {error ? (
                <Typography
                  variant="caption"
                  color="error"
                  sx={{ display: "block", mt: 1 }}
                >
                  {error.response?.data?.error ||
                    "The camera rejected the PTZ command."}
                </Typography>
              ) : null}
            </Box>
          </Card>
        </Portal>
      )}
    </>
  );
}
