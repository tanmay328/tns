import { describe, expect, it } from "vitest";

// The rule in CLAUDE.md: every kind of recording, also one added later, offers
// every way to download it, TNS Video included.
const sources = import.meta.glob<string>(
  ["/src/components/**/*.{ts,tsx}", "/src/pages/**/*.{ts,tsx}"],
  { query: "?raw", import: "default", eager: true },
);
const views = Object.entries(sources).filter(
  ([path]) => !/\.test\.tsx?$/.test(path),
);

const ONE_RECORDING = /\buseExportRecording\(/;
const A_PERIOD = /\b(useExportTimespan|downloadContinuousRecording)\(/;
const TNS_VIDEO = /\b(useExportTnsVideo|exportTnsVideo)\(/;

describe("downloads of recordings", () => {
  it("finds the views", () => {
    expect(views.length).toBeGreaterThan(50);
  });

  it("downloads one recording only through RecordingDownloadButton", () => {
    const others = views
      .filter(([, text]) => ONE_RECORDING.test(text))
      .map(([path]) => path)
      .filter((path) => !path.endsWith("/RecordingDownloadButton.tsx"));
    expect(others).toEqual([]);
  });

  it("offers TNS Video wherever a period can be downloaded", () => {
    const without = views
      .filter(([, text]) => A_PERIOD.test(text) && !TNS_VIDEO.test(text))
      .map(([path]) => path);
    expect(without).toEqual([]);
  });

  it("offers TNS Video in RecordingDownloadButton", () => {
    const [, button] = views.find(([path]) =>
      path.endsWith("/RecordingDownloadButton.tsx"),
    )!;
    expect(button).toMatch(TNS_VIDEO);
    expect(button).toContain("Download with proof");
  });
});
