import { Close, Flash, Renew, SettingsAdjust } from "@carbon/icons-react";
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Collapse,
  Dialog,
  DialogContent,
  DialogTitle,
  FormControl,
  IconButton,
  InputLabel,
  MenuItem,
  Paper,
  Select,
  Stack,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableRow,
  TextField,
  ToggleButton,
  ToggleButtonGroup,
  Typography,
} from "@mui/material";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { useToast } from "hooks/UseToast";
import {
  type NativeOptimizeSubstreamsResponse,
  type OnvifConfiguredDevice,
  type OnvifEncoderRecord,
  type OnvifEncoderUpdateItem,
  type OnvifEncodersResponse,
  type OnvifOptimizeSubstreamsResponse,
  extractOnvifErrorMessage,
  useFetchOnvifEncoders,
  useOnvifConfiguredDevices,
  useOptimizeNativeSubstreams,
  useOptimizeOnvifSubstreams,
  useUpdateOnvifEncoders,
} from "lib/api/onvif";

type FeedbackSeverity = "success" | "warning" | "error" | "info";

interface Feedback {
  severity: FeedbackSeverity;
  text: string;
}

/**
 * True when ONVIF could not shorten anything on the device (it errored, or
 * every write was refused) — the cue to retry through the device's own API.
 * "Nothing to do" (all already optimal) is not a failure.
 */
export function onvifOptimizeFullyFailed(
  res: OnvifOptimizeSubstreamsResponse | null,
): boolean {
  return res === null || (res.failed_count > 0 && res.optimized_count === 0);
}

/** Operator-facing summary of a native-API optimize result. */
export function describeNativeOptimizeResult(
  res: NativeOptimizeSubstreamsResponse,
): Feedback {
  if (!res.supported) {
    return {
      severity: "warning",
      text:
        res.guidance ??
        "This device does not accept encoder changes from TNS. Set its Sub-Stream keyframe interval to about 1 second in the device menu.",
    };
  }
  if (res.failed_count > 0) {
    const firstErr =
      res.results.find((r) => !r.ok)?.error ?? "Rejected by device";
    if (res.updated_count > 0) {
      return {
        severity: "warning",
        text: `Set a ~1s keyframe on ${res.updated_count} channel(s) through the device's own API; ${res.failed_count} failed. ${firstErr}`,
      };
    }
    return { severity: "error", text: firstErr };
  }
  if (res.updated_count > 0) {
    return {
      severity: "success",
      text: `Set a ~1s keyframe on ${res.updated_count} channel(s) through the device's own API (${res.skipped_count} already optimal). Live view will now open in about a second.`,
    };
  }
  return {
    severity: "info",
    text: `All ${res.skipped_count} channel(s) already have a short keyframe interval.`,
  };
}

interface RowDraft {
  gov_length: string;
  bitrate_kbps: string;
  fps: string;
  resolution: string;
}

type RoleFilter = "sub" | "main" | "all";

export interface OnvifEncoderPanelProps {
  active?: boolean;
  onApplied?: () => void;
  footerActions?: React.ReactNode;
}

export interface OnvifEncoderDialogProps {
  open: boolean;
  onClose: () => void;
  onApplied?: () => void;
}

function getDeviceKey(
  dev: Pick<OnvifConfiguredDevice, "host" | "port">,
): string {
  return `${dev.host}:${dev.port ?? "auto"}`;
}

function makeDraft(enc: OnvifEncoderRecord): RowDraft {
  return {
    gov_length: enc.gov_length != null ? String(enc.gov_length) : "",
    bitrate_kbps: enc.bitrate_kbps != null ? String(enc.bitrate_kbps) : "",
    fps: enc.fps != null ? String(enc.fps) : "",
    resolution: enc.width && enc.height ? `${enc.width}x${enc.height}` : "",
  };
}

