import { AxiosError } from "axios";

import { DeviceIdentity, detectRtsp } from "lib/api/direct";
import {
  OnvifDiscoveredDevice,
  OnvifProfileInfo,
  OnvifProfilesResponse,
  extractOnvifErrorMessage,
  fetchOnvifProfiles,
} from "lib/api/onvif";

const DEFAULT_RTSP_PORT = 554;
const IP_TARGET_RE = /^[\d.]+(?:[-/][\d.]+)?$/;
const SINGLE_IP_RE = /^\d{1,3}(?:\.\d{1,3}){3}$/;
const RECORDER_NAME_RE = /\b(?:[a-z]{0,2}nvr|dvr|xvr|hvr)/i;

export type ConnectStatus =
  | "queued"
  | "connecting"
  | "ready"
  | "auth_failed"
  | "no_stream"
  | "unreachable"
  | "recorder"
  | "error";

export interface ConnectTarget {
  key: string;
  host: string;
  /** Known ONVIF port, or null to look for it. */
  onvifPort: number | null;
  brandHint: string;
  username: string;
  password: string;
}

/** A stream that played, with exactly the login that worked. */
export interface ConnectedStream {
  host: string;
  connection: "onvif" | "rtsp";
  rtspPort: number;
  onvifPort: number | null;
  mainPath: string;
  subPath: string;
  mainInfo: string;
  subInfo: string;
  /** Preset that matched when the stream was found without ONVIF. */
  presetLabel: string | null;
  ptz: boolean;
  profiles: OnvifProfileInfo[];
  username: string;
  password: string;
  device: DeviceIdentity;
}

export interface ConnectOutcome {
  status: ConnectStatus;
  message?: string;
  stream?: ConnectedStream;
  channelCount?: number;
}

export interface ConnectOptions {
  /** Go straight to RTSP, e.g. when ONVIF has a different login. */
  skipOnvif?: boolean;
  /** RTSP path typed by the operator. */
  path?: string;
}

export function describeStream(info?: {
  width?: number | null;
  height?: number | null;
  codec?: string | null;
  encoding?: string | null;
}): string {
  if (!info) {
    return "";
  }
  const size = info.width && info.height ? `${info.width}×${info.height}` : "";
  const codec = (info.codec ?? info.encoding ?? "").toUpperCase();
  return [size, codec].filter(Boolean).join(" ");
}

export function looksLikeRecorder(device: OnvifDiscoveredDevice): boolean {
  return [device.name, device.hardware].some(
    (text) => text && RECORDER_NAME_RE.test(text),
  );
}

/** Split typed targets into what the server scans and single hosts to keep. */
export function parseTypedTargets(text: string): {
  subnets: string[];
  hosts: string[];
} {
  const items = [
    ...new Set(
      text
        .split(/[\s,;]+/)
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  ];
  return {
    subnets: items.filter((item) => IP_TARGET_RE.test(item)),
    hosts: items.filter(
      (item) => SINGLE_IP_RE.test(item) || !IP_TARGET_RE.test(item),
    ),
  };
}

function streamFromOnvif(
  target: ConnectTarget,
  result: OnvifProfilesResponse,
): ConnectedStream | null {
  const firstChannel = result.channels[0];
  const mainPath = result.recommended_main_path || firstChannel?.main_path;
  if (!mainPath) {
    return null;
  }
  const subPath =
    result.recommended_substream_path || firstChannel?.substream_path || "";
  const byPath = (path: string) =>
    result.profiles.find((profile) => profile.rtsp_path === path);
  const info = result.device_info ?? {};
  return {
    host: target.host,
    connection: "onvif",
    rtspPort:
      byPath(mainPath)?.rtsp_port ||
      result.recommended_rtsp_port ||
      DEFAULT_RTSP_PORT,
    onvifPort: result.resolved_port,
    mainPath,
    subPath,
    mainInfo: describeStream(byPath(mainPath)),
    subInfo: describeStream(byPath(subPath)),
    presetLabel: null,
    ptz: result.ptz_supported,
    profiles: result.profiles.filter((profile) => profile.rtsp_path),
    username: target.username,
    password: target.password,
    device: {
      manufacturer: info.manufacturer,
      model: info.model,
      serial: info.serial_number,
      firmware: info.firmware_version,
      mac: result.mac,
    },
  };
}

async function connectRtsp(
  target: ConnectTarget,
  path?: string,
): Promise<ConnectOutcome> {
  const result = await detectRtsp({
    host: target.host,
    username: target.username,
    password: target.password,
    brand: target.brandHint,
    ...(path ? { path } : {}),
  });
  switch (result.status) {
    case "online":
      return {
        status: "ready",
        message:
          "Connected without ONVIF, so camera motion events and PTZ are not available",
        stream: {
          host: target.host,
          connection: "rtsp",
          rtspPort: DEFAULT_RTSP_PORT,
          onvifPort: null,
          mainPath: result.main_path ?? "",
          subPath: result.substream_path ?? "",
          mainInfo: describeStream(result.main),
          subInfo: describeStream(result.sub ?? undefined),
          presetLabel: result.label ?? null,
          ptz: false,
          profiles: [],
          username: target.username,
          password: target.password,
          device: {},
        },
      };
    case "auth_error":
      return {
        status: "auth_failed",
        message: "The camera rejected this username or password",
      };
    case "unreachable":
      return {
        status: "unreachable",
        message: "Nothing answered at this address",
      };
    default:
      return {
        status: "no_stream",
        message: path
          ? (result.error ?? "This path did not play")
          : "ONVIF is off and no known stream path worked. Enter the RTSP path from the camera's manual.",
      };
  }
}

/** Connect to one camera: ONVIF first, then known RTSP paths. Never throws. */
export async function connectCamera(
  target: ConnectTarget,
  { skipOnvif = false, path }: ConnectOptions = {},
): Promise<ConnectOutcome> {
  try {
    if (skipOnvif || path) {
      return await connectRtsp(target, path);
    }
    let result: OnvifProfilesResponse;
    try {
      result = await fetchOnvifProfiles({
        host: target.host,
        port: target.onvifPort ?? "auto",
        username: target.username,
        password: target.password,
      });
    } catch (error) {
      if ((error as AxiosError).response?.status === 401) {
        return {
          status: "auth_failed",
          message: "The camera rejected this username or password",
        };
      }
      return await connectRtsp(target);
    }
    const stream = streamFromOnvif(target, result);
    if (!stream) {
      return await connectRtsp(target);
    }
    if (result.is_recorder) {
      return {
        status: "recorder",
        channelCount: result.channel_count,
        message: `Reports ${result.channel_count} channels, so it is probably an NVR / DVR`,
        stream,
      };
    }
    return { status: "ready", stream };
  } catch (error) {
    return {
      status: "error",
      message: extractOnvifErrorMessage(error, "Connection failed"),
    };
  }
}
