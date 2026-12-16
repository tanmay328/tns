import { screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { describe, expect, test, vi } from "vitest";

import type {
  PlaybackSettings,
  PlaybackSummary,
  RecordingPlaybackResponse,
} from "lib/api/recording";
import * as types from "lib/types";
import Recordings from "pages/recordings/Recordings";

vi.mock("components/recording/RecordingCardLatest", () => ({
  default: ({ camera_identifier }: { camera_identifier: string }) => (
    <div data-testid={`recording-card-${camera_identifier}`}>
      {camera_identifier}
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

describe("Recordings page", () => {
  test("renders mode/retention header banner, admin storage path, and quick links alongside camera cards", async () => {
    renderWithContext(<Recordings />, { user: adminUser });

    expect(
      await screen.findByTestId("recording-card-camera1"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("recording-card-camera2")).toBeInTheDocument();
    expect(screen.getByTestId("recording-card-camera3")).toBeInTheDocument();

    expect(
      await screen.findByTestId("recording-mode-banner"),
    ).toBeInTheDocument();
    expect(screen.getByText("Motion Only")).toBeInTheDocument();
    expect(screen.getByText("Events: 7d")).toBeInTheDocument();
    expect(screen.queryByText("24/7: Off")).not.toBeInTheDocument();
    expect(screen.getByText("D:\\TNS-Recordings")).toBeInTheDocument();

    const eventsLink = screen.getByRole("link", {
      name: /Open Events & Timeline/i,
    });
    expect(eventsLink).toHaveAttribute("href", "/events");

    const settingsLink = screen.getByRole("link", {
      name: /Recording & Storage Settings/i,
    });
    expect(settingsLink).toHaveAttribute("href", "/settings/recording");
  });

  test("shows read-only summary for write role without calling /recording/settings", async () => {
    const settingsRequested = vi.fn();
    server.use(
      http.get(`${API_BASE_URL}/recording/settings`, () => {
        settingsRequested();
        return HttpResponse.json(
          { status: 403, error: "Forbidden" },
          { status: 403 },
        );
      }),
    );

    renderWithContext(<Recordings />, { user: writeUser });

    expect(
      await screen.findByTestId("recording-mode-banner"),
    ).toBeInTheDocument();
    expect(screen.getByText("Motion Only")).toBeInTheDocument();
    expect(screen.getByText("Events: 7d")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Open Events & Timeline/i }),
    ).toBeInTheDocument();

    expect(
      screen.queryByRole("link", { name: /Recording & Storage Settings/i }),
    ).toBeNull();
    expect(screen.queryByText("D:\\TNS-Recordings")).toBeNull();
    expect(settingsRequested).not.toHaveBeenCalled();
  });

  test("hides mode header strip when show_mode_banner is false", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(makePlaybackPayload({ show_mode_banner: false })),
      ),
    );

    renderWithContext(<Recordings />, { user: adminUser });

    expect(
      await screen.findByTestId("recording-card-camera1"),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByTestId("recording-mode-banner")).toBeNull();
    });
  });

  test("displays disabled recording warning alert while still rendering camera cards when mode is off", async () => {
    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(
          makePlaybackPayload(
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

    renderWithContext(<Recordings />, { user: adminUser });

    expect(
      await screen.findByTestId("recording-card-camera1"),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(/Recording is currently disabled/i),
    ).toBeInTheDocument();

    const configureLink = screen.getByRole("link", {
      name: /Configure Recording/i,
    });
    expect(configureLink).toHaveAttribute("href", "/settings/recording");
  });

  test("preserves NoCamerasConfigured when no cameras exist", async () => {
    server.use(
      http.get(`${API_BASE_URL}/cameras`, () =>
        HttpResponse.json({}, { status: 200 }),
      ),
      http.get(`${API_BASE_URL}/cameras/failed`, () =>
        HttpResponse.json({}, { status: 200 }),
      ),
    );

    renderWithContext(<Recordings />, {
      user: adminUser,
      viseronOverrides: {
        connected: true,
        setupStatus: {
          components: [{ name: "webserver", status: "loaded", domains: [] }],
        } as never,
      },
    });

    expect(
      await screen.findByText("No cameras configured"),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("recording-mode-banner")).toBeNull();
  });
});
