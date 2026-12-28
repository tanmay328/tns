import { useMutation, useQuery } from "@tanstack/react-query";

import { useToast } from "hooks/UseToast";
import queryClient, { viseronAPI } from "lib/api/client";
import { MAX_CAMERAS_PER_REQUEST, describeError } from "lib/api/portions";
import * as types from "lib/types";

/** Not a limit of TNS: larger numbers are typing mistakes. */
export const MAX_CHANNEL_NUMBER = 4096;

export interface NvrBrandPreset {
  id: string;
  label: string;
  vendor_group: string;
  main_path_template: string;
  sub_path_template: string;
  default_port: number;
  default_stream_format: "rtsp" | "rtmp" | "mjpeg";
  notes: string;
}

export interface NvrPresetsResponse {
  presets: NvrBrandPreset[];
}

export interface ProbeNvrPayload {
  host: string;
  port: number;
  stream_format: "rtsp" | "rtmp" | "mjpeg";
  path_template?: string;
  channel_paths?: Record<string, string>;
  username: string;
  password: string;
  channels: number[];
  timeout_seconds?: number;
}

export interface ProbedChannelResult {
  channel: number;
  path: string;
  status: "online" | "auth_error" | "offline";
  codec: string | null;
  width: number | null;
  height: number | null;
  error: string | null;
}

export interface ProbeNvrResponse {
  channels: ProbedChannelResult[];
  online_count: number;
  total_probed: number;
  auth_failed: boolean;
}

export interface BulkNvrChannelSpec {
  channel: number;
  name?: string;
  identifier?: string;
  path?: string;
  substream_path?: string;
  port?: number;
}

export type BulkNvrChannelPayload = BulkNvrChannelSpec;

export interface BulkNvrPayload {
  nvr_name: string;
  identifier_prefix: string;
  brand: string;
  host: string;
  port: number;
  stream_format: "rtsp" | "rtmp" | "mjpeg";
  path_template?: string;
  substream_path_template?: string;
  use_substream: boolean;
  username: string;
  password: string;
  channels: BulkNvrChannelSpec[];
  enable_go2rtc: boolean;
  motion_detector: "onvif" | "mog2" | "background_subtractor" | "none";
  enable_yolo: boolean;
  trigger_motion_recording?: boolean;
  continuous_recording?: boolean;
  lookback?: number;
  idle_timeout?: number;
  create_event_clip?: boolean;
  enable_onvif?: boolean;
  onvif_port?: "auto" | number;
  onvif_username?: string;
  onvif_password?: string;
}

export interface BulkNvrResponse {
  nvr_name: string;
  added: Array<{
    channel: number;
    identifier: string;
    name: string;
    path: string;
  }>;
  skipped: Array<{
    channel: number;
    identifier: string;
    reason: string;
  }>;
  message: string;
  onvif_enabled?: boolean;
  onvif_port?: number | null;
}

export const FALLBACK_NVR_PRESETS: NvrBrandPreset[] = [
  {
    id: "cpplus_live",
    label: "CP Plus / Generic RTSP (Video Live)",
    vendor_group: "CP Plus / Generic",
    main_path_template: "/video/live?channel={ch}&subtype=0",
    sub_path_template: "/video/live?channel={ch}&subtype=1",
    default_port: 554,
    default_stream_format: "rtsp",
    notes: "Uses channel=1, 2, 3... with subtype=0 (main) / subtype=1 (sub).",
  },
  {
    id: "hikvision",
    label: "Hikvision / HiLook / Prama / Ezviz",
    vendor_group: "Hikvision OEM",
    main_path_template: "/Streaming/Channels/{ch}01",
    sub_path_template: "/Streaming/Channels/{ch}02",
    default_port: 554,
    default_stream_format: "rtsp",
    notes: "Channel 1 = 101/102, Channel 2 = 201/202, Channel 16 = 1601/1602.",
  },
  {
    id: "dahua",
    label: "Dahua / Lorex / Amcrest",
    vendor_group: "Dahua OEM",
    main_path_template: "/cam/realmonitor?channel={ch}&subtype=0",
    sub_path_template: "/cam/realmonitor?channel={ch}&subtype=1",
    default_port: 554,
    default_stream_format: "rtsp",
    notes: "Standard Dahua NVR/XVR/DVR RTSP URL.",
  },
  {
    id: "cpplus_dahua",
    label: "CP Plus / Godrej / Secureye / Trueview (Dahua OEM)",
    vendor_group: "Indian OEM (Dahua)",
    main_path_template: "/cam/realmonitor?channel={ch}&subtype=0",
    sub_path_template: "/cam/realmonitor?channel={ch}&subtype=1",
    default_port: 554,
    default_stream_format: "rtsp",
    notes: "Most CP Plus Orange/Indigo, Godrej, and Secureye DVRs/NVRs.",
  },
  {
    id: "uniview",
    label: "Uniview (UNV) / Honeywell (UNV OEM)",
    vendor_group: "Uniview / Honeywell",
    main_path_template: "/unicast/c{ch}/s0/live",
    sub_path_template: "/unicast/c{ch}/s1/live",
    default_port: 554,
    default_stream_format: "rtsp",
    notes: "UNV NVR301/NVR302/NVR304 and Honeywell 35-series NVRs.",
  },
  {
    id: "tvt",
    label: "TVT / Matrix / Provision-ISR",
    vendor_group: "TVT / Matrix",
    main_path_template: "/chID={ch}&streamType=main",
    sub_path_template: "/chID={ch}&streamType=sub",
    default_port: 554,
    default_stream_format: "rtsp",
    notes: "TVT, Matrix SATATYA, and Provision-ISR NVRs/DVRs.",
  },
  {
    id: "reolink",
    label: "Reolink NVR (RLN8 / RLN16 / RLN36)",
    vendor_group: "Reolink",
    main_path_template: "/h264Preview_{ch:02d}_main",
    sub_path_template: "/h264Preview_{ch:02d}_sub",
    default_port: 554,
    default_stream_format: "rtsp",
    notes: "Zero-padded channels (01, 02, ...).",
  },
  {
    id: "custom",
    label: "Custom NVR / DVR Template",
    vendor_group: "Custom",
    main_path_template: "/video/live?channel={ch}&subtype=0",
    sub_path_template: "/video/live?channel={ch}&subtype=1",
    default_port: 554,
    default_stream_format: "rtsp",
    notes: "Use {ch} for 1, 2, 3... or {ch:02d} for 01, 02, 03...",
  },
];

