import {
  Activity,
  Chip as ChipIcon,
  CircleDash,
  CircleFill,
  Dashboard,
  DataBlob,
  Renew,
} from "@carbon/icons-react";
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
import { alpha, useTheme } from "@mui/material/styles";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useState } from "react";

import { useTitle } from "hooks/UseTitle";
import { CameraHealth, ServiceStatus, useSystemHealth } from "lib/api/health";

// ─── Helpers ──────────────────────────────────────────────────────────────────

function formatUptime(seconds: number): string {
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (d > 0) return `${d}d ${h}h ${m}m`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

function cpuColor(pct: number): "success" | "warning" | "error" {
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

// ─── MetricBar ────────────────────────────────────────────────────────────────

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

// ─── ServiceCard ──────────────────────────────────────────────────────────────

function ServiceCard({
  name,
  port,
  service,
}: {
  name: string;
  port: number;
  service: ServiceStatus | undefined;
}) {
  const theme = useTheme();
  const isOnline = service?.status === "online";
  const statusColor = isOnline
    ? theme.palette.success.main
    : theme.palette.error.main;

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
              {name}
            </Typography>
            <Typography variant="caption" color="text.secondary">
              :{port}
            </Typography>
          </Box>
          <Stack direction="column" alignItems="flex-end" spacing={0.5}>
            <Chip
              label={isOnline ? "Online" : "Offline"}
              size="small"
              color={isOnline ? "success" : "error"}
              variant="filled"
              icon={isOnline ? <CircleFill size={8} /> : <CircleDash size={8} />}
              sx={{ fontWeight: 700, fontSize: "0.7rem" }}
            />
            {service?.latency_ms !== undefined && (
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

// ─── CameraStatusChip ─────────────────────────────────────────────────────────

function CameraStatusChip({ camera }: { camera: CameraHealth }) {
  const isOnline = camera.status === "online";
  return (
    <Chip
      label={isOnline ? "Online" : "Offline"}
      size="small"
      color={isOnline ? "success" : "default"}
      variant={isOnline ? "filled" : "outlined"}
      sx={{ fontWeight: 600, fontSize: "0.7rem" }}
    />
  );
}

// ─── Main Page ────────────────────────────────────────────────────────────────

export default function Health() {
  useTitle("System Health");
  const theme = useTheme();
  const [autoRefresh, setAutoRefresh] = useState(true);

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
      {/* Header */}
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
              System Health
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
            Real-time hardware vitals, subsystem heartbeats, and camera stream
            status
          </Typography>
        </Box>

        <Stack direction="row" spacing={1.5} alignItems="center">
          <Tooltip
            title={
              autoRefresh
                ? "Live refresh active (0.5 ms)"
                : "Enable live refresh (0.5 ms)"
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

      {/* Loading */}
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

      {/* Error */}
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
            {(error as any)?.message ||
              "Make sure the backend is running and you are logged in."}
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

      {/* Data */}
      {data && (
        <Grid container spacing={3}>
          {/* Hardware Vitals */}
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
                  color={cpuColor(data.host.cpu_percent)}
                  note={`${data.host.cpu_count} cores`}
                />

                <MetricBar
                  label="RAM Usage"
                  value={data.host.memory.used_gb}
                  max={data.host.memory.total_gb}
                  unit="GB"
                  color={
                    data.host.memory.percent >= 90
                      ? "error"
                      : data.host.memory.percent >= 70
                        ? "warning"
                        : "success"
                  }
                  note={`${data.host.memory.percent.toFixed(1)}%`}
                />

                <MetricBar
                  label={`Disk (${data.storage.drive})`}
                  value={data.storage.total_gb - data.storage.free_gb}
                  max={data.storage.total_gb}
                  unit="GB"
                  color={storageColor(data.storage.status)}
                  note={`${data.storage.percent.toFixed(1)}% — ${data.storage.status}`}
                />

                <Divider sx={{ my: 1.5 }} />

                <Stack direction="row" spacing={3} sx={{ mt: 1.5 }} flexWrap="wrap">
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
              </CardContent>
            </Card>
          </Grid>

          {/* Subsystem Services */}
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
                    Subsystem Status
                  </Typography>
                </Stack>

                <Grid container spacing={1.5}>
                  <Grid size={{ xs: 12, sm: 6 }}>
                    <ServiceCard
                      name="Node.js Gateway"
                      port={8888}
                      service={data.services.gateway}
                    />
                  </Grid>
                  <Grid size={{ xs: 12, sm: 6 }}>
                    <ServiceCard
                      name="Python Backend"
                      port={9999}
                      service={data.services.viseron}
                    />
                  </Grid>
                  <Grid size={{ xs: 12, sm: 6 }}>
                    <ServiceCard
                      name="go2rtc Streamer"
                      port={1984}
                      service={data.services.go2rtc}
                    />
                  </Grid>
                  <Grid size={{ xs: 12, sm: 6 }}>
                    <ServiceCard
                      name="PostgreSQL"
                      port={5432}
                      service={data.services.postgresql}
                    />
                  </Grid>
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

          {/* Camera Stream Table */}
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
                    <Chip
                      label={`${data.camera_summary.offline} Offline`}
                      size="small"
                      color={
                        data.camera_summary.offline > 0 ? "default" : "success"
                      }
                      variant="outlined"
                      sx={{ fontWeight: 600 }}
                    />
                  </Stack>
                </Stack>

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
                          <TableCell sx={{ fontWeight: 700 }} align="center">
                            Producers
                          </TableCell>
                          <TableCell sx={{ fontWeight: 700 }} align="center">
                            Consumers
                          </TableCell>
                          <TableCell sx={{ fontWeight: 700 }}>Source</TableCell>
                          <TableCell sx={{ fontWeight: 700 }}>Codec</TableCell>
                          <TableCell sx={{ fontWeight: 700 }} align="center">
                            Resolution
                          </TableCell>
                        </TableRow>
                      </TableHead>
                      <TableBody>
                        {data.cameras.map((cam) => (
                          <TableRow
                            key={cam.identifier}
                            sx={{
                              "&:last-child td": { border: 0 },
                              opacity: cam.status === "online" ? 1 : 0.65,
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
                                    sx={{ fontFamily: "monospace" }}
                                  >
                                    {cam.identifier}
                                  </Typography>
                                )}
                              </Box>
                            </TableCell>
                            <TableCell>
                              <CameraStatusChip camera={cam} />
                            </TableCell>
                            <TableCell align="center">
                              <Typography variant="body2">
                                {cam.active_producers}
                              </Typography>
                            </TableCell>
                            <TableCell align="center">
                              <Typography variant="body2">
                                {cam.active_consumers}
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
                                {cam.codec || "—"}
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
                        ))}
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
