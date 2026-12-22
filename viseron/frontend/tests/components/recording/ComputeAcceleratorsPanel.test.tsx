import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";

import ComputeAcceleratorsPanel from "components/recording/ComputeAcceleratorsPanel";
import type { ComputeInventory } from "lib/api/recording";

const inventory: ComputeInventory = {
  prefs: {
    global_ai_device: "auto",
    ffmpeg_hwaccel: "auto",
    components: {
      yolo: { device: "inherit" },
      ffmpeg: { hwaccel: "auto" },
    },
  },
  summary: {
    on: 1,
    starting: 0,
    failed: 0,
    missing_deps: 0,
    off_needs_config: 1,
    remote: 1,
    needs_attention: 0,
  },
  hardware: {
    cuda_available: false,
    openvino_available: false,
    hwaccel_backend: "d3d11va",
    ai_accelerator: "cpu",
  },
  recommended: {
    global_ai_device: "cpu",
    ffmpeg_hwaccel: "auto",
    components: {
      yolo: { device: "inherit" },
      ffmpeg: { hwaccel: "auto" },
    },
  },
  rows: [
    {
      name: "yolo",
      title: "YOLO",
      remote: false,
      badge: "on",
      features: ["Object detection", "Used by Recording"],
      domains: ["object_detector"],
      runtime: "Object detection · 1 camera loaded",
      warning: null,
      configured: true,
      state: "loaded",
      raw_state: "loaded",
      device_key: "device",
      extra_keys: [],
      current_device: "inherit",
      prefs: { device: "inherit" },
      options: [
        { value: "inherit", label: "Inherit global" },
        { value: "cpu", label: "CPU" },
      ],
      configure_path: "/components",
    },
    {
      name: "darknet",
      title: "Darknet",
      remote: false,
      badge: "off_needs_config",
      features: ["Object detection"],
      domains: ["object_detector"],
      runtime: null,
      warning: null,
      configured: false,
      state: "disabled",
      raw_state: null,
      device_key: null,
      extra_keys: ["dnn_backend", "dnn_target"],
      current_device: null,
      prefs: {},
      options: [],
      configure_path: "/components",
    },
    {
      name: "deepstack",
      title: "DeepStack",
      remote: true,
      badge: "remote",
      features: ["Object detection"],
      domains: ["object_detector"],
      runtime: null,
      warning: null,
      configured: false,
      state: "disabled",
      raw_state: null,
      device_key: null,
      extra_keys: [],
      current_device: null,
      prefs: {},
      options: [],
      configure_path: "/components",
    },
  ],
};

describe("ComputeAcceleratorsPanel", () => {
  it("shows hardware banner, status badges, and feature chips", () => {
    render(
      <MemoryRouter>
        <ComputeAcceleratorsPanel
          inventory={inventory}
          saving={false}
          onSave={vi.fn()}
        />
      </MemoryRouter>,
    );

    expect(screen.getByText(/Detected hardware/i)).toBeInTheDocument();
    expect(screen.getByText("YOLO")).toBeInTheDocument();
    expect(screen.getByText("On")).toBeInTheDocument();
    expect(screen.getByText("Used by Recording")).toBeInTheDocument();
    expect(screen.getByText("Off — needs config")).toBeInTheDocument();
    expect(screen.getByText("Remote")).toBeInTheDocument();
    expect(screen.getByText(/Global AI accelerator/i)).toBeInTheDocument();
  });
});
