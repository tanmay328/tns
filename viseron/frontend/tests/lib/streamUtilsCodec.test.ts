import { afterEach, describe, expect, it } from "vitest";

import { formatUnavailableStatusLabel } from "components/player/LiveUnavailableOverlay";
import {
  CODEC_MISMATCH_MESSAGE,
  isCodecMismatchError,
  isLiveSrcIncompatible,
  markLiveSrcIncompatible,
  resetIncompatibleLiveSrcs,
} from "lib/streamUtils";

describe("codec mismatch helpers", () => {
  afterEach(() => resetIncompatibleLiveSrcs());

  it("recognises go2rtc's codec mismatch answers only", () => {
    expect(
      isCodecMismatchError(
        "mse: streams: codecs not matched: video:H265 => video:H264",
      ),
    ).toBe(true);
    expect(isCodecMismatchError("webrtc/offer: Codecs Not Matched")).toBe(true);
    expect(isCodecMismatchError("streams: source unavailable")).toBe(false);
    expect(isCodecMismatchError("")).toBe(false);
    expect(isCodecMismatchError(null)).toBe(false);
  });

  it("remembers incompatible sources for the page session", () => {
    const src = "/live?src=any_camera";
    expect(isLiveSrcIncompatible(src)).toBe(false);
    markLiveSrcIncompatible(src);
    markLiveSrcIncompatible("");
    expect(isLiveSrcIncompatible(src)).toBe(true);
    expect(isLiveSrcIncompatible("")).toBe(false);
    resetIncompatibleLiveSrcs();
    expect(isLiveSrcIncompatible(src)).toBe(false);
  });

  it("shows an operator-readable reason instead of the raw error", () => {
    const base = {
      isCameraOff: false,
      isCameraFailed: false,
      isDisconnected: false,
    };
    expect(
      formatUnavailableStatusLabel({
        ...base,
        rawStatus: "mse: streams: codecs not matched: video:H265 => video:H264",
      }),
    ).toBe(CODEC_MISMATCH_MESSAGE);
    expect(
      formatUnavailableStatusLabel({ ...base, rawStatus: "401 Unauthorized" }),
    ).toBe("401 Unauthorized");
  });
});
