import { Renew, VideoOff } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { useEffect, useRef } from "react";

import { CODEC_MISMATCH_MESSAGE, isCodecMismatchError } from "lib/streamUtils";

export const LIVE_STREAM_RETRY_DELAYS_MS = [3000, 6000, 12000, 15000] as const;
export const LIVE_BACKEND_RETRY_DELAYS_MS = [
  5000, 15000, 30000, 60000,
] as const;

const RAW_TRANSPORT_STATUSES = new Set([
  "rtc",
  "mse",
  "hls",
  "mp4",
  "mjpeg",
  "loading",
  "reconnecting",
]);

export function formatUnavailableStatusLabel({
  isCameraOff,
  isCameraFailed,
  isDisconnected,
  rawStatus,
}: {
  isCameraOff: boolean;
  isCameraFailed: boolean;
  isDisconnected: boolean;
  rawStatus?: string | null;
}): string {
  if (isCameraOff) {
    return "Camera is Off";
  }
  if (isCameraFailed) {
    return rawStatus?.trim() || "Camera Failed";
  }
  if (isDisconnected) {
    return "Camera Disconnected";
  }
  const trimmed = rawStatus?.trim() || "";
  if (!trimmed || RAW_TRANSPORT_STATUSES.has(trimmed.toLowerCase())) {
    return "Stream Unavailable";
  }
  if (isCodecMismatchError(trimmed)) {
    return CODEC_MISMATCH_MESSAGE;
  }
  return trimmed;
}

export function useStreamAutoRetry({
  active,
  delaysMs = LIVE_STREAM_RETRY_DELAYS_MS,
  onRetry,
}: {
  active: boolean;
  delaysMs?: readonly number[];
  onRetry?: () => void;
}) {
  const attemptRef = useRef(0);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const onRetryRef = useRef(onRetry);
  onRetryRef.current = onRetry;

  useEffect(() => {
    const clearPending = () => {
      if (timerRef.current !== null) {
        clearTimeout(timerRef.current);
        timerRef.current = null;
      }
    };

    if (!active || !onRetryRef.current) {
      attemptRef.current = 0;
      clearPending();
      return undefined;
    }

    const scheduleNext = () => {
      clearPending();
      if (typeof document !== "undefined" && document.hidden) {
        return;
      }
      const idx = Math.min(
        attemptRef.current,
        Math.max(0, delaysMs.length - 1),
      );
      const delay = delaysMs[idx] ?? 5000;
      timerRef.current = setTimeout(() => {
        timerRef.current = null;
        attemptRef.current += 1;
        onRetryRef.current?.();
        scheduleNext();
      }, delay);
    };

    const handleVisibilityChange = () => {
      if (typeof document === "undefined") {
        return;
      }
      if (document.hidden) {
        clearPending();
      } else if (timerRef.current === null) {
        scheduleNext();
      }
    };

    scheduleNext();
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", handleVisibilityChange);
    }

    return () => {
      clearPending();
      if (typeof document !== "undefined") {
        document.removeEventListener(
          "visibilitychange",
          handleVisibilityChange,
        );
      }
    };
  }, [active, delaysMs]);
}

export interface LiveUnavailableOverlayProps {
  isCameraOff: boolean;
  isCameraFailed: boolean;
  isDisconnected: boolean;
  rawStatus?: string | null;
  retrying?: boolean;
  autoRetrying?: boolean;
  onRetry?: () => void;
}

export function LiveUnavailableOverlay({
  isCameraOff,
  isCameraFailed,
  isDisconnected,
  rawStatus,
  retrying = false,
  autoRetrying = false,
  onRetry,
}: LiveUnavailableOverlayProps) {
  const theme = useTheme();
  const label = formatUnavailableStatusLabel({
    isCameraOff,
    isCameraFailed,
    isDisconnected,
    rawStatus,
  });

  return (
    <Box
      data-testid="live-player-unavailable-overlay"
      sx={{
        position: "absolute",
        inset: 0,
        zIndex: 2,
        backgroundColor: theme.palette.background.default,
        display: "flex",
        flexDirection: "column",
        alignItems: "center",
        justifyContent: "center",
        gap: 0.75,
        px: 1.5,
        py: 1,
        textAlign: "center",
      }}
    >
      <VideoOff
        size={34}
        style={{
          color: theme.palette.text.secondary,
          opacity: 0.55,
          flexShrink: 0,
        }}
      />
      <Typography
        variant="body2"
        sx={{
          color: theme.palette.text.secondary,
          fontSize: "0.8rem",
          fontWeight: 600,
          lineHeight: 1.25,
          maxWidth: "90%",
          wordBreak: "break-word",
        }}
      >
        {label}
      </Typography>
      {!isCameraOff && (autoRetrying || retrying) && (
        <Typography
          variant="caption"
          sx={{
            color: theme.palette.text.secondary,
            opacity: 0.7,
            fontSize: "0.68rem",
          }}
        >
          {retrying ? "Retrying stream..." : "Retrying automatically..."}
        </Typography>
      )}
      {!isCameraOff && onRetry && (
        <Button
          size="small"
          variant="outlined"
          color="primary"
          disabled={retrying}
          startIcon={
            retrying ? (
              <CircularProgress size={13} color="inherit" />
            ) : (
              <Renew size={14} />
            )
          }
          onMouseDown={(e) => e.stopPropagation()}
          onTouchStart={(e) => e.stopPropagation()}
          onDoubleClick={(e) => e.stopPropagation()}
          onClick={(e) => {
            e.stopPropagation();
            onRetry();
          }}
          data-testid="live-player-retry-overlay-button"
          sx={{
            mt: 0.25,
            py: 0.25,
            px: 1.25,
            minHeight: 26,
            fontSize: "0.72rem",
            textTransform: "none",
          }}
        >
          {retrying ? "Retrying..." : "Retry"}
        </Button>
      )}
    </Box>
  );
}
