import { Launch, MachineLearning, Renew } from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import Divider from "@mui/material/Divider";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";
import { Link as RouterLink } from "react-router-dom";

import type {
  ComputeBadge,
  ComputeInventory,
  ComputePrefs,
  UpdateComputePayload,
} from "lib/api/recording";

type StatusFilter = "all" | "on" | "off" | "needs_attention";

const BADGE_LABEL: Record<ComputeBadge, string> = {
  on: "On",
  starting: "Starting",
  failed: "Failed",
  missing_deps: "Missing deps",
  off_needs_config: "Off — needs config",
  remote: "Remote",
};

const BADGE_COLOR: Record<
  ComputeBadge,
  "success" | "info" | "error" | "warning" | "default"
> = {
  on: "success",
  starting: "info",
  failed: "error",
  missing_deps: "warning",
  off_needs_config: "default",
  remote: "info",
};

interface ComputeAcceleratorsPanelProps {
  inventory: ComputeInventory | undefined;
  saving: boolean;
  onSave: (payload: UpdateComputePayload) => void;
}

export default function ComputeAcceleratorsPanel({
  inventory,
  saving,
  onSave,
}: ComputeAcceleratorsPanelProps) {
  const [filter, setFilter] = useState<StatusFilter>("all");
  const [draft, setDraft] = useState<ComputePrefs | null>(null);

  const prefs = draft ?? inventory?.prefs;
  const hardware = inventory?.hardware;
  const summary = inventory?.summary;

  const rows = useMemo(() => {
    const all = inventory?.rows ?? [];
    if (filter === "all") return all;
    if (filter === "on") return all.filter((r) => r.badge === "on");
    if (filter === "off")
      return all.filter((r) => r.badge === "off_needs_config");
    return all.filter(
      (r) =>
        r.badge === "failed" ||
        r.badge === "missing_deps" ||
        Boolean(r.warning),
    );
  }, [inventory?.rows, filter]);

  if (!inventory || !prefs) {
    return (
      <Alert severity="info">
        Compute inventory is unavailable. Save recording settings once, then
        reopen this tab.
      </Alert>
    );
  }

  const setGlobal = (value: string) => {
    setDraft({ ...prefs, global_ai_device: value });
  };

  const setComponentDevice = (
    name: string,
    deviceKey: string,
    value: string,
  ) => {
    const nextComponents = {
      ...prefs.components,
      [name]: {
        ...(prefs.components[name] || {}),
        [deviceKey]: value,
      },
    };
    const next: ComputePrefs = {
      ...prefs,
      components: nextComponents,
    };
    if (name === "ffmpeg" && deviceKey === "hwaccel") {
      next.ffmpeg_hwaccel = value;
    }
    setDraft(next);
  };

  const hwLine = [
    hardware?.cuda_available
      ? `CUDA${hardware.cuda_device_name ? `: ${hardware.cuda_device_name}` : ""}${
          hardware.cuda_device_count ? ` ×${hardware.cuda_device_count}` : ""
        }`
      : "CUDA: no",
    hardware?.openvino_available ? "OpenVINO: yes" : "OpenVINO: no",
    hardware?.hwaccel_backend
      ? `Decode: ${hardware.hwaccel_backend}`
      : null,
    hardware?.ai_accelerator
      ? `AI tier: ${hardware.ai_accelerator}`
      : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <Stack spacing={3}>
      <Card variant="outlined" sx={{ borderRadius: 2 }}>
        <CardContent sx={{ p: 2.5 }}>
          <Stack spacing={1.5}>
            <Stack direction="row" spacing={1} alignItems="center">
              <MachineLearning size={22} />
              <Typography variant="h6" sx={{ fontWeight: 700 }}>
                Detected hardware
              </Typography>
            </Stack>
            <Typography variant="body2" color="text.secondary">
              {hwLine || "Probing host accelerators…"}
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Recommended: Auto (CUDA → OpenVINO → CPU). Device prefs apply when
              a component is enabled.
            </Typography>
          </Stack>
        </CardContent>
      </Card>

      {summary ? (
        <Stack
          direction="row"
          spacing={1}
          flexWrap="wrap"
          useFlexGap
          alignItems="center"
        >
          {(
            [
              ["all", "All"],
              ["on", `On: ${summary.on}`],
              ["off", `Off: ${summary.off_needs_config}`],
              ["needs_attention", `Needs attention: ${summary.needs_attention}`],
            ] as const
          ).map(([key, label]) => (
            <Chip
              key={key}
              label={label}
              size="small"
              color={filter === key ? "primary" : "default"}
              variant={filter === key ? "filled" : "outlined"}
              onClick={() => setFilter(key)}
              sx={{ fontWeight: 600 }}
            />
          ))}
          <Typography variant="caption" color="text.secondary" sx={{ ml: 1 }}>
            Failed: {summary.failed} · Missing deps: {summary.missing_deps} ·
            Remote: {summary.remote}
          </Typography>
        </Stack>
      ) : null}

      <Card variant="outlined" sx={{ borderRadius: 2 }}>
        <CardContent sx={{ p: 2.5 }}>
          <Stack
            direction={{ xs: "column", sm: "row" }}
            spacing={2}
            alignItems={{ sm: "center" }}
            justifyContent="space-between"
          >
            <Box sx={{ flex: 1, minWidth: 220 }}>
              <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 1 }}>
                Global AI accelerator
              </Typography>
              <TextField
                select
                fullWidth
                size="small"
                label="Default for Inherit"
                value={
                  ["auto", "cpu", "cuda:0", "openvino"].includes(
                    prefs.global_ai_device,
                  )
                    ? prefs.global_ai_device
                    : "__custom__"
                }
                onChange={(e) => {
                  const val = e.target.value;
                  if (val === "__custom__") {
                    setGlobal(prefs.global_ai_device || "cuda:1");
                  } else {
                    setGlobal(val);
                  }
                }}
              >
                <MenuItem value="auto">Auto</MenuItem>
                <MenuItem value="cpu">CPU</MenuItem>
                <MenuItem
                  value="cuda:0"
                  disabled={hardware?.cuda_available === false}
                >
                  NVIDIA CUDA (cuda:0)
                </MenuItem>
                <MenuItem
                  value="openvino"
                  disabled={hardware?.openvino_available === false}
                >
                  OpenVINO
                </MenuItem>
                <MenuItem value="__custom__">Custom…</MenuItem>
              </TextField>
              {!["auto", "cpu", "cuda:0", "openvino"].includes(
                prefs.global_ai_device,
              ) ? (
                <TextField
                  fullWidth
                  size="small"
                  sx={{ mt: 1 }}
                  label="Custom global device"
                  value={prefs.global_ai_device}
                  onChange={(e) => setGlobal(e.target.value)}
                />
              ) : null}
            </Box>
            <Stack direction="row" spacing={1}>
              <Button
                variant="outlined"
                startIcon={<Renew size={16} />}
                disabled={saving || !inventory.recommended}
                onClick={() => {
                  onSave({ apply_recommended: true });
                  setDraft(null);
                }}
              >
                Apply recommended
              </Button>
              <Button
                variant="contained"
                disabled={saving || !draft}
                onClick={() => {
                  if (!draft) return;
                  onSave({ prefs: draft });
                  setDraft(null);
                }}
              >
                Save compute settings
              </Button>
            </Stack>
          </Stack>
        </CardContent>
      </Card>

      <Stack spacing={1.5}>
        {rows.map((row) => {
          const deviceKey = row.device_key;
          const canPick =
            !row.remote && Boolean(deviceKey) && row.options.length > 0;
          const current =
            deviceKey && prefs.components[row.name]
              ? prefs.components[row.name][deviceKey] ||
                row.current_device ||
                "inherit"
              : row.current_device || "inherit";

          return (
            <Card key={row.name} variant="outlined" sx={{ borderRadius: 2 }}>
              <CardContent sx={{ p: 2 }}>
                <Stack spacing={1}>
                  <Stack
                    direction={{ xs: "column", sm: "row" }}
                    justifyContent="space-between"
                    spacing={1}
                    alignItems={{ sm: "center" }}
                  >
                    <Stack direction="row" spacing={1} alignItems="center">
                      <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
                        {row.title}
                      </Typography>
                      <Chip
                        size="small"
                        label={
                          row.name === "yolo" && row.badge === "starting"
                            ? "Warming up"
                            : BADGE_LABEL[row.badge]
                        }
                        color={BADGE_COLOR[row.badge]}
                        sx={{ fontWeight: 600 }}
                      />
                    </Stack>
                    <Button
                      size="small"
                      component={RouterLink}
                      to={row.configure_path}
                      endIcon={<Launch size={14} />}
                    >
                      Configure
                    </Button>
                  </Stack>

                  <Stack direction="row" spacing={0.75} flexWrap="wrap" useFlexGap>
                    {row.features.map((feat) => (
                      <Chip
                        key={`${row.name}-${feat}`}
                        size="small"
                        variant="outlined"
                        label={feat}
                      />
                    ))}
                  </Stack>

                  {row.runtime ? (
                    <Typography variant="caption" color="text.secondary">
                      Runtime: {row.runtime}
                    </Typography>
                  ) : null}

                  {row.warning ? (
                    <Alert severity="warning" sx={{ py: 0 }}>
                      {row.warning}
                    </Alert>
                  ) : null}

                  {row.badge === "off_needs_config" && canPick ? (
                    <Typography variant="caption" color="text.secondary">
                      Device pref saved — applies when you enable {row.title} on
                      Components.
                    </Typography>
                  ) : null}

                  {canPick && deviceKey ? (
                    <TextField
                      select
                      size="small"
                      label="Device"
                      sx={{ maxWidth: 360, mt: 0.5 }}
                      value={
                        row.options.some((o) => o.value === current)
                          ? current
                          : current || "inherit"
                      }
                      onChange={(e) =>
                        setComponentDevice(row.name, deviceKey, e.target.value)
                      }
                    >
                      {row.options.map((opt) => (
                        <MenuItem
                          key={opt.value}
                          value={opt.value}
                          disabled={
                            opt.value.startsWith("cuda") &&
                            hardware?.cuda_available === false
                          }
                        >
                          {opt.label}
                        </MenuItem>
                      ))}
                    </TextField>
                  ) : null}

                  {row.remote ? (
                    <Typography variant="body2" color="text.secondary">
                      Runs on a remote host — set host/port on the Components
                      page. No local GPU setting.
                    </Typography>
                  ) : null}

                  {row.name === "darknet" ? (
                    <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
                      <TextField
                        select
                        size="small"
                        label="DNN backend"
                        sx={{ minWidth: 180 }}
                        value={
                          prefs.components.darknet?.dnn_backend || "inherit"
                        }
                        onChange={(e) =>
                          setComponentDevice(
                            "darknet",
                            "dnn_backend",
                            e.target.value,
                          )
                        }
                      >
                        <MenuItem value="inherit">Inherit</MenuItem>
                        <MenuItem value="default">default</MenuItem>
                        <MenuItem value="opencv">opencv</MenuItem>
                        <MenuItem value="openvino">openvino</MenuItem>
                      </TextField>
                      <TextField
                        select
                        size="small"
                        label="DNN target"
                        sx={{ minWidth: 180 }}
                        value={prefs.components.darknet?.dnn_target || "inherit"}
                        onChange={(e) =>
                          setComponentDevice(
                            "darknet",
                            "dnn_target",
                            e.target.value,
                          )
                        }
                      >
                        <MenuItem value="inherit">Inherit</MenuItem>
                        <MenuItem value="cpu">cpu</MenuItem>
                        <MenuItem value="opencl">opencl</MenuItem>
                        <MenuItem value="opencl_fp16">opencl_fp16</MenuItem>
                      </TextField>
                    </Stack>
                  ) : null}
                </Stack>
              </CardContent>
            </Card>
          );
        })}
      </Stack>

      <Divider />
      <Typography variant="caption" color="text.secondary">
        Enabling/disabling components still happens on the Components page. This
        tab only chooses how they run on your hardware.
      </Typography>
    </Stack>
  );
}
