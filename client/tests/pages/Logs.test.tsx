import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import type { LogEntry, LogsResponse } from "lib/api/logger";
import Logs from "pages/settings/Logs";

function buildTestLogs(): LogEntry[] {
  const baseTs = 1717430400000;
  return [
    {
      id: "log-1",
      timestamp: "2024-06-03 16:00:00.000",
      timestamp_unix_ms: baseTs,
      level: "info",
      name: "tns.components.webserver",
      message: "Starting webserver on port 8888",
      raw: "2024-06-03 16:00:00.000 [INFO    ] [tns.components.webserver] - Starting webserver on port 8888",
    },
    {
      id: "log-2",
      timestamp: "2024-06-03 16:00:01.000",
      timestamp_unix_ms: baseTs + 1000,
      level: "info",
      name: "tns.components.ffmpeg.camera.camera1",
      message:
        "\u001b[32mCamera 1 connected, resolution 1920x1080 @ 20 FPS\u001b[0m",
      raw: "2024-06-03 16:00:01.000 [INFO    ] [tns.components.ffmpeg.camera.camera1] - \u001b[32mCamera 1 connected, resolution 1920x1080 @ 20 FPS\u001b[0m",
    },
    {
      id: "log-3",
      timestamp: "2024-06-03 16:00:02.000",
      timestamp_unix_ms: baseTs + 2000,
      level: "info",
      name: "tns.domains.motion_detector.camera2",
      message: "Motion detected, max area 0.14",
      raw: "2024-06-03 16:00:02.000 [INFO    ] [tns.domains.motion_detector.camera2] - Motion detected, max area 0.14",
    },
    {
      id: "log-4",
      timestamp: "2024-06-03 16:00:03.000",
      timestamp_unix_ms: baseTs + 3000,
      level: "debug",
      name: "tns.components.darknet.object_detector.camera2",
      message: "Objects detected: person 0.91, car 0.63",
      raw: "2024-06-03 16:00:03.000 [DEBUG   ] [tns.components.darknet.object_detector.camera2] - Objects detected: person 0.91, car 0.63",
    },
    {
      id: "log-5",
      timestamp: "2024-06-03 16:00:04.000",
      timestamp_unix_ms: baseTs + 4000,
      level: "error",
      name: "tns.components.ffmpeg.camera.camera3",
      message: "Error starting camera: Connection refused",
      raw: "2024-06-03 16:00:04.000 [ERROR   ] [tns.components.ffmpeg.camera.camera3] - Error starting camera: Connection refused",
    },
    {
      id: "log-6",
      timestamp: "2024-06-03 16:00:05.000",
      timestamp_unix_ms: baseTs + 5000,
      level: "info",
      name: "tns.domains.camera.recorder.camera2",
      message: "Starting recorder for camera2, trigger type object",
      raw: "2024-06-03 16:00:05.000 [INFO    ] [tns.domains.camera.recorder.camera2] - Starting recorder for camera2, trigger type object",
    },
    {
      id: "log-7",
      raw: "Traceback (most recent call last):",
      unparsed: true,
    },
  ];
}

function selectDropdownOption(labelText: string, optionText: string) {
  const selectTrigger = screen.getByLabelText(labelText);
  fireEvent.mouseDown(selectTrigger);
  const listbox = screen.getByRole("listbox");
  fireEvent.click(within(listbox).getByText(optionText));
}

