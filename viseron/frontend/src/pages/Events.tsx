import { DataBase, Video } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { Dayjs } from "dayjs";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  countCamerasBySource,
  filterCamerasBySource,
  getCameraSourceType,
  useSourceFilterStore,
} from "stores/SourceFilterStore";
import ServerDown from "svg/undraw/server_down.svg?react";
import { useShallow } from "zustand/react/shallow";

import { SourceFilterToggle } from "components/camera/SourceFilterToggle";
import { useCameraStore } from "components/camera/useCameraStore";
import { ErrorMessage } from "components/error/ErrorMessage";
import { Layout } from "components/events/Layouts";
import {
  useFilterStore,
  useReferencePlayerStore,
} from "components/events/utils";
import { Loading } from "components/loading/Loading";
import { RecordingModeBanner } from "components/recording/RecordingModeBanner";
import { useAuthContext } from "context/AuthContext";
import { useHideScrollbar } from "hooks/UseHideScrollbar";
import { useTitle } from "hooks/UseTitle";
import { useCamerasAll } from "lib/api/cameras";
import { useRecordingPlayback } from "lib/api/recording";
import {
  insertURLParameter,
  objHasValues,
  objIsEmpty,
  removeURLParameter,
} from "lib/helpers";
import {
  getDateStringFromDayjs,
  getDayjs,
  getDayjsFromDateString,
} from "lib/helpers/dates";

const FILTER_STORE_KEY = "filter-store";
const FILTER_SYNC_SNAPSHOT_KEY = "tns-filter-store-synced-snapshot";

const getDefaultTab = (searchParams: URLSearchParams) => {
  if (
    searchParams.has("tab") &&
    (searchParams.get("tab") === "events" ||
      searchParams.get("tab") === "timeline")
  ) {
    return searchParams.get("tab") as "events" | "timeline";
  }
  return "events";
};