function buildUpdateFromDraft(
  enc: OnvifEncoderRecord,
  draft: RowDraft | undefined,
): OnvifEncoderUpdateItem | null {
  if (!draft) {
    return null;
  }
  const item: OnvifEncoderUpdateItem = { encoder_token: enc.encoder_token };
  let changed = false;

  const govNum = Number.parseInt(draft.gov_length, 10);
  if (Number.isFinite(govNum) && govNum > 0 && govNum !== enc.gov_length) {
    item.gov_length = govNum;
    changed = true;
  }
  const bitrateNum = Number.parseInt(draft.bitrate_kbps, 10);
  if (
    Number.isFinite(bitrateNum) &&
    bitrateNum > 0 &&
    bitrateNum !== enc.bitrate_kbps
  ) {
    item.bitrate_kbps = bitrateNum;
    changed = true;
  }
  const fpsNum = Number.parseInt(draft.fps, 10);
  if (Number.isFinite(fpsNum) && fpsNum > 0 && fpsNum !== enc.fps) {
    item.fps = fpsNum;
    changed = true;
  }
  const currentRes =
    enc.width && enc.height ? `${enc.width}x${enc.height}` : "";
  if (draft.resolution && draft.resolution !== currentRes) {
    const [wStr, hStr] = draft.resolution.split("x");
    const w = Number.parseInt(wStr, 10);
    const h = Number.parseInt(hStr, 10);
    if (Number.isFinite(w) && Number.isFinite(h) && w > 0 && h > 0) {
      item.width = w;
      item.height = h;
      changed = true;
    }
  }
  return changed ? item : null;
}

