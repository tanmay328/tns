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
import { useNVRs } from "lib/api/nvr";
import { useRooms } from "lib/api/rooms";
import { LogEntry, useLogs } from "lib/api/logger";
import {
  getDayjsFromUnixTimestamp,
  getDisplayDateStringFromDayjs,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";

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
  return text.replace(/\x1b\[[0-9;]*[a-zA-Z]/g, "").trim();
};

const isCodeOrTraceback = (msg?: string): boolean => {
  if (!msg) return false;
  return /(?:Traceback\s*\(most recent call last\):|^\s*File\s+"[^"]+",\s+line|\b[A-Za-z0-9_]+(?:Error|Exception):|^\s*(?:if|self\.|def|class|return|import|from)\b|\bDid you forget to import\b|\[Command\]|ffmpeg.*\.exe)/i.test(
    msg
  );
};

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
        gridTemplateColumns: "145px 75px 180px 140px minmax(0, 1fr)",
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

function LogLine({ entry }: { entry: LogEntry }) {
  const theme = useTheme();

  const formattedTimestamp = entry.timestamp_unix_ms
    ? formatLogTimestamp(entry.timestamp_unix_ms)
    : null;

  const rawMessage = entry.message || entry.raw || "";
  const messageText = cleanAnsi(rawMessage);

  // Category determination
  const lowerMsg = messageText.toLowerCase();
  let eventType = entry.event_type || "camera";
  if (!entry.event_type) {
    if (lowerMsg.includes("object detected") || lowerMsg.includes("plate detected") || lowerMsg.includes("face")) {
      eventType = "detection";
    } else if (lowerMsg.includes("motion detected") || lowerMsg.includes("motion stopped")) {
      eventType = "motion";
    } else if (lowerMsg.includes("camera_added") || lowerMsg.includes("added camera") || lowerMsg.includes("registered with")) {
      eventType = "lifecycle";
    } else if (lowerMsg.includes("connected") || lowerMsg.includes("disconnected") || lowerMsg.includes("online") || lowerMsg.includes("offline")) {
      eventType = "status";
    } else if (lowerMsg.includes("recording") || lowerMsg.includes("snapshot")) {
      eventType = "recording";
    }
  }

  const eventBadgeColor =
    eventType === "detection"
      ? "success"
      : eventType === "motion"
      ? "warning"
      : eventType === "lifecycle"
      ? "info"
      : eventType === "status"
      ? "primary"
      : eventType === "recording"
      ? "secondary"
      : "default";

  const eventLabel =
    eventType === "detection"
      ? "DETECTION"
      : eventType === "motion"
      ? "MOTION"
      : eventType === "lifecycle"
      ? "CAMERA UPDATE"
      : eventType === "status"
      ? "STATUS"
      : eventType === "recording"
      ? "RECORDING"
      : "SURVEILLANCE";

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
          md: "145px 75px 180px 140px minmax(0, 1fr)",
        },
        gap: {
          xs: 0.5,
          md: 1.5,
        },
        p: 1,
        px: 2,
        borderBottom: "1px solid",
        borderColor: "divider",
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
          fontFamily: "monospace",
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
          color: "primary.main",
          overflow: "hidden",
          textOverflow: "ellipsis",
          whiteSpace: "nowrap",
          fontWeight: 600,
          fontSize: 12,
        }}
        title={entry.name}
      >
        <Camera size={14} style={{ flexShrink: 0 }} />
        <Typography
          variant="caption"
          noWrap
          sx={{ fontWeight: 600, fontSize: 12 }}
        >
          {entry.camera_identifier || entry.name || "System"}
        </Typography>
      </Box>

      {/* Event Type Badge */}
      <Box>
        <Chip
          label={eventLabel}
          size="small"
          color={eventBadgeColor as any}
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
          color: theme.palette.text.primary,
          minWidth: 0,
          wordBreak: "break-word",
          overflowWrap: "anywhere",
          fontSize: 12.5,
        }}
      >
        {messageText}
      </Box>
    </Box>
  );
}

