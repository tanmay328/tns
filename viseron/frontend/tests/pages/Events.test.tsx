import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, describe, expect, test, vi } from "vitest";

import {
  useFilterStore,
  useReferencePlayerStore,
} from "components/events/utils";
import type {
  PlaybackSettings,
  PlaybackSummary,
  RecordingPlaybackResponse,
} from "lib/api/recording";
import * as types from "lib/types";
import Events from "pages/Events";

vi.mock("components/events/Layouts", () => ({
  Layout: ({
    selectedTab,
    setSelectedTab,
  }: {
    selectedTab: "events" | "timeline";
    setSelectedTab: (tab: "events" | "timeline") => void;
  }) => (
    <div>
      <div data-testid="selected-tab">{selectedTab}</div>
      <button type="button" onClick={() => setSelectedTab("events")}>
        select-events
      </button>
      <button type="button" onClick={() => setSelectedTab("timeline")}>
        select-timeline
      </button>
    </div>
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

const writeUser: types.AuthUserResponse = {
  id: "write-1",
  name: "Operator",
  username: "operator",
  role: "write",
  assigned_cameras: null,
  preferences: null,
};

function makePlaybackPayload(
  playbackOverrides: Partial<PlaybackSettings> = {},
  summaryOverrides: Partial<PlaybackSummary> = {},
): RecordingPlaybackResponse {
  return {
    playback: {
      default_tab: "events",
      default_playback_speed: 1,
      lookback_adjust: true,
      group_cameras: false,
      show_mode_banner: true,
      ...playbackOverrides,
    },
    summary: {
      mode: "continuous_ai",
      mode_label: "24/7 Continuous + AI (YOLO)",
      continuous_enabled: true,
      events_enabled: true,
      events_retention_days: 7,
      events_retention_label: "7d",
      continuous_retention_days: 14,
      continuous_retention_label: "14d",
      camera_count: 3,
      camera_modes: {},
      ...summaryOverrides,
    },
  };
}

describe("Events page playback defaults & mode strip", () => {
  afterEach(() => {
    window.localStorage.clear();
    useReferencePlayerStore.setState({ playbackSpeed: 1 });
    useFilterStore.setState((state) => ({
      filters: {
        ...state.filters,
        groupCameras: { ...state.filters.groupCameras, checked: false },
        lookbackAdjust: { ...state.filters.lookbackAdjust, checked: true },
      },
    }));
  });

  test("applies default_tab, default_playback_speed, lookback_adjust, group_cameras, and renders slim banner", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(
          makePlaybackPayload({
            default_tab: "timeline",
            default_playback_speed: 2,
            lookback_adjust: false,
            group_cameras: true,
            show_mode_banner: true,
          }),
        ),
      ),
    );

    renderWithContext(<Events />, {
      user: adminUser,
      initialEntries: ["/events"],
    });

    await waitFor(() => {
      expect(screen.getByTestId("selected-tab")).toHaveTextContent("timeline");
    });

    expect(useReferencePlayerStore.getState().playbackSpeed).toBe(2);
    expect(useFilterStore.getState().filters.lookbackAdjust.checked).toBe(
      false,
    );
    expect(useFilterStore.getState().filters.groupCameras.checked).toBe(true);

    const banner = await screen.findByTestId("recording-mode-banner");
    expect(banner).toHaveTextContent("24/7 Continuous + AI (YOLO)");
    expect(banner).toHaveTextContent("Events: 7d");
    expect(banner).not.toHaveTextContent("24/7: 14d");

    const settingsLink = screen.getByRole("link", {
      name: /Recording Settings/i,
    });
    expect(settingsLink).toHaveAttribute("href", "/settings/recording");
  });

  test("preserves explicit ?tab=events query param even when default_tab is timeline", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(
          makePlaybackPayload({
            default_tab: "timeline",
          }),
        ),
      ),
    );

    renderWithContext(<Events />, {
      user: adminUser,
      initialEntries: ["/events?tab=events"],
    });

    expect(await screen.findByTestId("selected-tab")).toHaveTextContent(
      "events",
    );
    await waitFor(() => {
      expect(screen.getByTestId("recording-mode-banner")).toBeInTheDocument();
    });
    expect(screen.getByTestId("selected-tab")).toHaveTextContent("events");

    // User can still switch tabs manually
    fireEvent.click(screen.getByRole("button", { name: "select-timeline" }));
    expect(screen.getByTestId("selected-tab")).toHaveTextContent("timeline");
  });

  test("does not overwrite customized localStorage filter-store or user-selected playbackSpeed", async () => {
    window.localStorage.setItem(
      "filter-store",
      JSON.stringify({
        state: {
          filters: {
            ...useFilterStore.getState().filters,
            groupCameras: { label: "Group Cameras", checked: false },
            lookbackAdjust: { label: "Adjust for Lookback", checked: true },
          },
        },
        version: 3,
      }),
    );

    let resolvePlayback: ((value: Response) => void) | undefined;
    server.use(
      http.get(
        `${API_BASE_URL}/recording/playback`,
        () =>
          new Promise((resolve) => {
            resolvePlayback = resolve;
          }),
      ),
    );

    renderWithContext(<Events />, {
      user: adminUser,
      initialEntries: ["/events"],
    });

    expect(await screen.findByTestId("selected-tab")).toBeInTheDocument();
    // User changes speed before query resolves
    useReferencePlayerStore.getState().setPlaybackSpeed(5);

    resolvePlayback?.(
      HttpResponse.json(
        makePlaybackPayload({
          default_playback_speed: 2,
          lookback_adjust: false,
          group_cameras: true,
        }),
      ),
    );

    await waitFor(() => {
      expect(screen.getByTestId("recording-mode-banner")).toBeInTheDocument();
    });
    expect(useReferencePlayerStore.getState().playbackSpeed).toBe(5);
    expect(useFilterStore.getState().filters.lookbackAdjust.checked).toBe(true);
    expect(useFilterStore.getState().filters.groupCameras.checked).toBe(false);
  });

  test("shows read-only mode banner to write role and hides banner when show_mode_banner is false", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(makePlaybackPayload({ show_mode_banner: true })),
      ),
    );

    const { unmount } = renderWithContext(<Events />, {
      user: writeUser,
      initialEntries: ["/events"],
    });

    expect(
      await screen.findByTestId("recording-mode-banner"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /Recording Settings/i }),
    ).toBeNull();
    unmount();

    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(makePlaybackPayload({ show_mode_banner: false })),
      ),
    );

    renderWithContext(<Events />, {
      user: adminUser,
      initialEntries: ["/events"],
    });

    expect(await screen.findByTestId("selected-tab")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByTestId("recording-mode-banner")).toBeNull();
    });
  });

  test("does not block Events rendering when /recording/playback fails", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json({ status: 500, error: "fail" }, { status: 500 }),
      ),
    );

    renderWithContext(<Events />, {
      user: adminUser,
      initialEntries: ["/events"],
    });

    expect(await screen.findByTestId("selected-tab")).toHaveTextContent(
      "events",
    );
    expect(screen.queryByTestId("recording-mode-banner")).toBeNull();
  });
});
