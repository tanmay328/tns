import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { usePlayerSettingsStore } from "components/player/UsePlayerSettingsStore";
import {
  TRIPWIRE_POPUP_AUTO_CLOSE_MS,
  TripwireSnapshotOverlay,
} from "components/player/liveplayer/TripwireSnapshotOverlay";
import type * as types from "lib/types";
import { renderWithContext } from "tests/utils/renderWithContext";

const CAM = "synthetic_cam_a";
const OTHER = "synthetic_cam_b";

type Handler = (event: types.Event) => void;

function mockConnection() {
  const handlers = new Map<string, Handler>();
  const unsubscribed: string[] = [];
  const connection = {
    subscribeEvent: vi.fn(async (event: string, callback: Handler) => {
      handlers.set(event, callback);
      return async () => {
        unsubscribed.push(event);
        handlers.delete(event);
      };
    }),
  };
  return { connection, handlers, unsubscribed };
}

const user = (role: string, permissions?: string[]) =>
  ({
    id: `${role}-1`,
    name: role,
    username: role,
    role,
    assigned_cameras: null,
    preferences: null,
    ...(permissions ? { permissions } : {}),
  }) as types.AuthUserResponse;

let seq = 0;
function crossing(camera = CAM, direction = "in") {
  seq += 1;
  const filename = `tw_${1_800_000_000_000 + seq}_${seq}_${direction}.jpg`;
  return {
    name: `${camera}/tripwire/crossing`,
    timestamp: 0,
    data: {
      camera_identifier: camera,
      direction,
      crossed_at: 1_800_000_000 + seq,
      snapshot_url: `/files/rec/${camera}/snapshots/trespass/${filename}`,
      filename,
      seq,
    },
  } as unknown as types.Event;
}

async function flush() {
  await act(async () => {
    await Promise.resolve();
    await Promise.resolve();
  });
}

function setup(options: { role?: string; permissions?: string[] } = {}) {
  const mock = mockConnection();
  const view = renderWithContext(
    <TripwireSnapshotOverlay cameraIdentifier={CAM} />,
    {
      connection: mock.connection as never,
      user: user(options.role ?? "read", options.permissions),
    },
  );
  return { ...mock, ...view };
}

function emit(handlers: Map<string, Handler>, event: types.Event) {
  act(() => {
    handlers.get(event.name)?.(event);
  });
}

describe("TripwireSnapshotOverlay", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    usePlayerSettingsStore.setState({ tripwirePopupMap: {} });
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("shows the saved snapshot and closes it after 5 seconds", async () => {
    const { handlers, connection } = setup();
    await flush();
    expect(connection.subscribeEvent).toHaveBeenCalledWith(
      `${CAM}/tripwire/crossing`,
      expect.any(Function),
      true,
      undefined,
    );

    const event = crossing();
    emit(handlers, event);
    const img = screen.getByRole("img", { name: /Tripwire in snapshot/ });
    expect(img.getAttribute("src")).toContain(
      (event.data as { snapshot_url: string }).snapshot_url,
    );
    expect(screen.getByText("IN")).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(TRIPWIRE_POPUP_AUTO_CLOSE_MS - 10);
    });
    expect(screen.getAllByTestId("tripwire-popup")).toHaveLength(1);
    act(() => {
      vi.advanceTimersByTime(20);
    });
    expect(screen.queryByTestId("tripwire-popup")).toBeNull();
  });

  it("closes immediately with the cross", async () => {
    const { handlers } = setup();
    await flush();
    emit(handlers, crossing());
    fireEvent.click(
      screen.getByRole("button", { name: "Close tripwire snapshot" }),
    );
    expect(screen.queryByTestId("tripwire-popup")).toBeNull();
  });

  it("stacks a burst as 3 cards plus a counter and drains it", async () => {
    const { handlers } = setup();
    await flush();
    for (let i = 0; i < 5; i += 1) emit(handlers, crossing());

    expect(screen.getAllByTestId("tripwire-popup")).toHaveLength(3);
    expect(screen.getByText("+2")).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(TRIPWIRE_POPUP_AUTO_CLOSE_MS + 10);
    });
    expect(screen.getAllByTestId("tripwire-popup")).toHaveLength(2);
    expect(screen.queryByText(/^\+\d/)).toBeNull();

    act(() => {
      vi.advanceTimersByTime(TRIPWIRE_POPUP_AUTO_CLOSE_MS + 10);
    });
    expect(screen.queryByTestId("tripwire-popup")).toBeNull();
  });

  it("pauses the countdown while the mouse is over the stack", async () => {
    const { handlers } = setup();
    await flush();
    emit(handlers, crossing());
    const card = screen.getByTestId("tripwire-popup");
    fireEvent.mouseEnter(card.parentElement as HTMLElement);
    act(() => {
      vi.advanceTimersByTime(TRIPWIRE_POPUP_AUTO_CLOSE_MS * 2);
    });
    expect(screen.getByTestId("tripwire-popup")).toBeInTheDocument();
    fireEvent.mouseLeave(card.parentElement as HTMLElement);
    act(() => {
      vi.advanceTimersByTime(TRIPWIRE_POPUP_AUTO_CLOSE_MS + 10);
    });
    expect(screen.queryByTestId("tripwire-popup")).toBeNull();
  });

  it("enlarges a card inside the tile on click", async () => {
    const { handlers } = setup();
    await flush();
    emit(handlers, crossing(CAM, "out"));
    fireEvent.click(screen.getByTestId("tripwire-popup"));
    expect(screen.getByTestId("tripwire-popup-expanded")).toBeInTheDocument();
    act(() => {
      vi.advanceTimersByTime(TRIPWIRE_POPUP_AUTO_CLOSE_MS * 3);
    });
    expect(screen.getByTestId("tripwire-popup-expanded")).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole("button", { name: "Close enlarged tripwire snapshot" }),
    );
    expect(screen.queryByTestId("tripwire-popup-overlay")).toBeNull();
  });

  it("ignores other cameras and crossings without a saved snapshot", async () => {
    const { handlers } = setup();
    await flush();
    const foreign = crossing(OTHER);
    act(() => {
      handlers.get(`${CAM}/tripwire/crossing`)?.(foreign);
    });
    const noFile = crossing();
    (noFile.data as Record<string, unknown>).snapshot_url = null;
    emit(handlers, noFile);
    expect(screen.queryByTestId("tripwire-popup")).toBeNull();
  });

  it("drops crossings while the tab is hidden", async () => {
    const { handlers } = setup();
    await flush();
    const hidden = vi
      .spyOn(document, "hidden", "get")
      .mockReturnValue(true);
    emit(handlers, crossing());
    hidden.mockRestore();
    expect(screen.queryByTestId("tripwire-popup")).toBeNull();
  });

  it("does not subscribe when turned off or without live alerts", async () => {
    usePlayerSettingsStore.setState({ tripwirePopupMap: { [CAM]: false } });
    const off = setup();
    await flush();
    expect(off.connection.subscribeEvent).not.toHaveBeenCalled();
    off.unmount();

    usePlayerSettingsStore.setState({ tripwirePopupMap: {} });
    const noAlerts = setup({ role: "read", permissions: ["live.view"] });
    await flush();
    expect(noAlerts.connection.subscribeEvent).not.toHaveBeenCalled();
  });

  it("unsubscribes and clears timers on unmount", async () => {
    const { handlers, unsubscribed, unmount } = setup();
    await flush();
    emit(handlers, crossing());
    unmount();
    await flush();
    expect(unsubscribed).toEqual([`${CAM}/tripwire/crossing`]);
    expect(vi.getTimerCount()).toBe(0);
  });
});
