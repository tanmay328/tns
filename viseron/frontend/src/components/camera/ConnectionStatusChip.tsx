import {
  CheckmarkFilled,
  DataBase,
  Locked,
  Time,
  Unlink,
  WarningAlt,
} from "@carbon/icons-react";
import Chip, { ChipProps } from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import { ReactElement } from "react";

import { ConnectStatus } from "lib/directCameras";

const STATUS: Record<
  ConnectStatus,
  { label: string; color: ChipProps["color"]; icon: ReactElement }
> = {
  queued: { label: "Waiting", color: "default", icon: <Time size={16} /> },
  connecting: {
    label: "Connecting",
    color: "info",
    icon: <CircularProgress size={12} color="inherit" />,
  },
  ready: {
    label: "Ready",
    color: "success",
    icon: <CheckmarkFilled size={16} />,
  },
  auth_failed: {
    label: "Wrong password",
    color: "error",
    icon: <Locked size={16} />,
  },
  no_stream: {
    label: "Path needed",
    color: "warning",
    icon: <WarningAlt size={16} />,
  },
  unreachable: {
    label: "Unreachable",
    color: "error",
    icon: <Unlink size={16} />,
  },
  recorder: {
    label: "NVR / DVR",
    color: "warning",
    icon: <DataBase size={16} />,
  },
  error: { label: "Failed", color: "error", icon: <WarningAlt size={16} /> },
};

export function ConnectionStatusChip({ status }: { status?: ConnectStatus }) {
  if (!status) {
    return <Chip size="small" variant="outlined" label="Not connected" />;
  }
  const { label, color, icon } = STATUS[status];
  return (
    <Chip
      size="small"
      variant="outlined"
      color={color}
      icon={icon}
      label={label}
    />
  );
}
