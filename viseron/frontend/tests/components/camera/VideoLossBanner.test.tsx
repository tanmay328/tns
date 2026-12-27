import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { describe, expect, test } from "vitest";

import {
  VideoLossAlert,
  VideoLossBanner,
} from "components/camera/VideoLossBanner";
import queryClient from "lib/api/client";
import type { RecordingQuality } from "lib/api/recordingQuality";
import * as types from "lib/types";

const user = (role: types.AuthUserResponse["role"]) =>
  ({
    id: "1",
    name: "User",
    username: "user",
    role,
    assigned_cameras: null,
    preferences: null,
  }) as types.AuthUserResponse;

function answer(quality: RecordingQuality) {
  let calls = 0;
  server.use(
    // Cameras without a known name are shown by their identifier
    http.get(`${API_BASE_URL}/cameras`, () =>
      HttpResponse.json({ a: { identifier: "a", name: "Front Gate" } }),
    ),
    http.get(`${API_BASE_URL}/system/recording_quality`, () => {
      calls += 1;
      return HttpResponse.json(quality);
    }),
  );
  return () => calls;
}

describe("VideoLossBanner", () => {
  test("shows nothing while all recordings are complete", async () => {
    const calls = answer({ judged: 3, poor: [], cause: null });
    renderWithContext(<VideoLossBanner />, { user: user("admin") });
    await waitFor(() => expect(calls()).toBe(1));
    expect(screen.queryByTestId("video-loss-alert")).toBeNull();
  });

  test("names the network and what to do about it", async () => {
    answer({ judged: 9, poor: ["a", "b"], cause: "network" });
    renderWithContext(<VideoLossBanner />, { user: user("admin") });
    expect(
      await screen.findByText("2 cameras (Front Gate and b) are losing video"),
    ).toBeVisible();
    expect(screen.getByText(/network of this PC/)).toBeVisible();
    expect(screen.getByRole("link", { name: "Details" })).toHaveAttribute(
      "href",
      "/settings/health",
    );
  });

  test("hides the details link from users who can not open that page", async () => {
    answer({ judged: 1, poor: ["a"], cause: "camera" });
    renderWithContext(<VideoLossBanner />, { user: user("read") });
    expect(
      await screen.findByText("1 camera (Front Gate) is losing video"),
    ).toBeVisible();
    expect(screen.queryByRole("link", { name: "Details" })).toBeNull();
  });

  test.each([
    { cause: "network" as const, poor: ["a"], shown: true },
    { cause: "saving" as const, poor: ["a"], shown: false },
    { cause: null, poor: [], shown: false },
  ])(
    "adds the hint of a page only where it helps ($cause)",
    async ({ cause, poor, shown }) => {
      answer({ judged: 3, poor, cause, on_sub_stream: ["b"] });
      renderWithContext(<VideoLossBanner hint="Set Stream to AUTO." />, {
        user: user("read"),
      });
      expect(await screen.findByTestId("video-loss-alert")).toBeVisible();
      expect(Boolean(screen.queryByText(/Set Stream to AUTO\./))).toBe(shown);
    },
  );

  test("tells a broken connection from pictures that get lost", async () => {
    answer({
      judged: 2,
      poor: ["a"],
      reconnecting: ["a"],
      cause: "wifi_interrupted",
    });
    renderWithContext(<VideoLossBanner />, { user: user("read") });
    const alert = await screen.findByTestId("video-loss-alert");
    await waitFor(() =>
      expect(alert).toHaveTextContent(
        "The connection to 1 camera (Front Gate) breaks.",
      ),
    );
    expect(alert).toHaveTextContent("The Wi-Fi of this PC is interrupted");
    expect(alert).not.toHaveTextContent("Pictures get lost on the way");
  });

  test("says that late video is not lost", async () => {
    answer({ judged: 2, poor: [], late: ["a", "b"], cause: null });
    renderWithContext(<VideoLossBanner hint="Set Stream to AUTO." />, {
      user: user("read"),
    });
    const alert = await screen.findByTestId("video-loss-alert");
    await waitFor(() =>
      expect(alert).toHaveTextContent(
        "Video of 2 cameras (Front Gate and b) arrives late",
      ),
    );
    expect(alert).toHaveTextContent("Nothing is lost in the recordings");
    expect(alert).not.toHaveTextContent("Set Stream to AUTO.");
  });

  test("can be closed", async () => {
    answer({ judged: 1, poor: ["a"], cause: "cpu" });
    renderWithContext(<VideoLossBanner />, { user: user("read") });
    fireEvent.click(await screen.findByRole("button", { name: "Close" }));
    expect(screen.queryByTestId("video-loss-alert")).toBeNull();
  });

  test("does not blame the network when the PC does not save the video", async () => {
    answer({ judged: 4, poor: ["a"], not_saved: ["a"], cause: "saving" });
    renderWithContext(<VideoLossBanner />, { user: user("admin") });
    expect(
      await screen.findByText("1 camera (Front Gate) is not being recorded"),
    ).toBeVisible();
    expect(screen.getByText(/Check the free space/)).toBeVisible();
    expect(screen.queryByText(/Live view can freeze/)).toBeNull();
  });

  test("tells that some cameras record less detail for now", async () => {
    answer({
      judged: 3,
      poor: [],
      cause: null,
      on_sub_stream: ["a", "b"],
    });
    renderWithContext(<VideoLossBanner />, { user: user("read") });
    expect(
      await screen.findByText(
        "2 cameras (Front Gate and b) are recording the sub stream",
      ),
    ).toBeVisible();
    expect(screen.queryByText(/losing video/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByTestId("video-loss-alert")).toBeNull();
  });

  test("puts lost video first, and comes back when only less detail is left", async () => {
    answer({ judged: 3, poor: ["a"], cause: "network", on_sub_stream: ["b"] });
    renderWithContext(<VideoLossBanner />, { user: user("read"), queryClient });
    expect(
      await screen.findByText("1 camera (Front Gate) is losing video"),
    ).toBeVisible();
    expect(
      screen.getByText(/1 camera \(b\) is recording the sub stream until/),
    ).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Close" }));
    expect(screen.queryByTestId("video-loss-alert")).toBeNull();

    answer({ judged: 3, poor: [], cause: null, on_sub_stream: ["b"] });
    await queryClient.refetchQueries({
      queryKey: ["system", "recording_quality"],
    });
    expect(
      await screen.findByText("1 camera (b) is recording the sub stream"),
    ).toBeVisible();
  });

  test("lists addresses only when the server sent them", () => {
    renderWithContext(
      <VideoLossAlert
        quality={{
          judged: 4,
          poor: ["a", "b"],
          cause: "host",
          hosts: ["192.0.2.10"],
        }}
      />,
      { user: user("admin") },
    );
    expect(screen.getByText(/192\.0\.2\.10/)).toBeVisible();
  });
});
