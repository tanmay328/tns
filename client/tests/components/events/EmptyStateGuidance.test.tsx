import { screen } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { useRef } from "react";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { describe, expect, test, vi } from "vitest";

import { EventTable } from "components/events/events/EventTable";
import { TimelineTable } from "components/events/timeline/TimelineTable";
import type {
  PlaybackSummary,
  RecordingPlaybackResponse,
} from "lib/api/recording";
import { getDayjsFromDateString } from "lib/helpers/dates";
import * as types from "lib/types";

vi.mock("components/camera/useCameraStore", () => ({
  useFilteredCameras: () => ({
    camera1: { identifier: "camera1", name: "Camera 1" },
  }),
  useCameraStore: () => ({
    selectedCameras: ["camera1"],
  }),
}));

vi.mock("components/events/timeline/VirtualList", () => ({
  VirtualList: () => <div data-testid="timeline-virtual-list" />,
}));

vi.mock("components/events/timeline/ProgressLine", () => ({
  ProgressLine: () => null,
}));

vi.mock("components/events/timeline/HoverLine", () => ({
  HoverLine: () => null,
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

function makePlaybackSummary(
  summaryOverrides: Partial<PlaybackSummary>,
): RecordingPlaybackResponse {
  return {
    playback: {
      default_tab: "events",
      default_playback_speed: 1,
      lookback_adjust: true,
      group_cameras: false,
      show_mode_banner: true,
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
      camera_count: 1,
      camera_modes: {},
      ...summaryOverrides,
    },
  };
}

function EventTableHarness() {
  const parentRef = useRef<HTMLDivElement | null>(null);
  return (
    <div ref={parentRef}>
      <EventTable
        parentRef={parentRef}
        date={getDayjsFromDateString("2026-12-04")}
      />
    </div>
  );
}

function TimelineTableHarness() {
  const parentRef = useRef<HTMLDivElement | null>(null);
  return (
    <div ref={parentRef}>
      <TimelineTable
        parentRef={parentRef}
        date={getDayjsFromDateString("2026-12-04")}
      />
    </div>
  );
}

describe("EventTable & TimelineTable smart empty-state guidance", () => {
  test("EventTable distinguishes off, continuous_only, and event-triggered modes while keeping base empty text", async () => {
    server.use(
      http.get(`${API_BASE_URL}/events/:camera_identifier`, () =>
        HttpResponse.json({ events: [] }, { status: 200 }),
      ),
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(
          makePlaybackSummary({
            mode: "off",
            mode_label: "Off (Live View Only)",
            continuous_enabled: false,
            events_enabled: false,
          }),
        ),
      ),
    );

    const { unmount: unmountOff } = renderWithContext(<EventTableHarness />, {
      user: adminUser,
    });
    expect(
      await screen.findByText("No Events found for 2026-12-04."),
    ).toBeInTheDocument();
    expect(
      await screen.findByText(/Recording is currently Off/i),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Configure Recording" }),
    ).toHaveAttribute("href", "/settings/recording");
    unmountOff();

    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(
          makePlaybackSummary({
            mode: "continuous_only",
            mode_label: "24/7 Continuous Only",
            continuous_enabled: true,
            events_enabled: false,
          }),
        ),
      ),
    );

    const { unmount: unmountContinuous } = renderWithContext(
      <EventTableHarness />,
      { user: writeUser },
    );
    expect(
      await screen.findByText(/24\/7 Continuous Only mode is active/i),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: "Configure Recording" }),
    ).toBeNull();
    unmountContinuous();

    server.use(
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(
          makePlaybackSummary({
            mode: "motion_only",
            mode_label: "Motion Only",
            continuous_enabled: false,
            events_enabled: true,
          }),
        ),
      ),
    );

    renderWithContext(<EventTableHarness />, { user: adminUser });
    expect(
      await screen.findByText(
        /Waiting for motion or AI object triggers on 2026-12-04\. Active mode: Motion Only\./i,
      ),
    ).toBeInTheDocument();
  });

  test("TimelineTable renders guidance banner when continuous recording is disabled without hiding timeline grid", async () => {
    server.use(
      http.get(`${API_BASE_URL}/events/:camera_identifier`, () =>
        HttpResponse.json({ events: [] }, { status: 200 }),
      ),
      http.get(`${API_BASE_URL}/recording/playback`, () =>
        HttpResponse.json(
          makePlaybackSummary({
            mode: "motion_only",
            mode_label: "Motion Only",
            continuous_enabled: false,
            events_enabled: true,
          }),
        ),
      ),
    );

    renderWithContext(<TimelineTableHarness />, { user: adminUser });

    expect(
      await screen.findByText(
        /24\/7 Continuous recording is currently disabled — Timeline shows event clips only/i,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Configure Recording" }),
    ).toHaveAttribute("href", "/settings/recording");
    expect(screen.getByTestId("timeline-virtual-list")).toBeInTheDocument();
  });
});
