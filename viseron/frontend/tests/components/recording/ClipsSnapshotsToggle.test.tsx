import { fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { HttpResponse, http } from "msw";
import { describe, expect, it, vi } from "vitest";

import { getDayjsFromDateString } from "lib/helpers/dates";

import {
  countRecordingsByType,
  matchesAnalyticsSnapshotScope,
  matchesEventRecordingType,
} from "stores/RecordingTypeFilterStore";

import AnalyticsSnapshotGrid from "components/recording/AnalyticsSnapshotGrid";
import ClipsSnapshotsToggle, {
  TrespassScopeToggle,
} from "components/recording/ClipsSnapshotsToggle";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";

describe("ClipsSnapshotsToggle", () => {
  it("switches between clips and snapshots modes", () => {
    const onChange = vi.fn();
    render(<ClipsSnapshotsToggle mode="clips" onChange={onChange} />);

    expect(screen.getByTestId("clips-snapshots-toggle")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("snapshots-mode-button"));
    expect(onChange).toHaveBeenCalledWith("snapshots");
  });
});

describe("AnalyticsSnapshotGrid", () => {
  it("loads analytics-snapshots API and renders grid", async () => {
    server.use(
      http.get(
        `${API_BASE_URL}/recordings/cam1/analytics-snapshots`,
        ({ request }) => {
          const url = new URL(request.url);
          expect(url.searchParams.get("kind")).toBe("trespass");
          return HttpResponse.json([
            {
              path: "C:/snaps/1_12-00-00.jpg",
              url: "/files/snaps/1_12-00-00.jpg",
              mtime: 100,
              size: 10,
              recording_id: 1,
              filename: "1_12-00-00.jpg",
              kind: "trespass",
            },
          ]);
        },
      ),
    );

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={client}>
        <AnalyticsSnapshotGrid cameraIdentifier="cam1" kind="trespass" />
      </QueryClientProvider>,
    );

    expect(
      await screen.findByTestId("analytics-snapshots-grid"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("analytics-snapshots-count")).toHaveTextContent(
      "1 snapshot",
    );
    expect(
      screen.getByTestId("analytics-snapshot-1_12-00-00.jpg"),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId("analytics-snapshot-time-1_12-00-00.jpg"),
    ).not.toBeEmptyDOMElement();

    fireEvent.click(screen.getByTestId("analytics-snapshot-1_12-00-00.jpg"));
    expect(
      await screen.findByRole("button", { name: "Close snapshot" }),
    ).toBeInTheDocument();
  });

  it("groups snapshots by calendar date newest-first and respects start/end date filters", async () => {
    const day1 = Math.floor(new Date("2026-12-17T10:00:00").getTime() / 1000);
    const day2Earlier = Math.floor(
      new Date("2026-12-18T09:15:00").getTime() / 1000,
    );
    const day2Later = Math.floor(
      new Date("2026-12-18T11:30:00").getTime() / 1000,
    );
    const observedDates: string[][] = [];

    server.use(
      http.get(`${API_BASE_URL}/recordings/future_nvr_ch4/analytics-snapshots`, () =>
        HttpResponse.json([
          {
            path: "C:/snaps/3_11-30-00.jpg",
            url: "/files/snaps/3_11-30-00.jpg",
            mtime: day2Later,
            size: 10,
            recording_id: 3,
            filename: "3_11-30-00.jpg",
            kind: "people_counter",
          },
          {
            path: "C:/snaps/2_09-15-00.jpg",
            url: "/files/snaps/2_09-15-00.jpg",
            mtime: day2Earlier,
            size: 10,
            recording_id: 2,
            filename: "2_09-15-00.jpg",
            kind: "people_counter",
          },
          {
            path: "C:/snaps/1_10-00-00.jpg",
            url: "/files/snaps/1_10-00-00.jpg",
            mtime: day1,
            size: 10,
            recording_id: 1,
            filename: "1_10-00-00.jpg",
            kind: "people_counter",
          },
        ]),
      ),
    );

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const { rerender } = render(
      <QueryClientProvider client={client}>
        <AnalyticsSnapshotGrid
          cameraIdentifier="future_nvr_ch4"
          kind="people_counter"
          onSnapshotDatesChange={(dates) => observedDates.push(dates)}
        />
      </QueryClientProvider>,
    );

    expect(
      await screen.findByTestId("analytics-snapshots-grid"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("analytics-snapshots-count")).toHaveTextContent(
      "3 snapshots across 2 days",
    );

    const day2Section = screen.getByTestId(
      "analytics-snapshots-date-section-2026-12-18",
    );
    const day1Section = screen.getByTestId(
      "analytics-snapshots-date-section-2026-12-17",
    );
    expect(within(day2Section).getByText("2 Snapshots")).toBeInTheDocument();
    expect(within(day1Section).getByText("1 Snapshot")).toBeInTheDocument();
    expect(observedDates.at(-1)).toEqual(["2026-12-18", "2026-12-17"]);

    // Filter to 2026-12-17 only
    rerender(
      <QueryClientProvider client={client}>
        <AnalyticsSnapshotGrid
          cameraIdentifier="future_nvr_ch4"
          kind="people_counter"
          startDate={getDayjsFromDateString("2026-12-17")}
          endDate={getDayjsFromDateString("2026-12-17")}
        />
      </QueryClientProvider>,
    );
    expect(screen.getByTestId("analytics-snapshots-count")).toHaveTextContent(
      "1 snapshot across 1 day",
    );
    expect(
      screen.queryByTestId("analytics-snapshots-date-section-2026-12-18"),
    ).toBeNull();
    expect(
      screen.getByTestId("analytics-snapshots-date-section-2026-12-17"),
    ).toBeInTheDocument();

    // Filter outside range -> clean empty date-range state
    rerender(
      <QueryClientProvider client={client}>
        <AnalyticsSnapshotGrid
          cameraIdentifier="future_nvr_ch4"
          kind="people_counter"
          startDate={getDayjsFromDateString("2026-12-19")}
          endDate={getDayjsFromDateString("2026-12-19")}
        />
      </QueryClientProvider>,
    );
    expect(
      screen.getByTestId("analytics-snapshots-date-empty"),
    ).toBeInTheDocument();
  });

  it("filters trespassing snapshots and clips between All Detection Events and Trespassed Events Only", async () => {
    const onScopeChange = vi.fn();
    const { unmount: unmountToggle } = render(
      <ClipsSnapshotsToggle
        mode="clips"
        onChange={vi.fn()}
        showTrespassScopeToggle
        trespassFilterMode="all"
        onTrespassFilterModeChange={onScopeChange}
      />,
    );
    expect(screen.getByTestId("trespass-scope-toggle")).toBeInTheDocument();
    expect(screen.getByTestId("trespass-scope-all")).toHaveTextContent(
      "All Detection Events",
    );
    expect(screen.getByTestId("trespass-scope-only")).toHaveTextContent(
      "Trespassed Events Only",
    );
    fireEvent.click(screen.getByTestId("trespass-scope-only"));
    expect(onScopeChange).toHaveBeenCalledWith("trespass_only");

    // Store helper checks on trespass + object detections vs trespass-only
    const recordings = [
      { id: 1, trigger_type: "trespass", initial_trigger_type: "trespass" },
      { id: 2, trigger_type: "trespass", initial_trigger_type: "object" },
      { id: 3, trigger_type: "trespass", initial_trigger_type: "motion" },
      { id: 4, trigger_type: "object", initial_trigger_type: "object" },
      { id: 5, trigger_type: "motion", initial_trigger_type: "motion" },
    ];
    expect(
      recordings
        .filter((r) => matchesEventRecordingType(r, "trespass", "all"))
        .map((r) => r.id),
    ).toEqual([1, 2, 3, 4]);
    expect(
      recordings
        .filter((r) => matchesEventRecordingType(r, "trespass", "trespass_only"))
        .map((r) => r.id),
    ).toEqual([1, 2, 3]);
    expect(countRecordingsByType(recordings, [], "all").trespass).toBe(4);
    expect(
      countRecordingsByType(recordings, [], "trespass_only").trespass,
    ).toBe(3);

    // Snapshot filtering checks under trespass_only vs all
    const snapTs = Math.floor(
      new Date("2026-12-18T11:30:00").getTime() / 1000,
    );
    server.use(
      http.get(
        `${API_BASE_URL}/recordings/cam_trespass/analytics-snapshots`,
        ({ request }) => {
          const url = new URL(request.url);
          const includeAll =
            url.searchParams.get("include_all_detections") === "true";
          const trespassOnlyItems = [
            {
              path: "C:/snaps/trespass/10_11-30-00.jpg",
              url: "/files/snaps/trespass/10_11-30-00.jpg",
              mtime: snapTs,
              size: 10,
              recording_id: 10,
              filename: "10_11-30-00.jpg",
              kind: "trespass",
              trigger_type: "trespass",
              initial_trigger_type: "object",
            },
          ];
          const objectDetectorItems = [
            {
              path: "C:/snaps/object_detector/2026-12-18-11-29-00.jpg",
              url: "/files/snaps/object_detector/2026-12-18-11-29-00.jpg",
              mtime: snapTs - 60,
              size: 10,
              recording_id: null,
              filename: "2026-12-18-11-29-00.jpg",
              kind: "trespass",
              trigger_type: "object",
              initial_trigger_type: "object",
            },
          ];
          return HttpResponse.json(
            includeAll
              ? [...trespassOnlyItems, ...objectDetectorItems]
              : trespassOnlyItems,
          );
        },
      ),
    );

    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const { rerender } = render(
      <QueryClientProvider client={client}>
        <AnalyticsSnapshotGrid
          cameraIdentifier="cam_trespass"
          kind="trespass"
          trespassFilterMode="all"
        />
      </QueryClientProvider>,
    );
    expect(
      await screen.findByTestId("analytics-snapshot-10_11-30-00.jpg"),
    ).toBeInTheDocument();
    expect(
      screen.getByTestId("analytics-snapshot-2026-12-18-11-29-00.jpg"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("analytics-snapshots-count")).toHaveTextContent(
      "2 snapshots across 1 day",
    );

    rerender(
      <QueryClientProvider client={client}>
        <AnalyticsSnapshotGrid
          cameraIdentifier="cam_trespass"
          kind="trespass"
          trespassFilterMode="trespass_only"
        />
      </QueryClientProvider>,
    );
    expect(
      await screen.findByTestId("analytics-snapshot-10_11-30-00.jpg"),
    ).toBeInTheDocument();
    expect(
      screen.queryByTestId("analytics-snapshot-2026-12-18-11-29-00.jpg"),
    ).toBeNull();
    expect(screen.getByTestId("analytics-snapshots-count")).toHaveTextContent(
      "1 snapshot across 1 day",
    );

    // Direct TrespassScopeToggle switch interaction
    unmountToggle();
    const switchFn = vi.fn();
    render(<TrespassScopeToggle value="all" onChange={switchFn} />);
    const checkbox = screen
      .getByTestId("trespass-scope-switch")
      .querySelector("input[type='checkbox']");
    expect(checkbox).not.toBeNull();
    fireEvent.click(checkbox as HTMLElement);
    expect(switchFn).toHaveBeenCalledWith("trespass_only");
  });

  it("shows People counter and BOTH/IN/OUT dropdown only in trespass_only mode and filters clips & snapshots", () => {
    const onDirection = vi.fn();
    const { rerender } = render(
      <ClipsSnapshotsToggle
        mode="clips"
        onChange={vi.fn()}
        showTrespassScopeToggle
        trespassFilterMode="all"
        onTrespassFilterModeChange={vi.fn()}
        trespassDirectionFilter="both"
        onTrespassDirectionFilterChange={onDirection}
        peopleCounterCount={12}
      />,
    );

    expect(screen.queryByTestId("trespass-people-counter")).toBeNull();
    expect(
      screen.queryByTestId("trespass-direction-filter-select"),
    ).toBeNull();

    rerender(
      <ClipsSnapshotsToggle
        mode="clips"
        onChange={vi.fn()}
        showTrespassScopeToggle
        trespassFilterMode="trespass_only"
        onTrespassFilterModeChange={vi.fn()}
        trespassDirectionFilter="both"
        onTrespassDirectionFilterChange={onDirection}
        peopleCounterCount={12}
      />,
    );

    expect(screen.getByTestId("trespass-people-counter")).toHaveTextContent(
      "People counter: 12",
    );
    expect(
      screen.getByTestId("trespass-direction-filter-select"),
    ).toBeInTheDocument();

    fireEvent.mouseDown(screen.getByRole("combobox"));
    fireEvent.click(screen.getByRole("option", { name: "IN" }));
    expect(onDirection).toHaveBeenCalledWith("in");

    const recIn = {
      trigger_type: "trespass",
      initial_trigger_type: "trespass",
      trigger_direction: "in" as const,
    };
    const recOut = {
      trigger_type: "trespass",
      initial_trigger_type: "trespass",
      trigger_direction: "out" as const,
    };
    const recBoth = {
      trigger_type: "trespass",
      initial_trigger_type: "trespass",
      trigger_direction: "both" as const,
    };
    const recLegacy = {
      trigger_type: "trespass",
      initial_trigger_type: "trespass",
      trigger_direction: null,
    };

    expect(
      matchesEventRecordingType(recIn, "trespass", "trespass_only", "in"),
    ).toBe(true);
    expect(
      matchesEventRecordingType(recOut, "trespass", "trespass_only", "in"),
    ).toBe(false);
    // Strict direction filter: a legacy "both" crossing is not shown under IN.
    expect(
      matchesEventRecordingType(recBoth, "trespass", "trespass_only", "in"),
    ).toBe(false);
    expect(
      matchesEventRecordingType(recLegacy, "trespass", "trespass_only", "in"),
    ).toBe(false);
    expect(
      matchesEventRecordingType(recLegacy, "trespass", "trespass_only", "both"),
    ).toBe(true);

    expect(
      countRecordingsByType(
        [recIn, recOut, recBoth, recLegacy],
        [],
        "trespass_only",
        "in",
      ).trespass,
    ).toBe(1);
    expect(
      countRecordingsByType(
        [recIn, recOut, recBoth, recLegacy],
        [],
        "trespass_only",
        "out",
      ).trespass,
    ).toBe(1);
    expect(
      countRecordingsByType(
        [recIn, recOut, recBoth, recLegacy],
        [],
        "trespass_only",
        "both",
      ).trespass,
    ).toBe(4);

    expect(
      matchesAnalyticsSnapshotScope(
        { trigger_type: "trespass", direction: "in" },
        "trespass",
        "trespass_only",
        "out",
      ),
    ).toBe(false);
    expect(
      matchesAnalyticsSnapshotScope(
        { trigger_type: "trespass", direction: "both" },
        "trespass",
        "trespass_only",
        "out",
      ),
    ).toBe(false);
  });

  it("renders reset button beside people counter in trespass_only mode and calls handler", () => {
    const onReset = vi.fn();
    render(
      <ClipsSnapshotsToggle
        mode="clips"
        onChange={vi.fn()}
        showTrespassScopeToggle
        trespassFilterMode="trespass_only"
        onTrespassFilterModeChange={vi.fn()}
        trespassDirectionFilter="both"
        onTrespassDirectionFilterChange={vi.fn()}
        peopleCounterCount={6}
        onResetPeopleCounter={onReset}
      />,
    );

    expect(screen.getByTestId("trespass-people-counter")).toHaveTextContent(
      "People counter: 6",
    );
    fireEvent.click(screen.getByTestId("reset-people-counter-button"));
    expect(onReset).toHaveBeenCalledTimes(1);
  });

  it("hides reset button when onResetPeopleCounter is omitted or in all mode", () => {
    const { rerender } = render(
      <ClipsSnapshotsToggle
        mode="clips"
        onChange={vi.fn()}
        showTrespassScopeToggle
        trespassFilterMode="trespass_only"
        onTrespassFilterModeChange={vi.fn()}
        peopleCounterCount={4}
      />,
    );
    expect(
      screen.queryByTestId("reset-people-counter-button"),
    ).not.toBeInTheDocument();

    rerender(
      <ClipsSnapshotsToggle
        mode="clips"
        onChange={vi.fn()}
        showTrespassScopeToggle
        trespassFilterMode="all"
        onTrespassFilterModeChange={vi.fn()}
        peopleCounterCount={4}
        onResetPeopleCounter={vi.fn()}
      />,
    );
    expect(
      screen.queryByTestId("reset-people-counter-button"),
    ).not.toBeInTheDocument();
  });
});
