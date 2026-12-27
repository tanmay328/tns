import { View, ViewOff } from "@carbon/icons-react";
import Button from "@mui/material/Button";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";

import {
  ConnectRow,
  DeviceConnectTable,
  LoginOverride,
} from "components/camera/DeviceConnectTable";
import { useConnectQueue } from "hooks/useConnectQueue";
import { ConnectOptions, ConnectTarget } from "lib/directCameras";

export type ConnectCandidate = ConnectRow &
  Pick<ConnectTarget, "onvifPort" | "brandHint">;

/** Login fields plus the connection queue shared by both direct wizards. */
export function useConnectStep(
  candidates: ConnectCandidate[],
  initialPassword = "",
) {
  const queue = useConnectQueue();
  const { connect, forget } = queue;
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState(initialPassword);
  const [perCamera, setPerCamera] = useState(false);
  const [overrides, setOverrides] = useState<Record<string, LoginOverride>>({});

  const toTarget = (candidate: ConnectCandidate): ConnectTarget => ({
    key: candidate.key,
    host: candidate.host,
    onvifPort: candidate.onvifPort,
    brandHint: candidate.brandHint,
    username: (overrides[candidate.key]?.username || username).trim(),
    password: overrides[candidate.key]?.password || password,
  });

  // A candidate re-pointed at another address has to connect again.
  const connected = candidates.filter((candidate) => {
    const outcome = queue.outcomes[candidate.key];
    return (
      outcome?.status === "ready" && outcome.stream?.host === candidate.host
    );
  });
  const isBusy = candidates.some((candidate) =>
    ["queued", "connecting"].includes(
      queue.outcomes[candidate.key]?.status ?? "",
    ),
  );
  const pending = candidates.filter(
    (candidate) => !connected.includes(candidate),
  );

  const connectPending = () => connect(pending.map(toTarget));
  const retry = (key: string, options?: ConnectOptions) => {
    const candidate = candidates.find((item) => item.key === key);
    if (candidate) {
      connect([toTarget(candidate)], options);
    }
  };
  const changeOverride = (key: string, override: LoginOverride) => {
    setOverrides((previous) => ({ ...previous, [key]: override }));
    if (queue.outcomes[key]?.status === "ready") {
      forget(key);
    }
  };

  return {
    ...queue,
    username,
    setUsername,
    password,
    setPassword,
    perCamera,
    setPerCamera,
    overrides,
    changeOverride,
    connected,
    pending,
    isBusy,
    connectPending,
    retry,
  };
}

export function ConnectStep({
  step,
  candidates,
  onUseNvr,
}: {
  step: ReturnType<typeof useConnectStep>;
  candidates: ConnectCandidate[];
  onUseNvr?: () => void;
}) {
  const [showPassword, setShowPassword] = useState(false);
  const attention = useMemo(
    () =>
      candidates.filter((candidate) => {
        const status = step.outcomes[candidate.key]?.status;
        return status && !["queued", "connecting", "ready"].includes(status);
      }).length,
    [candidates, step.outcomes],
  );

  return (
    <Stack spacing={2}>
      <Paper variant="outlined" sx={{ p: 2 }}>
        <Stack spacing={1.5}>
          <Typography variant="subtitle2">Camera login</Typography>
          <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
            <TextField
              label="Shared username"
              size="small"
              fullWidth
              autoComplete="off"
              value={step.username}
              onChange={(e) => step.setUsername(e.target.value)}
            />
            <TextField
              label="Shared password"
              size="small"
              fullWidth
              type={showPassword ? "text" : "password"}
              autoComplete="new-password"
              value={step.password}
              onChange={(e) => step.setPassword(e.target.value)}
              slotProps={{
                input: {
                  endAdornment: (
                    <InputAdornment position="end">
                      <IconButton
                        size="small"
                        edge="end"
                        aria-label={
                          showPassword ? "Hide password" : "Show password"
                        }
                        onClick={() => setShowPassword(!showPassword)}
                      >
                        {showPassword ? (
                          <ViewOff size={16} />
                        ) : (
                          <View size={16} />
                        )}
                      </IconButton>
                    </InputAdornment>
                  ),
                },
              }}
            />
            <Button
              variant="contained"
              disabled={step.isBusy || step.pending.length === 0}
              onClick={step.connectPending}
              sx={{ flexShrink: 0, minWidth: 130 }}
            >
              {step.isBusy ? "Connecting..." : "Connect"}
            </Button>
          </Stack>
          <FormControlLabel
            control={
              <Switch
                size="small"
                checked={step.perCamera}
                onChange={(e) => step.setPerCamera(e.target.checked)}
              />
            }
            label="Some cameras have a different login"
          />
        </Stack>
      </Paper>
      <Typography variant="body2" color="text.secondary" aria-live="polite">
        {[
          `${candidates.length} selected`,
          `${step.connected.length} ready`,
          attention > 0
            ? `${attention} need${attention === 1 ? "s" : ""} attention`
            : "",
        ]
          .filter(Boolean)
          .join(" · ")}
      </Typography>
      <DeviceConnectTable
        rows={candidates}
        outcomes={step.outcomes}
        overrides={step.overrides}
        perCamera={step.perCamera}
        onOverrideChange={step.changeOverride}
        onRetry={step.retry}
        onAccept={step.accept}
        onUseNvr={onUseNvr}
      />
    </Stack>
  );
}
