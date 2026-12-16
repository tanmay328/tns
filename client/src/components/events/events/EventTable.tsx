import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useVirtualizer } from "@tanstack/react-virtual";
import { Dayjs } from "dayjs";
import { memo, useLayoutEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { useFilteredCameras } from "components/camera/useCameraStore";
import { EventTableItem } from "components/events/events/EventTableItem";
import {
  getEventTimestamp,
  useFilterStore,
  useTimespansRef,
} from "components/events/utils";
import { Loading } from "components/loading/Loading";
import { useAuthContext } from "context/AuthContext";
import { useEventsMultiple } from "lib/api/events";
import { useRecordingPlayback } from "lib/api/recording";
import { objIsEmpty } from "lib/helpers";
import { getDateStringFromDayjs } from "lib/helpers/dates";
import * as types from "lib/types";

// Group events that are within 2 minutes of each other
const useGroupedEvents = (snapshotEvents: types.CameraEvent[]) => {
  const { filters } = useFilterStore();

  return useMemo(() => {
    if (snapshotEvents.length === 0) {
      return [];
    }

    const groups: types.CameraEvent[][] = [];
    let currentGroup: types.CameraEvent[] = [];
    let groupStartTime = getEventTimestamp(snapshotEvents[0]);
    let groupCameraIdentifier = snapshotEvents[0].camera_identifier;

    snapshotEvents.forEach((event) => {
      // Filter out unwanted event types
      if (!filters.eventTypes[event.type].checked) return;

      const currentTime = getEventTimestamp(event);

      if (
        groupStartTime - currentTime < 120 &&
        (filters.groupCameras.checked ||
          event.camera_identifier === groupCameraIdentifier)
      ) {
        currentGroup.push(event);
      } else {
        if (currentGroup.length > 0) {
          groups.push(currentGroup);
        }
        currentGroup = [event];
        groupStartTime = currentTime;
        groupCameraIdentifier = event.camera_identifier;
      }
    });

    // Add the last group if it has any items
    if (currentGroup.length > 0) {
      groups.push(currentGroup);
    }

    return groups;
  }, [snapshotEvents, filters]);
};

type EventTableProps = {
  parentRef: React.RefObject<HTMLDivElement | null>;
  date: Dayjs;
};

export const EventTable = memo(({ parentRef, date }: EventTableProps) => {
  const dateString = getDateStringFromDayjs(date);
  const { auth, user } = useAuthContext();
  const canReadPlayback =
    !auth.enabled || user?.role === "admin" || user?.role === "write";
  const isAdmin = !auth.enabled || user?.role === "admin";
  const playbackQuery = useRecordingPlayback(canReadPlayback);

  const [elementHeight, setElementHeight] = useState<number | null>(null);
  const filteredCameras = useFilteredCameras();
  const eventsQueries = useEventsMultiple({
    camera_identifiers: Object.keys(filteredCameras),
    date: dateString,
    configOptions: { enabled: !!date },
  });

  // Subscribe to timespans so it updates for child components
  useTimespansRef(date);

  const groupedEvents = useGroupedEvents(eventsQueries.data || []);

  const parentElement = parentRef.current;
  // https://github.com/TanStack/virtual/issues/736
  // eslint-disable-next-line react-hooks/incompatible-library
  const rowVirtualizer = useVirtualizer({
    count: groupedEvents.length,
    getScrollElement: () => parentElement,
    estimateSize: () => elementHeight || 100,
    overscan: 5,
  });

  useLayoutEffect(() => {
    rowVirtualizer.measure();
  }, [rowVirtualizer, elementHeight]);

  if (eventsQueries.isPending) {
    return <Loading text="Loading Events" fullScreen={false} />;
  }

  if (!eventsQueries.data || objIsEmpty(eventsQueries.data)) {
    const summary = playbackQuery.data?.summary;
    let guidanceMessage: string | null = null;
    if (summary) {
      if (summary.mode === "off") {
        guidanceMessage =
          "Recording is currently Off. Enable Motion, 24/7 Continuous, or AI (YOLO) recording to capture events.";
      } else if (
        summary.mode === "continuous_only" ||
        (summary.continuous_enabled && !summary.events_enabled)
      ) {
        guidanceMessage =
          "24/7 Continuous Only mode is active (no motion/AI event triggers). Switch to the Timeline tab to scrub continuous video.";
      } else {
        guidanceMessage = `Waiting for motion or AI object triggers on ${dateString}. Active mode: ${summary.mode_label}.`;
      }
    }

    return (
      <Box sx={{ p: 2 }}>
        <Typography align="center" sx={{ mb: guidanceMessage ? 1.5 : 0 }}>
          No Events found for {dateString}.
        </Typography>
        {guidanceMessage ? (
          <Alert severity={summary?.mode === "off" ? "warning" : "info"}>
            <Stack spacing={1} alignItems="flex-start">
              <Typography variant="body2">{guidanceMessage}</Typography>
              {isAdmin ? (
                <Button
                  component={Link}
                  to="/settings/recording"
                  size="small"
                  variant="outlined"
                  color="inherit"
                >
                  Configure Recording
                </Button>
              ) : null}
            </Stack>
          </Alert>
        ) : null}
      </Box>
    );
  }
  return (
    <div
      style={{
        height: `${rowVirtualizer.getTotalSize()}px`,
        width: "100%",
        position: "relative",
      }}
    >
      {rowVirtualizer.getVirtualItems().map((virtualRow) => {
        const events = groupedEvents[virtualRow.index];
        return (
          <div
            key={virtualRow.key}
            style={{
              position: "absolute",
              top: 0,
              left: 0,
              width: "100%",
              height: `${virtualRow.size}px`,
              transform: `translateY(${virtualRow.start}px)`,
            }}
          >
            <EventTableItem
              events={events}
              isScrolling={rowVirtualizer.isScrolling}
              virtualRowIndex={virtualRow.index}
              measureElement={rowVirtualizer.measureElement}
              setElementHeight={setElementHeight}
            />
          </div>
        );
      })}
    </div>
  );
});