function Logs() {
  "use no memo";

  useTitle("Surveillance Logs");
  const toast = useToast();
  const theme = useTheme();
  const autoScrollRef = useRef<HTMLDivElement>(null);
  const intervalRef = useRef<number | null>(null);

  const [search, setSearch] = useState<string>("");
  const [selectedCamera, setSelectedCamera] = useState<string>("");
  const [selectedCategory, setSelectedCategory] = useState<string>("");
  const [selectedLevel, setSelectedLevel] = useState<string>("");
  const [cameraOnly, setCameraOnly] = useState<boolean>(false);
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [appliedSearch, setAppliedSearch] = useState<string>("");
  const hasInitialLoadCompleted = useRef(false);

  const { combinedData: allCameras } = useCamerasAll();
  const { data: nvrs = [] } = useNVRs();
  const { data: rooms = [] } = useRooms();

  const {
    data: logsData,
    isLoading,
    refetch,
  } = useLogs(1000, appliedSearch || null, selectedLevel || null, {
    refetchOnWindowFocus: false,
    refetchInterval: autoRefresh ? 0.5 : false,
  });

  // Build unified list of all added cameras with their display names
  const cameraList = useMemo(() => {
    const map = new Map<string, string>(); // identifier -> displayName

    // 1. From Viseron cameras & failed cameras (from config.yaml / discovery)
    if (allCameras) {
      Object.entries(allCameras).forEach(([identifier, cam]: [string, any]) => {
        const displayName = cam.name || cam.title || identifier;
        map.set(identifier, displayName);
      });
    }

    // 2. From NVRs & channels
    if (nvrs && Array.isArray(nvrs)) {
      nvrs.forEach((nvr) => {
        nvr.camera_identifiers?.forEach((id, index) => {
          const channelNum = nvr.channels?.[index] ?? index + 1;
          map.set(id, `${nvr.name} - Ch ${channelNum}`);
        });
      });
    }

    // 3. From configured Rooms
    if (rooms && Array.isArray(rooms)) {
      rooms.forEach((room) => {
        room.camera_identifiers?.forEach((id) => {
          if (!map.has(id)) {
            map.set(id, id);
          }
        });
      });
    }

    // 4. From incoming log data
    if (logsData?.logs) {
      logsData.logs.forEach((entry) => {
        if (entry.camera_identifier && !map.has(entry.camera_identifier)) {
          map.set(entry.camera_identifier, entry.camera_identifier);
        }
      });
    }

    return Array.from(map.entries())
      .map(([identifier, name]) => ({ identifier, name }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [allCameras, nvrs, rooms, logsData?.logs]);

  // Filter out all commands, code dumps, tracebacks, and non-camera noise
  const displayLogs = useMemo(() => {
    if (!logsData?.logs) return [];

    const rawList = [...logsData.logs].reverse();
    return rawList.filter((entry) => {
      // 1. Exclude unparsed or code/traceback lines completely
      if (entry.unparsed) return false;
      const msg = entry.message || entry.raw || "";
      if (isCodeOrTraceback(msg) || isCodeOrTraceback(entry.name)) return false;

      // 1b. Camera-only toggle filter
      if (cameraOnly) {
        const nameLower = (entry.name || "").toLowerCase();
        const msgLower = msg.toLowerCase();
        const hasCameraId = Boolean(entry.camera_identifier);
        const matchesKnownCamera = cameraList.some(
          (cam) =>
            nameLower.includes(cam.identifier.toLowerCase()) ||
            msgLower.includes(cam.identifier.toLowerCase()) ||
            (cam.name && msgLower.includes(cam.name.toLowerCase()))
        );
        const isCameraSubsystem =
          nameLower.includes("camera") ||
          nameLower.includes("ffmpeg") ||
          nameLower.includes("gstreamer") ||
          nameLower.includes("go2rtc") ||
          nameLower.includes("recorder") ||
          nameLower.includes("motion_detector") ||
          nameLower.includes("object_detector") ||
          msgLower.includes("rtsp://");
        if (!hasCameraId && !matchesKnownCamera && !isCameraSubsystem) {
          return false;
        }
      }

      // 2. Camera filter
      if (selectedCamera) {
        const camLower = selectedCamera.toLowerCase();
        const selectedCamObj = cameraList.find(
          (c) => c.identifier.toLowerCase() === camLower
        );
        const nameLower = selectedCamObj ? selectedCamObj.name.toLowerCase() : "";
        const matchesCam =
          (entry.camera_identifier &&
            entry.camera_identifier.toLowerCase() === camLower) ||
          (entry.name &&
            (entry.name.toLowerCase().includes(camLower) ||
              (nameLower && entry.name.toLowerCase().includes(nameLower)))) ||
          msg.toLowerCase().includes(camLower) ||
          (nameLower && msg.toLowerCase().includes(nameLower));
        if (!matchesCam) return false;
      }

      // 3. Category filter
      if (selectedCategory) {
        const msgLower = msg.toLowerCase();
        if (selectedCategory === "detection") {
          if (!msgLower.includes("object detected") && !msgLower.includes("plate") && !msgLower.includes("face")) return false;
        } else if (selectedCategory === "motion") {
          if (!msgLower.includes("motion detected") && !msgLower.includes("motion stopped")) return false;
        } else if (selectedCategory === "lifecycle") {
          if (!msgLower.includes("camera_added") && !msgLower.includes("added camera") && !msgLower.includes("registered with")) return false;
        } else if (selectedCategory === "status") {
          if (!msgLower.includes("connected") && !msgLower.includes("online") && !msgLower.includes("offline") && !msgLower.includes("disconnected")) return false;
        } else if (selectedCategory === "recording") {
          if (!msgLower.includes("recording") && !msgLower.includes("snapshot")) return false;
        }
      }

      return true;
    });
  }, [logsData, selectedCamera, selectedCategory, cameraOnly, cameraList]);

  // eslint-disable-next-line react-hooks/incompatible-library
  const rowVirtualizer = useVirtualizer({
    count: displayLogs.length,
    getScrollElement: () => autoScrollRef.current,
    estimateSize: () => 38,
    overscan: 15,
    useFlushSync: false,
  });

  const handleApplyFilters = () => {
    setAppliedSearch(search.trim() || "");
  };

  const handleClearFilters = () => {
    setSearch("");
    setSelectedCamera("");
    setSelectedCategory("");
    setSelectedLevel("");
    setCameraOnly(false);
    setAppliedSearch("");
  };

  const handleKeyPress = (e: React.KeyboardEvent) => {
    if (e.key === "Enter") {
      handleApplyFilters();
    }
  };

  const scrollToTop = () => {
    rowVirtualizer.scrollToIndex(0, {
      align: "start",
      behavior: "auto",
    });
  };

  useEffect(() => {
    if (autoRefresh && displayLogs.length > 0) {
      scrollToTop();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [autoRefresh, displayLogs.length]);

  const toggleAutoRefresh = () => {
    setAutoRefresh((prev) => !prev);
  };

  useEffect(() => {
    // Live polling is handled by React Query's refetchInterval: 0.5 ms
    return () => {
      if (intervalRef.current) {
        clearInterval(intervalRef.current);
      }
    };
  }, [autoRefresh, refetch]);

  if (!isLoading && !hasInitialLoadCompleted.current) {
    hasInitialLoadCompleted.current = true;
  }

  if (isLoading && !hasInitialLoadCompleted.current) {
    return <Loading text="Loading Surveillance Logs" />;
  }

  const scrollToBottom = () => {
    if (!displayLogs?.length) return;
    rowVirtualizer.scrollToIndex(displayLogs.length - 1, {
      align: "end",
      behavior: "auto",
    });
  };

  const handleCopyLogs = async () => {
    if (!displayLogs?.length) return;

    const text = displayLogs
      .map((entry) => {
        const timestamp = entry.timestamp_unix_ms
          ? formatLogTimestamp(entry.timestamp_unix_ms)
          : "";
        const log_level = entry.level?.toUpperCase() ?? "";
        const camera = entry.camera_identifier || entry.name || "";
        const message = cleanAnsi(entry.message || entry.raw || "");
        return `[${timestamp}] [${log_level}] [${camera}] ${message}`;
      })
      .join("\n");

    try {
      await navigator.clipboard.writeText(text);
      toast.success("Successfully copied surveillance logs");
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      toast.error(message ? `Failed to copy logs: ${message}` : "Failed to copy logs");
    }
  };

  return (
    <Container
      maxWidth={false}
      sx={{
        py: 1,
        px: { xs: 1, md: 2 },
        display: "flex",
        flexDirection: "column",
        height: `calc(100dvh - var(--header-height, ${theme.headerHeight}px) - ${theme.headerMargin})`,
      }}
    >
      <Paper variant="outlined" sx={{ p: 2.5, mb: 1, flexShrink: 0, borderRadius: 2 }}>
        <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 1.5, mb: 2 }}>
          <Box>
            <Typography variant="h6" fontWeight={700}>
              Camera & Surveillance Logs
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Real-time surveillance events, object detections, motion triggers, and camera subsystem updates.
            </Typography>
          </Box>
          <Stack direction="row" alignItems="center" spacing={1}>
            <Typography
              variant="body2"
              sx={{ fontWeight: !cameraOnly ? 700 : 500, color: !cameraOnly ? "primary.main" : "text.secondary" }}
            >
              Show all logs
            </Typography>
            <Switch
              checked={cameraOnly}
              onChange={(e) => setCameraOnly(e.target.checked)}
              color="primary"
              size="small"
              inputProps={{ "aria-label": "Toggle Show all logs or Camera only" }}
            />
            <Typography
              variant="body2"
              sx={{ fontWeight: cameraOnly ? 700 : 500, color: cameraOnly ? "primary.main" : "text.secondary" }}
            >
              Camera only
            </Typography>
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
            <FormControl sx={{ minWidth: { xs: "100%", sm: 220 } }} size="small">
              <InputLabel shrink>Camera</InputLabel>
              <Select
                value={selectedCamera}
                label="Camera"
                onChange={(e) => setSelectedCamera(e.target.value)}
                displayEmpty
              >
                <MenuItem value="">All Cameras</MenuItem>
                {cameraList.map((cam) => (
                  <MenuItem key={cam.identifier} value={cam.identifier}>
                    {cam.name}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            {/* Level Filter */}
            <FormControl sx={{ minWidth: { xs: "100%", sm: 150 } }} size="small">
              <InputLabel shrink>Level</InputLabel>
              <Select
                value={selectedLevel}
                label="Level"
                onChange={(e) => setSelectedLevel(e.target.value)}
                displayEmpty
              >
                {LOG_LEVELS.map((lvl) => (
                  <MenuItem key={lvl.value} value={lvl.value}>
                    {lvl.label}
                  </MenuItem>
                ))}
              </Select>
            </FormControl>

            {/* Event Category Filter */}
            <FormControl sx={{ minWidth: { xs: "100%", sm: 200 } }} size="small">
              <InputLabel shrink>Event Category</InputLabel>
              <Select
                value={selectedCategory}
                label="Event Category"
                onChange={(e) => setSelectedCategory(e.target.value)}
                displayEmpty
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
                setSearch(e.target.value);
                setAppliedSearch(e.target.value.trim());
              }}
              onKeyDown={handleKeyPress}
              placeholder="Search cameras or events... <Enter>"
              sx={{ flex: { xs: "1 1 100%", md: 1 }, minWidth: 200 }}
              InputProps={{
                startAdornment: (
                  <InputAdornment position="start">
                    <Search size={16} />
                  </InputAdornment>
                ),
              }}
            />
          </Box>

          <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
            <Button
              variant="contained"
              size="small"
              onClick={handleApplyFilters}
              startIcon={<FilterEdit size={16} />}
              sx={{ bgcolor: "#0284c7", "&:hover": { bgcolor: "#0369a1" } }}
            >
              APPLY FILTERS
            </Button>

            <Button
              variant="outlined"
              size="small"
              color="inherit"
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
          borderRadius: 2,
        }}
      >
        {isLoading ? (
          <Box display="flex" justifyContent="center" alignItems="center" sx={{ flex: 1 }}>
            <CircularProgress />
          </Box>
        ) : logsData?.file_exists === false ? (
          <Box display="flex" justifyContent="center" alignItems="center" sx={{ flex: 1 }}>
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
                <Box display="flex" justifyContent="center" alignItems="center" sx={{ flex: 1 }}>
                  <Typography color="text.secondary" align="center">
                    No camera or surveillance events match the current filters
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
                      if (!entry) return null;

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
                          <LogLine entry={entry} />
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
