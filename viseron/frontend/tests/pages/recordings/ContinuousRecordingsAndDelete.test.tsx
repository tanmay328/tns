import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { Route, Routes } from "react-router-dom";
import { useRecordingTypeFilterStore } from "stores/RecordingTypeFilterStore";
import { useSourceFilterStore } from "stores/SourceFilterStore";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import ContinuousRecordingCard from "components/recording/ContinuousRecordingCard";
import queryClient from "lib/api/client";
import * as types from "lib/types";
import CameraRecordings from "pages/recordings/CameraRecordings";
import CameraRecordingsDaily from "pages/recordings/CameraRecordingsDaily";
import Recordings from "pages/recordings/Recordings";

vi.mock("components/player/hlsplayer/HlsVodPlayer", () => ({
  default: ({
    recording,
  }: {
    recording?: {
      id: string | number;
      hls_url: string;
      video_url?: string | null;
    } | null;
  }) => (
    <div
      data-testid="mock-hls-vod-player"
      data-hls-url={recording?.hls_url ?? ""}
      data-video-url={recording?.video_url ?? ""}
    />
  ),
}));

const adminUser: types.AuthUserResponse = {
  id: "admin-1",
  name: "Admin",
  username: "admin",
  role: "admin",
  assigned_cameras: null,
  preferences: null,
};

const readUser: types.AuthUserResponse = {
  id: "read-1",
  name: "Viewer",
  username: "viewer",
  role: "read",
  assigned_cameras: null,
  preferences: null,
};

const BLOCK_14: types.ContinuousRecordingBlock = {
  id: "continuous_1775829600_1775833200",
  camera_identifier: "camera3",
  date: "2026-04-10",
  hour: 14,
  start_time: "2026-04-10T14:00:00+00:00",
  end_time: "2026-04-10T15:00:00+00:00",
  start_timestamp: 1775829600,
  end_timestamp: 1775833200,
  duration_seconds: 3600,
  segment_count: 720,
  size_bytes: 524288000,
  hls_url:
    "/api/v1/hls/camera3/index.m3u8?start_timestamp=1775829600&end_timestamp=1775833200",
  thumbnail_path: "/api/v1/camera/camera3/snapshot",
};

const BLOCK_15: types.ContinuousRecordingBlock = {
  id: "continuous_1775833200_1775835000",
  camera_identifier: "camera3",
  date: "2026-04-10",
  hour: 15,
  start_time: "2026-04-10T15:00:00+00:00",
  end_time: "2026-04-10T15:30:00+00:00",
  start_timestamp: 1775833200,
  end_timestamp: 1775835000,
  duration_seconds: 1800,
  segment_count: 360,
  size_bytes: 262144000,
  hls_url:
    "/api/v1/hls/camera3/index.m3u8?start_timestamp=1775833200&end_timestamp=1775835000",
  thumbnail_path: "/api/v1/camera/camera3/snapshot",
};

const BLOCK_PREV_DAY: types.ContinuousRecordingBlock = {
  id: "continuous_1775743200_1775746800",
  camera_identifier: "camera3",
  date: "2026-04-09",
  hour: 14,
  start_time: "2026-04-09T14:00:00+00:00",
  end_time: "2026-04-09T15:00:00+00:00",
  start_timestamp: 1775743200,
  end_timestamp: 1775746800,
  duration_seconds: 3600,
  segment_count: 720,
  size_bytes: 524288000,
  hls_url:
    "/api/v1/hls/camera3/index.m3u8?start_timestamp=1775743200&end_timestamp=1775746800",
  thumbnail_path: "/api/v1/camera/camera3/snapshot",
};

const EVENT_REC_DAY1: types.Recording = {
  id: 101,
  camera_identifier: "camera3",
  start_time: "2026-04-10T16:05:00+00:00",
  start_timestamp: 1775837100,
  end_time: "2026-04-10T16:06:00+00:00",
  end_timestamp: 1775837160,
  trigger_type: "motion",
  trigger_id: null,
  thumbnail_path: "/files/tier1/thumbnails/camera3/101.jpg",
  hls_url: "/api/v1/hls/camera3/101/index.m3u8",
};

const EVENT_REC_DAY0: types.Recording = {
  id: 99,
  camera_identifier: "camera3",
  start_time: "2026-04-09T12:15:00+00:00",
  start_timestamp: 1775736900,
  end_time: "2026-04-09T12:16:00+00:00",
  end_timestamp: 1775736960,
  trigger_type: "object",
  trigger_id: null,
  thumbnail_path: "/files/tier1/thumbnails/camera3/99.jpg",
  hls_url: "/api/v1/hls/camera3/99/index.m3u8",
};

