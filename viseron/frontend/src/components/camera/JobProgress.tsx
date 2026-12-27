import {
  CheckmarkFilled,
  ErrorFilled,
  Time,
  WarningAlt,
} from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import CircularProgress from "@mui/material/CircularProgress";
import LinearProgress from "@mui/material/LinearProgress";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import { ReactElement, ReactNode } from "react";

import { JobItem, JobItemStatus, useProvisionJob } from "lib/api/provision";

const STATUS: Record<
  JobItemStatus,
  { color: string; icon: ReactElement; text: string }
> = {
  pending: {
    color: "text.secondary",
    icon: <Time size={20} />,
    text: "Waiting",
  },
  running: {
    color: "info.main",
    icon: <CircularProgress size={18} color="inherit" />,
    text: "Working. This can take a minute",
  },
  ok: {
    color: "success.main",
    icon: <CheckmarkFilled size={20} />,
    text: "Done",
  },
  failed: {
    color: "error.main",
    icon: <ErrorFilled size={20} />,
    text: "Failed",
  },
  attention: {
    color: "warning.main",
    icon: <WarningAlt size={20} />,
    text: "Needs you",
  },
};

function summary(items: JobItem[]) {
  const done = items.filter((item) => item.status === "ok").length;
  return {
    severity:
      done === items.length ? ("success" as const) : ("warning" as const),
    text:
      done === items.length
        ? `Finished ${done} camera${done === 1 ? "" : "s"}.`
        : `Finished ${done} of ${items.length}. The others were not changed unless noted below.`,
  };
}

/** Live per-camera result list of a background task. */
export function JobProgress({
  job,
  renderAction,
}: {
  job: ReturnType<typeof useProvisionJob>;
  renderAction?: (item: JobItem) => ReactNode;
}) {
  if (job.isLost && !job.isDone) {
    return (
      <Alert severity="warning">
        TNS lost track of this task, probably because it restarted. Check the
        cameras before you try again.
      </Alert>
    );
  }
  const finished = job.isDone ? summary(job.items) : null;
  return (
    <Stack spacing={2}>
      {finished ? (
        <Alert severity={finished.severity}>{finished.text}</Alert>
      ) : (
        <LinearProgress aria-label="Task progress" />
      )}
      <Paper variant="outlined" sx={{ maxHeight: 380, overflowY: "auto" }}>
        <List dense>
          {job.items.map((item) => {
            const { color, icon, text } = STATUS[item.status];
            return (
              <ListItem
                key={item.key}
                secondaryAction={renderAction?.(item)}
                data-testid={`job-item-${item.key}`}
              >
                <ListItemIcon sx={{ minWidth: 36, color }}>{icon}</ListItemIcon>
                <ListItemText
                  primary={
                    item.name === item.host
                      ? item.host
                      : `${item.name} · ${item.host}`
                  }
                  secondary={item.message || text}
                />
              </ListItem>
            );
          })}
        </List>
      </Paper>
    </Stack>
  );
}