function Events() {
  useTitle("Events");
  useHideScrollbar();
  const { auth, user } = useAuthContext();
  const canReadPlayback =
    !auth.enabled || user?.role === "admin" || user?.role === "write";
  const isAdmin = !auth.enabled || user?.role === "admin";
  const playbackQuery = useRecordingPlayback(canReadPlayback);

  const [searchParams] = useSearchParams();
  const { selectSingleCamera } = useCameraStore();
  const { setRequestedTimestamp } = useReferencePlayerStore(
    useShallow((state) => ({
      setRequestedTimestamp: state.setRequestedTimestamp,
    })),
  );
  const camerasAll = useCamerasAll();
  const sourceFilter = useSourceFilterStore((state) => state.sourceFilter);
  const setSourceFilter = useSourceFilterStore(
    (state) => state.setSourceFilter,
  );
  const sourceCounts = useMemo(
    () =>
      countCamerasBySource(
        camerasAll.cameras.data,
        camerasAll.failedCameras.data,
      ),
    [camerasAll.cameras.data, camerasAll.failedCameras.data],
  );
  const sourceMatchedCameras = useMemo(
    () => filterCamerasBySource(camerasAll.combinedData, sourceFilter),
    [camerasAll.combinedData, sourceFilter],
  );

  const [date, setDate] = useState<Dayjs>(
    searchParams.has("date")
      ? getDayjsFromDateString(searchParams.get("date") as string)
      : getDayjs(),
  );
  // Capture explicit ?tab= on mount BEFORE Layouts.tsx mutates URL via insertURLParameter
  const [explicitTabOnMount] = useState<"events" | "timeline" | null>(() => {
    const tab = searchParams.get("tab");
    return tab === "events" || tab === "timeline" ? tab : null;
  });
  const [initialFallbackTab] = useState<"events" | "timeline">(() =>
    getDefaultTab(searchParams),
  );
  const [userTabOverride, setUserTabOverride] = useState<
    "events" | "timeline" | null
  >(null);

  const handleSelectTab = useCallback((tab: "events" | "timeline") => {
    setUserTabOverride(tab);
  }, []);

  const selectedTab: "events" | "timeline" =
    userTabOverride ??
    explicitTabOnMount ??
    playbackQuery.data?.playback.default_tab ??
    initialFallbackTab;

  const speedSyncedRef = useRef(false);
  const userChangedSpeedRef = useRef(false);
  const applyingDefaultSpeedRef = useRef(false);

  const filtersSyncedRef = useRef(false);
  const userChangedFiltersRef = useRef(false);
  const applyingDefaultFiltersRef = useRef(false);

  useEffect(() => {
    const unsubscribeSpeed = useReferencePlayerStore.subscribe(
      (state, prevState) => {
        if (
          !applyingDefaultSpeedRef.current &&
          state.playbackSpeed !== prevState.playbackSpeed
        ) {
          userChangedSpeedRef.current = true;
        }
      },
    );
    const unsubscribeFilters = useFilterStore.subscribe((state, prevState) => {
      if (
        !applyingDefaultFiltersRef.current &&
        state.filters !== prevState.filters
      ) {
        userChangedFiltersRef.current = true;
      }
    });
    return () => {
      unsubscribeSpeed();
      unsubscribeFilters();
    };
  }, []);

  useEffect(() => {
    const defaultSpeed = playbackQuery.data?.playback.default_playback_speed;
    if (
      defaultSpeed === undefined ||
      speedSyncedRef.current ||
      userChangedSpeedRef.current
    ) {
      return;
    }
    speedSyncedRef.current = true;
    applyingDefaultSpeedRef.current = true;
    useReferencePlayerStore.getState().setPlaybackSpeed(defaultSpeed);
    applyingDefaultSpeedRef.current = false;
  }, [playbackQuery.data?.playback.default_playback_speed]);

  useEffect(() => {
    const playback = playbackQuery.data?.playback;
    if (
      !playback ||
      filtersSyncedRef.current ||
      userChangedFiltersRef.current
    ) {
      return;
    }
    filtersSyncedRef.current = true;

    let rawFilterStore: string | null = null;
    let syncedSnapshot: string | null = null;
    try {
      rawFilterStore = window.localStorage.getItem(FILTER_STORE_KEY);
      syncedSnapshot = window.localStorage.getItem(FILTER_SYNC_SNAPSHOT_KEY);
    } catch {
      return;
    }

    const isUncustomized =
      rawFilterStore === null ||
      (syncedSnapshot !== null && rawFilterStore === syncedSnapshot);
    if (!isUncustomized) {
      return;
    }

    const currentFilters = useFilterStore.getState().filters;
    if (
      currentFilters.lookbackAdjust.checked === playback.lookback_adjust &&
      currentFilters.groupCameras.checked === playback.group_cameras
    ) {
      return;
    }

    applyingDefaultFiltersRef.current = true;
    useFilterStore.getState().setFilters({
      ...currentFilters,
      lookbackAdjust: {
        ...currentFilters.lookbackAdjust,
        checked: playback.lookback_adjust,
      },
      groupCameras: {
        ...currentFilters.groupCameras,
        checked: playback.group_cameras,
      },
    });
    applyingDefaultFiltersRef.current = false;

    try {
      const nextRaw = window.localStorage.getItem(FILTER_STORE_KEY);
      if (nextRaw !== null) {
        window.localStorage.setItem(FILTER_SYNC_SNAPSHOT_KEY, nextRaw);
      }
    } catch {
      // Ignore storage errors
    }
  }, [playbackQuery.data?.playback]);

  useEffect(() => {
    if (objHasValues(camerasAll.combinedData) && searchParams.has("camera")) {
      const targetCamera =
        camerasAll.combinedData[searchParams.get("camera") as string];
      if (targetCamera) {
        setSourceFilter(getCameraSourceType(targetCamera));
        selectSingleCamera(targetCamera.identifier);
      }
      searchParams.delete("camera");
      const newUrl = removeURLParameter(window.location.href, "camera");
      window.history.pushState({ path: newUrl }, "", newUrl);
    }
  }, [
    camerasAll.combinedData,
    searchParams,
    selectSingleCamera,
    setSourceFilter,
  ]);

  useEffect(() => {
    if (date) {
      insertURLParameter("date", getDateStringFromDayjs(date));
    }
  }, [date]);

  useEffect(() => {
    if (searchParams.has("timestamp")) {
      const timestamp = searchParams.get("timestamp");
      if (timestamp && !isNaN(Number(timestamp))) {
        setRequestedTimestamp(Number(timestamp));
      }
      searchParams.delete("timestamp");
      const newUrl = removeURLParameter(window.location.href, "timestamp");
      window.history.pushState({ path: newUrl }, "", newUrl);
    }
  }, [searchParams, setRequestedTimestamp]);

  if (camerasAll.cameras.isError) {
    return (
      <ErrorMessage
        text="Error loading cameras"
        subtext={camerasAll.cameras.error.message}
        image={
          <ServerDown
            width={150}
            height={150}
            role="img"
            aria-label="Server down"
          />
        }
      />
    );
  }

  if (camerasAll.cameras.isPending || camerasAll.failedCameras.isPending) {
    return <Loading text="Loading Cameras" />;
  }

  if (objIsEmpty(camerasAll.combinedData)) {
    return null;
  }

  const summary = playbackQuery.data?.summary;
  const showModeBanner =
    Boolean(summary) && Boolean(playbackQuery.data?.playback.show_mode_banner);
  const hasVisibleCameras = !objIsEmpty(sourceMatchedCameras);

  return (
    <>
      <Container sx={{ paddingX: { xs: 1, md: 2 }, pb: 0.75 }}>
        <Box
          sx={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            flexWrap: "wrap",
            gap: 1,
          }}
        >
          <SourceFilterToggle
            cameraCount={sourceCounts.camera}
            nvrCount={sourceCounts.nvr}
          />
        </Box>
        {showModeBanner && summary ? (
          <Box sx={{ mt: 0.75 }}>
            <RecordingModeBanner
              summary={summary}
              isAdmin={isAdmin}
              variant="compact"
            />
          </Box>
        ) : null}
      </Container>
      {hasVisibleCameras ? (
        <Layout
          date={date}
          setDate={setDate}
          selectedTab={selectedTab}
          setSelectedTab={handleSelectTab}
        />
      ) : (
        <Container sx={{ paddingX: { xs: 1, md: 2 }, pt: 1 }}>
          <Paper
            variant="outlined"
            data-testid="source-filter-empty-state"
            sx={{
              p: 4,
              textAlign: "center",
              borderRadius: 2,
            }}
          >
            <Stack spacing={1.5} alignItems="center">
              {sourceFilter === "nvr" ? (
                <DataBase size={32} />
              ) : (
                <Video size={32} />
              )}
              <Typography variant="h6" sx={{ fontWeight: 600 }}>
                {sourceFilter === "nvr"
                  ? "No NVR / DVR channels configured"
                  : "No standalone cameras configured"}
              </Typography>
              <Typography variant="body2" color="text.secondary">
                {sourceFilter === "nvr"
                  ? "Switch back to Show Cameras to browse standalone camera events and timeline."
                  : "Switch to Show NVR / DVR to browse NVR / DVR channel events and timeline."}
              </Typography>
              <Button
                variant="outlined"
                size="small"
                onClick={() =>
                  setSourceFilter(sourceFilter === "nvr" ? "camera" : "nvr")
                }
              >
                {sourceFilter === "nvr" ? "Show Cameras" : "Show NVR / DVR"}
              </Button>
            </Stack>
          </Paper>
        </Container>
      )}
    </>
  );
}

export default Events;