export function OnvifEncoderPanel({
  active = true,
  onApplied,
  footerActions,
}: OnvifEncoderPanelProps) {
  const toast = useToast();
  const devicesQuery = useOnvifConfiguredDevices(active);
  const fetchEncoders = useFetchOnvifEncoders();
  const { mutateAsync: fetchEncodersAsync } = fetchEncoders;
  const updateEncoders = useUpdateOnvifEncoders();
  const optimizeSubstreams = useOptimizeOnvifSubstreams();
  const optimizeNative = useOptimizeNativeSubstreams();
  const autoLoadedKeyRef = useRef<string | null>(null);

  const [selectedDeviceKey, setSelectedDeviceKey] = useState("");
  const [showAuthOverride, setShowAuthOverride] = useState(false);
  const [overridePort, setOverridePort] = useState("");
  const [overrideUser, setOverrideUser] = useState("");
  const [overridePass, setOverridePass] = useState("");
  const [roleFilter, setRoleFilter] = useState<RoleFilter>("sub");
  const [targetGopSec, setTargetGopSec] = useState<number>(1.0);
  const [maxBitrateKbps, setMaxBitrateKbps] = useState<number>(384);

  const [encoderData, setEncoderData] = useState<OnvifEncodersResponse | null>(
    null,
  );
  const [drafts, setDrafts] = useState<Record<string, RowDraft>>({});
  const [feedback, setFeedback] = useState<Feedback | null>(null);

  const notify = useCallback(
    (next: Feedback) => {
      setFeedback(next);
      toast[next.severity](next.text);
    },
    [toast],
  );

  const devices: OnvifConfiguredDevice[] = useMemo(
    () => devicesQuery.data?.devices ?? [],
    [devicesQuery.data],
  );

  const activeDevice = useMemo(
    () =>
      devices.find((d) => getDeviceKey(d) === selectedDeviceKey) ??
      devices[0] ??
      null,
    [devices, selectedDeviceKey],
  );

  const effectiveHost = activeDevice?.host || "";
  const effectivePort = overridePort.trim() || activeDevice?.port || "auto";
  const effectiveDeviceKey = activeDevice ? getDeviceKey(activeDevice) : "";

  const loadEncoders = useCallback(
    async (
      host: string,
      port: string | number = "auto",
      preserveExisting = false,
    ) => {
      if (!host) {
        return;
      }
      if (!preserveExisting) {
        setFeedback(null);
      }
      try {
        const res = await fetchEncodersAsync({
          host,
          port,
          username: overrideUser.trim() || undefined,
          password: overridePass || undefined,
          include_options: true,
        });
        setEncoderData(res);
        const nextDrafts: Record<string, RowDraft> = {};
        res.encoders.forEach((enc) => {
          nextDrafts[enc.encoder_token] = makeDraft(enc);
        });
        setDrafts(nextDrafts);
      } catch (err) {
        if (!preserveExisting) {
          setEncoderData(null);
          setFeedback({
            severity: "error",
            text: extractOnvifErrorMessage(
              err,
              `Failed to read ONVIF encoders from ${host}`,
            ),
          });
        }
      }
    },
    [fetchEncodersAsync, overrideUser, overridePass],
  );

  useEffect(() => {
    if (!active) {
      autoLoadedKeyRef.current = null;
      return undefined;
    }
    if (
      !effectiveDeviceKey ||
      autoLoadedKeyRef.current === effectiveDeviceKey
    ) {
      return undefined;
    }
    autoLoadedKeyRef.current = effectiveDeviceKey;
    const timer = setTimeout(() => {
      loadEncoders(effectiveHost, effectivePort);
    }, 0);
    return () => clearTimeout(timer);
  }, [active, effectiveDeviceKey, effectiveHost, effectivePort, loadEncoders]);

  const visibleEncoders = useMemo(() => {
    const list = encoderData?.encoders ?? [];
    if (roleFilter === "all") {
      return list;
    }
    return list.filter((enc) => enc.stream_role === roleFilter);
  }, [encoderData, roleFilter]);

  const pendingUpdates = useMemo(() => {
    const list = encoderData?.encoders ?? [];
    const items: OnvifEncoderUpdateItem[] = [];
    list.forEach((enc) => {
      const upd = buildUpdateFromDraft(enc, drafts[enc.encoder_token]);
      if (upd) {
        items.push(upd);
      }
    });
    return items;
  }, [encoderData, drafts]);

  const handleFieldChange = (
    token: string,
    field: keyof RowDraft,
    value: string,
  ) => {
    setDrafts((prev) => ({
      ...prev,
      [token]: {
        ...(prev[token] ?? {
          gov_length: "",
          bitrate_kbps: "",
          fps: "",
          resolution: "",
        }),
        [field]: value,
      },
    }));
  };

  const handleApplyUpdates = async (updates: OnvifEncoderUpdateItem[]) => {
    if (!effectiveHost || updates.length === 0) {
      return;
    }
    setFeedback(null);
    try {
      const res = await updateEncoders.mutateAsync({
        host: effectiveHost,
        port:
          overridePort.trim() || encoderData?.resolved_port || effectivePort,
        username: overrideUser.trim() || undefined,
        password: overridePass || undefined,
        updates,
      });
      if (res.failed_count > 0 && res.updated_count > 0) {
        const detail = res.abort_reason ? ` ${res.abort_reason}` : "";
        const msg = `Updated ${res.updated_count} channel(s); ${res.failed_count} failed.${detail}`;
        setFeedback({ severity: "warning", text: msg });
        toast.warning(msg);
      } else if (res.failed_count > 0) {
        const firstErr =
          res.abort_reason ||
          res.results.find((r) => !r.ok)?.error ||
          "Rejected by device";
        setFeedback({ severity: "error", text: firstErr });
        toast.error(firstErr);
      } else {
        const msg = `Applied ONVIF encoder settings to ${res.updated_count} stream(s).`;
        setFeedback({ severity: "success", text: msg });
        toast.success(msg);
      }
      if (res.updated_count > 0) {
        onApplied?.();
        if (!res.aborted) {
          await loadEncoders(effectiveHost, effectivePort, true);
        }
      }
    } catch (err) {
      const msg = extractOnvifErrorMessage(err, "Failed to update encoders");
      setFeedback({ severity: "error", text: msg });
      toast.error(msg);
    }
  };

  // Many NVRs expose ONVIF encoder settings read-only while their own HTTP
  // API (the one the vendor app uses) is writable. Retry there with the same
  // stored login so one click works on either kind of device.
  const runNativeOptimize = async (onvifReason: string | null) => {
    try {
      const res = await optimizeNative.mutateAsync({
        host: effectiveHost,
        username: overrideUser.trim() || undefined,
        password: overridePass || undefined,
        brand: encoderData?.device_info?.manufacturer || undefined,
        target_gop_seconds: targetGopSec,
      });
      notify(describeNativeOptimizeResult(res));
      if (res.updated_count > 0) {
        onApplied?.();
        await loadEncoders(effectiveHost, effectivePort, true);
      }
    } catch (err) {
      notify({
        severity: "error",
        text: extractOnvifErrorMessage(
          err,
          onvifReason ?? "Failed to optimize substreams",
        ),
      });
    }
  };

  const handleOptimizeAll = async () => {
    if (!effectiveHost) {
      return;
    }
    setFeedback(null);
    let res: OnvifOptimizeSubstreamsResponse | null = null;
    let onvifReason: string | null = null;
    try {
      res = await optimizeSubstreams.mutateAsync({
        host: effectiveHost,
        port:
          overridePort.trim() || encoderData?.resolved_port || effectivePort,
        username: overrideUser.trim() || undefined,
        password: overridePass || undefined,
        target_gop_seconds: targetGopSec,
        max_bitrate_kbps: maxBitrateKbps,
        max_width: 720,
      });
    } catch (err) {
      onvifReason = extractOnvifErrorMessage(
        err,
        "Failed to optimize substreams",
      );
    }

    if (res === null || onvifOptimizeFullyFailed(res)) {
      await runNativeOptimize(
        onvifReason ??
          res?.abort_reason ??
          res?.results.find((r) => !r.ok)?.error ??
          null,
      );
      return;
    }

    if (res.optimized_count > 0 && res.failed_count === 0) {
      notify({
        severity: "success",
        text: `Optimized ${res.optimized_count} substream(s) for faster Live View (${res.skipped_count} already optimal).`,
      });
    } else if (res.optimized_count > 0 && res.failed_count > 0) {
      const detail = res.abort_reason ? ` ${res.abort_reason}` : "";
      notify({
        severity: "warning",
        text: `Optimized ${res.optimized_count} substream(s), ${res.failed_count} failed, ${res.skipped_count} already optimal.${detail}`,
      });
    } else {
      notify({
        severity: "info",
        text: `All ${res.skipped_count} substream(s) are already optimized.`,
      });
    }
    if (res.optimized_count > 0) {
      onApplied?.();
      if (!res.aborted) {
        await loadEncoders(effectiveHost, effectivePort, true);
      }
    }
  };

  const isOptimizing = optimizeSubstreams.isPending || optimizeNative.isPending;
  const isBusy =
    fetchEncoders.isPending || updateEncoders.isPending || isOptimizing;

  return (
    <Stack spacing={2}>
      <Stack
        direction={{ xs: "column", sm: "row" }}
        spacing={1.5}
        alignItems={{ xs: "stretch", sm: "center" }}
      >
        <FormControl size="small" sx={{ minWidth: 260, flex: 1 }}>
          <InputLabel id="onvif-device-select-label">
            NVR / Camera Host
          </InputLabel>
          <Select
            labelId="onvif-device-select-label"
            label="NVR / Camera Host"
            value={effectiveDeviceKey}
            onChange={(e) => {
              const nextKey = String(e.target.value);
              setSelectedDeviceKey(nextKey);
              setEncoderData(null);
            }}
          >
            {devices.map((dev) => {
              const devKey = getDeviceKey(dev);
              const portSuffix = dev.port ? `:${dev.port}` : "";
              return (
                <MenuItem key={devKey} value={devKey}>
                  {dev.host}
                  {portSuffix} ({dev.camera_count} camera
                  {dev.camera_count === 1 ? "" : "s"})
                  {dev.role === "nvr" ? " · NVR/DVR" : ""}
                </MenuItem>
              );
            })}
          </Select>
        </FormControl>

        <Button
          variant="outlined"
          size="small"
          startIcon={
            fetchEncoders.isPending ? (
              <CircularProgress size={14} />
            ) : (
              <Renew size={16} />
            )
          }
          disabled={!effectiveHost || isBusy}
          onClick={() => {
            loadEncoders(effectiveHost, effectivePort);
          }}
        >
          Refresh from Device
        </Button>

        <Button
          variant="text"
          size="small"
          onClick={() => setShowAuthOverride((v) => !v)}
        >
          {showAuthOverride ? "Hide Auth Override" : "Auth / Port Override"}
        </Button>
      </Stack>

      <Collapse in={showAuthOverride}>
        <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
          <TextField
            size="small"
            label="ONVIF Port (auto)"
            value={overridePort}
            onChange={(e) => setOverridePort(e.target.value)}
            sx={{ width: { xs: "100%", sm: 150 } }}
          />
          <TextField
            size="small"
            label="ONVIF Username (optional)"
            value={overrideUser}
            onChange={(e) => setOverrideUser(e.target.value)}
            sx={{ flex: 1 }}
          />
          <TextField
            size="small"
            type="password"
            label="ONVIF Password (optional)"
            value={overridePass}
            onChange={(e) => setOverridePass(e.target.value)}
            sx={{ flex: 1 }}
          />
        </Stack>
      </Collapse>

      {feedback ? (
        <Alert severity={feedback.severity} onClose={() => setFeedback(null)}>
          {feedback.text}
        </Alert>
      ) : null}

      {devicesQuery.isLoading ? (
        <Box sx={{ display: "flex", justifyContent: "center", py: 4 }}>
          <CircularProgress size={28} />
        </Box>
      ) : devices.length === 0 ? (
        <Alert severity="info">
          No configured cameras or NVRs found yet. Add a camera or NVR first to
          manage its ONVIF stream encoder settings.
        </Alert>
      ) : (
        <>
          <Paper
            variant="outlined"
            sx={{
              p: 1.5,
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 1.5,
            }}
          >
            <Box>
              <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
                1-Click Fast Live Grid Substream Optimizer
              </Typography>
              <Typography variant="caption" color="text.secondary">
                {encoderData
                  ? `${encoderData.substream_count} substream(s) detected on ${encoderData.host}:${encoderData.resolved_port} · ${encoderData.optimizable_count} can be tightened for faster keyframe lock-on`
                  : "Lowers substream I-frame interval (GOP) and caps excess bitrate within device-supported ranges. Uses ONVIF, or the device's own API when its ONVIF settings are read-only."}
              </Typography>
            </Box>

            <Stack
              direction="row"
              spacing={1}
              alignItems="center"
              flexWrap="wrap"
              useFlexGap
            >
              <FormControl size="small" sx={{ minWidth: 118 }}>
                <InputLabel id="gop-target-label">Keyframe</InputLabel>
                <Select
                  labelId="gop-target-label"
                  label="Keyframe"
                  value={targetGopSec}
                  onChange={(e) => setTargetGopSec(Number(e.target.value))}
                >
                  <MenuItem value={1.0}>~1.0s (Fast)</MenuItem>
                  <MenuItem value={1.5}>~1.5s</MenuItem>
                  <MenuItem value={2.0}>~2.0s</MenuItem>
                </Select>
              </FormControl>

              <FormControl size="small" sx={{ minWidth: 128 }}>
                <InputLabel id="bitrate-cap-label">Max Bitrate</InputLabel>
                <Select
                  labelId="bitrate-cap-label"
                  label="Max Bitrate"
                  value={maxBitrateKbps}
                  onChange={(e) => setMaxBitrateKbps(Number(e.target.value))}
                >
                  <MenuItem value={256}>256 kbps</MenuItem>
                  <MenuItem value={384}>384 kbps</MenuItem>
                  <MenuItem value={512}>512 kbps</MenuItem>
                </Select>
              </FormControl>

              <Button
                variant="contained"
                size="small"
                data-testid="optimize-substreams-button"
                startIcon={
                  isOptimizing ? (
                    <CircularProgress size={14} color="inherit" />
                  ) : (
                    <Flash size={16} />
                  )
                }
                disabled={!effectiveHost || isBusy}
                onClick={() => {
                  handleOptimizeAll();
                }}
              >
                {isOptimizing ? "Optimizing..." : "Optimize All Substreams"}
              </Button>
            </Stack>
          </Paper>

          <Stack
            direction="row"
            alignItems="center"
            justifyContent="space-between"
            flexWrap="wrap"
            gap={1}
          >
            <ToggleButtonGroup
              size="small"
              exclusive
              value={roleFilter}
              onChange={(_, val: RoleFilter | null) => {
                if (val) setRoleFilter(val);
              }}
            >
              <ToggleButton value="sub">Substreams (SD)</ToggleButton>
              <ToggleButton value="main">Main Streams (HD)</ToggleButton>
              <ToggleButton value="all">All Streams</ToggleButton>
            </ToggleButtonGroup>

            {encoderData?.device_info?.model ? (
              <Chip
                size="small"
                variant="outlined"
                label={`${encoderData.device_info.manufacturer || ""} ${encoderData.device_info.model}`.trim()}
              />
            ) : null}
          </Stack>

          {roleFilter === "main" ? (
            <Alert severity="warning" sx={{ py: 0.25 }}>
              Main Streams (HD) are used for 24/7 and event recordings. Lowering
              Main Stream bitrate or FPS here will reduce recorded video
              quality.
            </Alert>
          ) : null}

          {fetchEncoders.isPending && !encoderData ? (
            <Box sx={{ display: "flex", justifyContent: "center", py: 5 }}>
              <CircularProgress size={30} />
            </Box>
          ) : (
            <TableContainer
              component={Paper}
              variant="outlined"
              sx={{ maxHeight: 380 }}
            >
              <Table size="small" stickyHeader>
                <TableHead>
                  <TableRow>
                    <TableCell>Channel / Profile</TableCell>
                    <TableCell>Codec</TableCell>
                    <TableCell>Resolution</TableCell>
                    <TableCell>FPS</TableCell>
                    <TableCell>Bitrate (kbps)</TableCell>
                    <TableCell>I-Frame (GOP)</TableCell>
                    <TableCell align="right">Action</TableCell>
                  </TableRow>
                </TableHead>
                <TableBody>
                  {visibleEncoders.map((enc) => {
                    const draft = drafts[enc.encoder_token] ?? makeDraft(enc);
                    const rowUpdate = buildUpdateFromDraft(enc, draft);
                    const draftGov = Number.parseInt(draft.gov_length, 10);
                    const draftFps = Number.parseInt(draft.fps, 10);
                    const liveSec =
                      Number.isFinite(draftGov) &&
                      draftGov > 0 &&
                      Number.isFinite(draftFps) &&
                      draftFps > 0
                        ? (draftGov / draftFps).toFixed(1)
                        : null;
                    const resOptions = enc.options?.resolutions ?? [];
                    const currentResStr =
                      enc.width && enc.height
                        ? `${enc.width}x${enc.height}`
                        : "";
                    const resChoices = Array.from(
                      new Set([
                        ...(currentResStr ? [currentResStr] : []),
                        ...resOptions.map((r) => `${r.width}x${r.height}`),
                      ]),
                    );

                    return (
                      <TableRow key={enc.encoder_token} hover>
                        <TableCell>
                          <Stack
                            direction="row"
                            spacing={0.75}
                            alignItems="center"
                          >
                            <Chip
                              size="small"
                              label={`Ch ${enc.channel_index}`}
                              sx={{ fontWeight: 700, height: 20 }}
                            />
                            <Chip
                              size="small"
                              variant="outlined"
                              color={
                                enc.stream_role === "sub"
                                  ? "primary"
                                  : "default"
                              }
                              label={
                                enc.stream_role === "main"
                                  ? "HD"
                                  : enc.stream_role === "sub"
                                    ? "SD"
                                    : "SD2"
                              }
                              sx={{ height: 20 }}
                            />
                          </Stack>
                          <Typography
                            variant="caption"
                            color="text.secondary"
                            sx={{ display: "block", mt: 0.25 }}
                          >
                            {enc.profile_name}
                          </Typography>
                        </TableCell>

                        <TableCell>{enc.encoding}</TableCell>

                        <TableCell>
                          {resChoices.length > 1 ? (
                            <Select
                              size="small"
                              value={draft.resolution}
                              onChange={(e) =>
                                handleFieldChange(
                                  enc.encoder_token,
                                  "resolution",
                                  String(e.target.value),
                                )
                              }
                              sx={{ minWidth: 112 }}
                            >
                              {resChoices.map((r) => (
                                <MenuItem key={r} value={r}>
                                  {r}
                                </MenuItem>
                              ))}
                            </Select>
                          ) : (
                            <Typography variant="body2">
                              {currentResStr || "—"}
                            </Typography>
                          )}
                        </TableCell>

                        <TableCell>
                          <TextField
                            size="small"
                            type="number"
                            value={draft.fps}
                            onChange={(e) =>
                              handleFieldChange(
                                enc.encoder_token,
                                "fps",
                                e.target.value,
                              )
                            }
                            slotProps={{
                              htmlInput: {
                                min: enc.options?.fps_min ?? 1,
                                max: enc.options?.fps_max ?? 60,
                              },
                            }}
                            sx={{ width: 72 }}
                          />
                        </TableCell>

                        <TableCell>
                          <TextField
                            size="small"
                            type="number"
                            value={draft.bitrate_kbps}
                            onChange={(e) =>
                              handleFieldChange(
                                enc.encoder_token,
                                "bitrate_kbps",
                                e.target.value,
                              )
                            }
                            slotProps={{
                              htmlInput: {
                                min: enc.options?.bitrate_min ?? 32,
                                max: enc.options?.bitrate_max ?? 16384,
                              },
                            }}
                            sx={{ width: 92 }}
                          />
                        </TableCell>

                        <TableCell>
                          <Stack
                            direction="row"
                            spacing={0.75}
                            alignItems="center"
                          >
                            <TextField
                              size="small"
                              type="number"
                              value={draft.gov_length}
                              onChange={(e) =>
                                handleFieldChange(
                                  enc.encoder_token,
                                  "gov_length",
                                  e.target.value,
                                )
                              }
                              slotProps={{
                                htmlInput: {
                                  min: enc.options?.gov_min ?? 1,
                                  max: enc.options?.gov_max ?? 300,
                                },
                              }}
                              sx={{ width: 78 }}
                            />
                            {liveSec ? (
                              <Chip
                                size="small"
                                label={`~${liveSec}s`}
                                color={
                                  Number(liveSec) <= 1.6 ? "success" : "warning"
                                }
                                variant="outlined"
                                sx={{ height: 22 }}
                              />
                            ) : null}
                          </Stack>
                        </TableCell>

                        <TableCell align="right">
                          <Button
                            size="small"
                            variant="outlined"
                            disabled={!rowUpdate || isBusy}
                            onClick={() => {
                              if (rowUpdate) {
                                handleApplyUpdates([rowUpdate]);
                              }
                            }}
                          >
                            Apply
                          </Button>
                        </TableCell>
                      </TableRow>
                    );
                  })}
                  {visibleEncoders.length === 0 && !fetchEncoders.isPending ? (
                    <TableRow>
                      <TableCell colSpan={7} align="center">
                        <Typography
                          variant="body2"
                          color="text.secondary"
                          sx={{ py: 2 }}
                        >
                          No matching encoder streams returned for this filter.
                        </Typography>
                      </TableCell>
                    </TableRow>
                  ) : null}
                </TableBody>
              </Table>
            </TableContainer>
          )}
        </>
      )}

      <Stack
        direction={{ xs: "column", sm: "row" }}
        spacing={1.5}
        alignItems={{ xs: "flex-start", sm: "center" }}
        justifyContent="space-between"
        sx={{ pt: 0.5 }}
      >
        <Typography variant="caption" color="text.secondary">
          Changes persist on the NVR/camera via ONVIF
          SetVideoEncoderConfiguration.
        </Typography>
        <Stack direction="row" spacing={1} alignItems="center">
          {pendingUpdates.length > 0 ? (
            <Button
              variant="contained"
              size="small"
              disabled={isBusy}
              onClick={() => {
                handleApplyUpdates(pendingUpdates);
              }}
            >
              Apply {pendingUpdates.length} Edited
            </Button>
          ) : null}
          {footerActions}
        </Stack>
      </Stack>
    </Stack>
  );
}

