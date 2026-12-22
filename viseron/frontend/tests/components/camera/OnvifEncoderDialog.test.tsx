import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { describe, expect, it, vi } from "vitest";

import {
  OnvifEncoderDialog,
  OnvifEncoderPanel,
  describeNativeOptimizeResult,
  onvifOptimizeFullyFailed,
} from "components/camera/OnvifEncoderDialog";
import StreamEncoder from "pages/settings/StreamEncoder";

const NVR_DEVICE = {
  host: "10.1.2.3",
  port: 80,
  use_https: false,
  camera_count: 4,
  camera_ids: ["ch1", "ch2", "ch3", "ch4"],
  camera_names: ["A", "B", "C", "D"],
  has_credentials: true,
  has_onvif_config: true,
  role: "nvr",
};

const SUB_ENCODER = {
  profile_token: "p1_s1",
  profile_name: "Channel1_Sub",
  encoder_token: "00101",
  encoder_name: "vec_00101",
  channel_index: 1,
  stream_role: "sub",
  encoding: "H264",
  width: 704,
  height: 576,
  fps: 15,
  bitrate_kbps: 512,
  encoding_interval: 1,
  gov_length: 300,
  keyframe_interval_sec: 20,
  quality: 4,
  options: {},
  recommended: null,
  needs_optimization: true,
};

function nativeResult(overrides: Record<string, unknown> = {}) {
  return {
    host: "10.1.2.3",
    supported: true,
    adapter: "dahua",
    guidance: null,
    updated_count: 0,
    skipped_count: 0,
    failed_count: 0,
    results: [],
    ...overrides,
  } as Parameters<typeof describeNativeOptimizeResult>[0];
}

describe("native optimize result helpers", () => {
  it("treats only refused/errored ONVIF runs as needing the native fallback", () => {
    expect(onvifOptimizeFullyFailed(null)).toBe(true);
    const base = {
      host: "h",
      resolved_port: 80,
      skipped_count: 0,
      results: [],
    };
    expect(
      onvifOptimizeFullyFailed({
        ...base,
        optimized_count: 0,
        failed_count: 3,
      }),
    ).toBe(true);
    expect(
      onvifOptimizeFullyFailed({
        ...base,
        optimized_count: 2,
        failed_count: 1,
      }),
    ).toBe(false);
    expect(
      onvifOptimizeFullyFailed({
        ...base,
        optimized_count: 0,
        failed_count: 0,
        skipped_count: 4,
      }),
    ).toBe(false);
  });

  it("describes every native outcome in operator language", () => {
    expect(
      describeNativeOptimizeResult(
        nativeResult({ supported: false, adapter: null, guidance: "Set GOP" }),
      ),
    ).toEqual({ severity: "warning", text: "Set GOP" });
    expect(
      describeNativeOptimizeResult(
        nativeResult({ updated_count: 4, skipped_count: 1 }),
      ).severity,
    ).toBe("success");
    expect(
      describeNativeOptimizeResult(nativeResult({ skipped_count: 4 })),
    ).toEqual({
      severity: "info",
      text: "All 4 channel(s) already have a short keyframe interval.",
    });
    const failed = describeNativeOptimizeResult(
      nativeResult({
        failed_count: 1,
        results: [{ ok: false, error: "Refused by device" }],
      }),
    );
    expect(failed).toEqual({ severity: "error", text: "Refused by device" });
    const mixed = describeNativeOptimizeResult(
      nativeResult({
        updated_count: 3,
        failed_count: 1,
        results: [{ ok: false, error: "Refused by device" }],
      }),
    );
    expect(mixed.severity).toBe("warning");
    expect(mixed.text).toContain("Refused by device");
  });
});

