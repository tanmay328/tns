import { fireEvent, screen } from "@testing-library/react";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, describe, expect, it, vi } from "vitest";

import { PlayerCard } from "components/events/PlayerCard";
import {
  LIVE_EDGE_DELAY,
  useHlsStore,
  useReferencePlayerStore,
} from "components/events/utils";
import * as types from "lib/types";

const mockedCamerasState = vi.hoisted(() => ({
  cameras: {} as types.CamerasOrFailedCameras,
}));

vi.mock("components/camera/useCameraStore", async (importOriginal) => {
  const actual =
    await importOriginal<typeof import("components/camera/useCameraStore")>();
  return {
    ...actual,
    useFilteredCameras: () => mockedCamerasState.cameras,
  };
});

vi.mock("components/events/SyncManager", () => ({
  default: ({ children }: { children: React.ReactNode }) => children,
}));

vi.mock("components/player/hlsplayer/HlsPlayer", () => ({
  default: ({ camera }: { camera: types.Camera }) => (
    <div data-testid={`mock-hls-player-${camera.identifier}`} />
  ),
}));

vi.mock("components/camera/CameraNameOverlay", () => ({
  CameraNameOverlay: ({ camera_identifier }: { camera_identifier: string }) => (
    <div data-testid={`mock-overlay-${camera_identifier}`} />
  ),
}));

vi.mock("components/player/CustomControls", () => ({
  CustomControls: ({
    onJumpBackward,
    onJumpForward,
    onLiveClick,
    onPlaybackSpeedChange,
    onVolumeChange,
    onMuteToggle,
  }: Record<string, (...args: unknown[]) => void>) => (
    <>
      <button type="button" onClick={onJumpBackward}>
        jump backward
      </button>
      <button type="button" onClick={onJumpForward}>
        jump forward
      </button>
      <button type="button" onClick={onLiveClick}>
        live
      </button>
      <button type="button" onClick={() => onPlaybackSpeedChange(2)}>
        speed
      </button>
      <button
        type="button"
        onClick={() => onVolumeChange(new Event("change"), 50)}
      >
        volume
      </button>
      <button type="button" onClick={onMuteToggle}>
        mute
      </button>
    </>
  ),
}));

function makeMockCamera(index: number): types.Camera {
  return {
    identifier: `camera${index}`,
    name: `Camera ${index}`,
    width: 1920,
    height: 1080,
    access_token: "testtoken",
    mainstream: { width: 1920, height: 1080 },
    still_image: {
      refresh_interval: 5,
      available: true,
      width: 1920,
      height: 1080,
    },
    failed: false,
    is_on: true,
    live_stream_available: true,
    connected: true,
    is_recording: false,
    is_manual_recording: false,
    timelapse: false,
    notifications_configured: false,
    notifications_paused: false,
    notifications_paused_until: null,
  };
}

function setMockCameras(count: number) {
  const cams: types.CamerasOrFailedCameras = {};
  for (let i = 1; i <= count; i += 1) {
    const cam = makeMockCamera(i);
    cams[cam.identifier] = cam;
  }
  mockedCamerasState.cameras = cams;
}

describe("PlayerCard", () => {
  afterEach(() => {
    mockedCamerasState.cameras = {};
    useHlsStore.setState({ hlsRefs: [] });
    useReferencePlayerStore.setState({
      isMuted: true,
      playbackSpeed: 1,
      requestedTimestamp: 0,
    });
  });

  it("syncs non-1x default playbackSpeed to newly loaded media elements", () => {
    const media = {
      currentTime: 100,
      duration: 200,
      playbackRate: 1,
      volume: 1,
      muted: true,
      paused: true,
    };
    useReferencePlayerStore.setState({ playbackSpeed: 2 });
    useHlsStore.setState({
      hlsRefs: [{ current: { media } }] as never,
    });

    renderWithContext(<PlayerCard />);

    expect(media.playbackRate).toBe(2);
  });

  it.each([
    { control: "jump backward", property: "currentTime", expected: 90 },
    { control: "jump forward", property: "currentTime", expected: 110 },
    {
      control: "live",
      property: "currentTime",
      expected: 200 - LIVE_EDGE_DELAY,
    },
    { control: "speed", property: "playbackRate", expected: 2 },
    { control: "volume", property: "volume", expected: 0.5 },
    { control: "mute", property: "muted", expected: false },
  ])(
    "$control reaches the players after one without a media element",
    ({ control, property, expected }) => {
      const media = {
        currentTime: 100,
        duration: 200,
        playbackRate: 1,
        volume: 1,
        muted: true,
        paused: true,
      };
      useReferencePlayerStore.setState({ isMuted: true });
      useHlsStore.setState({
        hlsRefs: [
          // Refs are registered before and after their Hls instance is alive
          { current: null },
          { current: { media: null } },
          { current: { media } },
        ] as never,
      });
      renderWithContext(<PlayerCard />);

      fireEvent.click(screen.getByRole("button", { name: control }));

      expect(media[property as keyof typeof media]).toBe(expected);
    },
  );

  it.each([
    { count: 1, expectedCols: "1" },
    { count: 2, expectedCols: "2" },
    { count: 3, expectedCols: "2" },
    { count: 5, expectedCols: "3" },
  ])(
    "renders auto-adjusted grid with $count cameras ($expectedCols columns), no toolbar, and zero empty slot placeholders",
    ({ count, expectedCols }) => {
      setMockCameras(count);
      useReferencePlayerStore.setState({ requestedTimestamp: 1_700_000_000 });

      renderWithContext(<PlayerCard />);

      expect(screen.queryByTestId("events-grid-toolbar")).toBeNull();
      expect(screen.queryByTestId("surveillance-grid-matrix")).toBeNull();
      expect(screen.queryByText(/Empty slot/i)).toBeNull();

      const grid = screen.getByTestId("events-auto-grid");
      expect(grid).toHaveAttribute("data-camera-count", String(count));
      expect(grid).toHaveAttribute("data-columns", expectedCols);
      expect(grid.children).toHaveLength(count);
      for (let i = 1; i <= count; i += 1) {
        expect(
          screen.getByTestId(`events-grid-camera-camera${i}`),
        ).toBeInTheDocument();
      }
    },
  );
});