export function OnvifEncoderDialog({
  open,
  onClose,
  onApplied,
}: OnvifEncoderDialogProps) {
  return (
    <Dialog
      open={open}
      onClose={onClose}
      maxWidth="lg"
      fullWidth
      data-testid="onvif-encoder-dialog"
    >
      <DialogTitle sx={{ pb: 1, pr: 6, position: "relative" }}>
        <Stack direction="row" alignItems="center" spacing={1}>
          <SettingsAdjust size={20} />
          <Typography variant="h6" component="span" sx={{ fontWeight: 700 }}>
            ONVIF Stream Encoder &amp; Substream Optimizer
          </Typography>
        </Stack>
        <IconButton
          aria-label="Close"
          data-testid="onvif-encoder-close-button"
          onClick={onClose}
          size="small"
          sx={{
            position: "absolute",
            right: 12,
            top: 12,
            color: "text.secondary",
          }}
        >
          <Close size={20} />
        </IconButton>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
          Tune NVR/DVR or camera I-frame interval (GOP), bitrate, FPS, and
          resolution directly from TNS over ONVIF without opening the NVR web
          UI.
        </Typography>
      </DialogTitle>

      <DialogContent dividers>
        <OnvifEncoderPanel
          active={open}
          onApplied={onApplied}
          footerActions={<Button onClick={onClose}>Close</Button>}
        />
      </DialogContent>
    </Dialog>
  );
}
