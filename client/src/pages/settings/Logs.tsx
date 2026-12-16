import {
  ArrowDown,
  ArrowUp,
  Camera,
  Copy,
  FilterEdit,
  FilterRemove,
  PlayFilledAlt,
  Search,
  StopFilledAlt,
} from "@carbon/icons-react";
import {
  Box,
  Button,
  Chip,
  CircularProgress,
  Container,
  Fab,
  FormControl,
  FormControlLabel,
  InputAdornment,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Stack,
  Switch,
  TextField,
  Tooltip,
  Typography,
} from "@mui/material";
import { useTheme } from "@mui/material/styles";
import { useVirtualizer } from "@tanstack/react-virtual";
import { useEffect, useMemo, useRef, useState } from "react";

import { Loading } from "components/loading/Loading";
import { useTitle } from "hooks/UseTitle";
import { useToast } from "hooks/UseToast";
import { useCamerasAll } from "lib/api/cameras";
import { LogEntry, useLogs } from "lib/api/logger";
import {
  getDayjsFromUnixTimestamp,
  getDisplayDateStringFromDayjs,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";

type CameraOption = {
  identifier: string;
  name: string;
};

type EventCategory =
  "detection" | "motion" | "lifecycle" | "status" | "recording" | "system";

const EVENT_CATEGORIES = [
  { value: "", label: "All Events" },
  { value: "detection", label: "Object Detections" },
  { value: "motion", label: "Motion Events" },
  { value: "lifecycle", label: "Camera Lifecycle & Updates" },
  { value: "status", label: "Connection Status" },
  { value: "recording", label: "Recordings & Snapshots" },
];

const LOG_LEVELS = [
  { value: "", label: "All Levels" },
  { value: "critical", label: "CRITICAL" },
  { value: "error", label: "ERROR" },
  { value: "warning", label: "WARNING" },
  { value: "info", label: "INFO" },
  { value: "debug", label: "DEBUG" },
];

const EVENT_BADGE_MAP: Record<
  EventCategory,
  {
    label: string;
    color: "success" | "warning" | "info" | "primary" | "secondary" | "default";
  }
> = {
  detection: { label: "DETECTION", color: "success" },
  motion: { label: "MOTION", color: "warning" },
  lifecycle: { label: "CAMERA UPDATE", color: "info" },
  status: { label: "STATUS", color: "primary" },
  recording: { label: "RECORDING", color: "secondary" },
  system: { label: "SYSTEM", color: "default" },
};

const levelColor = (level?: string) => {
  switch (level) {
    case "critical":
    case "error":
      return "error";
    case "warning":
      return "warning";
    case "info":
      return "info";
    case "debug":
      return "secondary";
    default:
      return "default";
  }
};

const levelBgColor = (level?: string) => {
  switch (level) {
    case "critical":
      return "background.paper";
    case "error":
      return "rgba(211, 47, 47, 0.08)";
    case "warning":
      return "rgba(237, 108, 2, 0.06)";
    case "info":
      return "rgba(2, 136, 209, 0.04)";
    case "debug":
      return "rgba(156, 39, 176, 0.04)";
    default:
      return "transparent";
  }
};

const cleanAnsi = (text?: string): string => {
  if (!text) return "";
  // eslint-disable-next-line no-control-regex
  return text.replace(/\x1b\[[0-9;]*[a-zA-Z]/g, "");
};

const isCodeOrTraceback = (msg?: string): boolean => {
  if (!msg) return false;
  return (
    /(?:Traceback\s*\(most recent call last\):|^\s*File\s+"[^"]+",\s+line\s+\d+|\b[A-Za-z0-9_]+(?:Error|Exception):|\bDid you forget to import\b|\[Command\]|ffmpeg.*\.exe)/i.test(
      msg,
    ) ||
    /^\s*(?:if\s+.*:|self\.[A-Za-z_]|def\s+[A-Za-z_]|class\s+[A-Za-z_]|return\b|import\s+[A-Za-z_]|from\s+[A-Za-z_.]+\s+import\b)/.test(
      msg,
    )
  );
};

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function matchesIdentifierBoundary(text: string, identifier: string): boolean {
  if (!text || !identifier) return false;
  const pattern = new RegExp(
    `(^|[^a-z0-9_])${escapeRegExp(identifier.toLowerCase())}([^a-z0-9_]|$)`,
    "i",
  );
  return pattern.test(text);
}

function matchesCamera(
  entry: LogEntry,
  cleanedMessage: string,
  camera: CameraOption,
): boolean {
  const loggerName = entry.name || "";
  if (matchesIdentifierBoundary(loggerName, camera.identifier)) {
    return true;
  }
  if (matchesIdentifierBoundary(cleanedMessage, camera.identifier)) {
    return true;
  }
  if (camera.name) {
    const camNameLower = camera.name.toLowerCase();
    if (
      cleanedMessage.toLowerCase().includes(camNameLower) ||
      loggerName.toLowerCase().includes(camNameLower)
    ) {
      return true;
    }
  }
  return false;
}

function resolveCameraSource(
  entry: LogEntry,
  cameraList: CameraOption[],
): CameraOption | undefined {
  const loggerName = entry.name || "";
  if (!loggerName) return undefined;
  return cameraList.find(
    (cam) =>
      matchesIdentifierBoundary(loggerName, cam.identifier) ||
      (cam.name && loggerName.toLowerCase().includes(cam.name.toLowerCase())),
  );
}

function isCameraLog(
  entry: LogEntry,
  cleanedMessage: string,
  cameraList: CameraOption[],
): boolean {
  const nameLower = (entry.name || "").toLowerCase();
  const msgLower = cleanedMessage.toLowerCase();

  if (cameraList.some((cam) => matchesCamera(entry, cleanedMessage, cam))) {
    return true;
  }

  return (
    nameLower.includes("camera") ||
    nameLower.includes("ffmpeg") ||
    nameLower.includes("gstreamer") ||
    nameLower.includes("go2rtc") ||
    nameLower.includes("recorder") ||
    nameLower.includes("motion_detector") ||
    nameLower.includes("object_detector") ||
    nameLower.includes("face_recognition") ||
    nameLower.includes("license_plate") ||
    msgLower.includes("rtsp://")
  );
}

function inferEventCategory(
  entry: LogEntry,
  cleanedMessage: string,
): EventCategory {
  const lowerMsg = cleanedMessage.toLowerCase();
  const lowerName = (entry.name || "").toLowerCase();

  if (
    lowerMsg.includes("object detected") ||
    lowerMsg.includes("objects detected") ||
    lowerMsg.includes("plate detected") ||
    lowerMsg.includes("face") ||
    lowerName.includes("object_detector") ||
    lowerName.includes("face_recognition") ||
    lowerName.includes("license_plate")
  ) {
    return "detection";
  }
  if (
    lowerMsg.includes("motion detected") ||
    lowerMsg.includes("motion stopped") ||
    lowerName.includes("motion_detector")
  ) {
    return "motion";
  }
  if (
    lowerMsg.includes("recording") ||
    lowerMsg.includes("snapshot") ||
    lowerName.includes("recorder")
  ) {
    return "recording";
  }
  if (
    lowerMsg.includes("connected") ||
    lowerMsg.includes("disconnected") ||
    lowerMsg.includes("online") ||
    lowerMsg.includes("offline") ||
    lowerMsg.includes("connection refused")
  ) {
    return "status";
  }
  if (
    lowerMsg.includes("camera_added") ||
    lowerMsg.includes("added camera") ||
    lowerMsg.includes("registered with") ||
    lowerMsg.includes("restarting camera") ||
    lowerMsg.includes("starting camera")
  ) {
    return "lifecycle";
  }
  return "system";
}

function formatLogTimestamp(timestamp_unix_ms: number): string | number {
  const d = getDayjsFromUnixTimestamp(timestamp_unix_ms);
  if (!d.isValid()) return timestamp_unix_ms;
  return `${getDisplayDateStringFromDayjs(d)} ${getTimeStringFromDayjs(d)}`;
}

function LogHeader() {
  return (
    <Box
      sx={{
        display: { xs: "none", md: "grid" },
        gridTemplateColumns: "145px 75px 210px 130px minmax(0, 1fr)",
        gap: 1.5,
        px: 2,
        py: 1,

        position: "sticky",
        top: 0,
        zIndex: 10,

        backgroundColor: "background.paper",
        borderBottom: "1px solid",
        borderColor: "divider",

        fontSize: 11,
        fontWeight: 700,
        color: "text.secondary",
        textTransform: "uppercase",
      }}
    >
      <Box>TIMESTAMP</Box>
      <Box>LEVEL</Box>
      <Box>CAMERA / SOURCE</Box>
      <Box>EVENT TYPE</Box>
      <Box>MESSAGE</Box>
    </Box>
  );
}

function LogLine({
  entry,
  cameraList,
}: {
  entry: LogEntry;
  cameraList: CameraOption[];
}) {
  const theme = useTheme();

  const formattedTimestamp = entry.timestamp_unix_ms
    ? formatLogTimestamp(entry.timestamp_unix_ms)
    : null;

  const messageText = cleanAnsi(entry.message || entry.raw || "");
  const matchedCamera = resolveCameraSource(entry, cameraList);
  const sourceLabel = matchedCamera?.name || entry.name || "System";
  const eventCategory = inferEventCategory(entry, messageText);
  const eventBadge = EVENT_BADGE_MAP[eventCategory];

  return (
    <Box
      sx={{
        display: {
          xs: "flex",
          md: "grid",
        },
        flexDirection: {
          xs: "column",
        },
        gridTemplateColumns: {
          md: "145px 75px 210px 130px minmax(0, 1fr)",
        },
        gap: {
          xs: 0.5,
          md: 1.5,
        },
        p: 1,
        px: 2,
        borderBottom: "1px solid",
        borderColor: "divider",
        fontFamily: "monospace",
        fontSize: 12.5,
        backgroundColor: levelBgColor(entry.level),
        alignItems: "center",
        "&:hover": {
          backgroundColor: "action.hover",
        },
      }}
    >
      {/* Timestamp */}
      <Box
        sx={{
          color: "text.secondary",
          whiteSpace: "nowrap",
          fontSize: 11.5,
        }}
      >
        {formattedTimestamp}
      </Box>

      {/* Level */}
      <Box>
        {entry.level && (
          <Chip
            label={entry.level.toUpperCase()}
            size="small"
            color={levelColor(entry.level) as any}
            sx={{
              height: 18,
              fontSize: 10,
              fontWeight: 700,
              minWidth: 52,
            }}
          />
        )}
      </Box>

      {/* Camera / Source */}
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          gap: 0.75,
          color: matchedCamera ? "primary.main" : "text.primary",
          overflow: "hidden",
          textOverflow: "ellipsis",
          whiteSpace: {
            xs: "normal",
            md: "nowrap",
          },
          fontWeight: 600,
          fontSize: 12,
        }}
        title={entry.name || sourceLabel}
      >
        {matchedCamera && <Camera size={14} style={{ flexShrink: 0 }} />}
        <Typography
          variant="caption"
          noWrap
          sx={{ fontWeight: 600, fontSize: 12 }}
        >
          {sourceLabel}
        </Typography>
      </Box>

      {/* Event Type Badge */}
      <Box>
        <Chip
          label={eventBadge.label}
          size="small"
          color={eventBadge.color}
          variant="outlined"
          sx={{
            height: 18,
            fontSize: 9.5,
            fontWeight: 700,
            textTransform: "uppercase",
          }}
        />
      </Box>

      {/* Message */}
      <Box
        sx={{
          color: entry.unparsed
            ? theme.palette.text.secondary
            : theme.palette.text.primary,
          minWidth: 0,
          wordBreak: "break-word",
          overflowWrap: "anywhere",
          whiteSpace: "pre-wrap",
        }}
      >
        {messageText}
      </Box>
    </Box>
  );
}

