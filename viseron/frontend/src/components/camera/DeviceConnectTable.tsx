import { Renew } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Divider from "@mui/material/Divider";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState } from "react";

import { ConnectionStatusChip } from "components/camera/ConnectionStatusChip";
import { ConnectOptions, ConnectOutcome } from "lib/directCameras";

export interface ConnectRow {
  key: string;
  title: string;
  host: string;
}

export interface LoginOverride {
  username?: string;
  password?: string;
}

interface DeviceConnectTableProps {
  rows: ConnectRow[];
  outcomes: Record<string, ConnectOutcome>;
  overrides: Record<string, LoginOverride>;
  /** Show login fields on every row, not only where the login failed. */
  perCamera: boolean;
  onOverrideChange: (key: string, override: LoginOverride) => void;
  onRetry: (key: string, options?: ConnectOptions) => void;
  onAccept: (key: string) => void;
  onUseNvr?: () => void;
}

function describeConnection({ stream }: ConnectOutcome): string {
  if (!stream) {
    return "";
  }
  const { manufacturer, model } = stream.device;
  return [
    [manufacturer, model].filter(Boolean).join(" "),
    stream.mainInfo && `Main ${stream.mainInfo}`,
    stream.subInfo && `Sub ${stream.subInfo}`,
    stream.presetLabel && `RTSP preset: ${stream.presetLabel}`,
  ]
    .filter(Boolean)
    .join(" · ");
}

function ConnectRowItem({
  row,
  outcome,
  override,
  perCamera,
  onOverrideChange,
  onRetry,
  onAccept,
  onUseNvr,
}: {
  row: ConnectRow;
  outcome?: ConnectOutcome;
  override: LoginOverride;
} & Omit<DeviceConnectTableProps, "rows" | "outcomes" | "overrides">) {
  const [path, setPath] = useState("");
  const status = outcome?.status;
  const busy = status === "queued" || status === "connecting";
  const showLogin = perCamera || status === "auth_failed";
  const canRetry =
    status === "auth_failed" || status === "unreachable" || status === "error";
  const details = outcome ? describeConnection(outcome) : "";

  return (
    <Box sx={{ p: 1.5 }} data-testid={`connect-row-${row.key}`}>
      <Stack
        direction={{ xs: "column", sm: "row" }}
        spacing={1.5}
        alignItems={{ xs: "stretch", sm: "center" }}
      >
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Typography variant="body2" fontWeight={600} noWrap>
            {row.title}
          </Typography>
          <Typography variant="caption" color="text.secondary">
            {[row.title === row.host ? "" : row.host, details]
              .filter(Boolean)
              .join(" · ")}
          </Typography>
        </Box>
        {showLogin ? (
          <Stack direction="row" spacing={1}>
            <TextField
              label="Username"
              size="small"
              autoComplete="off"
              disabled={busy}
              value={override.username ?? ""}
              placeholder="Shared"
              onChange={(e) =>
                onOverrideChange(row.key, {
                  ...override,
                  username: e.target.value,
                })
              }
              sx={{ width: 130 }}
            />
            <TextField
              label="Password"
              size="small"
              type="password"
              autoComplete="new-password"
              disabled={busy}
              value={override.password ?? ""}
              placeholder="Shared"
              onChange={(e) =>
                onOverrideChange(row.key, {
                  ...override,
                  password: e.target.value,
                })
              }
              sx={{ width: 130 }}
            />
          </Stack>
        ) : null}
        <Box sx={{ minWidth: 130 }}>
          <ConnectionStatusChip status={status} />
        </Box>
      </Stack>
      {outcome?.message ? (
        <Typography
          variant="caption"
          color="text.secondary"
          sx={{ display: "block", mt: 0.5 }}
        >
          {outcome.message}
        </Typography>
      ) : null}
      {status === "no_stream" ? (
        <Stack direction="row" spacing={1} sx={{ mt: 1 }}>
          <TextField
            label="RTSP path"
            size="small"
            fullWidth
            placeholder="/stream1"
            value={path}
            onChange={(e) => setPath(e.target.value)}
          />
          <Button
            size="small"
            variant="outlined"
            disabled={!path.trim()}
            onClick={() => onRetry(row.key, { path: path.trim() })}
          >
            Try
          </Button>
        </Stack>
      ) : null}
      {canRetry || status === "recorder" ? (
        <Stack direction="row" spacing={1} sx={{ mt: 1 }}>
          {canRetry ? (
            <Button
              size="small"
              variant="outlined"
              startIcon={<Renew size={16} />}
              onClick={() => onRetry(row.key)}
            >
              Retry
            </Button>
          ) : null}
          {status === "auth_failed" ? (
            <Button
              size="small"
              onClick={() => onRetry(row.key, { skipOnvif: true })}
            >
              Try without ONVIF
            </Button>
          ) : null}
          {status === "recorder" ? (
            <>
              {onUseNvr ? (
                <Button size="small" variant="outlined" onClick={onUseNvr}>
                  Use NVR / DVR setup
                </Button>
              ) : null}
              <Button size="small" onClick={() => onAccept(row.key)}>
                It is one camera
              </Button>
            </>
          ) : null}
        </Stack>
      ) : null}
    </Box>
  );
}

export function DeviceConnectTable({
  rows,
  outcomes,
  overrides,
  perCamera,
  onOverrideChange,
  onRetry,
  onAccept,
  onUseNvr,
}: DeviceConnectTableProps) {
  return (
    <Paper variant="outlined" sx={{ maxHeight: 380, overflowY: "auto" }}>
      <Stack divider={<Divider />}>
        {rows.map((row) => (
          <ConnectRowItem
            key={row.key}
            row={row}
            outcome={outcomes[row.key]}
            override={overrides[row.key] ?? {}}
            perCamera={perCamera}
            onOverrideChange={onOverrideChange}
            onRetry={onRetry}
            onAccept={onAccept}
            onUseNvr={onUseNvr}
          />
        ))}
      </Stack>
    </Paper>
  );
}