describe("Settings Logs Page", () => {
  beforeEach(() => {
    vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(
      1200,
    );
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  test("renders Live Refresh, Camera Only, Camera dropdown from useCamerasAll, Level, Event Category, Hide tracebacks, and Search", async () => {
    renderWithContext(<Logs />);

    const webserverLogs = await screen.findAllByText(
      /Starting webserver on port 8888/i,
    );
    expect(webserverLogs.length).toBeGreaterThan(0);

    expect(screen.getByLabelText("Live Refresh")).toBeInTheDocument();
    expect(
      screen.getByLabelText("Toggle Show all logs or Camera only"),
    ).toBeInTheDocument();
    expect(screen.getByText("Show all logs")).toBeInTheDocument();
    expect(screen.getByText("Camera only")).toBeInTheDocument();
    expect(screen.getByLabelText("Hide tracebacks")).toBeInTheDocument();
    expect(screen.getByLabelText("Camera")).toBeInTheDocument();
    expect(screen.getByLabelText("Level")).toBeInTheDocument();
    expect(screen.getByLabelText("Event Category")).toBeInTheDocument();
    expect(screen.getByLabelText("Search")).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /START LIVE LOGGING/i }),
    ).toBeInTheDocument();

    // Verify dynamic camera friendly names from /api/v1/cameras
    fireEvent.mouseDown(screen.getByLabelText("Camera"));
    const listbox = screen.getByRole("listbox");
    expect(within(listbox).getByText("All Cameras")).toBeInTheDocument();
    expect(within(listbox).getByText("Camera 1")).toBeInTheDocument();
    expect(within(listbox).getByText("Camera 2")).toBeInTheDocument();
    expect(within(listbox).getByText("Camera 3")).toBeInTheDocument();
  });

  test("filters by Camera Only toggle, Camera selector, Level, Event Category, and Search", async () => {
    const entries = buildTestLogs();
    server.use(
      http.get(`${API_BASE_URL}/logger/logs`, ({ request }) => {
        const url = new URL(request.url);
        const level = url.searchParams.get("level");
        const search = url.searchParams.get("search");
        const filtered = entries
          .filter((entry) => (level ? entry.level === level : true))
          .filter((entry) =>
            search
              ? entry.raw.toLowerCase().includes(search.toLowerCase())
              : true,
          );
        return HttpResponse.json(
          {
            logs: filtered,
            total_lines_returned: filtered.length,
            requested_lines: 500,
            file_exists: true,
            file_size: 2048,
            filters: { search, level },
          } satisfies LogsResponse,
          { status: 200 },
        );
      }),
    );

    renderWithContext(<Logs />);

    expect(
      await screen.findByText("Starting webserver on port 8888"),
    ).toBeInTheDocument();
    // ANSI codes stripped
    expect(
      screen.getByText("Camera 1 connected, resolution 1920x1080 @ 20 FPS"),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Traceback (most recent call last):"),
    ).not.toBeInTheDocument();

    // 1. Toggle Camera Only -> hides non-camera webserver log
    fireEvent.click(
      screen.getByLabelText("Toggle Show all logs or Camera only"),
    );
    expect(
      screen.queryByText("Starting webserver on port 8888"),
    ).not.toBeInTheDocument();
    expect(
      screen.getByText("Motion detected, max area 0.14"),
    ).toBeInTheDocument();

    // Toggle Camera Only back off
    fireEvent.click(
      screen.getByLabelText("Toggle Show all logs or Camera only"),
    );
    expect(
      screen.getByText("Starting webserver on port 8888"),
    ).toBeInTheDocument();

    // 2. Filter by specific camera friendly name ("Camera 2")
    selectDropdownOption("Camera", "Camera 2");
    expect(
      screen.getByText("Motion detected, max area 0.14"),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Camera 1 connected, resolution 1920x1080 @ 20 FPS"),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText("Error starting camera: Connection refused"),
    ).not.toBeInTheDocument();

    // Clear filters restores all logs
    fireEvent.click(screen.getByRole("button", { name: /CLEAR FILTERS/i }));
    expect(
      await screen.findByText("Starting webserver on port 8888"),
    ).toBeInTheDocument();

    // 3. Filter by Log Level ("ERROR")
    selectDropdownOption("Level", "ERROR");
    await waitFor(() => {
      expect(
        screen.queryByText("Starting webserver on port 8888"),
      ).not.toBeInTheDocument();
    });
    expect(
      screen.getByText("Error starting camera: Connection refused"),
    ).toBeInTheDocument();

    // Clear filters
    fireEvent.click(screen.getByRole("button", { name: /CLEAR FILTERS/i }));
    expect(
      await screen.findByText("Starting webserver on port 8888"),
    ).toBeInTheDocument();

    // 4. Filter by Event Category ("Object Detections")
    selectDropdownOption("Event Category", "Object Detections");
    expect(
      screen.getByText("Objects detected: person 0.91, car 0.63"),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Motion detected, max area 0.14"),
    ).not.toBeInTheDocument();

    // Clear filters and test Search
    fireEvent.click(screen.getByRole("button", { name: /CLEAR FILTERS/i }));
    const searchInput = screen.getByLabelText("Search");
    fireEvent.change(searchInput, { target: { value: "webserver" } });
    fireEvent.click(screen.getByRole("button", { name: /APPLY FILTERS/i }));
    await waitFor(() => {
      expect(
        screen.queryByText("Motion detected, max area 0.14"),
      ).not.toBeInTheDocument();
    });
    expect(
      screen.getByText("Starting webserver on port 8888"),
    ).toBeInTheDocument();
  });

  test("toggles Hide tracebacks, copies sanitized logs, and supports Live Refresh polling", async () => {
    const entries = buildTestLogs();
    let fetchCount = 0;

    server.use(
      http.get(`${API_BASE_URL}/logger/logs`, () => {
        fetchCount += 1;
        return HttpResponse.json(
          {
            logs: entries,
            total_lines_returned: entries.length,
            requested_lines: 500,
            file_exists: true,
            file_size: 2048,
            filters: { search: null, level: null },
          } satisfies LogsResponse,
          { status: 200 },
        );
      }),
    );

    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: writeTextMock },
      configurable: true,
    });

    renderWithContext(<Logs />);

    expect(
      await screen.findByText("Starting webserver on port 8888"),
    ).toBeInTheDocument();
    expect(
      screen.queryByText("Traceback (most recent call last):"),
    ).not.toBeInTheDocument();

    // Toggle Hide tracebacks OFF to inspect unparsed traceback lines
    fireEvent.click(screen.getByLabelText("Hide tracebacks"));
    expect(
      screen.getByText("Traceback (most recent call last):"),
    ).toBeInTheDocument();

    // Toggle Hide tracebacks back ON
    fireEvent.click(screen.getByLabelText("Hide tracebacks"));
    expect(
      screen.queryByText("Traceback (most recent call last):"),
    ).not.toBeInTheDocument();

    // Copy sanitized logs (ANSI codes removed)
    fireEvent.click(screen.getByRole("button", { name: "copy current logs" }));
    await waitFor(() => expect(writeTextMock).toHaveBeenCalledTimes(1));
    const copiedText = writeTextMock.mock.calls[0][0] as string;
    expect(copiedText).toContain(
      "Camera 1 connected, resolution 1920x1080 @ 20 FPS",
    );
    expect(copiedText).not.toContain("\u001b[32m");

    // Toggle Play/Pause button
    fireEvent.click(
      screen.getByRole("button", { name: /START LIVE LOGGING/i }),
    );
    expect(
      screen.getByRole("button", { name: /STOP LIVE LOGGING/i }),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /STOP LIVE LOGGING/i }));

    // Enable Live Refresh switch and verify non-overlapping polling fetches again
    const initialFetchCount = fetchCount;
    fireEvent.click(screen.getByLabelText("Live Refresh"));
    await waitFor(
      () => {
        expect(fetchCount).toBeGreaterThan(initialFetchCount);
      },
      { timeout: 3000 },
    );
  });
});
