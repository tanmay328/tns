import {
  Activity,
  Chip as ChipIcon,
  CircleDash,
  CircleFill,
  Dashboard,
  DataBlob,
  Renew,
} from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Container from "@mui/material/Container";
import Divider from "@mui/material/Divider";
import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import LinearProgress from "@mui/material/LinearProgress";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { alpha, useTheme } from "@mui/material/styles";
import { useState } from "react";

import { VideoLossAlert } from "components/camera/VideoLossBanner";
import { useAuthContext } from "context/AuthContext";
import { useTitle } from "hooks/UseTitle";
import {
  CameraHealth,
  HardwareTelemetry,
  ServiceStatus,
  useSystemHealth,
} from "lib/api/health";

function formatUptime(seconds: number): string {
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (d > 0) return `${d}d ${h}h ${m}m`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

function usageColor(pct: number): "success" | "warning" | "error" {
  if (pct >= 90) return "error";
  if (pct >= 70) return "warning";
  return "success";
}

function storageColor(
  status: string,
): "success" | "warning" | "error" | "inherit" {
  if (status === "critical") return "error";
  if (status === "warning") return "warning";
  if (status === "healthy") return "success";
  return "inherit";
}

function MetricBar({
  label,
  value,
  max,
  unit,
  color,
  note,
}: {
  label: string;
  value: number;
  max: number;
  unit: string;
  color: "success" | "warning" | "error" | "inherit";
  note?: string;
}) {
  const pct = max > 0 ? Math.min(100, (value / max) * 100) : 0;
  return (
    <Box sx={{ mb: 2 }}>
      <Stack
        direction="row"
        justifyContent="space-between"
        alignItems="center"
        sx={{ mb: 0.5 }}
      >
        <Typography variant="body2" sx={{ fontWeight: 600 }}>
          {label}
        </Typography>
        <Typography variant="body2" color="text.secondary">
          {value.toFixed(1)} / {max.toFixed(1)} {unit}
          {note && (
            <Typography component="span" variant="caption" sx={{ ml: 1 }}>
              ({note})
            </Typography>
          )}
        </Typography>
      </Stack>
      <LinearProgress
        variant="determinate"
        value={pct}
        color={color === "inherit" ? "primary" : color}
        sx={{ height: 8, borderRadius: 4 }}
      />
    </Box>
  );
}

function ServiceCard({
  fallbackName,
  fallbackPort,
  service,
}: {
  fallbackName: string;
  fallbackPort: number;
  service: ServiceStatus | undefined;
}) {
  const theme = useTheme();
  const status = service?.status ?? "offline";
  const isOnline = status === "online";
  const isNotConfigured = status === "not_configured";

  const statusColor = isOnline
    ? theme.palette.success.main
    : isNotConfigured
      ? theme.palette.text.secondary
      : theme.palette.error.main;

  const chipColor = isOnline
    ? "success"
    : isNotConfigured
      ? "default"
      : "error";

  const label = isOnline
    ? "Online"
    : isNotConfigured
      ? "Not Configured"
      : "Offline";

  const displayName = service?.name || fallbackName;
  const displayPort = service?.port ?? fallbackPort;
  const endpointLabel =
    service?.external && service?.host
      ? `${service.host}:${displayPort}`
      : `:${displayPort}`;

  return (
    <Card
      variant="outlined"
      sx={{
        borderRadius: 2,
        borderColor: alpha(statusColor, 0.4),
        background: alpha(statusColor, 0.04),
      }}
    >
      <CardContent sx={{ py: 1.5, px: 2, "&:last-child": { pb: 1.5 } }}>
        <Stack
          direction="row"
          alignItems="center"
          justifyContent="space-between"
        >
          <Box>
            <Typography variant="body2" sx={{ fontWeight: 700 }}>
              {displayName}
            </Typography>
            <Typography variant="caption" color="text.secondary">
              {endpointLabel}
            </Typography>
          </Box>
          <Stack direction="column" alignItems="flex-end" spacing={0.5}>
            <Chip
              label={label}
              size="small"
              color={chipColor}
              variant={isNotConfigured ? "outlined" : "filled"}
              icon={
                isOnline ? <CircleFill size={8} /> : <CircleDash size={8} />
              }
              sx={{ fontWeight: 700, fontSize: "0.7rem" }}
            />
            {service?.latency_ms !== undefined &&
              service?.latency_ms !== null && (
                <Typography variant="caption" color="text.secondary">
                  {service.latency_ms.toFixed(1)} ms
                </Typography>
              )}
          </Stack>
        </Stack>
      </CardContent>
    </Card>
  );
}

function formatVideoDecodeStatus(hardware: HardwareTelemetry): {
  label: string;
  color: "success" | "warning" | "default";
  tooltip: string;
} {
  if (hardware.global_hwaccel_fallback) {
    return {
      label: "Video Decode: CPU Fallback",
      color: "warning",
      tooltip: hardware.global_hwaccel_fallback_reason
        ? `Global CPU fallback active: ${hardware.global_hwaccel_fallback_reason}`
        : "Hardware decode failed; running CPU software decode across all cameras",
    };
  }
  const backend = (hardware.hwaccel_backend || "cpu").trim().toLowerCase();
  if (backend && backend !== "cpu") {
    return {
      label: `Video Decode: HW: ${backend.toUpperCase()}`,
      color: "success",
      tooltip: `Hardware-accelerated FFmpeg decode (${backend.toUpperCase()})`,
    };
  }
  return {
    label: "Video Decode: CPU",
    color: "default",
    tooltip: "Software CPU decode (no active hardware decode backend)",
  };
}

function formatAiRuntimeStatus(hardware: HardwareTelemetry): {
  label: string;
  color: "success" | "info" | "default";
} {
  const ai = (hardware.ai_accelerator || "cpu").trim().toLowerCase();
  const device = hardware.ai_device_name ? ` · ${hardware.ai_device_name}` : "";
  if (ai === "cuda") {
    return { label: `AI Runtime: CUDA GPU${device}`, color: "success" };
  }
  if (ai === "openvino") {
    return { label: `AI Runtime: Intel OpenVINO${device}`, color: "info" };
  }
  return { label: "AI Runtime: CPU (Bounded)", color: "default" };
}

function formatDecodeModeBadge(mode?: string): string {
  if (!mode) return "—";
  if (mode === "idle") return "Idle";
  if (mode === "recording_only") return "Recording Only";
  if (mode === "cpu_fallback") return "CPU Fallback";
  if (mode === "cpu") return "CPU";
  if (mode.startsWith("hw:")) return `HW: ${mode.slice(3).toUpperCase()}`;
  return mode;
}

function formatMotionBackendBadge(backend?: string): string {
  if (!backend) return "—";
  if (backend === "onvif") return "ONVIF";
  if (backend === "mog2_fallback") return "MOG2 Fallback";
  if (backend === "mog2") return "MOG2";
  if (backend === "background_subtractor") return "BG Subtractor";
  if (backend === "mqtt") return "MQTT";
  if (backend === "none") return "None";
  return backend;
}

function CameraStatusChip({ camera }: { camera: CameraHealth }) {
  const isViewFirstReady =
    Boolean(camera.view_first_idle) &&
    camera.status === "online" &&
    camera.active_producers === 0;
  const isOnline = camera.status === "online";
  const isDegraded = camera.status === "degraded";
  const label = isViewFirstReady
    ? "Live Ready"
    : isOnline
      ? "Online"
      : isDegraded
        ? "Degraded"
        : "Offline";
  const color = isViewFirstReady
    ? "info"
    : isOnline
      ? "success"
      : isDegraded
        ? "warning"
        : "default";

  return (
    <Chip
      label={label}
      size="small"
      color={color}
      variant={
        isViewFirstReady
          ? "outlined"
          : isOnline || isDegraded
            ? "filled"
            : "outlined"
      }
      sx={{ fontWeight: 600, fontSize: "0.7rem" }}
    />
  );
}

function SavedVideo({ camera }: { camera: CameraHealth }) {
  if (typeof camera.saved_fps !== "number") {
    return <Typography variant="body2">—</Typography>;
  }
  const poor = camera.recording_quality === "poor";
  return (
    <Tooltip title="Frames per second that reach the recording, and how many the camera sends">
      <Typography
        variant="body2"
        noWrap
        sx={poor ? { color: "warning.main", fontWeight: 700 } : undefined}
      >
        {typeof camera.expected_fps === "number"
          ? `${camera.saved_fps} of ${camera.expected_fps} fps`
          : `${camera.saved_fps} fps`}
        {camera.records_sub_stream ? " (sub stream)" : null}
      </Typography>
    </Tooltip>
  );
}

const NATIVE_SERVICES: Array<{
  key: string;
  fallbackName: string;
  fallbackPort: number;
}> = [
  { key: "webserver", fallbackName: "TNS Web Server", fallbackPort: 8888 },
  { key: "go2rtc", fallbackName: "go2rtc Streamer", fallbackPort: 1984 },
  { key: "postgresql", fallbackName: "PostgreSQL", fallbackPort: 5432 },
];

export default function Health() {
  useTitle("System & Camera Health");
  const theme = useTheme();
  const [autoRefresh, setAutoRefresh] = useState(true);
  const { auth } = useAuthContext();

  const { data, isLoading, isError, error, refetch, isFetching } =
    useSystemHealth(autoRefresh);

  const overallColor =
    data?.status === "healthy"
      ? "success"
      : data?.status === "critical"
        ? "error"
        : "warning";

  return (
    <Container maxWidth="lg" sx={{ py: 4, px: { xs: 2, md: 4 }, pb: 10 }}>
      {!auth.enabled ? (
        <Alert severity="error" sx={{ mb: 3 }}>
          Login is disabled (<code>webserver: auth: false</code> in the
          configuration). Anyone who can reach this computer has full Super
          Admin access. Remove that line and restart TNS to require login.
        </Alert>
      ) : null}
      <Stack
        direction={{ xs: "column", sm: "row" }}
        alignItems={{ xs: "flex-start", sm: "center" }}
        justifyContent="space-between"
        spacing={2}
        sx={{ mb: 4 }}
      >
        <Box>
          <Stack
            direction="row"
            alignItems="center"
            spacing={1.5}
            sx={{ mb: 0.5 }}
          >
            <Dashboard size={28} color={theme.palette.primary.main} />
            <Typography variant="h5" sx={{ fontWeight: 800 }}>
              System &amp; Camera Health
            </Typography>
            {data && (
              <Chip
                label={
                  data.status.charAt(0).toUpperCase() + data.status.slice(1)
                }
                size="small"
                color={overallColor}
                sx={{ fontWeight: 700, ml: 1 }}
              />
            )}
          </Stack>
          <Typography variant="body2" color="text.secondary">
            Real-time hardware vitals, native TNS service heartbeats, and camera
            stream telemetry
          </Typography>
        </Box>

        <Stack direction="row" spacing={1.5} alignItems="center">
          <Tooltip
            title={
              autoRefresh
                ? "Live refresh active (every 2s)"
                : "Enable live refresh (every 2s)"
            }
          >
            <FormControlLabel
              control={
                <Switch
                  checked={autoRefresh}
                  onChange={(e) => setAutoRefresh(e.target.checked)}
                  color="primary"
                  size="small"
                />
              }
              label={
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                  Live Refresh
                </Typography>
              }
              sx={{ mr: 0.5 }}
            />
          </Tooltip>
          <Button
            variant="outlined"
            size="small"
            startIcon={
              isFetching ? (
                <CircularProgress size={14} color="inherit" />
              ) : (
                <Renew size={16} />
              )
            }
            onClick={() => refetch()}
            disabled={isFetching}
            sx={{ fontWeight: 600 }}
          >
            Refresh
          </Button>
        </Stack>
      </Stack>

      {isLoading && (
        <Box sx={{ display: "flex", justifyContent: "center", py: 8 }}>
          <Stack alignItems="center" spacing={2}>
            <CircularProgress />
            <Typography color="text.secondary">
              Loading health data...
            </Typography>
          </Stack>
        </Box>
      )}

      {isError && !isLoading && (
        <Card
          variant="outlined"
          sx={{
            borderColor: "error.main",
            background: alpha(theme.palette.error.main, 0.05),
            borderRadius: 2,
            p: 3,
            mb: 3,
          }}
        >
          <Typography color="error" sx={{ fontWeight: 700, mb: 0.5 }}>
            Failed to load health data
          </Typography>
          <Typography variant="body2" color="text.secondary">
            {(error as Error)?.message ||
              "Make sure TNS is running and you are signed in as an admin."}
          </Typography>
          <Button
            size="small"
            variant="outlined"
            color="error"
            onClick={() => refetch()}
            sx={{ mt: 2 }}
            startIcon={<Renew size={14} />}
          >
            Retry
          </Button>
        </Card>
      )}

      {data && (
        <Grid container spacing={3}>
          <Grid size={{ xs: 12, md: 6 }}>
            <Card variant="outlined" sx={{ borderRadius: 2, height: "100%" }}>
              <CardContent sx={{ p: 3 }}>
                <Stack
                  direction="row"
                  spacing={1}
                  alignItems="center"
                  sx={{ mb: 2 }}
                >
                  <ChipIcon size={20} color={theme.palette.primary.main} />
                  <Typography variant="h6" sx={{ fontWeight: 700 }}>
                    Hardware Vitals
                  </Typography>
                </Stack>

                <MetricBar
                  label="CPU Usage"
                  value={data.host.cpu_percent}
                  max={100}
                  unit="%"
                  color={usageColor(data.host.cpu_percent)}
                  note={`${data.host.cpu_count} cores`}
                />

                <MetricBar
                  label="RAM Usage"
                  value={data.host.memory.used_gb}
                  max={data.host.memory.total_gb}
                  unit="GB"
                  color={usageColor(data.host.memory.percent)}
                  note={`${data.host.memory.percent.toFixed(1)}%`}
                />

                <MetricBar
                  label={`Disk (${data.storage.drive})`}
                  value={data.storage.used_gb}
                  max={data.storage.total_gb}
                  unit="GB"
                  color={storageColor(data.storage.status)}
                  note={`${data.storage.percent.toFixed(1)}% — ${data.storage.status}`}
                />

                <Divider sx={{ my: 1.5 }} />

                <Stack
                  direction="row"
                  spacing={3}
                  sx={{ mt: 1.5 }}
                  flexWrap="wrap"
                >
                  <Box>
                    <Typography variant="caption" color="text.secondary">
                      Host Uptime
                    </Typography>
                    <Typography variant="body2" sx={{ fontWeight: 700 }}>
                      {formatUptime(data.host.uptime_seconds)}
                    </Typography>
                  </Box>
                  {data.host.process_uptime_seconds !== undefined && (
                    <Box>
                      <Typography variant="caption" color="text.secondary">
                        TNS Surveillance Uptime
                      </Typography>
                      <Typography variant="body2" sx={{ fontWeight: 700 }}>
                        {formatUptime(data.host.process_uptime_seconds)}
                      </Typography>
                    </Box>
                  )}
                  <Box>
                    <Typography variant="caption" color="text.secondary">
                      Storage Path
                    </Typography>
                    <Typography
                      variant="body2"
                      sx={{
                        fontWeight: 700,
                        fontFamily: "monospace",
                        fontSize: "0.75rem",
                      }}
                    >
                      {data.storage.path}
                    </Typography>
                  </Box>
                </Stack>

                {data.hardware && (
                  <>
                    <Divider sx={{ my: 1.5 }} />
                    <Stack
                      direction="row"
                      spacing={1}
                      flexWrap="wrap"
                      useFlexGap
                      data-testid="hardware-telemetry-chips"
                    >
                      {(() => {
                        const decodeMeta = formatVideoDecodeStatus(
                          data.hardware,
                        );
                        const aiMeta = formatAiRuntimeStatus(data.hardware);
                        return (
                          <>
                            <Tooltip title={decodeMeta.tooltip}>
                              <Chip
                                size="small"
                                color={decodeMeta.color}
                                variant={
                                  decodeMeta.color === "default"
                                    ? "outlined"
                                    : "filled"
                                }
                                label={decodeMeta.label}
                                sx={{ fontWeight: 600 }}
                              />
                            </Tooltip>
                            <Chip
                              size="small"
                              color={aiMeta.color}
                              variant={
                                aiMeta.color === "default"
                                  ? "outlined"
                                  : "filled"
                              }
                              label={aiMeta.label}
                              sx={{ fontWeight: 600 }}
                            />
                            <Chip
                              size="small"
                              color="primary"
                              variant="outlined"
                              label={`Active Frame Decoders: ${data.hardware.active_frame_readers} / ${data.camera_summary.total}`}
                              sx={{ fontWeight: 600 }}
                            />
                          </>
                        );
                      })()}
                    </Stack>
                    {data.hardware.global_hwaccel_fallback &&
                      data.hardware.global_hwaccel_fallback_reason && (
                        <Typography
                          variant="caption"
                          color="warning.main"
                          sx={{ display: "block", mt: 0.75 }}
                        >
                          Fallback reason:{" "}
                          {data.hardware.global_hwaccel_fallback_reason}
                        </Typography>
                      )}
                  </>
                )}
              </CardContent>
            </Card>
          </Grid>

          <Grid size={{ xs: 12, md: 6 }}>
            <Card variant="outlined" sx={{ borderRadius: 2, height: "100%" }}>
              <CardContent sx={{ p: 3 }}>
                <Stack
                  direction="row"
                  spacing={1}
                  alignItems="center"
                  sx={{ mb: 2 }}
                >
                  <Activity size={20} color={theme.palette.primary.main} />
                  <Typography variant="h6" sx={{ fontWeight: 700 }}>
                    Native Services
                  </Typography>
                </Stack>

                <Grid container spacing={1.5}>
                  {NATIVE_SERVICES.map(
                    ({ key, fallbackName, fallbackPort }) => (
                      <Grid key={key} size={{ xs: 12, sm: 6 }}>
                        <ServiceCard
                          fallbackName={fallbackName}
                          fallbackPort={fallbackPort}
                          service={data.services[key]}
                        />
                      </Grid>
                    ),
                  )}
                </Grid>

                <Box sx={{ mt: 2 }}>
                  <Typography variant="caption" color="text.secondary">
                    Last checked:{" "}
                    {new Date(data.timestamp * 1000).toLocaleTimeString()}
                  </Typography>
                </Box>
              </CardContent>
            </Card>
          </Grid>

          <Grid size={{ xs: 12 }}>
            <Card variant="outlined" sx={{ borderRadius: 2 }}>
              <CardContent sx={{ p: 3 }}>
                <Stack
                  direction="row"
                  spacing={1}
                  alignItems="center"
                  justifyContent="space-between"
                  sx={{ mb: 2 }}
                >
                  <Stack direction="row" spacing={1} alignItems="center">
                    <DataBlob size={20} color={theme.palette.primary.main} />
                    <Typography variant="h6" sx={{ fontWeight: 700 }}>
                      Camera Streams
                    </Typography>
                  </Stack>
                  <Stack direction="row" spacing={1}>
                    <Chip
                      label={`${data.camera_summary.online} Online`}
                      size="small"
                      color="success"
                      variant="filled"
                      sx={{ fontWeight: 700 }}
                    />
                    {(data.camera_summary.degraded ?? 0) > 0 && (
                      <Chip
                        label={`${data.camera_summary.degraded} Degraded`}
                        size="small"
                        color="warning"
                        variant="filled"
                        sx={{ fontWeight: 700 }}
                      />
                    )}
                    <Chip
                      label={`${data.camera_summary.offline} Offline`}
                      size="small"
                      color={
                        data.camera_summary.offline > 0 ? "error" : "success"
                      }
                      variant="outlined"
                      sx={{ fontWeight: 600 }}
                    />
                  </Stack>
                </Stack>

                {data.recording_quality && (
                  <VideoLossAlert
                    quality={data.recording_quality}
                    link={{
                      to: "/settings/recording",
                      label: "Slow network setting",
                    }}
                    sx={{ mb: 2 }}
                  />
                )}

                {data.cameras.length === 0 ? (
                  <Typography
                    variant="body2"
                    color="text.secondary"
                    sx={{ py: 3, textAlign: "center" }}
                  >
                    No cameras configured
                  </Typography>
                ) : (
                  <TableContainer>
                    <Table size="small">
                      <TableHead>
                        <TableRow>
                          <TableCell sx={{ fontWeight: 700 }}>Camera</TableCell>
                          <TableCell sx={{ fontWeight: 700 }}>Status</TableCell>
                          <TableCell sx={{ fontWeight: 700 }}>
                            Decode / Motion
                          </TableCell>
                          <TableCell sx={{ fontWeight: 700 }} align="center">
                            Producers
                          </TableCell>
                          <TableCell sx={{ fontWeight: 700 }} align="center">
                            Consumers
                          </TableCell>
                          <TableCell sx={{ fontWeight: 700 }} align="center">
                            FPS
                          </TableCell>
                          <TableCell sx={{ fontWeight: 700 }} align="center">
                            Saved
                          </TableCell>
                          <TableCell sx={{ fontWeight: 700 }} align="center">
                            Received
                          </TableCell>
                          <TableCell sx={{ fontWeight: 700 }}>Source</TableCell>
                          <TableCell sx={{ fontWeight: 700 }}>Codec</TableCell>
                          <TableCell sx={{ fontWeight: 700 }} align="center">
                            Resolution
                          </TableCell>
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {data.cameras.map((cam) => {
                          const consumerCount =
                            cam.consumers ?? cam.active_consumers ?? 0;
                          const codecLabel =
                            cam.codec ||
                            (cam.codecs && cam.codecs.length > 0
                              ? cam.codecs.join(", ")
                              : "—");

                          return (
                            <TableRow
                              key={cam.identifier}
                              sx={{
                                "&:last-child td": { border: 0 },
                                opacity: cam.status === "online" ? 1 : 0.75,
                              }}
                            >
                              <TableCell>
                                <Box>
                                  <Typography
                                    variant="body2"
                                    sx={{ fontWeight: 600 }}
                                  >
                                    {cam.name || cam.identifier}
                                  </Typography>
                                  {cam.name && cam.name !== cam.identifier && (
                                    <Typography
                                      variant="caption"
                                      color="text.secondary"
                                      sx={{
                                        fontFamily: "monospace",
                                        display: "block",
                                      }}
                                    >
                                      {cam.identifier}
                                    </Typography>
                                  )}
                                  {cam.error && (
                                    <Typography
                                      variant="caption"
                                      color="error"
                                      sx={{ display: "block" }}
                                    >
                                      {cam.error}
                                    </Typography>
                                  )}
                                </Box>
                              </TableCell>
                              <TableCell>
                                <CameraStatusChip camera={cam} />
                              </TableCell>
                              <TableCell>
                                {cam.decode_mode ||
                                cam.motion_backend ||
                                cam.records_camera_times ? (
                                  <Stack
                                    direction="row"
                                    spacing={0.5}
                                    flexWrap="wrap"
                                    useFlexGap
                                  >
                                    {cam.decode_mode && (
                                      <Chip
                                        size="small"
                                        variant="outlined"
                                        color={
                                          cam.decode_mode === "cpu_fallback"
                                            ? "warning"
                                            : cam.decode_mode.startsWith("hw:")
                                              ? "success"
                                              : "default"
                                        }
                                        label={formatDecodeModeBadge(
                                          cam.decode_mode,
                                        )}
                                        sx={{ fontSize: "0.7rem", height: 22 }}
                                      />
                                    )}
                                    {cam.motion_backend && (
                                      <Chip
                                        size="small"
                                        variant="outlined"
                                        color={
                                          cam.motion_backend === "mog2_fallback"
                                            ? "warning"
                                            : cam.motion_backend === "onvif"
                                              ? "info"
                                              : "default"
                                        }
                                        label={`Motion: ${formatMotionBackendBadge(cam.motion_backend)}`}
                                        sx={{ fontSize: "0.7rem", height: 22 }}
                                      />
                                    )}
                                    {cam.records_camera_times && (
                                      <Tooltip title="The spacing of the pictures comes from the camera, so video that arrives late is saved without a gap">
                                        <Chip
                                          size="small"
                                          variant="outlined"
                                          label="Times: camera"
                                          sx={{
                                            fontSize: "0.7rem",
                                            height: 22,
                                          }}
                                        />
                                      </Tooltip>
                                    )}
                                  </Stack>
                                ) : (
                                  <Typography
                                    variant="body2"
                                    color="text.secondary"
                                  >
                                    —
                                  </Typography>
                                )}
                              </TableCell>
                              <TableCell align="center">
                                <Typography variant="body2">
                                  {cam.active_producers}
                                </Typography>
                              </TableCell>
                              <TableCell align="center">
                                <Typography variant="body2">
                                  {consumerCount}
                                </Typography>
                              </TableCell>
                              <TableCell align="center">
                                <Typography variant="body2">
                                  {cam.fps !== null && cam.fps !== undefined
                                    ? cam.fps
                                    : "—"}
                                </Typography>
                              </TableCell>
                              <TableCell align="center">
                                <SavedVideo camera={cam} />
                              </TableCell>
                              <TableCell align="center">
                                <Typography variant="body2" noWrap>
                                  {typeof cam.receive_mbps === "number"
                                    ? `${cam.receive_mbps} Mbps`
                                    : "—"}
                                </Typography>
                              </TableCell>
                              <TableCell>
                                <Typography
                                  variant="body2"
                                  sx={{
                                    fontFamily: "monospace",
                                    fontSize: "0.75rem",
                                  }}
                                >
                                  {cam.source_type || "—"}
                                </Typography>
                              </TableCell>
                              <TableCell>
                                <Typography
                                  variant="body2"
                                  sx={{
                                    fontFamily: "monospace",
                                    fontSize: "0.75rem",
                                  }}
                                >
                                  {codecLabel}
                                </Typography>
                              </TableCell>
                              <TableCell align="center">
                                <Typography variant="body2">
                                  {cam.width && cam.height
                                    ? `${cam.width}×${cam.height}`
                                    : "—"}
                                </Typography>
                              </TableCell>
                            </TableRow>
                          );
                        })}
                      </TableBody>
                    </Table>
                  </TableContainer>
                )}
              </CardContent>
            </Card>
          </Grid>
        </Grid>
      )}
    </Container>
  );
}