describe("OnvifEncoderDialog layered optimize", () => {
  it("falls back to the device's own API when ONVIF refuses the write", async () => {
    let nativeBody: Record<string, unknown> | null = null;
    server.use(
      http.get(`${API_BASE_URL}/onvif/devices`, () =>
        HttpResponse.json({ count: 1, devices: [NVR_DEVICE] }),
      ),
      http.post(`${API_BASE_URL}/onvif/encoders`, () =>
        HttpResponse.json({
          host: "10.1.2.3",
          resolved_port: 80,
          use_https: false,
          device_info: { manufacturer: "CPPLUS", model: "VNR" },
          substream_count: 1,
          optimizable_count: 1,
          encoders: [SUB_ENCODER],
        }),
      ),
      http.post(`${API_BASE_URL}/onvif/encoders/optimize-substreams`, () =>
        HttpResponse.json({
          host: "10.1.2.3",
          resolved_port: 80,
          optimized_count: 0,
          skipped_count: 0,
          failed_count: 1,
          aborted: true,
          abort_reason: "ONVIF encoder settings are read-only",
          results: [{ encoder_token: "00101", ok: false }],
        }),
      ),
      http.post(
        `${API_BASE_URL}/onvif/encoders/optimize-substreams-native`,
        async ({ request }) => {
          nativeBody = (await request.json()) as Record<string, unknown>;
          return HttpResponse.json(
            nativeResult({ updated_count: 4, skipped_count: 0 }),
          );
        },
      ),
    );

    renderWithContext(<OnvifEncoderDialog open onClose={vi.fn()} />);
    await waitFor(() => {
      expect(screen.getByText("Channel1_Sub")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByTestId("optimize-substreams-button"));

    await waitFor(() => {
      expect(
        screen.getAllByText(/through the device's own API/i).length,
      ).toBeGreaterThan(0);
    });
    expect(nativeBody).toMatchObject({
      host: "10.1.2.3",
      brand: "CPPLUS",
      target_gop_seconds: 1,
    });
    expect(nativeBody).not.toHaveProperty("channels");
  });

  it("does not call the native API when ONVIF succeeds or nothing is needed", async () => {
    let nativeCalled = false;
    server.use(
      http.get(`${API_BASE_URL}/onvif/devices`, () =>
        HttpResponse.json({ count: 1, devices: [NVR_DEVICE] }),
      ),
      http.post(`${API_BASE_URL}/onvif/encoders`, () =>
        HttpResponse.json({
          host: "10.1.2.3",
          resolved_port: 80,
          use_https: false,
          device_info: {},
          substream_count: 1,
          optimizable_count: 0,
          encoders: [SUB_ENCODER],
        }),
      ),
      http.post(`${API_BASE_URL}/onvif/encoders/optimize-substreams`, () =>
        HttpResponse.json({
          host: "10.1.2.3",
          resolved_port: 80,
          optimized_count: 0,
          skipped_count: 4,
          failed_count: 0,
          results: [],
        }),
      ),
      http.post(
        `${API_BASE_URL}/onvif/encoders/optimize-substreams-native`,
        () => {
          nativeCalled = true;
          return HttpResponse.json(nativeResult());
        },
      ),
    );

    renderWithContext(<OnvifEncoderDialog open onClose={vi.fn()} />);
    await waitFor(() => {
      expect(screen.getByText("Channel1_Sub")).toBeInTheDocument();
    });
    fireEvent.click(screen.getByTestId("optimize-substreams-button"));
    await waitFor(() => {
      expect(
        screen.getAllByText(/already optimized/i).length,
      ).toBeGreaterThan(0);
    });
    expect(nativeCalled).toBe(false);
  });
});

describe("OnvifEncoderDialog", () => {
  it("loads configured ONVIF devices, lists substreams, and runs 1-click optimize", async () => {
    let optimizeBody: Record<string, unknown> | null = null;
    let optimized = false;
    let encoderFetchCount = 0;

    server.use(
      http.get(`${API_BASE_URL}/onvif/devices`, () =>
        HttpResponse.json({
          count: 1,
          devices: [
            {
              host: "192.168.11.75",
              port: 80,
              use_https: false,
              camera_count: 16,
              camera_ids: ["ch1", "ch2"],
              camera_names: ["Entry", "Hall"],
              has_credentials: true,
              has_onvif_config: true,
            },
          ],
        }),
      ),
      http.post(`${API_BASE_URL}/onvif/encoders`, () => {
        encoderFetchCount += 1;
        return HttpResponse.json({
          host: "192.168.11.75",
          resolved_port: 80,
          use_https: false,
          device_info: { manufacturer: "CPPLUS", model: "CP-VNR-3216" },
          substream_count: 1,
          optimizable_count: optimized ? 0 : 1,
          encoders: [
            {
              profile_token: "p1_s1",
              profile_name: "MediaProfile_Channel1_SubStream1",
              encoder_token: "00101",
              encoder_name: "vec_00101",
              channel_index: 1,
              stream_role: "sub",
              encoding: "H264",
              width: 704,
              height: 576,
              fps: 15,
              bitrate_kbps: optimized ? 384 : 1024,
              encoding_interval: 1,
              gov_length: optimized ? 25 : 50,
              keyframe_interval_sec: optimized ? 1.67 : 3.33,
              quality: 4,
              options: {
                gov_min: 25,
                gov_max: 150,
                fps_min: 1,
                fps_max: 30,
                bitrate_min: 64,
                bitrate_max: 4096,
                resolutions: [{ width: 704, height: 576 }],
              },
              recommended: null,
              needs_optimization: !optimized,
            },
          ],
        });
      }),
      http.post(
        `${API_BASE_URL}/onvif/encoders/optimize-substreams`,
        async ({ request }) => {
          optimizeBody = (await request.json()) as Record<string, unknown>;
          optimized = true;
          return HttpResponse.json({
            host: "192.168.11.75",
            resolved_port: 80,
            optimized_count: 1,
            skipped_count: 0,
            failed_count: 0,
            results: [{ encoder_token: "00101", ok: true }],
          });
        },
      ),
    );

    const onClose = vi.fn();
    renderWithContext(<OnvifEncoderDialog open onClose={onClose} />);

    await waitFor(() => {
      expect(
        screen.getByText("MediaProfile_Channel1_SubStream1"),
      ).toBeInTheDocument();
    });
    expect(screen.getByText("~3.3s")).toBeInTheDocument();
    expect(encoderFetchCount).toBe(1);

    fireEvent.click(screen.getByTestId("optimize-substreams-button"));

    await waitFor(() => {
      expect(
        screen.getAllByText(/Optimized 1 substream\(s\)/i).length,
      ).toBeGreaterThan(0);
    });
    expect(optimizeBody).toMatchObject({
      host: "192.168.11.75",
      target_gop_seconds: 1,
      max_bitrate_kbps: 384,
    });

    fireEvent.click(screen.getByTestId("onvif-encoder-close-button"));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("renders StreamEncoder settings tab directly with OnvifEncoderPanel", async () => {
    server.use(
      http.get(`${API_BASE_URL}/onvif/devices`, () =>
        HttpResponse.json({
          count: 1,
          devices: [
            {
              host: "192.168.11.75",
              port: 80,
              use_https: false,
              camera_count: 16,
              camera_ids: ["ch1"],
              camera_names: ["Entry"],
              has_credentials: true,
              has_onvif_config: true,
            },
          ],
        }),
      ),
      http.post(`${API_BASE_URL}/onvif/encoders`, () =>
        HttpResponse.json({
          host: "192.168.11.75",
          resolved_port: 80,
          use_https: false,
          device_info: { manufacturer: "CPPLUS", model: "CP-VNR-3216" },
          substream_count: 1,
          optimizable_count: 0,
          encoders: [
            {
              profile_token: "p1_s1",
              profile_name: "MediaProfile_Channel1_SubStream1",
              encoder_token: "00101",
              encoder_name: "vec_00101",
              channel_index: 1,
              stream_role: "sub",
              encoding: "H264",
              width: 704,
              height: 576,
              fps: 15,
              bitrate_kbps: 384,
              encoding_interval: 1,
              gov_length: 25,
              keyframe_interval_sec: 1.67,
              quality: 4,
              options: {},
              recommended: null,
              needs_optimization: false,
            },
          ],
        }),
      ),
    );

    expect(OnvifEncoderPanel).toBeDefined();
    renderWithContext(<StreamEncoder />);

    expect(
      screen.getByText(/ONVIF Stream Encoder & Substream Optimizer/i),
    ).toBeInTheDocument();
    await waitFor(() => {
      expect(
        screen.getByText("MediaProfile_Channel1_SubStream1"),
      ).toBeInTheDocument();
    });
  });
});
