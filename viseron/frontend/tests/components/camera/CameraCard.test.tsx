import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, describe, expect, test, vi } from "vitest";

import { CameraCard } from "components/camera/CameraCard";
import * as types from "lib/types";

// IntersectionObserver only reports visibility after the first render
const { onScreenStore } = vi.hoisted(() => {
  const listeners = new Set<() => void>();
  return {
    onScreenStore: {
      value: false,
      subscribe(listener: () => void) {
        listeners.add(listener);
        return () => listeners.delete(listener);
      },
      set(value: boolean) {
        this.value = value;
        listeners.forEach((listener) => listener());
      },
    },
  };
});

vi.mock("hooks/UseOnScreen", async () => {
  const { useSyncExternalStore } = await import("react");
  return {
    default: function useOnScreenMock() {
      return useSyncExternalStore(
        (listener: () => void) => onScreenStore.subscribe(listener),
        () => onScreenStore.value,
      );
    },
  };
});

afterEach(() => {
  onScreenStore.value = false;
});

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

const renderCameraCard = () =>
  renderWithContext(<CameraCard camera_identifier="camera1" buttons={false} />);

const snapshotSrc = "/api/v1/camera/camera1/snapshot";

describe("CameraCard", () => {
  test("shows a loading indicator before the first snapshot is requested", async () => {
    renderCameraCard();

    expect(
      await screen.findByTestId("camera-snapshot-loading"),
    ).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toBeInTheDocument();
  });

  test("keeps the loading indicator up until the first snapshot has loaded", async () => {
    const { container } = renderCameraCard();
    await screen.findByText("Camera 1");

    // A load fired while off screen is not the first snapshot
    container.querySelectorAll("img").forEach((img) => fireEvent.load(img));

    act(() => onScreenStore.set(true));

    const snapshot = await screen.findByRole("img");
    await waitFor(() =>
      expect(snapshot).toHaveAttribute(
        "src",
        expect.stringContaining(snapshotSrc),
      ),
    );
    // The snapshot is still in flight, so the spinner has to stay visible.
    expect(screen.getByRole("progressbar")).toBeInTheDocument();

    fireEvent.load(snapshot);

    await waitFor(() =>
      expect(screen.queryByRole("progressbar")).not.toBeInTheDocument(),
    );
  });

  test("renders Open in File Explorer button for admin/write users and dispatches open-native API without card click propagation", async () => {
    const openNativeSpy = vi.fn();
    const cardClickSpy = vi.fn();
    server.use(
      http.post(
        `${API_BASE_URL}/recording/directories/open-native`,
        async ({ request }) => {
          const body = await request.json();
          openNativeSpy(body);
          return HttpResponse.json(
            { supported: true, opened: true, path: "D:\\TNS-Recordings\\camera1" },
            { status: 200 },
          );
        },
      ),
    );

    const { unmount } = renderWithContext(
      <div onClick={cardClickSpy}>
        <CameraCard camera_identifier="camera1" buttons />
      </div>,
      { user: adminUser },
    );

    const explorerBtn = await screen.findByTestId("open-file-explorer-button");
    fireEvent.click(explorerBtn);

    await waitFor(() => {
      expect(openNativeSpy).toHaveBeenCalledWith({
        camera_identifier: "camera1",
      });
    });
    expect(cardClickSpy).not.toHaveBeenCalled();
    unmount();

    // Read-only users do not see the Open in File Explorer button
    renderWithContext(<CameraCard camera_identifier="camera1" buttons />, {
      user: readUser,
    });
    await screen.findByText("Camera 1");
    expect(screen.queryByTestId("open-file-explorer-button")).toBeNull();
  });
});
