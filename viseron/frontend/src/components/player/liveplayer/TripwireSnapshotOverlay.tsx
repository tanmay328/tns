import { Close } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Grow from "@mui/material/Grow";
import IconButton from "@mui/material/IconButton";
import Typography from "@mui/material/Typography";
import { useCallback, useContext, useEffect, useRef, useState } from "react";

import { usePlayerSettingsStore } from "components/player/UsePlayerSettingsStore";
import { ViseronContext } from "context/ViseronContext";
import { usePermissions } from "hooks/usePermissions";
import { BASE_PATH } from "lib/api/client";
import { subscribeEvent } from "lib/commands";
import {
  getDayjsFromUnixTimestamp,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";
import { PERMISSIONS } from "lib/permissions";
import type * as types from "lib/types";

export const TRIPWIRE_POPUP_AUTO_CLOSE_MS = 5000;
export const TRIPWIRE_POPUP_MAX_VISIBLE = 3;
// A burst can't grow memory without bound; the oldest unseen ones drop off.
export const TRIPWIRE_POPUP_MAX_QUEUE = 20;

export type TripwireCrossingPopup = {
  key: string;
  url: string;
  direction: "in" | "out" | null;
  crossedAt: number;
};

type CrossingEventData = {
  camera_identifier?: string;
  direction?: string | null;
  crossed_at?: number;
  snapshot_url?: string | null;
  filename?: string | null;
  seq?: number | null;
};

export function crossingFromEvent(
  cameraIdentifier: string,
  data: CrossingEventData | undefined,
): TripwireCrossingPopup | null {
  if (!data?.snapshot_url || data.camera_identifier !== cameraIdentifier) {
    return null;
  }
  const direction =
    data.direction === "in" || data.direction === "out" ? data.direction : null;
  return {
    key: data.filename ?? `${data.crossed_at}-${data.seq}`,
    url: data.snapshot_url.startsWith("/")
      ? `${BASE_PATH}${data.snapshot_url}`
      : `${BASE_PATH}/${data.snapshot_url}`,
    direction,
    crossedAt: data.crossed_at ?? Date.now() / 1000,
  };
}

const stopEvent = (e: React.SyntheticEvent) => e.stopPropagation();

function DirectionBadge({ direction }: { direction: "in" | "out" | null }) {
  if (!direction) return null;
  return (
    <Box
      component="span"
      sx={{
        px: 0.5,
        borderRadius: 0.5,
        fontSize: "0.65rem",
        fontWeight: 700,
        color: "#fff",
        bgcolor: direction === "in" ? "success.main" : "warning.main",
      }}
    >
      {direction.toUpperCase()}
    </Box>
  );
}

function SnapshotCard({
  crossing,
  paused,
  onClose,
  onOpen,
}: {
  crossing: TripwireCrossingPopup;
  paused: boolean;
  onClose: (key: string) => void;
  onOpen: (crossing: TripwireCrossingPopup) => void;
}) {
  const remaining = useRef(TRIPWIRE_POPUP_AUTO_CLOSE_MS);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (paused) return undefined;
    const started = Date.now();
    const timer = setTimeout(() => onClose(crossing.key), remaining.current);
    return () => {
      clearTimeout(timer);
      remaining.current = Math.max(
        0,
        remaining.current - (Date.now() - started),
      );
    };
  }, [paused, crossing.key, onClose]);

  return (
    <Grow in>
      <Box
        data-testid="tripwire-popup"
        sx={{
          position: "relative",
          width: "100%",
          bgcolor: "#000",
          borderRadius: 1,
          overflow: "hidden",
          boxShadow: 4,
          border: 1,
          borderColor: "rgba(255,255,255,0.25)",
          pointerEvents: "auto",
          cursor: "zoom-in",
        }}
        onClick={(e) => {
          e.stopPropagation();
          onOpen(crossing);
        }}
      >
        {failed ? (
          <Box
            sx={{
              aspectRatio: "16 / 9",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            <Typography variant="caption" color="grey.400">
              Snapshot unavailable
            </Typography>
          </Box>
        ) : (
          <Box
            component="img"
            src={crossing.url}
            alt={`Tripwire ${crossing.direction ?? ""} snapshot`}
            onError={() => setFailed(true)}
            draggable={false}
            sx={{
              display: "block",
              width: "100%",
              aspectRatio: "16 / 9",
              objectFit: "contain",
            }}
          />
        )}
        <Box
          sx={{
            position: "absolute",
            left: 0,
            right: 0,
            bottom: 0,
            display: "flex",
            alignItems: "center",
            gap: 0.5,
            px: 0.5,
            py: 0.25,
            bgcolor: "rgba(0,0,0,0.55)",
          }}
        >
          <DirectionBadge direction={crossing.direction} />
          <Typography
            variant="caption"
            sx={{ color: "#fff", fontSize: "0.65rem", lineHeight: 1.4 }}
          >
            {getTimeStringFromDayjs(
              getDayjsFromUnixTimestamp(crossing.crossedAt),
            )}
          </Typography>
        </Box>
        <IconButton
          size="small"
          aria-label="Close tripwire snapshot"
          onClick={(e) => {
            e.stopPropagation();
            onClose(crossing.key);
          }}
          sx={{
            position: "absolute",
            top: 2,
            right: 2,
            p: 0.25,
            color: "#fff",
            bgcolor: "rgba(0,0,0,0.55)",
            "&:hover": { bgcolor: "rgba(0,0,0,0.8)" },
          }}
        >
          <Close size={14} />
        </IconButton>
      </Box>
    </Grow>
  );
}

interface TripwireSnapshotOverlayProps {
  cameraIdentifier: string;
}

// Pop-ups for this camera's tripwire crossings, shown on its own live tile:
// the same evidence file Recordings lists, newest on top, each closing itself
// after a few seconds (paused while the mouse is over them).
export function TripwireSnapshotOverlay({
  cameraIdentifier,
}: TripwireSnapshotOverlayProps) {
  const { connection, connected } = useContext(ViseronContext);
  const { can } = usePermissions();
  const canAlerts = can(PERMISSIONS.liveAlerts);
  const enabled = usePlayerSettingsStore(
    (state) => state.tripwirePopupMap[cameraIdentifier] ?? true,
  );
  const [queue, setQueue] = useState<TripwireCrossingPopup[]>([]);
  const [expanded, setExpanded] = useState<TripwireCrossingPopup | null>(null);
  const [hovering, setHovering] = useState(false);

  useEffect(() => {
    if (!enabled || !canAlerts || !connection || !connected) {
      return undefined;
    }
    let cancelled = false;
    let unsubscribe: (() => Promise<void>) | null = null;
    subscribeEvent<types.Event>(
      connection,
      `${cameraIdentifier}/tripwire/crossing`,
      (event) => {
        // A hidden tab would pile up stale pop-ups for when the operator returns.
        if (typeof document !== "undefined" && document.hidden) return;
        const crossing = crossingFromEvent(
          cameraIdentifier,
          event.data as CrossingEventData,
        );
        if (!crossing) return;
        setQueue((current) =>
          [
            ...current.filter((item) => item.key !== crossing.key),
            crossing,
          ].slice(-TRIPWIRE_POPUP_MAX_QUEUE),
        );
      },
    )
      .then((unsub) => {
        if (cancelled) {
          unsub().catch(() => {});
        } else {
          unsubscribe = unsub;
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
      if (unsubscribe) unsubscribe().catch(() => {});
      // Turning pop-ups off (or losing the permission) drops what is showing.
      setQueue([]);
      setExpanded(null);
    };
  }, [cameraIdentifier, enabled, canAlerts, connection, connected]);

  const close = useCallback((key: string) => {
    setQueue((current) => current.filter((item) => item.key !== key));
  }, []);

  const closeExpanded = useCallback(() => {
    setExpanded((current) => {
      if (current) close(current.key);
      return null;
    });
  }, [close]);

  if (!enabled || !canAlerts || (queue.length === 0 && !expanded)) {
    return null;
  }

  const visible = queue.slice(-TRIPWIRE_POPUP_MAX_VISIBLE).reverse();
  const hiddenCount = queue.length - visible.length;
  const paused = hovering || expanded !== null;

  return (
    <Box
      data-testid="tripwire-popup-overlay"
      onMouseDown={stopEvent}
      onDoubleClick={stopEvent}
      onWheel={stopEvent}
      sx={{
        position: "absolute",
        inset: 0,
        zIndex: 5,
        pointerEvents: "none",
        overflow: "hidden",
      }}
    >
      <Box
        onMouseEnter={() => setHovering(true)}
        onMouseLeave={() => setHovering(false)}
        sx={{
          position: "absolute",
          top: 8,
          left: 8,
          width: "clamp(72px, 34%, 220px)",
          maxHeight: "calc(100% - 64px)",
          display: "flex",
          flexDirection: "column",
          gap: 0.5,
          overflow: "hidden",
        }}
      >
        {visible.map((crossing) => (
          <SnapshotCard
            key={crossing.key}
            crossing={crossing}
            paused={paused}
            onClose={close}
            onOpen={setExpanded}
          />
        ))}
        {hiddenCount > 0 && (
          <Chip
            size="small"
            label={`+${hiddenCount}`}
            title="Dismiss all tripwire snapshots"
            onClick={(e) => {
              e.stopPropagation();
              setQueue([]);
            }}
            sx={{
              alignSelf: "flex-start",
              pointerEvents: "auto",
              color: "#fff",
              bgcolor: "rgba(0,0,0,0.65)",
            }}
          />
        )}
      </Box>
      {expanded && (
        <Box
          data-testid="tripwire-popup-expanded"
          onClick={(e) => {
            e.stopPropagation();
            closeExpanded();
          }}
          sx={{
            position: "absolute",
            inset: 0,
            bgcolor: "rgba(0,0,0,0.85)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            pointerEvents: "auto",
            cursor: "zoom-out",
          }}
        >
          <Box
            component="img"
            src={expanded.url}
            alt="Tripwire snapshot"
            draggable={false}
            sx={{ maxWidth: "100%", maxHeight: "100%", objectFit: "contain" }}
          />
          <Box
            sx={{
              position: "absolute",
              left: 8,
              bottom: 8,
              display: "flex",
              gap: 0.5,
              alignItems: "center",
            }}
          >
            <DirectionBadge direction={expanded.direction} />
            <Typography variant="caption" sx={{ color: "#fff" }}>
              {getTimeStringFromDayjs(
                getDayjsFromUnixTimestamp(expanded.crossedAt),
              )}
            </Typography>
          </Box>
          <IconButton
            aria-label="Close enlarged tripwire snapshot"
            onClick={(e) => {
              e.stopPropagation();
              closeExpanded();
            }}
            sx={{
              position: "absolute",
              top: 8,
              right: 8,
              color: "#fff",
              bgcolor: "rgba(0,0,0,0.55)",
            }}
          >
            <Close size={18} />
          </IconButton>
        </Box>
      )}
    </Box>
  );
}
