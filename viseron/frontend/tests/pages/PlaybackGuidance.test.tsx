import { screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import {
  useFilterStore,
  useReferencePlayerStore,
} from "components/events/utils";
import queryClient from "lib/api/client";
import type {
  PlaybackSettings,
  PlaybackSummary,
  RecordingPlaybackResponse,
} from "lib/api/recording";
import * as types from "lib/types";
import Events from "pages/Events";
import Recordings from "pages/recordings/Recordings";

vi.mock("components/events/Layouts", () => ({
  Layout: ({ selectedTab }: { selectedTab: "events" | "timeline" }) => (
    <div data-testid="events-layout-tab">{selectedTab}</div>
  ),
}));

vi.mock("components/recording/RecordingCardLatest", () => ({
  default: ({ camera_identifier }: { camera_identifier: string }) => (
    <div data-testid={`recording-card-${camera_identifier}`}>
      {camera_identifier}
    </div>
  ),
}));

const adminUser: types.AuthUserResponse = {
  id: "admin-1",
  name: "Super Admin",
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

function makePlaybackResponse(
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
      mode: "motion_only",
      mode_label: "Motion Only",
      continuous_enabled: false,
      events_enabled: true,
      events_retention_days: 7,
      events_retention_label: "7d",
      continuous_retention_days: 0,
      continuous_retention_label: "Off",
      camera_count: 3,
      camera_modes: {},
      ...summaryOverrides,
    },
  };
}

describe("PlaybackGuidance across Events and Recordings", () => {
  beforeEach(() => {
    queryClient.clear();
  });

  afterEach(() => {
    queryClient.clear();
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

  test("Events opens on timeline tab and applies default speed when ?tab= is absent", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(
          makePlaybackResponse({
            default_tab: "timeline",
            default_playback_speed: 2,
          }),
        ),
      ),
    );

    renderWithContext(<Events />, {
      user: adminUser,
      queryClient,
      initialEntries: ["/events"],
    });

    await waitFor(() => {
      expect(screen.getByTestId("events-layout-tab")).toHaveTextContent(
        "timeline",
      );
    });
    expect(useReferencePlayerStore.getState().playbackSpeed).toBe(2);
  });

  test("Events honors explicit ?tab=events even when default_tab is timeline", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(
          makePlaybackResponse({
            default_tab: "timeline",
            default_playback_speed: 2,
          }),
        ),
      ),
    );

    renderWithContext(<Events />, {
      user: adminUser,
      queryClient,
      initialEntries: ["/events?tab=events"],
    });

    expect(await screen.findByTestId("events-layout-tab")).toHaveTextContent(
      "events",
    );
    await waitFor(() => {
      expect(screen.getByTestId("recording-mode-banner")).toBeInTheDocument();
    });
    expect(screen.getByTestId("events-layout-tab")).toHaveTextContent("events");
  });

  test("Recordings displays active Motion Only mode chip when motion recording is active", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(
          makePlaybackResponse(
            {},
            {
              mode: "motion_only",
              mode_label: "Motion Only",
              continuous_enabled: false,
              events_enabled: true,
            },
          ),
        ),
      ),
    );

    renderWithContext(<Recordings />, {
      user: adminUser,
      queryClient,
    });

    const banner = await screen.findByTestId("recording-mode-banner");
    expect(banner).toHaveTextContent("Motion Only");
    expect(banner).toHaveTextContent("Events: 7d");
    expect(screen.queryByText(/Recording is currently disabled/i)).toBeNull();
  });

  test("Recordings displays Off mode chip and smart guidance alert when recording mode is off", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(
          makePlaybackResponse(
            {},
            {
              mode: "off",
              mode_label: "Off (Live View Only)",
              continuous_enabled: false,
              events_enabled: false,
            },
          ),
        ),
      ),
    );

    const { unmount } = renderWithContext(<Recordings />, {
      user: adminUser,
      queryClient,
    });

    const banner = await screen.findByTestId("recording-mode-banner");
    expect(banner).toHaveTextContent("Off (Live View Only)");
    expect(
      await screen.findByText(
        /Recording is currently disabled \(Off — Live View Only\)/i,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Configure Recording" }),
    ).toHaveAttribute("href", "/settings/recording");
    unmount();

    // Non-admin write user still sees guidance alert, without admin-only settings links
    queryClient.clear();
    renderWithContext(<Recordings />, {
      user: writeUser,
      queryClient,
    });

    expect(
      await screen.findByText(
        /Recording is currently disabled \(Off — Live View Only\)/i,
      ),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "Configure Recording" }),
    ).toBeNull();
  });
});