function Logs() {
  "use no memo";

  useTitle("Logs");
  const toast = useToast();
  const theme = useTheme();
  const autoScrollRef = useRef<HTMLDivElement>(null);

  const [search, setSearch] = useState<string>("");
  const [appliedSearch, setAppliedSearch] = useState<string>("");
  const [level, setLevel] = useState<string>("");
  const [selectedCamera, setSelectedCamera] = useState<string>("");
  const [selectedCategory, setSelectedCategory] = useState<string>("");
  const [cameraOnly, setCameraOnly] = useState<boolean>(false);
  const [hideTracebacks, setHideTracebacks] = useState<boolean>(true);
  const [autoRefresh, setAutoRefresh] = useState<boolean>(false);
  const [liveRefresh, setLiveRefresh] = useState<boolean>(false);
  const hasInitialLoadCompleted = useRef(false);

  const { combinedData: allCameras } = useCamerasAll();

  const {
    data: logsData,
    isLoading,
    refetch,
  } = useLogs(undefined, appliedSearch || null, level || null, {
    refetchOnWindowFocus: false,
    placeholderData: (previousData) => previousData,
  });

  const cameraList = useMemo<CameraOption[]>(() => {
    const map = new Map<string, string>();
    Object.entries(allCameras).forEach(([identifier, cam]) => {
      const camId = cam?.identifier || identifier;
      const displayName = cam?.name || camId;
      map.set(camId, displayName);
    });

    return Array.from(map.entries())
      .map(([identifier, name]) => ({ identifier, name }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [allCameras]);

  const displayLogs = useMemo(() => {
    if (!logsData?.logs) return [];

    const trimmedSearch = search.trim().toLowerCase();
    const selectedCamObj = selectedCamera
      ? cameraList.find((c) => c.identifier === selectedCamera)
      : undefined;

    return logsData.logs.filter((entry) => {
      const rawMessage = entry.message || entry.raw || "";
      const cleanedMessage = cleanAnsi(rawMessage);

      if (
        hideTracebacks &&
        (entry.unparsed || isCodeOrTraceback(cleanedMessage))
      ) {
        return false;
      }

      if (level && entry.level !== level) {
        return false;
      }

      if (cameraOnly && !isCameraLog(entry, cleanedMessage, cameraList)) {
        return false;
      }

      if (selectedCamera) {
        const targetCam = selectedCamObj ?? {
          identifier: selectedCamera,
          name: selectedCamera,
        };
        if (!matchesCamera(entry, cleanedMessage, targetCam)) {
          return false;
        }
      }

      if (
        selectedCategory &&
        inferEventCategory(entry, cleanedMessage) !== selectedCategory
      ) {
        return false;
      }

      if (trimmedSearch) {
        const searchable =
          `${entry.name || ""} ${cleanedMessage} ${cleanAnsi(entry.raw)}`.toLowerCase();
        if (!searchable.includes(trimmedSearch)) {
          return false;
        }
      }

      return true;
    });
  }, [
    logsData,
    search,
    level,
    cameraOnly,
    selectedCamera,
    selectedCategory,
    hideTracebacks,
    cameraList,
  ]);

  // see https://github.com/TanStack/virtual/issues/1119 = no solution yet :(
  // eslint-disable-next-line react-hooks/incompatible-library -- opted out of memoization via "use no memo"
  const rowVirtualizer = useVirtualizer({
    count: displayLogs.length,
    getScrollElement: () => autoScrollRef.current,
    estimateSize: () => 36,
    overscan: 15,
    useFlushSync: false,
  });

  const handleApplyFilters = () => {
    const trimmed = search.trim();
    if (trimmed === appliedSearch) {
      refetch();
    } else {
      setAppliedSearch(trimmed);
    }
  };

  const handleClearFilters = () => {
    setSearch("");
    setAppliedSearch("");
    setLevel("");
    setSelectedCamera("");
    setSelectedCategory("");
    setCameraOnly(false);
    setHideTracebacks(true);
  };

  const handleKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") {
      handleApplyFilters();
    }
  };

  const toggleAutoRefresh = () => {
    setAutoRefresh((prev) => !prev);
  };

  // Non-overlapping polling loop: waits until previous refetch settles before scheduling next
  useEffect(() => {
    if (!liveRefresh && !autoRefresh) {
      return undefined;
    }

    let cancelled = false;
    let timerId: number | null = null;
    const pollIntervalMs = liveRefresh ? 1000 : 3000;

    const schedulePoll = () => {
      timerId = window.setTimeout(async () => {
        if (cancelled) return;
        try {
          await refetch();
        } finally {
          if (!cancelled) {
            schedulePoll();
          }
        }
      }, pollIntervalMs);
    };

    schedulePoll();

    return () => {
      cancelled = true;
      if (timerId !== null) {
        window.clearTimeout(timerId);
      }
    };
  }, [liveRefresh, autoRefresh, refetch]);

  if (!isLoading && !hasInitialLoadCompleted.current) {
    hasInitialLoadCompleted.current = true;
  }

  if (isLoading && !hasInitialLoadCompleted.current) {
    return <Loading text="Loading System Logs" />;
  }

  const scrollToTop = () => {
    if (!displayLogs.length) return;
    rowVirtualizer.scrollToIndex(0, {
      align: "start",
      behavior: "auto",
    });
  };

  const scrollToBottom = () => {
    if (!displayLogs.length) return;

    rowVirtualizer.scrollToIndex(displayLogs.length - 1, {
      align: "end",
      behavior: "auto",
    });
  };

  const handleCopyLogs = async () => {
    if (!displayLogs.length) return;

    const text = displayLogs
      .map((entry) => {
        const timestamp = entry.timestamp_unix_ms
          ? formatLogTimestamp(entry.timestamp_unix_ms)
          : "";

        const log_level = entry.level?.toUpperCase() ?? "";
        const source =
          resolveCameraSource(entry, cameraList)?.name || entry.name || "";
        const message = cleanAnsi(entry.message || entry.raw || "");

        return `[${timestamp}] [${log_level}] [${source}] ${message}`;
      })
      .join("\n");

    try {
      await navigator.clipboard.writeText(text);
      toast.success("Successfully copied current logs");
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      toast.error(
        message ? `Failed to copy logs: ${message}` : "Failed to copy logs",
      );
    }
  };

  return (
    <Container
      maxWidth={false}
      sx={{
        paddingX: { xs: 1, md: 2 },
        paddingY: 0.5,

        height: `calc(
          99.5dvh -
          var(--header-height, ${theme.headerHeight}px) -
          ${theme.headerMargin}
        )`,

        display: "flex",
        flexDirection: "column",
        minHeight: 0,
      }}
    >
      <Paper variant="outlined" sx={{ p: 2.5, mb: 1, flexShrink: 0 }}>
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            flexWrap: "wrap",
            gap: 1.5,
            mb: 2,
          }}
        >
          <Box>
            <Typography variant="h6">System Logs</Typography>
            <Typography variant="caption" color="text.secondary">
              Real-time surveillance events, object detections, motion triggers,
              and system diagnostics.
            </Typography>
          </Box>

          <Stack
            direction="row"
            alignItems="center"
            spacing={2}
            flexWrap="wrap"
            useFlexGap
          >
            <Stack direction="row" alignItems="center" spacing={1}>
              <Typography
                variant="body2"
                sx={{
                  fontWeight: !cameraOnly ? 700 : 500,
                  color: !cameraOnly ? "primary.main" : "text.secondary",
                }}
              >
                Show all logs
              </Typography>
              <Switch
                checked={cameraOnly}
                onChange={(e) => setCameraOnly(e.target.checked)}
                color="primary"
                size="small"
                slotProps={{
                  input: {
                    "aria-label": "Toggle Show all logs or Camera only",
                  },
                }}
              />
              <Typography
                variant="body2"
                sx={{
                  fontWeight: cameraOnly ? 700 : 500,
                  color: cameraOnly ? "primary.main" : "text.secondary",
                }}
              >
                Camera only
              </Typography>
            </Stack>

            <FormControlLabel
              control={
                <Switch
                  checked={hideTracebacks}
                  onChange={(e) => setHideTracebacks(e.target.checked)}
                  color="primary"
                  size="small"
                />
              }
              label="Hide tracebacks"
            />

            <FormControlLabel
              control={
                <Switch
                  checked={liveRefresh}
                  onChange={(e) => setLiveRefresh(e.target.checked)}
                  color="success"
                  size="small"
                />
              }
              label="Live Refresh"
            />
          </Stack>
        </Box>

        <Stack gap={1.5}>
          <Box
            sx={{
              display: "flex",
              flexWrap: "wrap",
              gap: 1.5,
              alignItems: "center",
            }}
          >
            {/* Camera Filter */}
            <FormControl
              size="small"
              sx={{
                minWidth: { xs: "100%", sm: 200 },
              }}
            >
              <InputLabel id="logs-camera-label" shrink>
                Camera
              </InputLabel>
              <Select
                labelId="logs-camera-label"
                id="logs-camera-select"
                value={selectedCamera}
                label="Camera"
                onChange={(e) => setSelectedCamera(e.target.value)}
                displayEmpty
                renderValue={(val) =>
                  val
                    ? (cameraList.find((cam) => cam.identifier === val)?.name ??
                      val)
                    : "All Cameras"
                }
              >
                <MenuItem value="">All Cameras</MenuItem>
                {cameraList.map((cam) => (
                  <MenuItem key={cam.identifier} value={cam.identifier}>
                    {cam.name}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            {/* Level */}
            <FormControl
              size="small"
              sx={{
                minWidth: { xs: "100%", sm: 145 },
              }}
            >
              <InputLabel id="logs-level-label" shrink>
                Level
              </InputLabel>
              <Select
                labelId="logs-level-label"
                id="logs-level-select"
                value={level}
                label="Level"
                onChange={(e) => setLevel(e.target.value)}
                displayEmpty
                renderValue={(val) =>
                  LOG_LEVELS.find((l) => l.value === val)?.label || "All Levels"
                }
              >
                {LOG_LEVELS.map((opt) => (
                  <MenuItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            {/* Event Category */}
            <FormControl
              size="small"
              sx={{
                minWidth: { xs: "100%", sm: 210 },
              }}
            >
              <InputLabel id="logs-category-label" shrink>
                Event Category
              </InputLabel>
              <Select
                labelId="logs-category-label"
                id="logs-category-select"
                value={selectedCategory}
                label="Event Category"
                onChange={(e) => setSelectedCategory(e.target.value)}
                displayEmpty
                renderValue={(val) =>
                  EVENT_CATEGORIES.find((cat) => cat.value === val)?.label ||
                  "All Events"
                }
              >
                {EVENT_CATEGORIES.map((cat) => (
                  <MenuItem key={cat.value} value={cat.value}>
                    {cat.label}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            {/* Search */}
            <TextField
              label="Search"
              size="small"
              value={search}
              onChange={(e) => {
                const nextValue = e.target.value;
                setSearch(nextValue);
                if (nextValue.trim() === "" && appliedSearch !== "") {
                  setAppliedSearch("");
                }
              }}
              onKeyDown={handleKeyPress}
              placeholder="Search in logs... <Enter>"
              sx={{
                minWidth: { md: 220 },
                flex: {
                  xs: "0 0 100%",
                  md: 1,
                },
              }}
              InputProps={{
                startAdornment: (
                  <InputAdornment position="start">
                    <Search size={16} />
                  </InputAdornment>
                ),
              }}
            />
          </Box>

          <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
            <Button
              variant="contained"
              size="small"
              onClick={handleApplyFilters}
              startIcon={<FilterEdit size={16} />}
            >
              APPLY FILTERS
            </Button>

            <Button
              variant="contained"
              size="small"
              color="error"
              onClick={handleClearFilters}
              startIcon={<FilterRemove size={16} />}
            >
              CLEAR FILTERS
            </Button>

            {autoRefresh ? (
              <Button
                variant="contained"
                size="small"
                color="warning"
                onClick={toggleAutoRefresh}
                startIcon={<StopFilledAlt size={16} />}
              >
                STOP LIVE LOGGING
              </Button>
            ) : (
              <Button
                variant="contained"
                size="small"
                color="success"
                onClick={toggleAutoRefresh}
                startIcon={<PlayFilledAlt size={16} />}
              >
                START LIVE LOGGING
              </Button>
            )}
          </Stack>
        </Stack>
      </Paper>

      <Paper
        variant="outlined"
        sx={{
          overflow: "hidden",
          flex: 1,
          minHeight: 0,
          display: "flex",
          flexDirection: "column",
        }}
      >
        {isLoading ? (
          <Box
            display="flex"
            justifyContent="center"
            alignItems="center"
            sx={{
              flex: 1,
            }}
          >
            <CircularProgress enableTrackSlot />
          </Box>
        ) : logsData?.file_exists === false ? (
          <Box
            display="flex"
            justifyContent="center"
            alignItems="center"
            sx={{
              flex: 1,
            }}
          >
            <Typography>Log file not found.</Typography>
          </Box>
        ) : (
          <Box
            sx={{
              position: "relative",
              flex: 1,
              minHeight: 0,
              display: "flex",
              flexDirection: "column",
            }}
          >
            <Box
              ref={autoScrollRef}
              sx={{
                overflow: "auto",
                flex: 1,
                minHeight: 0,
              }}
              display={displayLogs.length === 0 ? "flex" : ""}
              justifyContent={displayLogs.length === 0 ? "center" : ""}
            >
              {displayLogs.length === 0 ? (
                <Box
                  display="flex"
                  justifyContent="center"
                  alignItems="center"
                  sx={{
                    flex: 1,
                  }}
                >
                  <Typography color="text.secondary" align="center">
                    No logs match the current filters
                  </Typography>
                </Box>
              ) : (
                <>
                  <LogHeader />

                  <Box
                    sx={{
                      height: `${rowVirtualizer.getTotalSize()}px`,
                      width: "100%",
                      position: "relative",
                    }}
                  >
                    {rowVirtualizer.getVirtualItems().map((virtualRow) => {
                      const entry = displayLogs[virtualRow.index];

                      if (!entry) {
                        return null;
                      }

                      return (
                        <Box
                          key={entry.id}
                          data-index={virtualRow.index}
                          ref={rowVirtualizer.measureElement}
                          sx={{
                            position: "absolute",
                            top: 0,
                            left: 0,
                            width: "100%",
                            transform: `translateY(${virtualRow.start}px)`,
                          }}
                        >
                          <LogLine entry={entry} cameraList={cameraList} />
                        </Box>
                      );
                    })}
                  </Box>
                </>
              )}
            </Box>
            {displayLogs.length !== 0 && (
              <Stack
                spacing={1}
                sx={{
                  position: "absolute",
                  right: 16,
                  bottom: 16,
                  zIndex: 10,
                }}
              >
                <Tooltip title="Copy current logs" placement="left">
                  <Fab
                    size="small"
                    color="secondary"
                    onClick={handleCopyLogs}
                    aria-label="copy current logs"
                  >
                    <Copy />
                  </Fab>
                </Tooltip>

                <Tooltip title="Go to top" placement="left">
                  <Fab
                    size="small"
                    color="primary"
                    onClick={scrollToTop}
                    aria-label="go to top"
                  >
                    <ArrowUp />
                  </Fab>
                </Tooltip>

                <Tooltip title="Go to bottom" placement="left">
                  <Fab
                    size="small"
                    color="primary"
                    onClick={scrollToBottom}
                    aria-label="go to bottom"
                  >
                    <ArrowDown />
                  </Fab>
                </Tooltip>
              </Stack>
            )}
          </Box>
        )}
      </Paper>
    </Container>
  );
}

export default Logs;
