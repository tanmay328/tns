import { Close, Time } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import Divider from "@mui/material/Divider";
import Grid from "@mui/material/Grid";
import IconButton from "@mui/material/IconButton";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { Dayjs } from "dayjs";
import { useEffect, useMemo, useState } from "react";
import { Link, useInRouterContext } from "react-router-dom";
import {
  type TrespassDirectionFilter,
  type TrespassFilterMode,
  matchesAnalyticsSnapshotScope,
} from "stores/RecordingTypeFilterStore";

import { BASE_PATH } from "lib/api/client";
import {
  type AnalyticsSnapshot,
  type AnalyticsSnapshotKind,
  useAnalyticsSnapshots,
} from "lib/api/recordings";
import {
  DATE_FORMAT,
  getDayjsFromDateString,
  getDayjsFromUnixTimestamp,
  getDisplayDateStringFromDayjs,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";

type AnalyticsSnapshotGridProps = {
  cameraIdentifier: string;
  kind: AnalyticsSnapshotKind;
  failed?: boolean;
  startDate?: Dayjs | null;
  endDate?: Dayjs | null;
  trespassFilterMode?: TrespassFilterMode;
  trespassDirectionFilter?: TrespassDirectionFilter;
  onResetTrespassFilter?: () => void;
  onResetTrespassDirection?: () => void;
  onSnapshotDatesChange?: (dates: string[]) => void;
};

type SnapshotDateGroup = {
  date: string;
  displayDate: string;
  items: AnalyticsSnapshot[];
};

function resolveSnapshotSrc(url: string): string {
  if (url.startsWith("http://") || url.startsWith("https://")) {
    return url;
  }
  if (url.startsWith("/")) {
    return `${BASE_PATH}${url}`;
  }
  return `${BASE_PATH}/${url}`;
}

export default function AnalyticsSnapshotGrid({
  cameraIdentifier,
  kind,
  failed = true,
  startDate = null,
  endDate = null,
  trespassFilterMode = "all",
  trespassDirectionFilter = "both",
  onResetTrespassFilter,
  onResetTrespassDirection,
  onSnapshotDatesChange,
}: AnalyticsSnapshotGridProps) {
  const [selectedSnapshot, setSelectedSnapshot] =
    useState<AnalyticsSnapshot | null>(null);
  const inRouter = useInRouterContext();
  const snapshotsQuery = useAnalyticsSnapshots({
    camera_identifier: cameraIdentifier,
    kind,
    failed,
    include_all_detections:
      kind === "trespass" && trespassFilterMode === "all",
  });

  const rawSnapshots = useMemo(
    () => snapshotsQuery.data ?? [],
    [snapshotsQuery.data],
  );

  const snapshots = useMemo(
    () =>
      rawSnapshots.filter((snap) =>
        matchesAnalyticsSnapshotScope(
          snap,
          kind,
          trespassFilterMode,
          trespassDirectionFilter,
        ),
      ),
    [rawSnapshots, kind, trespassFilterMode, trespassDirectionFilter],
  );

  const allSnapshotDates = useMemo(() => {
    const dates = new Set<string>();
    for (const snap of snapshots) {
      dates.add(getDayjsFromUnixTimestamp(snap.mtime).format(DATE_FORMAT));
    }
    return Array.from(dates).sort().reverse();
  }, [snapshots]);

  useEffect(() => {
    onSnapshotDatesChange?.(allSnapshotDates);
  }, [allSnapshotDates, onSnapshotDatesChange]);

  const dateGroups = useMemo<SnapshotDateGroup[]>(() => {
    const byDate = new Map<string, AnalyticsSnapshot[]>();
    for (const snap of snapshots) {
      const d = getDayjsFromUnixTimestamp(snap.mtime);
      const afterStart = !startDate || !d.isBefore(startDate, "day");
      const beforeEnd = !endDate || !d.isAfter(endDate, "day");
      if (afterStart && beforeEnd) {
        const dateKey = d.format(DATE_FORMAT);
        const list = byDate.get(dateKey);
        if (list) {
          list.push(snap);
        } else {
          byDate.set(dateKey, [snap]);
        }
      }
    }

    return Array.from(byDate.entries())
      .sort(([a], [b]) => b.localeCompare(a))
      .map(([date, items]) => ({
        date,
        displayDate: getDisplayDateStringFromDayjs(getDayjsFromDateString(date)),
        items: items.slice().sort((a, b) => b.mtime - a.mtime),
      }));
  }, [snapshots, startDate, endDate]);

  const totalFilteredCount = useMemo(
    () => dateGroups.reduce((sum, group) => sum + group.items.length, 0),
    [dateGroups],
  );

  if (snapshotsQuery.isPending) {
    return (
      <Stack alignItems="center" spacing={1} sx={{ py: 6 }}>
        <CircularProgress size={28} />
        <Typography variant="body2" color="text.secondary">
          Loading snapshots…
        </Typography>
      </Stack>
    );
  }

  if (snapshotsQuery.isError) {
    return (
      <Paper variant="outlined" sx={{ p: 4, textAlign: "center", mt: 1 }}>
        <Typography variant="body1" color="text.secondary">
          Could not load analytics snapshots.
        </Typography>
        <Typography variant="caption" color="error">
          {snapshotsQuery.error?.message}
        </Typography>
      </Paper>
    );
  }

  if (rawSnapshots.length === 0) {
    return (
      <Paper
        variant="outlined"
        data-testid="analytics-snapshots-empty"
        sx={{ p: 4, textAlign: "center", mt: 1 }}
      >
        <Typography variant="body1" color="text.secondary">
          No annotated snapshots yet for this analytics type.
        </Typography>
      </Paper>
    );
  }

  if (snapshots.length === 0) {
    return (
      <Paper
        variant="outlined"
        data-testid="analytics-snapshots-scope-empty"
        sx={{ p: 4, textAlign: "center", mt: 1 }}
      >
        <Stack spacing={1.5} alignItems="center">
          <Typography variant="body1" color="text.secondary">
            {trespassDirectionFilter !== "both"
              ? `No ${trespassDirectionFilter.toUpperCase()} tripwire trespassing snapshots found.`
              : "No tripwire trespassing snapshots found."}
          </Typography>
          <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
            {trespassDirectionFilter !== "both" && onResetTrespassDirection ? (
              <Button
                variant="outlined"
                size="small"
                data-testid="show-both-trespass-snapshots-button"
                onClick={onResetTrespassDirection}
              >
                Show BOTH
              </Button>
            ) : null}
            {onResetTrespassFilter ? (
              <Button
                variant="outlined"
                size="small"
                data-testid="show-all-trespass-snapshots-button"
                onClick={onResetTrespassFilter}
              >
                Show All Detection Events
              </Button>
            ) : null}
          </Stack>
        </Stack>
      </Paper>
    );
  }

  if (dateGroups.length === 0) {
    return (
      <Paper
        variant="outlined"
        data-testid="analytics-snapshots-date-empty"
        sx={{ p: 4, textAlign: "center", mt: 2 }}
      >
        <Typography variant="body1" color="text.secondary">
          No snapshots found in the selected date range.
        </Typography>
      </Paper>
    );
  }

  const selectedDayjs = selectedSnapshot
    ? getDayjsFromUnixTimestamp(selectedSnapshot.mtime)
    : null;

  return (
    <>
      <Typography
        variant="body2"
        color="text.secondary"
        sx={{ mb: 1.5 }}
        data-testid="analytics-snapshots-count"
      >
        {totalFilteredCount} snapshot{totalFilteredCount === 1 ? "" : "s"} across{" "}
        {dateGroups.length} {dateGroups.length === 1 ? "day" : "days"}
      </Typography>
      <Stack spacing={3} sx={{ mt: 1.5, pb: 3 }} data-testid="analytics-snapshots-grid">
        {dateGroups.map(({ date, displayDate, items }, dateIndex) => {
          const timelineHref = `/events?tab=timeline&date=${encodeURIComponent(date)}&camera=${encodeURIComponent(cameraIdentifier)}`;
          return (
            <Box
              key={date}
              data-testid={`analytics-snapshots-date-section-${date}`}
            >
              {dateIndex > 0 ? <Divider sx={{ mb: 2 }} /> : null}
              <Stack
                direction={{ xs: "column", sm: "row" }}
                alignItems={{ xs: "flex-start", sm: "center" }}
                justifyContent="space-between"
                spacing={1}
                sx={{ mb: 1.5 }}
              >
                <Stack
                  direction="row"
                  alignItems="center"
                  spacing={1}
                  flexWrap="wrap"
                  useFlexGap
                >
                  <Typography variant="h6" sx={{ fontWeight: 700 }}>
                    {displayDate}
                  </Typography>
                  <Chip
                    label={`${items.length} ${
                      items.length === 1 ? "Snapshot" : "Snapshots"
                    }`}
                    size="small"
                    variant="outlined"
                    color="info"
                  />
                </Stack>
                {inRouter ? (
                  <Button
                    size="small"
                    variant="outlined"
                    component={Link}
                    to={timelineHref}
                    startIcon={<Time size={16} />}
                    data-testid={`snapshots-timeline-date-${date}`}
                  >
                    Open in Timeline
                  </Button>
                ) : (
                  <Button
                    size="small"
                    variant="outlined"
                    component="a"
                    href={`#${timelineHref}`}
                    startIcon={<Time size={16} />}
                    data-testid={`snapshots-timeline-date-${date}`}
                  >
                    Open in Timeline
                  </Button>
                )}
              </Stack>
              <Grid container spacing={1.5}>
                {items.map((snap) => {
                  const src = resolveSnapshotSrc(snap.url);
                  const timeLabel = getTimeStringFromDayjs(
                    getDayjsFromUnixTimestamp(snap.mtime),
                  );
                  return (
                    <Grid
                      key={snap.path}
                      size={{ xs: 6, sm: 4, md: 3, lg: 2 }}
                    >
                      <Box
                        component="button"
                        type="button"
                        onClick={() => setSelectedSnapshot(snap)}
                        data-testid={`analytics-snapshot-${snap.filename}`}
                        sx={{
                          position: "relative",
                          display: "block",
                          width: "100%",
                          p: 0,
                          border: 0,
                          borderRadius: 1,
                          overflow: "hidden",
                          cursor: "pointer",
                          bgcolor: "action.hover",
                          aspectRatio: "16 / 9",
                        }}
                      >
                        <Box
                          component="img"
                          src={src}
                          alt={`${snap.filename} (${displayDate} ${timeLabel})`}
                          loading="lazy"
                          sx={{
                            width: "100%",
                            height: "100%",
                            objectFit: "cover",
                            display: "block",
                          }}
                        />
                        <Box
                          component="span"
                          data-testid={`analytics-snapshot-time-${snap.filename}`}
                          sx={{
                            position: "absolute",
                            right: 6,
                            bottom: 6,
                            px: 0.75,
                            py: 0.2,
                            borderRadius: 0.75,
                            bgcolor: "rgba(10, 14, 22, 0.78)",
                            color: "#fff",
                            fontSize: "0.7rem",
                            fontWeight: 600,
                            lineHeight: 1.3,
                            pointerEvents: "none",
                          }}
                        >
                          {timeLabel}
                        </Box>
                      </Box>
                    </Grid>
                  );
                })}
              </Grid>
            </Box>
          );
        })}
      </Stack>
      <Dialog
        open={Boolean(selectedSnapshot)}
        onClose={() => setSelectedSnapshot(null)}
        maxWidth="lg"
        fullWidth
      >
        {selectedSnapshot && selectedDayjs ? (
          <>
            <DialogTitle
              sx={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                py: 1,
                px: 2,
              }}
            >
              <Typography
                variant="subtitle1"
                component="span"
                sx={{ fontWeight: 600 }}
              >
                {`${getDisplayDateStringFromDayjs(selectedDayjs)} · ${getTimeStringFromDayjs(selectedDayjs)}`}
              </Typography>
              <IconButton
                aria-label="Close snapshot"
                onClick={() => setSelectedSnapshot(null)}
                size="small"
              >
                <Close size={18} />
              </IconButton>
            </DialogTitle>
            <Box
              component="img"
              src={resolveSnapshotSrc(selectedSnapshot.url)}
              alt={`Analytics snapshot (${getDisplayDateStringFromDayjs(selectedDayjs)} · ${getTimeStringFromDayjs(selectedDayjs)})`}
              sx={{ width: "100%", display: "block" }}
            />
          </>
        ) : null}
      </Dialog>
    </>
  );
}
