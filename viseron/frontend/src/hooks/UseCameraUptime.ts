import { useCallback, useEffect, useMemo, useReducer, useRef } from "react";

interface UptimeData {
  connectedSince: number | null;
  uptime: string;
  isConnected: boolean;
}

interface UptimeState {
  connectedSince: number | null;
  uptime: string;
}

type UptimeAction =
  | { type: "CONNECT"; timestamp: number }
  | { type: "DISCONNECT" }
  | { type: "UPDATE_UPTIME"; uptime: string };

const LEGACY_STORAGE_PREFIX = "camera_uptime_";

function removeLegacyStoredUptime(storageKey: string): void {
  try {
    localStorage.removeItem(storageKey);
  } catch {
    // Ignore storage access errors in restricted environments
  }
}

function resolveConnectedSinceMs(connectedSince?: number | null): number | null {
  if (
    typeof connectedSince === "number" &&
    Number.isFinite(connectedSince) &&
    connectedSince > 0
  ) {
    return Math.round(connectedSince * 1000);
  }
  return null;
}

function uptimeReducer(state: UptimeState, action: UptimeAction): UptimeState {
  switch (action.type) {
    case "CONNECT":
      return {
        ...state,
        connectedSince: action.timestamp,
      };
    case "DISCONNECT":
      return {
        ...state,
        connectedSince: null,
        uptime: "--:--:--",
      };
    case "UPDATE_UPTIME":
      return {
        ...state,
        uptime: action.uptime,
      };
    default:
      return state;
  }
}

export function useCameraUptime(
  cameraIdentifier: string,
  isConnected: boolean,
  serverConnectedSince?: number | null,
): UptimeData {
  const legacyStorageKey = useMemo(
    () => `${LEGACY_STORAGE_PREFIX}${cameraIdentifier}`,
    [cameraIdentifier],
  );
  const connectedSinceRef = useRef<number | null>(null);

  const [state, dispatch] = useReducer(uptimeReducer, {
    connectedSince: null,
    uptime: "--:--:--",
  });

  // Derive uptime start from authoritative backend timestamp (never restore stale localStorage)
  useEffect(() => {
    removeLegacyStoredUptime(legacyStorageKey);

    if (!isConnected) {
      connectedSinceRef.current = null;
      dispatch({ type: "DISCONNECT" });
      return;
    }

    const serverTimestampMs = resolveConnectedSinceMs(serverConnectedSince);
    const nextTimestamp =
      serverTimestampMs ?? connectedSinceRef.current ?? Date.now();
    connectedSinceRef.current = nextTimestamp;
    dispatch({ type: "CONNECT", timestamp: nextTimestamp });
  }, [isConnected, legacyStorageKey, serverConnectedSince]);

  // Format uptime display
  const formatUptime = useCallback((startTime: number): string => {
    const now = Date.now();
    const diff = Math.max(0, now - startTime);

    const seconds = Math.floor(diff / 1000);
    const minutes = Math.floor(seconds / 60);
    const hours = Math.floor(minutes / 60);
    const days = Math.floor(hours / 24);

    if (days > 0) {
      return `${days}d ${hours % 24}h ${minutes % 60}m`;
    }
    if (hours > 0) {
      return `${hours}h ${minutes % 60}m ${seconds % 60}s`;
    }
    if (minutes > 0) {
      return `${minutes}m ${seconds % 60}s`;
    }
    return `${seconds}s`;
  }, []);

  // Update uptime display every second when connected
  useEffect(() => {
    if (!state.connectedSince || !isConnected) {
      return undefined;
    }

    const updateUptime = () => {
      // Double check if still connected before updating
      if (!isConnected) {
        return;
      }
      dispatch({
        type: "UPDATE_UPTIME",
        uptime: formatUptime(state.connectedSince!),
      });
    };

    // Update immediately
    updateUptime();

    // Update every second
    const interval = setInterval(updateUptime, 1000);

    return () => clearInterval(interval);
  }, [state.connectedSince, isConnected, formatUptime]);

  // Reset uptime when disconnected
  const displayUptime = useMemo(() => {
    if (!state.connectedSince || !isConnected) {
      return "--:--:--";
    }
    return state.uptime;
  }, [state.connectedSince, isConnected, state.uptime]);

  return {
    connectedSince: state.connectedSince,
    uptime: displayUptime,
    isConnected,
  };
}
