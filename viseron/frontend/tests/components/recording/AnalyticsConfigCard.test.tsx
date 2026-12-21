import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import AnalyticsConfigCard from "components/recording/AnalyticsConfigCard";
import {
  DEFAULT_ANALYTICS_CONFIG,
  type AnalyticsConfig,
} from "lib/api/recording";

describe("AnalyticsConfigCard", () => {
  it("uses live HD camera snapshot URL, not analytics-snapshots API", () => {
    const onChange = vi.fn();
    render(
      <AnalyticsConfigCard
        analytics={{
          ...DEFAULT_ANALYTICS_CONFIG,
          trespass: {
            ...DEFAULT_ANALYTICS_CONFIG.trespass,
            enabled: true,
          },
        }}
        cameraIdentifier="main_entry"
        onChange={onChange}
      />,
    );

    const img = screen.getByAltText(
      "Latest HD camera snapshot for tripwire",
    ) as HTMLImageElement;
    expect(img.src).toContain(
      "/api/v1/camera/main_entry/snapshot?hd=1",
    );
    expect(img.src).not.toContain("analytics-snapshots");
  });

  it("hides tripwire direction select and reverses IN/OUT endpoints on click", () => {
    let analytics: AnalyticsConfig = {
      ...DEFAULT_ANALYTICS_CONFIG,
      trespass: {
        ...DEFAULT_ANALYTICS_CONFIG.trespass,
        enabled: true,
        direction: "both",
        line: [
          { x: 0.2, y: 0.5 },
          { x: 0.8, y: 0.5 },
        ],
      },
    };
    const onChange = vi.fn((next: AnalyticsConfig) => {
      analytics = next;
    });

    const { rerender } = render(
      <AnalyticsConfigCard
        analytics={analytics}
        cameraIdentifier="cam1"
        onChange={onChange}
      />,
    );

    expect(screen.queryByTestId("tripwire-direction-select")).toBeNull();

    const inBefore = parseFloat(
      screen.getByTestId("tripwire-direction-label-in").style.top,
    );
    const outBefore = parseFloat(
      screen.getByTestId("tripwire-direction-label-out").style.top,
    );
    expect(inBefore).toBeLessThan(outBefore);

    fireEvent.click(screen.getByTestId("tripwire-reverse-direction-button"));
    expect(onChange).toHaveBeenCalledTimes(1);
    expect(analytics.trespass.direction).toBe("both");
    expect(analytics.trespass.line).toEqual([
      { x: 0.8, y: 0.5 },
      { x: 0.2, y: 0.5 },
    ]);

    rerender(
      <AnalyticsConfigCard
        analytics={analytics}
        cameraIdentifier="cam1"
        onChange={onChange}
      />,
    );
    const inAfter = parseFloat(
      screen.getByTestId("tripwire-direction-label-in").style.top,
    );
    const outAfter = parseFloat(
      screen.getByTestId("tripwire-direction-label-out").style.top,
    );
    expect(inAfter).toBeGreaterThan(outAfter);
  });

  it("always shows both IN and OUT direction labels even when legacy config specifies in or out", () => {
    const analyticsBoth: AnalyticsConfig = {
      ...DEFAULT_ANALYTICS_CONFIG,
      trespass: {
        ...DEFAULT_ANALYTICS_CONFIG.trespass,
        enabled: true,
        direction: "both",
        line: [
          { x: 0.2, y: 0.5 },
          { x: 0.8, y: 0.5 },
        ],
      },
    };

    const { rerender } = render(
      <AnalyticsConfigCard
        analytics={analyticsBoth}
        cameraIdentifier="cam1"
        onChange={vi.fn()}
      />,
    );

    const inBadge = screen.getByTestId("tripwire-direction-label-in");
    const outBadge = screen.getByTestId("tripwire-direction-label-out");
    expect(inBadge).toHaveTextContent("IN");
    expect(outBadge).toHaveTextContent("OUT");
    // Horizontal line left->right puts IN above (smaller top%) and OUT below (larger top%)
    expect(parseFloat(inBadge.style.top)).toBeLessThan(
      parseFloat(outBadge.style.top),
    );

    // Drawing mode hides IN/OUT until Save line is clicked
    fireEvent.click(screen.getByRole("button", { name: "Draw trespass line" }));
    expect(screen.queryByTestId("tripwire-direction-label-in")).toBeNull();
    expect(screen.queryByTestId("tripwire-direction-label-out")).toBeNull();

    // Legacy "in" or "out" config still shows both IN and OUT labels
    rerender(
      <AnalyticsConfigCard
        analytics={{
          ...analyticsBoth,
          trespass: { ...analyticsBoth.trespass, direction: "in" },
        }}
        cameraIdentifier="cam2"
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByTestId("tripwire-direction-label-in")).toHaveTextContent(
      "IN",
    );
    expect(
      screen.getByTestId("tripwire-direction-label-out"),
    ).toHaveTextContent("OUT");
  });
});
