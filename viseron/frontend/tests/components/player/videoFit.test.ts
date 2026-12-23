import { describe, expect, it } from "vitest";

import {
  MAX_COVER_CROP,
  VideoRTC,
  chooseObjectFit,
} from "components/player/liveplayer/video-rtc.js";
import { NUMERIC_GRID_TIERS } from "types/GridLayoutTypes";

class FitTestVideoRTC extends VideoRTC {}
if (!customElements.get("fit-test-video-rtc")) {
  customElements.define("fit-test-video-rtc", FitTestVideoRTC);
}

const SCREEN = { width: 1920, height: 1080 };
const CAMERA = { width: 1920, height: 1080 };

describe("chooseObjectFit", () => {
  it("fills a tile whose shape matches the camera", () => {
    expect(chooseObjectFit(960, 540, 1920, 1080)).toBe("cover");
    expect(chooseObjectFit(940, 540, 1920, 1080)).toBe("cover");
  });

  it("never trims more than the allowed share", () => {
    expect(chooseObjectFit(480, 540, 1920, 1080)).toBe("contain");
    expect(chooseObjectFit(1920, 540, 1920, 1080)).toBe("contain");
    expect(MAX_COVER_CROP).toBeLessThanOrEqual(0.1);
  });

  it("shows the whole picture until sizes are known", () => {
    expect(chooseObjectFit(0, 0, 1920, 1080)).toBe("contain");
    expect(chooseObjectFit(960, 540, 0, 0)).toBe("contain");
  });

  it("crops no numeric grid preset beyond the limit", () => {
    for (const tier of NUMERIC_GRID_TIERS) {
      const fit = chooseObjectFit(
        SCREEN.width / tier.cols,
        SCREEN.height / tier.rows,
        CAMERA.width,
        CAMERA.height,
      );
      const boxRatio = SCREEN.width / tier.cols / (SCREEN.height / tier.rows);
      const ratio = CAMERA.width / CAMERA.height;
      const crop = 1 - Math.min(boxRatio / ratio, ratio / boxRatio);
      if (fit === "cover") expect(crop).toBeLessThanOrEqual(MAX_COVER_CROP);
    }
  });

  it("uses contain for the tall and wide custom layout slots", () => {
    // 3plus1 main slot: 2/3 of the width, all 3 rows.
    expect(chooseObjectFit(1280, 1080, 1920, 1080)).toBe("contain");
    // 2plus1 bottom slot: full width, half height.
    expect(chooseObjectFit(1920, 540, 1920, 1080)).toBe("contain");
  });
});

describe("<video-stream> fit attribute", () => {
  it("forces contain or cover on the inner video", () => {
    const node = document.createElement("fit-test-video-rtc") as HTMLElement & {
      video: HTMLVideoElement;
    };
    document.body.appendChild(node);
    expect(node.video.style.objectFit).toBe("contain");

    node.setAttribute("fit", "cover");
    expect(node.video.style.objectFit).toBe("cover");
    node.setAttribute("fit", "contain");
    expect(node.video.style.objectFit).toBe("contain");
    node.remove();
  });
});