export const useNvrPresets = (enabled: boolean) =>
  useQuery<NvrPresetsResponse, types.APIErrorResponse>({
    queryKey: ["nvr", "presets"],
    queryFn: async () => {
      const response = await viseronAPI.get<NvrPresetsResponse>("/nvr/presets");
      return response.data;
    },
    enabled,
    staleTime: 5 * 60 * 1000,
  });

async function probeChannels(body: ProbeNvrPayload): Promise<ProbeNvrResponse> {
  let total: ProbeNvrResponse | undefined;
  for (let i = 0; i < body.channels.length; i += MAX_CAMERAS_PER_REQUEST) {
    // The recorder is asked for a few channels at a time, whatever we send.
    // eslint-disable-next-line no-await-in-loop
    const { data } = await viseronAPI.post<ProbeNvrResponse>("/nvr/probe", {
      ...body,
      channels: body.channels.slice(i, i + MAX_CAMERAS_PER_REQUEST),
    });
    total = {
      ...data,
      channels: [...(total?.channels ?? []), ...data.channels],
      online_count: (total?.online_count ?? 0) + data.online_count,
      total_probed: (total?.total_probed ?? 0) + data.total_probed,
    };
    if (data.auth_failed) {
      break;
    }
  }
  return total!;
}

async function addChannels(body: BulkNvrPayload): Promise<BulkNvrResponse> {
  let total: BulkNvrResponse | undefined;
  for (let i = 0; i < body.channels.length; i += MAX_CAMERAS_PER_REQUEST) {
    try {
      // One portion at a time: each one rewrites the same config file.
      // eslint-disable-next-line no-await-in-loop
      const { data } = await viseronAPI.post<BulkNvrResponse>("/nvr/bulk", {
        ...body,
        channels: body.channels.slice(i, i + MAX_CAMERAS_PER_REQUEST),
      });
      const added = [...(total?.added ?? []), ...data.added];
      total = {
        ...data,
        added,
        skipped: [...(total?.skipped ?? []), ...data.skipped],
        message: total
          ? `Added ${added.length} channels from '${data.nvr_name}'`
          : data.message,
      };
    } catch (error) {
      if (!total) {
        throw error;
      }
      // Earlier portions are saved already, so report the rest as skipped.
      const reason = describeError(error as types.APIErrorResponse);
      const missing = body.channels.slice(i);
      total.skipped.push(
        ...missing.map(({ channel, identifier }) => ({
          channel,
          identifier: identifier ?? "",
          reason,
        })),
      );
      total.message = `Added ${total.added.length} channels from '${total.nvr_name}'. ${missing.length} could not be added: ${reason}`;
      break;
    }
  }
  return total!;
}

export const useProbeNvrChannels = () => {
  const toast = useToast();
  return useMutation<ProbeNvrResponse, types.APIErrorResponse, ProbeNvrPayload>(
    {
      mutationFn: probeChannels,
      onError: (error) => {
        toast.error(
          error.response && error.response.data.error
            ? `Channel probe failed: ${error.response.data.error}`
            : `Channel probe failed: ${error.message}`,
        );
      },
    },
  );
};

export const useAddNvrBulk = () => {
  const toast = useToast();
  return useMutation<BulkNvrResponse, types.APIErrorResponse, BulkNvrPayload>({
    mutationFn: addChannels,
    onSuccess: async (data) => {
      toast.success(
        data.message ||
          `Added ${data.added.length} channels from '${data.nvr_name}'`,
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cameras"] }),
        queryClient.invalidateQueries({ queryKey: ["cameras", "failed"] }),
        queryClient.invalidateQueries({ queryKey: ["config"] }),
        queryClient.invalidateQueries({ queryKey: ["recording", "settings"] }),
        queryClient.invalidateQueries({ queryKey: ["recording", "playback"] }),
      ]);
    },
    onError: (error) => {
      toast.error(
        error.response && error.response.data.error
          ? `Failed to add NVR channels: ${error.response.data.error}`
          : `Failed to add NVR channels: ${error.message}`,
      );
    },
  });
};
