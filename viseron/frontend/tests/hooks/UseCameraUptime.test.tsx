import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useCameraUptime } from "hooks/UseCameraUptime";

describe("useCameraUptime", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-12-11T10:00:00.000Z"));
    localStorage.clear();
  });

  afterEach(() => {
    vi.useRealTimers();
    localStorage.clear();
  });

  it("ignores and clears stale localStorage uptime entries", () => {
    const eighteenHoursAgo = Date.now() - 18 * 60 * 60 * 1000;
    localStorage.setItem(
      "camera_uptime_cam_front",
      eighteenHoursAgo.toString(),
    );

    const serverConnectedSinceSeconds = Date.now() / 1000 - 15;
    const { result } = renderHook(() =>
      useCameraUptime("cam_front", true, serverConnectedSinceSeconds),
    );

    expect(localStorage.getItem("camera_uptime_cam_front")).toBeNull();
    expect(result.current.uptime).toBe("15s");
    expect(result.current.connectedSince).toBe(
      Math.round(serverConnectedSinceSeconds * 1000),
    );
  });

  it("ticks upward from backend connectedSince and resets on disconnect", () => {
    const startSeconds = Date.now() / 1000;
    const { result, rerender } = renderHook(
      ({ connected, since }) => useCameraUptime("cam_back", connected, since),
      {
        initialProps: {
          connected: true,
          since: startSeconds as number | null,
        },
      },
    );

    expect(result.current.uptime).toBe("0s");

    act(() => {
      vi.advanceTimersByTime(65_000);
    });
    expect(result.current.uptime).toBe("1m 5s");

    rerender({ connected: false, since: null });
    expect(result.current.uptime).toBe("--:--:--");
    expect(result.current.connectedSince).toBeNull();

    // Reconnecting uses the new backend connectedSince timestamp
    const reconnectSeconds = Date.now() / 1000;
    rerender({ connected: true, since: reconnectSeconds });
    expect(result.current.uptime).toBe("0s");
  });

  it("falls back to in-memory session time without persisting to localStorage", () => {
    const { result, unmount } = renderHook(() =>
      useCameraUptime("cam_mem", true),
    );

    expect(result.current.uptime).toBe("0s");
    expect(localStorage.getItem("camera_uptime_cam_mem")).toBeNull();

    act(() => {
      vi.advanceTimersByTime(5_000);
    });
    expect(result.current.uptime).toBe("5s");

    unmount();
    act(() => {
      vi.advanceTimersByTime(3_600_000);
    });

    const remounted = renderHook(() => useCameraUptime("cam_mem", true));
    expect(remounted.result.current.uptime).toBe("0s");
    expect(localStorage.getItem("camera_uptime_cam_mem")).toBeNull();
  });
});
