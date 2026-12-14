import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { describe, expect, it, vi } from "vitest";

import {
  OnvifEncoderDialog,
  OnvifEncoderPanel,
} from "components/camera/OnvifEncoderDialog";
import StreamEncoder from "pages/settings/StreamEncoder";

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