describe("Continuous 24/7 recordings and delete workflows", () => {
  beforeEach(() => {
    queryClient.clear();
    useSourceFilterStore.getState().resetSourceFilter();
    useRecordingTypeFilterStore.getState().resetRecordingTypeFilter();
  });

  afterEach(() => {
    queryClient.clear();
    useSourceFilterStore.getState().resetSourceFilter();
    useRecordingTypeFilterStore.getState().resetRecordingTypeFilter();
  });

  test("Recordings page shows continuous-only camera with non-zero day count, 24/7 chip, Open in File Explorer button, and enabled actions", async () => {
    const deleteCameraSpy = vi.fn();
    const openNativeSpy = vi.fn();
    server.use(
      http.get(`${API_BASE_URL}/recordings/camera3`, () =>
        HttpResponse.json({}, { status: 200 }),
      ),
      http.get(`${API_BASE_URL}/recordings/continuous/camera3`, () =>
        HttpResponse.json(
          {
            "2026-04-10": [BLOCK_14, BLOCK_15],
            "2026-04-09": [BLOCK_PREV_DAY],
          } as types.ContinuousRecordingsByDate,
          { status: 200 },
        ),
      ),
      http.post(
        `${API_BASE_URL}/recording/directories/open-native`,
        async ({ request }) => {
          const body = await request.json();
          openNativeSpy(body);
          return HttpResponse.json(
            {
              supported: true,
              opened: true,
              path: "D:\\TNS-Recordings\\camera3",
            },
            { status: 200 },
          );
        },
      ),
      http.delete(`${API_BASE_URL}/recordings/camera3`, ({ request }) => {
        const url = new URL(request.url);
        deleteCameraSpy(url.searchParams.get("include_continuous"));
        return HttpResponse.json({ success: true }, { status: 200 });
      }),
    );

    renderWithContext(<Recordings />, { user: adminUser, queryClient });

    const cam3Card = await screen.findByTestId("recording-card-latest-camera3");

    await waitFor(() => {
      expect(within(cam3Card).getByText("2 Days")).toBeInTheDocument();
    });
    expect(within(cam3Card).getByText("24/7")).toBeInTheDocument();
    expect(within(cam3Card).queryByText("No recordings found")).toBeNull();

    // Open in File Explorer button calls POST /api/v1/recording/directories/open-native
    const explorerButton = within(cam3Card).getByTestId(
      "open-file-explorer-button",
    );
    fireEvent.click(explorerButton);
    await waitFor(() => {
      expect(openNativeSpy).toHaveBeenCalledWith({
        camera_identifier: "camera3",
      });
    });

    const viewLink = within(cam3Card).getByRole("link", {
      name: /View recordings for Camera 3/i,
    });
    expect(viewLink).toHaveAttribute("href", "/recordings/camera3");

    const deleteButton = within(cam3Card).getByRole("button", {
      name: /Delete recordings for Camera 3/i,
    });
    expect(deleteButton).toBeEnabled();

    fireEvent.click(deleteButton);
    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText(
        /Delete all event recordings and 24\/7 continuous footage for Camera 3/i,
      ),
    ).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => {
      expect(deleteCameraSpy).toHaveBeenCalledWith("true");
    });
  });

  test("Delete All Recordings and Open in File Explorer buttons are hidden for read-only users", async () => {
    const deleteAllSpy = vi.fn();
    server.use(
      http.delete(`${API_BASE_URL}/recordings`, ({ request }) => {
        const url = new URL(request.url);
        deleteAllSpy({
          include_continuous: url.searchParams.get("include_continuous"),
          camera_identifiers: url.searchParams.get("camera_identifiers"),
        });
        return HttpResponse.json(
          {
            deleted_recordings: 4,
            deleted_segments: 120,
            deleted_files_on_disk: 124,
          } as types.DeleteAllRecordingsResponse,
          { status: 200 },
        );
      }),
    );

    const { unmount } = renderWithContext(<Recordings />, {
      user: adminUser,
      queryClient,
    });

    const deleteAllBtn = await screen.findByTestId(
      "delete-all-recordings-button",
    );
    fireEvent.click(deleteAllBtn);

    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText(
        /permanently delete all event recordings and 24\/7 continuous segments/i,
      ),
    ).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() => {
      expect(deleteAllSpy).toHaveBeenCalledWith({
        include_continuous: "true",
        camera_identifiers: null,
      });
    });
    unmount();

    // Read-only user does not see Delete All Recordings or Open in File Explorer buttons
    queryClient.clear();
    renderWithContext(<Recordings />, { user: readUser, queryClient });
    expect(
      await screen.findByTestId("recording-card-latest-camera1"),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("delete-all-recordings-button")).toBeNull();
    expect(screen.queryByTestId("open-file-explorer-button")).toBeNull();
  });

  test("CameraRecordings directly shows all continuous blocks and event recordings across dates without RecordingCardDaily, and supports Open in File Explorer", async () => {
    const deleteDaySpy = vi.fn();
    const openNativeSpy = vi.fn();
    server.use(
      http.get(`${API_BASE_URL}/recordings/camera3`, () =>
        HttpResponse.json(
          {
            "2026-04-10": { "101": EVENT_REC_DAY1 },
            "2026-04-09": { "99": EVENT_REC_DAY0 },
          } as types.RecordingsCamera,
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/recordings/continuous/camera3`, () =>
        HttpResponse.json(
          {
            "2026-04-10": [BLOCK_14, BLOCK_15],
            "2026-04-09": [BLOCK_PREV_DAY],
          } as types.ContinuousRecordingsByDate,
          { status: 200 },
        ),
      ),
      http.post(
        `${API_BASE_URL}/recording/directories/open-native`,
        async ({ request }) => {
          const body = await request.json();
          openNativeSpy(body);
          return HttpResponse.json(
            {
              supported: true,
              opened: true,
              path: "D:\\TNS-Recordings\\camera3",
            },
            { status: 200 },
          );
        },
      ),
      http.delete(
        `${API_BASE_URL}/recordings/camera3/2026-04-10`,
        ({ request }) => {
          const url = new URL(request.url);
          deleteDaySpy(url.searchParams.get("include_continuous"));
          return HttpResponse.json({ success: true }, { status: 200 });
        },
      ),
    );

    renderWithContext(
      <Routes>
        <Route
          path="/recordings/:camera_identifier"
          element={<CameraRecordings />}
        />
      </Routes>,
      {
        user: adminUser,
        queryClient,
        initialEntries: ["/recordings/camera3"],
      },
    );

    // Date sections render directly (no intermediate RecordingCardDaily)
    const sectionApr10 = await screen.findByTestId(
      "recordings-date-section-2026-04-10",
    );
    const sectionApr09 = screen.getByTestId(
      "recordings-date-section-2026-04-09",
    );
    expect(screen.queryByTestId("recording-card-daily-2026-04-10")).toBeNull();
    expect(screen.queryByTestId("recording-card-daily-2026-04-09")).toBeNull();

    // Newest date section appears before older date section
    const renderedSections = screen.getAllByTestId(/^recordings-date-section-/);
    expect(renderedSections.map((el) => el.dataset.testid)).toEqual([
      "recordings-date-section-2026-04-10",
      "recordings-date-section-2026-04-09",
    ]);

    // Continuous hourly blocks and event recordings across both dates render immediately
    expect(
      within(sectionApr10).getByTestId(`continuous-block-card-${BLOCK_14.id}`),
    ).toBeInTheDocument();
    expect(
      within(sectionApr10).getByTestId(`continuous-block-card-${BLOCK_15.id}`),
    ).toBeInTheDocument();
    expect(
      within(sectionApr10).getByTestId("event-recordings-section-2026-04-10"),
    ).toBeInTheDocument();
    expect(
      within(sectionApr09).getByTestId(
        `continuous-block-card-${BLOCK_PREV_DAY.id}`,
      ),
    ).toBeInTheDocument();
    expect(
      within(sectionApr09).getByTestId("event-recordings-section-2026-04-09"),
    ).toBeInTheDocument();

    // Header has Open in File Explorer and Delete All buttons
    expect(
      screen.getByTestId("delete-camera-recordings-button"),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("open-file-explorer-button"));
    await waitFor(() => {
      expect(openNativeSpy).toHaveBeenCalledWith({
        camera_identifier: "camera3",
      });
    });

    // Clicking Play on a continuous block opens the HLS VOD player dialog
    fireEvent.click(
      within(sectionApr10).getByTestId(`play-continuous-${BLOCK_14.id}`),
    );
    const playerEl = await screen.findByTestId("mock-hls-vod-player");
    expect(playerEl).toHaveAttribute("data-hls-url", BLOCK_14.hls_url);
    fireEvent.click(screen.getByRole("button", { name: "Close player" }));

    // Delete Day button deletes that day with include_continuous=true
    fireEvent.click(
      within(sectionApr10).getByTestId("delete-date-recordings-2026-04-10"),
    );
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() => {
      expect(deleteDaySpy).toHaveBeenCalledWith("true");
    });
  });

  test("CameraRecordingsDaily lists continuous hourly blocks, plays HLS block, and deletes specific block with timestamps", async () => {
    const deleteBlockSpy = vi.fn();
    const deleteDaySpy = vi.fn();
    server.use(
      http.get(`${API_BASE_URL}/recordings/camera3/2026-04-10`, () =>
        HttpResponse.json({}, { status: 200 }),
      ),
      http.get(`${API_BASE_URL}/recordings/continuous/camera3/2026-04-10`, () =>
        HttpResponse.json(
          {
            "2026-04-10": [BLOCK_14, BLOCK_15],
          } as types.ContinuousRecordingsByDate,
          { status: 200 },
        ),
      ),
      http.delete(
        `${API_BASE_URL}/recordings/continuous/camera3/2026-04-10`,
        ({ request }) => {
          const url = new URL(request.url);
          deleteBlockSpy({
            start_timestamp: url.searchParams.get("start_timestamp"),
            end_timestamp: url.searchParams.get("end_timestamp"),
          });
          return HttpResponse.json(
            {
              deleted_segments: 720,
              deleted_files_on_disk: 720,
            } as types.DeleteContinuousRecordingResponse,
            { status: 200 },
          );
        },
      ),
      http.delete(
        `${API_BASE_URL}/recordings/camera3/2026-04-10`,
        ({ request }) => {
          const url = new URL(request.url);
          deleteDaySpy(url.searchParams.get("include_continuous"));
          return HttpResponse.json({ success: true }, { status: 200 });
        },
      ),
    );

    renderWithContext(
      <Routes>
        <Route
          path="/recordings/:camera_identifier/:date"
          element={<CameraRecordingsDaily />}
        />
      </Routes>,
      {
        user: adminUser,
        queryClient,
        initialEntries: ["/recordings/camera3/2026-04-10"],
      },
    );

    expect(
      await screen.findByTestId("continuous-recordings-section"),
    ).toBeInTheDocument();

    const block14Card = screen.getByTestId(
      `continuous-block-card-${BLOCK_14.id}`,
    );
    expect(within(block14Card).getByText("1h")).toBeInTheDocument();
    expect(within(block14Card).getByText("720 segments")).toBeInTheDocument();
    expect(within(block14Card).getByText("500.0 MiB")).toBeInTheDocument();

    const timelineLink = within(block14Card).getByTestId(
      `timeline-continuous-${BLOCK_14.id}`,
    );
    expect(timelineLink).toHaveAttribute(
      "href",
      "/events?tab=timeline&date=2026-04-10&camera=camera3",
    );

    // Clicking Play opens the HLS player dialog with block.hls_url
    fireEvent.click(
      within(block14Card).getByTestId(`play-continuous-${BLOCK_14.id}`),
    );
    const playerEl = await screen.findByTestId("mock-hls-vod-player");
    expect(playerEl).toHaveAttribute("data-hls-url", BLOCK_14.hls_url);
    fireEvent.click(screen.getByRole("button", { name: "Close player" }));

    // Deleting a specific block sends start_timestamp & end_timestamp
    fireEvent.click(
      within(block14Card).getByTestId(`delete-continuous-${BLOCK_14.id}`),
    );
    const deleteDialog = await screen.findByRole("dialog");
    fireEvent.click(
      within(deleteDialog).getByRole("button", { name: "Delete" }),
    );

    await waitFor(() => {
      expect(deleteBlockSpy).toHaveBeenCalledWith({
        start_timestamp: String(BLOCK_14.start_timestamp),
        end_timestamp: String(BLOCK_14.end_timestamp),
      });
    });

    // Delete All for This Day button in header
    fireEvent.click(screen.getByTestId("delete-day-recordings-button"));
    const deleteDayDialog = await screen.findByRole("dialog");
    fireEvent.click(
      within(deleteDayDialog).getByRole("button", { name: "Delete" }),
    );

    await waitFor(() => {
      expect(deleteDaySpy).toHaveBeenCalledWith("true");
    });
  });

  test("RecordingTypeFilter filters All, 24/7 Continuous, Motion Events, AI Detection, and Motion + AI on CameraRecordings with empty state reset", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recordings/camera3`, () =>
        HttpResponse.json(
          {
            "2026-04-10": { "101": EVENT_REC_DAY1 },
            "2026-04-09": { "99": EVENT_REC_DAY0 },
          } as types.RecordingsCamera,
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/recordings/continuous/camera3`, () =>
        HttpResponse.json(
          {
            "2026-04-10": [BLOCK_14],
          } as types.ContinuousRecordingsByDate,
          { status: 200 },
        ),
      ),
    );

    renderWithContext(
      <Routes>
        <Route
          path="/recordings/:camera_identifier"
          element={<CameraRecordings />}
        />
      </Routes>,
      {
        user: adminUser,
        queryClient,
        initialEntries: ["/recordings/camera3"],
      },
    );

    const filterGroup = await screen.findByTestId("recording-type-filter");
    expect(within(filterGroup).getByText("All (3)")).toBeInTheDocument();
    expect(
      within(filterGroup).getByText("24/7 Continuous (1)"),
    ).toBeInTheDocument();
    expect(
      within(filterGroup).getByText("Motion Events (1)"),
    ).toBeInTheDocument();
    expect(
      within(filterGroup).getByText("AI Detection (1)"),
    ).toBeInTheDocument();
    expect(
      within(filterGroup).queryByTestId("recording-type-filter-people_counter"),
    ).toBeNull();
    expect(within(filterGroup).queryByText(/People Counter/i)).toBeNull();
    expect(
      within(filterGroup).getByText("Motion + AI (2)"),
    ).toBeInTheDocument();

    // Filter to 24/7 Continuous only
    fireEvent.click(screen.getByTestId("recording-type-filter-continuous"));
    expect(
      screen.getByTestId(`continuous-block-card-${BLOCK_14.id}`),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId("event-recordings-section-2026-04-10"),
    ).toBeNull();
    expect(
      screen.queryByTestId("recordings-date-section-2026-04-09"),
    ).toBeNull();

    // Filter to Motion Events only (only 2026-04-10 has motion)
    fireEvent.click(screen.getByTestId("recording-type-filter-motion"));
    expect(
      screen.getByTestId("event-recordings-section-2026-04-10"),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId(`continuous-block-card-${BLOCK_14.id}`),
    ).toBeNull();
    expect(
      screen.queryByTestId("recordings-date-section-2026-04-09"),
    ).toBeNull();

    // Filter to AI Detection only (only 2026-04-09 has object)
    fireEvent.click(screen.getByTestId("recording-type-filter-ai"));
    expect(
      screen.getByTestId("event-recordings-section-2026-04-09"),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId("recordings-date-section-2026-04-10"),
    ).toBeNull();

    // Filter to Motion + AI (both dates show events, no continuous blocks)
    fireEvent.click(screen.getByTestId("recording-type-filter-motion_ai"));
    expect(
      screen.getByTestId("event-recordings-section-2026-04-10"),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId("event-recordings-section-2026-04-09"),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId(`continuous-block-card-${BLOCK_14.id}`),
    ).toBeNull();
  });

  test("CameraRecordings shows contextual empty state when filter matches 0 items and resets on Show All Recordings", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recordings/camera3`, () =>
        HttpResponse.json(
          {
            "2026-04-10": { "101": EVENT_REC_DAY1 },
          } as types.RecordingsCamera,
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/recordings/continuous/camera3`, () =>
        HttpResponse.json({} as types.ContinuousRecordingsByDate, {
          status: 200,
        }),
      ),
    );

    renderWithContext(
      <Routes>
        <Route
          path="/recordings/:camera_identifier"
          element={<CameraRecordings />}
        />
      </Routes>,
      {
        user: adminUser,
        queryClient,
        initialEntries: ["/recordings/camera3"],
      },
    );

    await screen.findByTestId("recordings-date-section-2026-04-10");

    fireEvent.click(screen.getByTestId("recording-type-filter-ai"));
    const emptyState = await screen.findByTestId(
      "recording-type-filter-empty-state",
    );
    expect(
      within(emptyState).getByText("No AI Detection recordings found"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("show-all-recordings-button"));
    expect(
      await screen.findByTestId("recordings-date-section-2026-04-10"),
    ).toBeInTheDocument();
  });

  test.each([
    ["one file", { consolidated: true, in_progress: false }, "1h MP4"],
    ["several files", { consolidated: false, in_progress: false }, null],
    [
      "still recording",
      { consolidated: false, in_progress: true },
      "Live Hour",
    ],
  ])("an hour with the sub stream: %s", (_name, state, label) => {
    renderWithContext(
      <ContinuousRecordingCard
        camera={
          {
            identifier: "camera3",
            name: "Camera 3",
            failed: false,
            mainstream: { width: 1920, height: 1080 },
          } as types.Camera
        }
        block={{ ...BLOCK_14, ...state, has_sub_stream: true }}
      />,
      { user: adminUser, queryClient },
    );
    expect(screen.getByText("Sub stream")).toBeInTheDocument();
    for (const chip of ["1h MP4", "Live Hour"]) {
      expect(screen.queryAllByText(chip)).toHaveLength(chip === label ? 1 : 0);
    }
    const play = screen.getByTestId(`play-continuous-${BLOCK_14.id}`);
    expect((play as HTMLButtonElement).disabled).toBe(state.in_progress);
  });

  test("ContinuousRecordingCard shows how much of a download is converted and received", async () => {
    let finish = () => {};
    let percent: number | null = null;
    const asked = new Set<string | null>();
    server.use(
      http.get(
        `${API_BASE_URL}/recordings/continuous/camera3/download/progress`,
        ({ request }) => {
          asked.add(new URL(request.url).searchParams.get("download_id"));
          percent = percent === null ? 7.9 : 41.2;
          return HttpResponse.json({ percent });
        },
      ),
      http.get(
        `${API_BASE_URL}/recordings/continuous/camera3/download`,
        async ({ request }) => {
          asked.add(new URL(request.url).searchParams.get("download_id"));
          await new Promise<void>((resolve) => {
            finish = resolve;
          });
          return HttpResponse.arrayBuffer(new ArrayBuffer(8));
        },
      ),
    );
    const createObjectURL = vi
      .spyOn(window.URL, "createObjectURL")
      .mockReturnValue("blob:x");
    const revokeObjectURL = vi
      .spyOn(window.URL, "revokeObjectURL")
      .mockImplementation(() => {});
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});
    try {
      renderWithContext(
        <ContinuousRecordingCard
          camera={
            {
              identifier: "camera3",
              name: "Camera 3",
              failed: false,
              mainstream: { width: 1920, height: 1080 },
            } as types.Camera
          }
          block={BLOCK_14}
        />,
        { user: adminUser, queryClient },
      );
      fireEvent.click(screen.getByTestId(`play-continuous-${BLOCK_14.id}`));
      const button = await screen.findByTestId(
        "continuous-download-menu-button",
      );
      fireEvent.click(button);
      fireEvent.click(await screen.findByTestId("download-format-option-mp4"));

      await waitFor(() => expect(button).toHaveTextContent("Preparing 7%"), {
        timeout: 4000,
      });
      await waitFor(() => expect(button).toHaveTextContent("Preparing 41%"), {
        timeout: 4000,
      });
      finish();
      await waitFor(() => expect(button).toHaveTextContent(/^Download$/));
      expect(click).toHaveBeenCalledTimes(1);
      expect(asked.size).toBe(1);
    } finally {
      createObjectURL.mockRestore();
      revokeObjectURL.mockRestore();
      click.mockRestore();
    }
  });

  test.each([true, false])(
    "ContinuousRecordingCard exports a TNS Video file with a password (player installed: %s)",
    async (playerAvailable) => {
      const bodies: Array<Record<string, unknown>> = [];
      server.use(
        http.get(`${API_BASE_URL}/proof`, () =>
          HttpResponse.json({
            key: "AB CD",
            player_available: playerAvailable,
          }),
        ),
        http.post(
          `${API_BASE_URL}/recordings/continuous/camera3/export`,
          async ({ request }) => {
            bodies.push((await request.json()) as Record<string, unknown>);
            return new HttpResponse(new Uint8Array([84, 78, 83]), {
              status: 200,
              headers: {
                "Content-Type": "application/zip",
                "Content-Disposition": 'attachment; filename="camera3.zip"',
              },
            });
          },
        ),
      );
      const createObjectURL = vi
        .spyOn(window.URL, "createObjectURL")
        .mockReturnValue("blob:x");
      const revokeObjectURL = vi
        .spyOn(window.URL, "revokeObjectURL")
        .mockImplementation(() => {});
      const click = vi
        .spyOn(HTMLAnchorElement.prototype, "click")
        .mockImplementation(() => {});
      try {
        renderWithContext(
          <ContinuousRecordingCard
            camera={
              {
                identifier: "camera3",
                name: "Camera 3",
                failed: false,
                mainstream: { width: 1920, height: 1080 },
              } as types.Camera
            }
            block={BLOCK_14}
          />,
          { user: adminUser, queryClient },
        );
        fireEvent.click(screen.getByTestId(`play-continuous-${BLOCK_14.id}`));
        const button = await screen.findByTestId(
          "continuous-download-menu-button",
        );
        fireEvent.click(button);
        fireEvent.click(
          await screen.findByTestId("download-container-option-tnsv"),
        );
        expect(screen.getByTestId("tns-video-options")).toBeInTheDocument();
        expect(screen.queryByText("Include proof")).toBeNull();
        const player = screen.getByTestId("tns-video-include-player");
        await waitFor(() =>
          expect(player).toHaveProperty("checked", playerAvailable),
        );
        expect(player).toHaveProperty("disabled", !playerAvailable);

        const copy = screen.getByTestId("download-format-option-copy");
        fireEvent.change(screen.getByTestId("tns-video-password"), {
          target: { value: "short" },
        });
        expect(copy).toHaveAttribute("aria-disabled", "true");
        expect(copy).toHaveTextContent("at least 8 characters");
        fireEvent.change(screen.getByTestId("tns-video-password"), {
          target: { value: "evidence-2026" },
        });
        fireEvent.change(screen.getByTestId("tns-video-confirm"), {
          target: { value: "evidence-2025" },
        });
        expect(copy).toHaveTextContent("The passwords are not the same");
        expect(copy).toHaveAttribute("aria-disabled", "true");
        fireEvent.change(screen.getByTestId("tns-video-confirm"), {
          target: { value: "evidence-2026" },
        });
        expect(copy).not.toHaveAttribute("aria-disabled");
        fireEvent.click(copy);

        await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
        expect(bodies).toEqual([
          expect.objectContaining({
            start_timestamp: BLOCK_14.start_timestamp,
            end_timestamp: BLOCK_14.end_timestamp,
            format: "copy",
            password: "evidence-2026",
            include_player: playerAvailable,
          }),
        ]);
        // The password is not kept for the next export
        fireEvent.click(button);
        expect(await screen.findByTestId("tns-video-password")).toHaveProperty(
          "value",
          "",
        );
      } finally {
        createObjectURL.mockRestore();
        revokeObjectURL.mockRestore();
        click.mockRestore();
      }
    },
  );

  test("ContinuousRecordingCard disables playback for in-progress Live Hour and offers a Download menu for completed recordings", async () => {
    const consolidatedBlock: types.ContinuousRecordingBlock = {
      ...BLOCK_14,
      consolidated: true,
      in_progress: false,
      video_url: "/files/recordings/camera3/2026-04-10/2026-04-10_14-00.mp4",
    };
    const liveHourBlock: types.ContinuousRecordingBlock = {
      ...BLOCK_15,
      consolidated: false,
      in_progress: true,
      video_url: null,
    };

    const requestedDownloadFormats: string[] = [];
    let recorded: types.RecordedFormats = {
      parts: [{ codec: "hevc", sub_stream: false }],
      not_original: ["avi"],
    };
    let formatsAsked = 0;
    const createObjectURLSpy = vi
      .spyOn(window.URL, "createObjectURL")
      .mockReturnValue("blob:mock-recording");
    const revokeObjectURLSpy = vi
      .spyOn(window.URL, "revokeObjectURL")
      .mockImplementation(() => {});
    const anchorClickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});

    try {
      server.use(
        http.get(`${API_BASE_URL}/recordings/camera3/2026-04-10`, () =>
          HttpResponse.json({}, { status: 200 }),
        ),
        http.get(
          `${API_BASE_URL}/recordings/continuous/camera3/2026-04-10`,
          () =>
            HttpResponse.json(
              {
                "2026-04-10": [liveHourBlock, consolidatedBlock],
              } as types.ContinuousRecordingsByDate,
              { status: 200 },
            ),
        ),
        http.get(
          `${API_BASE_URL}/recordings/continuous/camera3/formats`,
          () => {
            formatsAsked += 1;
            return HttpResponse.json(recorded);
          },
        ),
        http.get(
          `${API_BASE_URL}/recordings/continuous/camera3/download`,
          ({ request }) => {
            const url = new URL(request.url);
            const fmt = url.searchParams.get("format") ?? "missing";
            const container = url.searchParams.get("container") ?? "missing";
            requestedDownloadFormats.push(`${fmt}:${container}`);
            return new HttpResponse(new Uint8Array([0, 0, 0, 24]), {
              status: 200,
              headers: {
                "Content-Type": "video/mp4",
                "Content-Disposition": `attachment; filename="camera3_2026-04-10_14-00_${fmt}.${container}"`,
              },
            });
          },
        ),
      );

      renderWithContext(
        <Routes>
          <Route
            path="/recordings/:camera_identifier/:date"
            element={<CameraRecordingsDaily />}
          />
        </Routes>,
        {
          user: adminUser,
          queryClient,
          initialEntries: ["/recordings/camera3/2026-04-10"],
        },
      );

      const consolidatedCard = await screen.findByTestId(
        `continuous-block-card-${consolidatedBlock.id}`,
      );
      expect(within(consolidatedCard).getByText("1h MP4")).toBeInTheDocument();

      // Live in-progress hour (first card) is NOT playable
      const liveCard = screen.getByTestId(
        `continuous-block-card-${liveHourBlock.id}`,
      );
      expect(within(liveCard).getByText("Live Hour")).toBeInTheDocument();
      expect(
        within(liveCard).getByTestId(
          `recording-in-progress-badge-${liveHourBlock.id}`,
        ),
      ).toHaveTextContent("Recording in progress");
      const livePlayBtn = within(liveCard).getByTestId(
        `play-continuous-${liveHourBlock.id}`,
      );
      expect(livePlayBtn).toBeDisabled();
      expect(livePlayBtn).toHaveTextContent("Play");
      // Clicking the in-progress thumbnail does not open a player dialog
      fireEvent.click(
        within(liveCard).getByTestId(
          `recording-in-progress-badge-${liveHourBlock.id}`,
        ),
      );
      expect(
        screen.queryByTestId(`continuous-player-dialog-${liveHourBlock.id}`),
      ).toBeNull();
      // Timeline button remains available on the live hour card
      expect(
        within(liveCard).getByTestId(`timeline-continuous-${liveHourBlock.id}`),
      ).toBeEnabled();

      // Open consolidated block -> renders the player + multi-format Download menu
      fireEvent.click(
        within(consolidatedCard).getByTestId(
          `play-continuous-${consolidatedBlock.id}`,
        ),
      );
      // The same player as for hours that are not one file, with the same buttons
      expect(await screen.findByTestId("mock-hls-vod-player")).toHaveAttribute(
        "data-video-url",
        consolidatedBlock.video_url,
      );
      expect(screen.queryByTestId("continuous-download-mp4-button")).toBeNull();

      // TNS has to look into the files for that, so not before the menu opens
      expect(formatsAsked).toBe(0);
      const downloadMenuBtn = screen.getByTestId(
        "continuous-download-menu-button",
      );
      fireEvent.click(downloadMenuBtn);
      const formatMenu = await screen.findByTestId(
        "continuous-download-format-menu",
      );
      const option = (name: string) =>
        within(formatMenu).getByTestId(`download-format-option-${name}`);
      expect(
        within(formatMenu)
          .getAllByRole("menuitem")
          .map((item) => item.getAttribute("data-testid")),
      ).toEqual(["download-format-option-copy", "download-format-option-mp4"]);
      await waitFor(() =>
        expect(option("copy")).toHaveTextContent(
          "Exactly the picture of the camera (H.265). G.711 sound is saved as AAC",
        ),
      );
      expect(option("mp4")).toHaveTextContent("H.264 (plays everywhere)");
      expect(
        within(formatMenu).getByTestId("download-container-option-mp4"),
      ).toHaveAttribute("aria-pressed", "true");
      fireEvent.click(option("copy"));
      await waitFor(() => {
        expect(requestedDownloadFormats).toEqual(["copy:mp4"]);
        expect(downloadMenuBtn).toBeEnabled();
      });

      fireEvent.click(downloadMenuBtn);
      fireEvent.click(
        await screen.findByTestId("download-container-option-mkv"),
      );
      fireEvent.click(screen.getByTestId("download-format-option-copy"));
      await waitFor(() => {
        expect(requestedDownloadFormats).toEqual(["copy:mp4", "copy:mkv"]);
        expect(downloadMenuBtn).toBeEnabled();
      });

      // AVI can not hold H.265, and nothing is converted without being asked
      fireEvent.click(downloadMenuBtn);
      fireEvent.click(
        await screen.findByTestId("download-container-option-avi"),
      );
      expect(screen.getByText("AVI (for old programs)")).toBeInTheDocument();
      const original = screen.getByTestId("download-format-option-copy");
      await waitFor(() =>
        expect(original).toHaveAttribute("aria-disabled", "true"),
      );
      expect(original).toHaveTextContent("Use MKV or MP4 for the original");
      fireEvent.click(screen.getByTestId("download-format-option-mp4"));
      await waitFor(() => {
        expect(requestedDownloadFormats).toEqual([
          "copy:mp4",
          "copy:mkv",
          "mp4:avi",
        ]);
        expect(downloadMenuBtn).toBeEnabled();
      });

      // How many files come is told before the download starts
      recorded = {
        parts: [
          { codec: "hevc", sub_stream: false },
          { codec: "h264", sub_stream: true },
          { codec: "hevc", sub_stream: false },
        ],
        not_original: ["avi"],
      };
      await queryClient.invalidateQueries({ queryKey: ["recorded_formats"] });
      fireEvent.click(downloadMenuBtn);
      fireEvent.click(
        await screen.findByTestId("download-container-option-mp4"),
      );
      await waitFor(() =>
        expect(
          screen.getByTestId("download-format-option-copy"),
        ).toHaveTextContent(
          "You get 3 files in a ZIP, because a part of this time is SD",
        ),
      );
      expect(
        screen.getByTestId("download-format-option-mp4"),
      ).toHaveTextContent("One file, converted");
      expect(anchorClickSpy).toHaveBeenCalledTimes(3);
    } finally {
      createObjectURLSpy.mockRestore();
      revokeObjectURLSpy.mockRestore();
      anchorClickSpy.mockRestore();
    }
  });

  test("Recordings overview hides recording-type filter and inline video player, links card directly to camera recordings, and CameraRecordingsDaily filters cleanly", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recordings/camera3`, () =>
        HttpResponse.json(
          {
            "2026-04-10": { "101": EVENT_REC_DAY1 },
          } as types.RecordingsCamera,
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/recordings/continuous/camera3`, () =>
        HttpResponse.json(
          {
            "2026-04-10": [BLOCK_14],
          } as types.ContinuousRecordingsByDate,
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/recordings/camera3/2026-04-10`, () =>
        HttpResponse.json(
          {
            "2026-04-10": { "101": EVENT_REC_DAY1 },
          } as types.RecordingsCamera,
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/recordings/continuous/camera3/2026-04-10`, () =>
        HttpResponse.json(
          {
            "2026-04-10": [BLOCK_14],
          } as types.ContinuousRecordingsByDate,
          { status: 200 },
        ),
      ),
    );

    const { unmount } = renderWithContext(<Recordings />, {
      user: adminUser,
      queryClient,
    });

    const cam3Card = await screen.findByTestId("recording-card-latest-camera3");
    await waitFor(() => {
      expect(within(cam3Card).getByText("1 Day")).toBeInTheDocument();
    });

    // Recording type filter should NOT appear on /recordings overview
    expect(screen.queryByTestId("recording-type-filter")).toBeNull();
    // No inline HLS player on overview card; clicking card preview links to /recordings/camera3
    expect(within(cam3Card).queryByTestId("mock-hls-vod-player")).toBeNull();
    const previewLink = within(cam3Card).getByRole("link", {
      name: /Open recordings for Camera 3/i,
    });
    expect(previewLink).toHaveAttribute("href", "/recordings/camera3");
    // Highlighted "24/7: <size>" subtitle removed
    expect(within(cam3Card).queryByText(/^24\/7:\s/i)).toBeNull();

    unmount();

    // Recording type filter appears inside CameraRecordingsDaily -> shows contextual empty state and resets cleanly
    renderWithContext(
      <Routes>
        <Route
          path="/recordings/:camera_identifier/:date"
          element={<CameraRecordingsDaily />}
        />
      </Routes>,
      {
        user: adminUser,
        queryClient,
        initialEntries: ["/recordings/camera3/2026-04-10"],
      },
    );

    await screen.findByTestId("recording-type-filter");
    fireEvent.click(screen.getByTestId("recording-type-filter-ai"));

    const emptyState = await screen.findByTestId(
      "recording-type-filter-empty-state",
    );
    expect(
      within(emptyState).getByText("No AI Detection recordings found"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("show-all-recordings-button"));
    expect(
      await screen.findByTestId("continuous-recordings-section"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("event-recordings-section")).toBeInTheDocument();
  });

  test("All and Motion + AI tabs render separate subsections for Motion Events, AI Detection, and Trespassing", async () => {
    const aiRecDay1: types.Recording = {
      ...EVENT_REC_DAY1,
      id: 102,
      start_time: "2026-04-10T16:10:00+00:00",
      start_timestamp: 1775837400,
      end_time: "2026-04-10T16:11:00+00:00",
      end_timestamp: 1775837460,
      trigger_type: "object",
    };
    const trespassRecDay1: types.Recording = {
      ...EVENT_REC_DAY1,
      id: 103,
      start_time: "2026-04-10T16:15:00+00:00",
      start_timestamp: 1775837700,
      end_time: "2026-04-10T16:16:00+00:00",
      end_timestamp: 1775837760,
      trigger_type: "trespass",
    };

    server.use(
      http.get(`${API_BASE_URL}/recordings/camera3`, () =>
        HttpResponse.json(
          {
            "2026-04-10": {
              "101": EVENT_REC_DAY1,
              "102": aiRecDay1,
              "103": trespassRecDay1,
            },
          } as types.RecordingsCamera,
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/recordings/continuous/camera3`, () =>
        HttpResponse.json(
          {
            "2026-04-10": [BLOCK_14],
          } as types.ContinuousRecordingsByDate,
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/recordings/camera3/2026-04-10`, () =>
        HttpResponse.json(
          {
            "2026-04-10": {
              "101": EVENT_REC_DAY1,
              "102": aiRecDay1,
              "103": trespassRecDay1,
            },
          } as types.RecordingsCamera,
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/recordings/continuous/camera3/2026-04-10`, () =>
        HttpResponse.json(
          {
            "2026-04-10": [BLOCK_14],
          } as types.ContinuousRecordingsByDate,
          { status: 200 },
        ),
      ),
    );

    const { unmount } = renderWithContext(
      <Routes>
        <Route
          path="/recordings/:camera_identifier"
          element={<CameraRecordings />}
        />
      </Routes>,
      {
        user: adminUser,
        queryClient,
        initialEntries: ["/recordings/camera3"],
      },
    );

    const continuousSection = await screen.findByTestId(
      "continuous-recordings-section-2026-04-10",
    );
    expect(
      within(continuousSection).getByText("24/7 Continuous Recordings (1)"),
    ).toBeInTheDocument();

    const motionSectionAll = screen.getByTestId(
      "event-recordings-2026-04-10-motion",
    );
    const aiSectionAll = screen.getByTestId("event-recordings-2026-04-10-ai");
    const trespassSectionAll = screen.getByTestId(
      "event-recordings-2026-04-10-trespass",
    );
    expect(
      within(motionSectionAll).getByText("Motion Events (1)"),
    ).toBeInTheDocument();
    expect(
      within(aiSectionAll).getByText("AI Detection (1)"),
    ).toBeInTheDocument();
    expect(
      within(trespassSectionAll).getByText("Trespassing (1)"),
    ).toBeInTheDocument();

    // Switch to Motion + AI -> Motion Events first, then AI Detection, no continuous or trespass
    fireEvent.click(screen.getByTestId("recording-type-filter-motion_ai"));
    expect(
      screen.queryByTestId("continuous-recordings-section-2026-04-10"),
    ).toBeNull();
    expect(
      screen.queryByTestId("event-recordings-2026-04-10-trespass"),
    ).toBeNull();

    const motionSectionHybrid = screen.getByTestId(
      "event-recordings-2026-04-10-motion",
    );
    const aiSectionHybrid = screen.getByTestId(
      "event-recordings-2026-04-10-ai",
    );
    expect(
      within(motionSectionHybrid).getByText("Motion Events (1)"),
    ).toBeInTheDocument();
    expect(
      within(aiSectionHybrid).getByText("AI Detection (1)"),
    ).toBeInTheDocument();
    const orderedSections = Array.from(
      screen.getByTestId("event-recordings-section-2026-04-10").children,
    );
    expect(orderedSections).toEqual([motionSectionHybrid, aiSectionHybrid]);

    unmount();
    useRecordingTypeFilterStore.getState().resetRecordingTypeFilter();

    // Daily view also separates under All and Motion + AI
    renderWithContext(
      <Routes>
        <Route
          path="/recordings/:camera_identifier/:date"
          element={<CameraRecordingsDaily />}
        />
      </Routes>,
      {
        user: adminUser,
        queryClient,
        initialEntries: ["/recordings/camera3/2026-04-10"],
      },
    );

    expect(
      await screen.findByTestId("event-recordings-motion"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("event-recordings-ai")).toBeInTheDocument();
    expect(screen.getByTestId("event-recordings-trespass")).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("recording-type-filter-motion_ai"));
    expect(screen.getByTestId("event-recordings-motion")).toBeInTheDocument();
    expect(screen.getByTestId("event-recordings-ai")).toBeInTheDocument();
    expect(screen.queryByTestId("event-recordings-trespass")).toBeNull();
  });
});
