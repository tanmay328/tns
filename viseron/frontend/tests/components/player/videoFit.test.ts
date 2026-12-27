import {
  NUMERIC_GRID_TIERS,
  type NumericGridTier,
} from "types/GridLayoutTypes";
import { describe, expect, it, test } from "vitest";

import { CUSTOM_LAYOUT_SPECS } from "components/player/grid/CustomGridLayout";
import {
  MAX_AUTO_STRETCH,
  calculateAutoGrid,
  typicalAspectRatio,
} from "components/player/grid/utils";
import {
  LIVE_PICTURE_FIT,
  VideoRTC,
} from "components/player/liveplayer/video-rtc.js";

class FitTestVideoRTC extends VideoRTC {}
if (!customElements.get("fit-test-video-rtc")) {
  customElements.define("fit-test-video-rtc", FitTestVideoRTC);
}
type FitElement = HTMLElement & { video: HTMLVideoElement };

const PICTURE = 16 / 9;
const MAX_STRETCH = 1.6;
// The grid on a 16:9 screen: full screen, and beside the menu and the toolbar
const AREAS = [
  { width: 1920, height: 1080 },
  { width: 2480, height: 1290 },
  { width: 1366, height: 650 },
];

const stretch = (width: number, height: number) => {
  const ratio = width / height / PICTURE;
  return Math.max(ratio, 1 / ratio);
};

const share = (sizes: number[], [start, end]: [number, number]) =>
  sizes.slice(start - 1, end - 1).reduce((sum, size) => sum + size, 0) /
  sizes.reduce((sum, size) => sum + size, 0);

describe("live picture", () => {
  // 16:9, a squeezed sub stream (704x576), 4:3, and not known yet
  test.each([
    [1920, 1080],
    [704, 576],
    [640, 480],
    [0, 0],
  ])("fills its tile with a %ix%i stream", (width, height) => {
    const node = document.createElement("fit-test-video-rtc") as FitElement;
    document.body.appendChild(node);
    Object.defineProperty(node.video, "videoWidth", { value: width });
    Object.defineProperty(node.video, "videoHeight", { value: height });
    node.video.dispatchEvent(new Event("loadedmetadata"));
    node.video.dispatchEvent(new Event("resize"));

    expect(LIVE_PICTURE_FIT).toBe("fill");
    expect(node.video.style.objectFit).toBe("fill");
    expect(node.video.style.width).toBe("100%");
    expect(node.video.style.height).toBe("100%");
    node.remove();
  });

  it("can be overridden with the fit attribute", () => {
    const node = document.createElement("fit-test-video-rtc") as FitElement;
    document.body.appendChild(node);
    node.setAttribute("fit", "contain");
    expect(node.video.style.objectFit).toBe("contain");
    node.removeAttribute("fit");
    expect(node.video.style.objectFit).toBe("fill");
    node.remove();
  });
});

describe.each(AREAS)("tiles on $width x $height", ({ width, height }) => {
  test.each(NUMERIC_GRID_TIERS.map((tier) => [tier.count, tier] as const))(
    "grid %i has the shape of a camera picture",
    (_count, tier) => {
      expect(
        stretch(width / tier.cols, height / tier.rows),
      ).toBeLessThanOrEqual(MAX_STRETCH);
    },
  );

  test.each(Object.entries(CUSTOM_LAYOUT_SPECS))(
    "layout %s has the shape of a camera picture and covers everything",
    (_name, { columns, rows, main, sides }) => {
      let covered = 0;
      for (const area of [main, ...sides]) {
        const tileWidth = share(columns, area.column);
        const tileHeight = share(rows, area.row);
        covered += tileWidth * tileHeight;
        expect(
          stretch(tileWidth * width, tileHeight * height),
        ).toBeLessThanOrEqual(MAX_STRETCH);
      }
      expect(covered).toBeCloseTo(1);
    },
  );

  test("auto layout for 1 to 64 cameras", () => {
    for (let count = 1; count <= 64; count++) {
      const { columns, rows, box } = calculateAutoGrid(
        width,
        height,
        count,
        PICTURE,
      );
      expect(columns * rows).toBeGreaterThanOrEqual(count);
      expect(box!.width * columns).toBeLessThanOrEqual(width);
      expect(box!.height * rows).toBeLessThanOrEqual(height);
      expect(stretch(box!.width, box!.height)).toBeLessThanOrEqual(
        MAX_AUTO_STRETCH * 1.02,
      );
    }
  });
});

test("every numeric grid has a cell for each camera", () => {
  for (const tier of NUMERIC_GRID_TIERS as readonly NumericGridTier[]) {
    const span = tier.largeSpan ?? 1;
    const cells = tier.count - 1 + span * span;
    expect(cells).toBeLessThanOrEqual(tier.cols * tier.rows);
    expect(tier.cols * tier.rows - cells).toBeLessThanOrEqual(2);
  }
});

test("auto layout without cameras or before it is measured", () => {
  expect(calculateAutoGrid(1920, 1080, 0, PICTURE)).toMatchObject({
    columns: 1,
    rows: 1,
  });
  expect(calculateAutoGrid(0, 0, 13, PICTURE)).toEqual({
    columns: 4,
    rows: 4,
    box: null,
  });
});

test("one odd camera does not decide the shape of all boxes", () => {
  const shape = (width: number, height: number) => ({
    mainstream: { width, height },
  });
  expect(typicalAspectRatio([])).toBeCloseTo(PICTURE);
  expect(typicalAspectRatio([shape(0, 0)])).toBeCloseTo(PICTURE);
  expect(
    typicalAspectRatio([
      shape(1080, 1920),
      shape(1920, 1080),
      shape(1280, 720),
    ]),
  ).toBeCloseTo(PICTURE);
});
