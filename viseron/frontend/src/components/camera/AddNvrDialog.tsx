import {
  ChevronDown,
  Close,
  Renew,
  Search,
  View,
  ViewOff,
} from "@carbon/icons-react";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Alert from "@mui/material/Alert";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Divider from "@mui/material/Divider";
import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { FormEvent, createElement, useMemo, useState } from "react";

import {
  BulkNvrPayload,
  FALLBACK_NVR_PRESETS,
  ProbedChannelResult,
  useAddNvrBulk,
  useNvrPresets,
  useProbeNvrChannels,
} from "lib/api/nvr";
import {
  OnvifChannelProfiles,
  OnvifDiscoveredDevice,
  OnvifProfilesResponse,
  buildOnvifDiscoverPayload,
  extractOnvifErrorMessage,
  useDiscoverOnvif,
  useFetchOnvifProfiles,
} from "lib/api/onvif";
import { useRecordingSettings } from "lib/api/recording";
import { inferSubstreamPath } from "lib/streamUtils";

interface AddNvrDialogProps {
  open: boolean;
  onClose: () => void;
  existingCameraIds?: string[];
}

type ConnectionMode = "onvif" | "manual";
type OnvifPortMode = "auto" | "manual";

interface ChannelOnvifPathInfo {
  path: string;
  substream_path: string;
  rtsp_port?: number | null;
}

const CHANNEL_COUNT_PRESETS = [4, 8, 16, 32];

function formatDiscoveredDeviceLabel(device: OnvifDiscoveredDevice): string {
  const primary = (device.name || device.hardware || device.host).trim();
  const portSuffix =
    device.port && device.port !== 80 ? ` (ONVIF :${device.port})` : "";
  if (primary !== device.host) {
    return `${primary} — ${device.host}${portSuffix}`;
  }
  return `${device.host}${portSuffix}`;
}

function slugifyPrefix(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
}

function renderTemplatePreview(template: string, channel: number): string {
  const trimmed = template.trim();
  if (!trimmed) return "";
  const rendered = trimmed.replace(/\{ch(?::0(\d+)d)?\}/g, (_match, width) =>
    width
      ? String(channel).padStart(Number.parseInt(width, 10), "0")
      : String(channel),
  );
  return rendered.startsWith("/") ? rendered : `/${rendered}`;
}

export function AddNvrDialog({
  open,
  onClose,
  existingCameraIds = [],
}: AddNvrDialogProps) {
  const presetsQuery = useNvrPresets(open);
  const presets = presetsQuery.data?.presets ?? FALLBACK_NVR_PRESETS;
  const settingsQuery = useRecordingSettings(open);
  const probeMutation = useProbeNvrChannels();
  const addNvrMutation = useAddNvrBulk();
  const discoverOnvif = useDiscoverOnvif();
  const fetchProfiles = useFetchOnvifProfiles();

  const [connectionMode, setConnectionMode] = useState<ConnectionMode>("onvif");
  const [nvrName, setNvrName] = useState("");
  const [nameAutoFilled, setNameAutoFilled] = useState(false);
  const [prefix, setPrefix] = useState("");
  const [prefixEdited, setPrefixEdited] = useState(false);
  const [brandId, setBrandId] = useState("hikvision");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("554");
  const [streamFormat, setStreamFormat] =
    useState<BulkNvrPayload["stream_format"]>("rtsp");
  const [pathTemplate, setPathTemplate] = useState(
    "/Streaming/Channels/{ch}01",
  );
  const [subPathTemplate, setSubPathTemplate] = useState(
    "/Streaming/Channels/{ch}02",
  );
  const [subTemplateEditedManually, setSubTemplateEditedManually] =
    useState(false);
  const [useSubstream, setUseSubstream] = useState(true);
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  const [startChannel, setStartChannel] = useState("1");
  const [endChannel, setEndChannel] = useState("4");
  const [selectedChannels, setSelectedChannels] = useState<number[]>([
    1, 2, 3, 4,
  ]);
  const [channelNames, setChannelNames] = useState<Record<number, string>>({});
  const [channelSearch, setChannelSearch] = useState("");
  const [probeMap, setProbeMap] = useState<Record<number, ProbedChannelResult>>(
    {},
  );
  const [authFailed, setAuthFailed] = useState(false);

  const [motionDetectorOverride, setMotionDetectorOverride] = useState<
    BulkNvrPayload["motion_detector"] | null
  >(null);
  const [enableOnvif, setEnableOnvif] = useState(true);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [onvifPortMode, setOnvifPortMode] = useState<OnvifPortMode>("auto");
  const [onvifManualPort, setOnvifManualPort] = useState("80");
  const [discoveredDevices, setDiscoveredDevices] = useState<
    OnvifDiscoveredDevice[]
  >([]);
  const [scanSubnets, setScanSubnets] = useState("");
  const [selectedDiscoveredDevice, setSelectedDiscoveredDevice] =
    useState<OnvifDiscoveredDevice | null>(null);
  const [hasScannedOnvif, setHasScannedOnvif] = useState(false);
  const [discoverError, setDiscoverError] = useState<string | null>(null);
  const [onvifProfilesResult, setOnvifProfilesResult] =
    useState<OnvifProfilesResponse | null>(null);
  const [profilesError, setProfilesError] = useState<string | null>(null);
  const [channelOnvifPaths, setChannelOnvifPaths] = useState<
    Record<number, ChannelOnvifPathInfo>
  >({});
  const [enableYoloOverride, setEnableYoloOverride] = useState<boolean | null>(
    null,
  );
  const [triggerMotionRecordingOverride, setTriggerMotionRecordingOverride] =
    useState<boolean | null>(null);
  const [continuousRecordingOverride, setContinuousRecordingOverride] =
    useState<boolean | null>(null);

  const recordingDefaults = settingsQuery.data;
  const motionDetector = motionDetectorOverride ?? "none";
  const enableYolo = enableYoloOverride ?? false;
  const triggerMotionRecording =
    motionDetector !== "none" && (triggerMotionRecordingOverride ?? false);
  const continuousRecording = continuousRecordingOverride ?? false;
  const globalContinuousStorageEnabled =
    recordingDefaults?.storage.continuous.enabled ?? false;

  const activePreset = useMemo(
    () => presets.find((p) => p.id === brandId) ?? presets[0],
    [brandId, presets],
  );

  const effectivePrefix = prefixEdited
    ? prefix
    : slugifyPrefix(nvrName) || "nvr";
  const isPrefixValid = /^[a-z0-9_]+$/.test(effectivePrefix);

  const parsedPort = Number.parseInt(port, 10);
  const isPortValid =
    Number.isInteger(parsedPort) && parsedPort >= 1 && parsedPort <= 65535;
  const trimmedManualOnvifPort = onvifManualPort.trim();
  const parsedOnvifPort = Number.parseInt(trimmedManualOnvifPort, 10);
  const isOnvifPortValid =
    /^\d+$/.test(trimmedManualOnvifPort) &&
    Number.isInteger(parsedOnvifPort) &&
    parsedOnvifPort >= 1 &&
    parsedOnvifPort <= 65535;

  const hasOnvifSubstream = useMemo(
    () =>
      Object.values(channelOnvifPaths).some((entry) =>
        Boolean(entry.substream_path),
      ),
    [channelOnvifPaths],
  );
  const hasAnySubstreamSource =
    connectionMode === "onvif"
      ? hasOnvifSubstream
      : subPathTemplate.trim().length > 0;

  const parsedStart = Math.max(
    1,
    Math.min(64, Number.parseInt(startChannel, 10) || 1),
  );
  const parsedEnd = Math.max(
    parsedStart,
    Math.min(64, Number.parseInt(endChannel, 10) || parsedStart),
  );

  const rangeChannels = useMemo(() => {
    const list: number[] = [];
    for (let ch = parsedStart; ch <= parsedEnd; ch += 1) {
      list.push(ch);
    }
    return list;
  }, [parsedStart, parsedEnd]);

  const onvifChannels = useMemo(
    () =>
      Object.keys(channelOnvifPaths)
        .map(Number)
        .filter((n) => Number.isInteger(n) && n >= 1 && n <= 64)
        .sort((a, b) => a - b),
    [channelOnvifPaths],
  );

  const channelList =
    connectionMode === "onvif" ? onvifChannels : rangeChannels;

  const filteredChannels = useMemo(() => {
    const q = channelSearch.trim().toLowerCase();
    if (!q) {
      return channelList;
    }
    return channelList.filter((ch) => {
      const defaultLabel = nvrName.trim()
        ? `${nvrName.trim()} Ch ${ch}`
        : `Channel ${ch}`;
      const chName = (channelNames[ch] || defaultLabel).toLowerCase();
      const mainPath = (channelOnvifPaths[ch]?.path || "").toLowerCase();
      const subPath = (
        channelOnvifPaths[ch]?.substream_path || ""
      ).toLowerCase();
      const probeStatus = (probeMap[ch]?.status || "").toLowerCase();
      return (
        String(ch).includes(q) ||
        `ch ${ch}`.includes(q) ||
        `ch${ch}`.includes(q) ||
        chName.includes(q) ||
        mainPath.includes(q) ||
        subPath.includes(q) ||
        probeStatus.includes(q)
      );
    });
  }, [
    channelList,
    channelNames,
    channelOnvifPaths,
    channelSearch,
    nvrName,
    probeMap,
  ]);

  const existingSet = useMemo(
    () => new Set(existingCameraIds.map((id) => id.toLowerCase())),
    [existingCameraIds],
  );

  const channelListSet = useMemo(() => new Set(channelList), [channelList]);

  const activeSelectedChannels = useMemo(
    () =>
      selectedChannels.filter(
        (ch) =>
          channelListSet.has(ch) &&
          !existingSet.has(`${effectivePrefix}_ch${ch}`),
      ),
    [channelListSet, effectivePrefix, existingSet, selectedChannels],
  );

  const previewSampleChannel =
    connectionMode === "onvif" ? channelList[0] : parsedStart;

  const previewUrl = useMemo(() => {
    const trimmedHost = host.trim();
    if (!trimmedHost) return "";
    const authPart = username.trim()
      ? `${encodeURIComponent(username.trim())}${password ? ":••••••" : ""}@`
      : "";

    if (connectionMode === "onvif") {
      if (!previewSampleChannel) return "";
      const onvifInfo = channelOnvifPaths[previewSampleChannel];
      if (!onvifInfo?.path) return "";
      const rtspPort =
        onvifInfo.rtsp_port && onvifInfo.rtsp_port > 0
          ? onvifInfo.rtsp_port
          : isPortValid
            ? parsedPort
            : 554;
      const samplePath = onvifInfo.path.startsWith("/")
        ? onvifInfo.path
        : `/${onvifInfo.path}`;
      return `rtsp://${authPart}${trimmedHost}:${rtspPort}${samplePath}`;
    }

    if (!pathTemplate.trim()) return "";
    const scheme = streamFormat === "mjpeg" ? "http" : streamFormat;
    const samplePath = renderTemplatePreview(pathTemplate, parsedStart);
    return `${scheme}://${authPart}${trimmedHost}:${isPortValid ? parsedPort : 554}${samplePath}`;
  }, [
    channelOnvifPaths,
    connectionMode,
    host,
    isPortValid,
    parsedPort,
    parsedStart,
    password,
    pathTemplate,
    previewSampleChannel,
    streamFormat,
    username,
  ]);

  const applyChannelRange = (start: number, end: number) => {
    setStartChannel(String(start));
    setEndChannel(String(end));
    const list: number[] = [];
    for (let ch = start; ch <= end; ch += 1) {
      list.push(ch);
    }
    setSelectedChannels(list);
    setProbeMap({});
    setAuthFailed(false);
  };

  const handleBrandChange = (newBrandId: string) => {
    setBrandId(newBrandId);
    const found = presets.find((p) => p.id === newBrandId);
    if (found) {
      const nextSub =
        found.sub_path_template || inferSubstreamPath(found.main_path_template);
      setPathTemplate(found.main_path_template);
      setSubPathTemplate(nextSub);
      setSubTemplateEditedManually(false);
      setUseSubstream(Boolean(nextSub));
      setPort(String(found.default_port));
      setStreamFormat(found.default_stream_format);
      setProbeMap({});
      setAuthFailed(false);
      setChannelOnvifPaths({});
      setOnvifProfilesResult(null);
      setProfilesError(null);
    }
  };

  const handleConnectionModeChange = (
    _event: unknown,
    nextMode: ConnectionMode | null,
  ) => {
    if (!nextMode || nextMode === connectionMode) {
      return;
    }
    setConnectionMode(nextMode);
    setProfilesError(null);
    setProbeMap({});
    setAuthFailed(false);
    setDiscoverError(null);
    probeMutation.reset();
    if (nextMode === "manual") {
      setSelectedChannels(rangeChannels);
    } else if (onvifChannels.length > 0) {
      setSelectedChannels(onvifChannels);
    }
  };

  const toggleChannel = (ch: number) => {
    setSelectedChannels((prev) =>
      prev.includes(ch) ? prev.filter((item) => item !== ch) : [...prev, ch],
    );
  };

  const canProbe =
    connectionMode === "onvif"
      ? host.trim().length > 0 &&
        channelList.length > 0 &&
        channelList.length <= 64 &&
        !probeMutation.isPending &&
        !addNvrMutation.isPending
      : host.trim().length > 0 &&
        pathTemplate.trim().length > 0 &&
        isPortValid &&
        rangeChannels.length > 0 &&
        rangeChannels.length <= 32 &&
        !probeMutation.isPending &&
        !addNvrMutation.isPending;

  const handleProbe = () => {
    if (!canProbe) return;
    setAuthFailed(false);

    if (connectionMode === "onvif") {
      const channelPaths: Record<string, string> = {};
      channelList.forEach((ch) => {
        const chPath = channelOnvifPaths[ch]?.path?.trim();
        if (chPath) {
          channelPaths[String(ch)] = chPath;
        }
      });
      probeMutation.mutate(
        {
          host: host.trim(),
          port: isPortValid ? parsedPort : 554,
          stream_format: "rtsp",
          channel_paths: channelPaths,
          username: username.trim(),
          password,
          channels: channelList,
          timeout_seconds: 5,
        },
        {
          onSuccess: (res) => {
            const nextMap: Record<number, ProbedChannelResult> = {};
            const onlineChs: number[] = [];
            res.channels.forEach((item) => {
              nextMap[item.channel] = item;
              if (item.status === "online") {
                onlineChs.push(item.channel);
              }
            });
            setProbeMap(nextMap);
            setAuthFailed(res.auth_failed);
            if (onlineChs.length > 0) {
              setSelectedChannels(onlineChs);
            }
          },
        },
      );
      return;
    }

    probeMutation.mutate(
      {
        host: host.trim(),
        port: parsedPort,
        stream_format: streamFormat,
        path_template: pathTemplate.trim(),
        username: username.trim(),
        password,
        channels: rangeChannels,
        timeout_seconds: 5,
      },
      {
        onSuccess: (res) => {
          const nextMap: Record<number, ProbedChannelResult> = {};
          const onlineChs: number[] = [];
          res.channels.forEach((item) => {
            nextMap[item.channel] = item;
            if (item.status === "online") {
              onlineChs.push(item.channel);
            }
          });
          setProbeMap(nextMap);
          setAuthFailed(res.auth_failed);
          if (onlineChs.length > 0) {
            setSelectedChannels(onlineChs);
          }
        },
      },
    );
  };

  const handleScanLan = () => {
    setDiscoverError(null);
    setSelectedDiscoveredDevice(null);
    discoverOnvif.mutate(buildOnvifDiscoverPayload(scanSubnets, host), {
      onSuccess: (data) => {
        setDiscoveredDevices(data.devices || []);
        setHasScannedOnvif(true);
      },
      onError: (error) => {
        setHasScannedOnvif(false);
        setDiscoverError(
          extractOnvifErrorMessage(
            error,
            "Unable to scan the LAN for ONVIF devices.",
          ),
        );
      },
    });
  };

  const handleSelectDiscoveredDevice = (device: OnvifDiscoveredDevice) => {
    setSelectedDiscoveredDevice(device);
    setHost(device.host);
    setOnvifPortMode("manual");
    setOnvifManualPort(String(device.port || 80));

    const candidateName = (
      device.name ||
      device.hardware ||
      device.hostname ||
      device.host
    ).trim();
    if ((!nvrName.trim() || nameAutoFilled) && candidateName) {
      setNvrName(candidateName);
      setNameAutoFilled(true);
    }
    if (prefixEdited && !prefix.trim() && candidateName) {
      setPrefix(slugifyPrefix(candidateName) || "nvr");
    }

    setOnvifProfilesResult(null);
    setChannelOnvifPaths({});
    setChannelNames({});
    setProbeMap({});
    setAuthFailed(false);
    setProfilesError(null);
    setChannelSearch("");
    setPort("554");
    fetchProfiles.reset();
    probeMutation.reset();
  };

  const handleHostChange = (nextHost: string) => {
    setHost(nextHost);
    const trimmed = nextHost.trim();
    if (selectedDiscoveredDevice && trimmed !== selectedDiscoveredDevice.host) {
      setSelectedDiscoveredDevice(null);
    }
    if (onvifProfilesResult && trimmed !== onvifProfilesResult.host) {
      setOnvifProfilesResult(null);
      setChannelOnvifPaths({});
      setChannelNames({});
      setProbeMap({});
      setAuthFailed(false);
      setProfilesError(null);
      setChannelSearch("");
      fetchProfiles.reset();
      probeMutation.reset();
    }
  };

  const handleFetchOnvifProfiles = () => {
    if (!host.trim() || fetchProfiles.isPending) {
      return;
    }
    if (onvifPortMode === "manual" && !isOnvifPortValid) {
      setProfilesError("Enter a valid ONVIF port between 1 and 65535.");
      return;
    }
    setProfilesError(null);
    fetchProfiles.mutate(
      {
        host: host.trim(),
        port: onvifPortMode === "auto" ? "auto" : parsedOnvifPort,
        username: username.trim(),
        password,
      },
      {
        onSuccess: (data) => {
          setOnvifProfilesResult(data);
          setProfilesError(null);
          setChannelSearch("");
          if (data.resolved_port > 0) {
            setOnvifPortMode("manual");
            setOnvifManualPort(String(data.resolved_port));
          }
          setEnableOnvif(true);

          const nextPaths: Record<number, ChannelOnvifPathInfo> = {};
          const nextNames: Record<number, string> = {};
          const detectedIndices: number[] = [];
          let detectedSubstream = false;
          let resolvedRtspPort =
            data.recommended_rtsp_port && data.recommended_rtsp_port > 0
              ? data.recommended_rtsp_port
              : null;

          if (data.channels.length > 0) {
            data.channels.forEach((ch: OnvifChannelProfiles, idx: number) => {
              const chNum = ch.channel_index > 0 ? ch.channel_index : idx + 1;
              const rawMain = (ch.main_path || "").trim();
              const rawSub = (ch.substream_path || "").trim();
              const effectiveMain = rawMain || rawSub;
              const effectiveSub = rawMain ? rawSub : "";
              const chRtspPort =
                ch.rtsp_port && ch.rtsp_port > 0
                  ? ch.rtsp_port
                  : resolvedRtspPort;
              if (!resolvedRtspPort && chRtspPort) {
                resolvedRtspPort = chRtspPort;
              }
              if (effectiveMain) {
                nextPaths[chNum] = {
                  path: effectiveMain,
                  substream_path: effectiveSub,
                  rtsp_port: chRtspPort,
                };
                if (chNum >= 1 && chNum <= 64) {
                  detectedIndices.push(chNum);
                }
              }
              if (ch.channel_name?.trim()) {
                nextNames[chNum] = ch.channel_name.trim();
              }
              if (effectiveSub) {
                detectedSubstream = true;
              }
            });
          } else if (data.recommended_main_path) {
            const mainPath = data.recommended_main_path.trim();
            const subPath = (data.recommended_substream_path || "").trim();
            if (mainPath) {
              nextPaths[1] = {
                path: mainPath,
                substream_path: subPath,
                rtsp_port: resolvedRtspPort,
              };
              detectedIndices.push(1);
              if (subPath) {
                detectedSubstream = true;
              }
            }
          }

          setChannelOnvifPaths(nextPaths);
          setChannelNames(nextNames);
          if (resolvedRtspPort && resolvedRtspPort > 0) {
            setPort(String(resolvedRtspPort));
          }
          if (detectedIndices.length > 0) {
            setSelectedChannels(detectedIndices);
            setProbeMap({});
            setAuthFailed(false);
          } else {
            setSelectedChannels([]);
          }
          setUseSubstream(detectedSubstream);
        },
        onError: (error) => {
          const status = error.response?.status;
          const errCode = error.response?.data?.error;
          const message = extractOnvifErrorMessage(
            error,
            "Failed to probe ONVIF profiles.",
          );
          if (status === 401 || errCode === "onvif_auth_failed") {
            setProfilesError(
              `Authentication failed: ${message} Check the Username and Password fields above.`,
            );
          } else {
            setProfilesError(
              `ONVIF connection failed: ${message} Verify the Host/IP or try switching ONVIF Port between Auto and Manual.`,
            );
          }
        },
      },
    );
  };

  const resetRecordingOverrides = () => {
    setMotionDetectorOverride(null);
    setEnableYoloOverride(null);
    setTriggerMotionRecordingOverride(null);
    setContinuousRecordingOverride(null);
    setAdvancedOpen(false);
  };

  const resetForm = () => {
    setConnectionMode("onvif");
    setNvrName("");
    setNameAutoFilled(false);
    setPrefix("");
    setPrefixEdited(false);
    setBrandId("hikvision");
    setHost("");
    setPort("554");
    setStreamFormat("rtsp");
    setPathTemplate("/Streaming/Channels/{ch}01");
    setSubPathTemplate("/Streaming/Channels/{ch}02");
    setSubTemplateEditedManually(false);
    setUseSubstream(true);
    setUsername("admin");
    setPassword("");
    setShowPassword(false);
    setChannelNames({});
    setChannelSearch("");
    setProbeMap({});
    setAuthFailed(false);
    setEnableOnvif(true);
    setOnvifPortMode("auto");
    setOnvifManualPort("80");
    setDiscoveredDevices([]);
    setScanSubnets("");
    setSelectedDiscoveredDevice(null);
    setHasScannedOnvif(false);
    setDiscoverError(null);
    setOnvifProfilesResult(null);
    setProfilesError(null);
    setChannelOnvifPaths({});
    discoverOnvif.reset();
    fetchProfiles.reset();
    probeMutation.reset();
    resetRecordingOverrides();
    applyChannelRange(1, 4);
  };

  const canSubmit =
    connectionMode === "onvif"
      ? nvrName.trim().length > 0 &&
        host.trim().length > 0 &&
        isPrefixValid &&
        (!enableOnvif || onvifPortMode === "auto" || isOnvifPortValid) &&
        activeSelectedChannels.length > 0 &&
        activeSelectedChannels.every((ch) =>
          Boolean(channelOnvifPaths[ch]?.path?.trim()),
        ) &&
        !addNvrMutation.isPending
      : nvrName.trim().length > 0 &&
        host.trim().length > 0 &&
        pathTemplate.trim().length > 0 &&
        isPrefixValid &&
        isPortValid &&
        (!enableOnvif || onvifPortMode === "auto" || isOnvifPortValid) &&
        activeSelectedChannels.length > 0 &&
        !addNvrMutation.isPending;

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!canSubmit) return;
    if (enableOnvif && onvifPortMode === "manual" && !isOnvifPortValid) {
      return;
    }
    const sorted = [...activeSelectedChannels].sort((a, b) => a - b);
    const sharedFields = {
      nvr_name: nvrName.trim(),
      identifier_prefix: effectivePrefix,
      host: host.trim(),
      username: username.trim(),
      password,
      enable_go2rtc: true,
      enable_onvif: enableOnvif,
      onvif_port:
        onvifPortMode === "auto" || !isOnvifPortValid
          ? ("auto" as const)
          : parsedOnvifPort,
      motion_detector: motionDetector,
      enable_yolo: enableYolo,
      trigger_motion_recording:
        motionDetector !== "none" && triggerMotionRecording,
      continuous_recording: continuousRecording,
    };

    const payload: BulkNvrPayload =
      connectionMode === "onvif"
        ? {
            ...sharedFields,
            brand: "onvif",
            port: isPortValid ? parsedPort : 554,
            stream_format: "rtsp",
            path_template: "",
            substream_path_template: "",
            use_substream: useSubstream && hasOnvifSubstream,
            channels: sorted.map((ch) => {
              const onvifPaths = channelOnvifPaths[ch];
              return {
                channel: ch,
                name:
                  (channelNames[ch] || "").trim() ||
                  `${nvrName.trim()} Ch ${ch}`,
                identifier: `${effectivePrefix}_ch${ch}`,
                path: onvifPaths.path,
                ...(onvifPaths.substream_path
                  ? { substream_path: onvifPaths.substream_path }
                  : {}),
                ...(onvifPaths.rtsp_port && onvifPaths.rtsp_port > 0
                  ? { port: onvifPaths.rtsp_port }
                  : {}),
              };
            }),
          }
        : {
            ...sharedFields,
            brand: brandId,
            port: parsedPort,
            stream_format: streamFormat,
            path_template: pathTemplate.trim(),
            substream_path_template: subPathTemplate.trim(),
            use_substream: useSubstream && subPathTemplate.trim().length > 0,
            channels: sorted.map((ch) => ({
              channel: ch,
              name:
                (channelNames[ch] || "").trim() || `${nvrName.trim()} Ch ${ch}`,
              identifier: `${effectivePrefix}_ch${ch}`,
            })),
          };

    try {
      await addNvrMutation.mutateAsync(payload);
      resetForm();
      onClose();
    } catch {
      // Failure toast is handled by useAddNvrBulk onError.
    }
  };

  const handleClose = () => {
    if (!addNvrMutation.isPending && !probeMutation.isPending) {
      resetRecordingOverrides();
      onClose();
    }
  };

  const probedCount = Object.keys(probeMap).length;
  const onlineCount = Object.values(probeMap).filter(
    (item) => item.status === "online",
  ).length;
  const onvifDeviceSummary = useMemo(() => {
    if (!onvifProfilesResult?.device_info) {
      return "";
    }
    const { manufacturer, model } = onvifProfilesResult.device_info;
    return [manufacturer, model].filter(Boolean).join(" ");
  }, [onvifProfilesResult]);

  return (
    <Dialog open={open} onClose={handleClose} maxWidth="md" fullWidth>
      <form onSubmit={handleSubmit}>
        <DialogTitle>Add NVR / DVR (Multi-Channel)</DialogTitle>
        <DialogContent dividers>
          <Stack spacing={2}>
            <ToggleButtonGroup
              value={connectionMode}
              exclusive
              size="small"
              fullWidth
              color="primary"
              aria-label="NVR connection mode"
              onChange={handleConnectionModeChange}
              sx={{
                "& .MuiToggleButton-root": {
                  textTransform: "none",
                  fontWeight: 600,
                },
              }}
            >
              <ToggleButton value="onvif">ONVIF</ToggleButton>
              <ToggleButton value="manual">Manual RTSP</ToggleButton>
            </ToggleButtonGroup>

            {connectionMode === "onvif" ? (
              <Stack spacing={1}>
                <Stack
                  direction="row"
                  spacing={1}
                  alignItems="center"
                  justifyContent="space-between"
                  flexWrap="wrap"
                  useFlexGap
                >
                  <Typography variant="subtitle2">
                    NVR / DVR Connection &amp; ONVIF Discovery
                  </Typography>
                  <Button
                    variant="outlined"
                    size="small"
                    onClick={handleScanLan}
                    disabled={discoverOnvif.isPending}
                    startIcon={
                      discoverOnvif.isPending ? (
                        <CircularProgress size={14} />
                      ) : (
                        <Search size={16} />
                      )
                    }
                  >
                    {discoverOnvif.isPending
                      ? "Scanning LAN..."
                      : "Scan LAN (ONVIF)"}
                  </Button>
                </Stack>

                <TextField
                  label="Target Subnet / IP (optional)"
                  placeholder="e.g. 192.168.11.0/24 or 192.168.11.75"
                  value={scanSubnets}
                  onChange={(e) => setScanSubnets(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      handleScanLan();
                    }
                  }}
                  fullWidth
                  size="small"
                  helperText="Leave blank to auto-scan local LAN, ARP neighbors, and known camera subnets."
                />

                {discoverError ? (
                  <Alert
                    severity="error"
                    onClose={() => setDiscoverError(null)}
                  >
                    {discoverError}
                  </Alert>
                ) : null}

                {hasScannedOnvif && discoveredDevices.length === 0 ? (
                  <Alert severity="info">
                    No ONVIF devices responded on the local network. Enter the
                    NVR / DVR Host / IP manually below to fetch ONVIF profiles,
                    or switch to Manual RTSP.
                  </Alert>
                ) : null}

                {discoveredDevices.length > 0 ? (
                  <Autocomplete<OnvifDiscoveredDevice>
                    size="small"
                    options={discoveredDevices}
                    value={selectedDiscoveredDevice}
                    onChange={(_event, nextDevice) => {
                      if (nextDevice) {
                        handleSelectDiscoveredDevice(nextDevice);
                      } else {
                        setSelectedDiscoveredDevice(null);
                      }
                    }}
                    isOptionEqualToValue={(option, value) =>
                      option.host === value.host && option.port === value.port
                    }
                    getOptionLabel={formatDiscoveredDeviceLabel}
                    filterOptions={(options, { inputValue }) => {
                      const q = inputValue.trim().toLowerCase();
                      if (
                        !q ||
                        (selectedDiscoveredDevice &&
                          q ===
                            formatDiscoveredDeviceLabel(
                              selectedDiscoveredDevice,
                            ).toLowerCase())
                      ) {
                        return options;
                      }
                      return options.filter((dev) =>
                        [
                          dev.host,
                          dev.name ?? "",
                          dev.hardware ?? "",
                          dev.hostname ?? "",
                          dev.location ?? "",
                          String(dev.port),
                        ].some((field) => field.toLowerCase().includes(q)),
                      );
                    }}
                    renderOption={(optionProps, option) =>
                      createElement(
                        "li",
                        optionProps,
                        <Stack spacing={0.15} sx={{ py: 0.25 }}>
                          <Typography variant="body2" fontWeight={500}>
                            {(
                              option.name ||
                              option.hardware ||
                              option.host
                            ).trim()}
                          </Typography>
                          <Typography variant="caption" color="text.secondary">
                            {`IP: ${option.host} · ONVIF port ${option.port}${option.hardware ? ` · ${option.hardware}` : ""}`}
                          </Typography>
                        </Stack>,
                      )
                    }
                    renderInput={(params) => (
                      <TextField
                        {...params}
                        label={`Discovered ONVIF Devices (${discoveredDevices.length})`}
                        placeholder="Search by IP, name, or model..."
                        size="small"
                      />
                    )}
                  />
                ) : null}
              </Stack>
            ) : null}

            <Grid container spacing={2}>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="NVR / DVR Name"
                  placeholder="e.g. Office NVR"
                  value={nvrName}
                  onChange={(e) => {
                    setNvrName(e.target.value);
                    setNameAutoFilled(false);
                  }}
                  fullWidth
                  required
                  autoFocus
                  size="small"
                />
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="ID Prefix"
                  value={effectivePrefix}
                  onChange={(e) => {
                    setPrefixEdited(true);
                    setPrefix(e.target.value.toLowerCase());
                  }}
                  fullWidth
                  required
                  size="small"
                  error={!isPrefixValid}
                  helperText={
                    isPrefixValid
                      ? `Creates ${effectivePrefix}_ch1, ${effectivePrefix}_ch2...`
                      : "Use lowercase letters, numbers, underscores"
                  }
                />
              </Grid>

              {connectionMode === "manual" ? (
                <Grid size={{ xs: 12 }}>
                  <TextField
                    select
                    label="NVR / DVR Company (Brand Preset)"
                    value={brandId}
                    onChange={(e) => handleBrandChange(e.target.value)}
                    fullWidth
                    size="small"
                    helperText={activePreset?.notes}
                  >
                    {presets.map((preset) => (
                      <MenuItem key={preset.id} value={preset.id}>
                        {preset.label}
                      </MenuItem>
                    ))}
                  </TextField>
                </Grid>
              ) : null}

              <Grid
                size={{
                  xs: 12,
                  sm: connectionMode === "onvif" ? 12 : 6,
                }}
              >
                <TextField
                  label="NVR Host / IP Address"
                  placeholder="e.g. 192.168.1.100"
                  value={host}
                  onChange={(e) => handleHostChange(e.target.value)}
                  fullWidth
                  required
                  size="small"
                />
              </Grid>

              {connectionMode === "manual" ? (
                <>
                  <Grid size={{ xs: 6, sm: 3 }}>
                    <TextField
                      label="Port"
                      type="number"
                      value={port}
                      onChange={(e) => setPort(e.target.value)}
                      fullWidth
                      required
                      size="small"
                      error={!isPortValid}
                    />
                  </Grid>
                  <Grid size={{ xs: 6, sm: 3 }}>
                    <TextField
                      select
                      label="Format"
                      value={streamFormat}
                      onChange={(e) =>
                        setStreamFormat(
                          e.target.value as BulkNvrPayload["stream_format"],
                        )
                      }
                      fullWidth
                      size="small"
                    >
                      <MenuItem value="rtsp">RTSP</MenuItem>
                      <MenuItem value="rtmp">RTMP</MenuItem>
                      <MenuItem value="mjpeg">MJPEG</MenuItem>
                    </TextField>
                  </Grid>
                </>
              ) : null}

              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="Username"
                  placeholder="admin"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  fullWidth
                  size="small"
                />
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="Password"
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  fullWidth
                  size="small"
                  slotProps={{
                    input: {
                      endAdornment: (
                        <InputAdornment position="end">
                          <IconButton
                            aria-label="Toggle NVR password visibility"
                            onClick={() => setShowPassword((prev) => !prev)}
                            edge="end"
                            size="small"
                          >
                            {showPassword ? (
                              <ViewOff size={16} />
                            ) : (
                              <View size={16} />
                            )}
                          </IconButton>
                        </InputAdornment>
                      ),
                    },
                  }}
                />
              </Grid>

              {connectionMode === "manual" ? (
                <>
                  <Grid size={{ xs: 12, sm: 6 }}>
                    <TextField
                      label="Main Stream Path Template"
                      value={pathTemplate}
                      onChange={(e) => {
                        const nextMain = e.target.value;
                        setPathTemplate(nextMain);
                        if (!subTemplateEditedManually) {
                          const inferred = inferSubstreamPath(nextMain);
                          setSubPathTemplate(inferred);
                          if (inferred) {
                            setUseSubstream(true);
                          }
                        }
                      }}
                      fullWidth
                      required
                      size="small"
                      helperText="Use {ch} (1, 2...) or {ch:02d} (01, 02...)"
                    />
                  </Grid>
                  <Grid size={{ xs: 12, sm: 6 }}>
                    <TextField
                      label="Substream Path Template (Optional)"
                      value={subPathTemplate}
                      onChange={(e) => {
                        setSubTemplateEditedManually(true);
                        setSubPathTemplate(e.target.value);
                      }}
                      fullWidth
                      size="small"
                      helperText="Auto-filled for Auto SD/HD Live Grid & detection"
                    />
                  </Grid>
                </>
              ) : null}

              <Grid
                size={{
                  xs: 12,
                  sm: onvifPortMode === "manual" ? 6 : 12,
                }}
              >
                <Tooltip title="Auto-probes common ONVIF ports [80, 8000, 8080, 8899], or select Manual to specify an ONVIF port.">
                  <TextField
                    select
                    label="ONVIF Port"
                    value={onvifPortMode}
                    onChange={(e) =>
                      setOnvifPortMode(e.target.value as OnvifPortMode)
                    }
                    fullWidth
                    size="small"
                    helperText="Auto tries 80, 8000, 8080, 8899 (or use Manual)"
                  >
                    <MenuItem value="auto">
                      Auto (80, 8000, 8080, 8899)
                    </MenuItem>
                    <MenuItem value="manual">Manual</MenuItem>
                  </TextField>
                </Tooltip>
              </Grid>

              {onvifPortMode === "manual" ? (
                <Grid size={{ xs: 12, sm: 6 }}>
                  <TextField
                    label="Manual ONVIF Port"
                    type="number"
                    value={onvifManualPort}
                    onChange={(e) => setOnvifManualPort(e.target.value)}
                    fullWidth
                    size="small"
                    error={!isOnvifPortValid}
                    helperText={!isOnvifPortValid ? "Port 1-65535" : undefined}
                  />
                </Grid>
              ) : null}
            </Grid>

            {previewUrl ? (
              <Box
                sx={{
                  p: 1,
                  borderRadius: 1,
                  bgcolor: "action.hover",
                  wordBreak: "break-all",
                }}
              >
                <Typography variant="caption" color="text.secondary">
                  Ch {previewSampleChannel} Preview: {previewUrl}
                </Typography>
              </Box>
            ) : null}

            <Divider />

            <Stack spacing={1.5}>
              {connectionMode === "onvif" ? (
                <Stack
                  direction={{ xs: "column", sm: "row" }}
                  spacing={1.5}
                  alignItems={{ xs: "stretch", sm: "center" }}
                  justifyContent="space-between"
                >
                  <Typography variant="subtitle2">
                    {channelList.length > 0
                      ? `Detected Channels (${channelList.length})`
                      : "ONVIF Channel Discovery"}
                  </Typography>

                  <Stack
                    direction="row"
                    spacing={1}
                    alignItems="center"
                    sx={{ flexShrink: 0 }}
                  >
                    <Tooltip title="Stream through ONVIF: auto-detect per-channel main & substream RTSP paths, OSD camera names, and ONVIF port">
                      <span>
                        <Button
                          variant="outlined"
                          size="small"
                          startIcon={
                            fetchProfiles.isPending ? (
                              <CircularProgress size={14} />
                            ) : (
                              <Renew size={16} />
                            )
                          }
                          disabled={!host.trim() || fetchProfiles.isPending}
                          onClick={handleFetchOnvifProfiles}
                          sx={{ whiteSpace: "nowrap", flexShrink: 0 }}
                        >
                          {fetchProfiles.isPending
                            ? "Fetching Profiles..."
                            : "Fetch ONVIF Profiles"}
                        </Button>
                      </span>
                    </Tooltip>
                    <Button
                      variant="outlined"
                      size="small"
                      startIcon={
                        probeMutation.isPending ? (
                          <CircularProgress size={14} />
                        ) : (
                          <Renew size={16} />
                        )
                      }
                      disabled={!canProbe}
                      onClick={handleProbe}
                      sx={{ whiteSpace: "nowrap", flexShrink: 0 }}
                    >
                      {probeMutation.isPending
                        ? "Probing..."
                        : "Probe Online Channels"}
                    </Button>
                  </Stack>
                </Stack>
              ) : (
                <Stack
                  direction={{ xs: "column", sm: "row" }}
                  spacing={1.5}
                  alignItems={{ xs: "stretch", sm: "center" }}
                  justifyContent="space-between"
                >
                  <Stack
                    direction="row"
                    spacing={0.75}
                    alignItems="center"
                    flexWrap={{ xs: "wrap", sm: "nowrap" }}
                    useFlexGap
                  >
                    <Typography
                      variant="subtitle2"
                      sx={{ whiteSpace: "nowrap" }}
                    >
                      Channels:
                    </Typography>
                    {CHANNEL_COUNT_PRESETS.map((count) => (
                      <Chip
                        key={count}
                        label={`${count} ch`}
                        size="small"
                        color={
                          parsedStart === 1 && parsedEnd === count
                            ? "primary"
                            : "default"
                        }
                        onClick={() => applyChannelRange(1, count)}
                      />
                    ))}
                    <TextField
                      label="From"
                      type="number"
                      size="small"
                      value={startChannel}
                      onChange={(e) => {
                        const val = Number.parseInt(e.target.value, 10);
                        setStartChannel(e.target.value);
                        if (Number.isInteger(val) && val >= 1 && val <= 64) {
                          applyChannelRange(val, Math.max(val, parsedEnd));
                        }
                      }}
                      sx={{ width: 68, flexShrink: 0 }}
                    />
                    <TextField
                      label="To"
                      type="number"
                      size="small"
                      value={endChannel}
                      onChange={(e) => {
                        const val = Number.parseInt(e.target.value, 10);
                        setEndChannel(e.target.value);
                        if (
                          Number.isInteger(val) &&
                          val >= parsedStart &&
                          val <= 64
                        ) {
                          applyChannelRange(parsedStart, val);
                        }
                      }}
                      sx={{ width: 68, flexShrink: 0 }}
                    />
                  </Stack>

                  <Button
                    variant="outlined"
                    size="small"
                    startIcon={
                      probeMutation.isPending ? (
                        <CircularProgress size={14} />
                      ) : (
                        <Renew size={16} />
                      )
                    }
                    disabled={!canProbe}
                    onClick={handleProbe}
                    sx={{ whiteSpace: "nowrap", flexShrink: 0 }}
                  >
                    {probeMutation.isPending
                      ? "Probing..."
                      : "Probe Online Channels"}
                  </Button>
                </Stack>
              )}

              {connectionMode === "onvif" && profilesError ? (
                <Alert severity="error" onClose={() => setProfilesError(null)}>
                  {profilesError}
                </Alert>
              ) : null}

              {connectionMode === "onvif" && onvifProfilesResult ? (
                onvifProfilesResult.channels.length > 0 ||
                onvifProfilesResult.recommended_main_path ? (
                  <Alert severity="success">
                    Resolved ONVIF port: {onvifProfilesResult.resolved_port}
                    {onvifDeviceSummary ? ` · ${onvifDeviceSummary}` : ""}
                    {onvifProfilesResult.ptz_supported
                      ? " · PTZ supported"
                      : ""}
                    {onvifProfilesResult.channels.length > 0
                      ? ` · ${onvifProfilesResult.channels.length} channel${onvifProfilesResult.channels.length === 1 ? "" : "s"} mapped via ONVIF`
                      : " · Applied recommended RTSP paths from ONVIF"}
                  </Alert>
                ) : (
                  <Alert severity="warning">
                    Connected on ONVIF port {onvifProfilesResult.resolved_port},
                    but no RTSP media profiles were returned. Switch to Manual
                    RTSP to enter stream templates manually.
                  </Alert>
                )
              ) : null}

              {authFailed ? (
                <Alert severity="error">
                  NVR returned 401 Unauthorized. Check your username and
                  password before adding channels.
                </Alert>
              ) : null}

              {probedCount > 0 && !authFailed ? (
                <Alert severity={onlineCount > 0 ? "success" : "warning"}>
                  Found {onlineCount} online channel
                  {onlineCount === 1 ? "" : "s"} out of {probedCount} probed.
                  {onlineCount === 0
                    ? connectionMode === "onvif"
                      ? " Verify the NVR IP, credentials, or ONVIF paths."
                      : " Try a different Brand Preset or verify the NVR IP/port."
                    : " Online channels have been auto-selected below."}
                </Alert>
              ) : null}

              {connectionMode === "onvif" &&
              channelList.length === 0 &&
              !onvifProfilesResult ? (
                <Alert severity="info">
                  Click &quot;Fetch ONVIF Profiles&quot; above to detect NVR
                  channels, RTSP paths, and OSD camera names, or switch to
                  Manual RTSP.
                </Alert>
              ) : null}

              {channelList.length > 0 ? (
                <>
                  <TextField
                    size="small"
                    fullWidth
                    label="Search Channels"
                    placeholder="Filter by channel #, camera name, or stream path..."
                    value={channelSearch}
                    onChange={(e) => setChannelSearch(e.target.value)}
                    slotProps={{
                      input: {
                        startAdornment: (
                          <InputAdornment position="start">
                            <Search size={16} />
                          </InputAdornment>
                        ),
                        endAdornment: channelSearch ? (
                          <InputAdornment position="end">
                            <IconButton
                              aria-label="Clear channel search"
                              size="small"
                              onClick={() => setChannelSearch("")}
                              edge="end"
                            >
                              <Close size={14} />
                            </IconButton>
                          </InputAdornment>
                        ) : undefined,
                      },
                    }}
                  />

                  <Stack direction="row" spacing={1} alignItems="center">
                    <Button
                      size="small"
                      onClick={() => setSelectedChannels(channelList)}
                    >
                      Select All ({channelList.length})
                    </Button>
                    {onlineCount > 0 ? (
                      <Button
                        size="small"
                        onClick={() =>
                          setSelectedChannels(
                            Object.values(probeMap)
                              .filter((r) => r.status === "online")
                              .map((r) => r.channel),
                          )
                        }
                      >
                        Select Online ({onlineCount})
                      </Button>
                    ) : null}
                    <Button
                      size="small"
                      onClick={() => setSelectedChannels([])}
                    >
                      Clear
                    </Button>
                  </Stack>

                  <Box
                    sx={{
                      maxHeight: 220,
                      overflowY: "auto",
                      border: 1,
                      borderColor: "divider",
                      borderRadius: 1,
                      p: 1,
                    }}
                  >
                    {filteredChannels.length === 0 ? (
                      <Typography
                        variant="body2"
                        color="text.secondary"
                        sx={{ py: 2, textAlign: "center" }}
                      >
                        No channels match your search.
                      </Typography>
                    ) : (
                      <Grid container spacing={1}>
                        {filteredChannels.map((ch) => {
                          const chId = `${effectivePrefix}_ch${ch}`;
                          const alreadyExists = existingSet.has(chId);
                          const checked =
                            !alreadyExists && selectedChannels.includes(ch);
                          const probe = probeMap[ch];
                          const onvifChannelPaths =
                            connectionMode === "onvif"
                              ? channelOnvifPaths[ch]
                              : undefined;
                          const defaultLabel = nvrName.trim()
                            ? `${nvrName.trim()} Ch ${ch}`
                            : `Channel ${ch}`;

                          return (
                            <Grid size={{ xs: 12, sm: 6 }} key={ch}>
                              <Stack
                                spacing={0.25}
                                sx={{
                                  p: 0.5,
                                  borderRadius: 1,
                                  bgcolor: checked
                                    ? "action.selected"
                                    : "transparent",
                                }}
                              >
                                <Stack
                                  direction="row"
                                  spacing={1}
                                  alignItems="center"
                                >
                                  <Checkbox
                                    size="small"
                                    checked={checked}
                                    disabled={alreadyExists}
                                    onChange={() => toggleChannel(ch)}
                                    slotProps={{
                                      input: {
                                        "aria-label": `Select channel ${ch}`,
                                      },
                                    }}
                                  />
                                  <TextField
                                    size="small"
                                    variant="standard"
                                    disabled={alreadyExists}
                                    placeholder={defaultLabel}
                                    value={channelNames[ch] ?? ""}
                                    onChange={(e) =>
                                      setChannelNames((prev) => ({
                                        ...prev,
                                        [ch]: e.target.value,
                                      }))
                                    }
                                    sx={{ flexGrow: 1 }}
                                  />
                                  {alreadyExists ? (
                                    <Chip label="Exists" size="small" />
                                  ) : (
                                    <Stack
                                      direction="row"
                                      spacing={0.5}
                                      alignItems="center"
                                    >
                                      {onvifChannelPaths?.path ? (
                                        <Tooltip
                                          title={
                                            onvifChannelPaths.substream_path
                                              ? `Main: ${onvifChannelPaths.path} | Sub: ${onvifChannelPaths.substream_path}`
                                              : `Main: ${onvifChannelPaths.path}`
                                          }
                                        >
                                          <Chip
                                            size="small"
                                            color="info"
                                            variant="outlined"
                                            label={
                                              onvifChannelPaths.substream_path
                                                ? "ONVIF Main+Sub"
                                                : "ONVIF RTSP"
                                            }
                                          />
                                        </Tooltip>
                                      ) : null}
                                      {probe ? (
                                        <Chip
                                          size="small"
                                          color={
                                            probe.status === "online"
                                              ? "success"
                                              : probe.status === "auth_error"
                                                ? "error"
                                                : "default"
                                          }
                                          label={
                                            probe.status === "online"
                                              ? probe.width && probe.height
                                                ? `${probe.width}x${probe.height}`
                                                : "Online"
                                              : probe.status === "auth_error"
                                                ? "401"
                                                : "Offline"
                                          }
                                        />
                                      ) : !onvifChannelPaths?.path ? (
                                        <Typography
                                          variant="caption"
                                          color="text.secondary"
                                        >
                                          Ch {ch}
                                        </Typography>
                                      ) : null}
                                    </Stack>
                                  )}
                                </Stack>
                                {onvifChannelPaths?.path ? (
                                  <Typography
                                    variant="caption"
                                    color="text.secondary"
                                    noWrap
                                    sx={{ pl: 4.5 }}
                                    title={onvifChannelPaths.path}
                                  >
                                    {onvifChannelPaths.path}
                                    {onvifChannelPaths.substream_path
                                      ? ` · Sub: ${onvifChannelPaths.substream_path}`
                                      : ""}
                                  </Typography>
                                ) : null}
                              </Stack>
                            </Grid>
                          );
                        })}
                      </Grid>
                    )}
                  </Box>
                </>
              ) : null}
            </Stack>

            <Divider />

            <Stack spacing={1.25}>
              <FormControlLabel
                control={
                  <Switch
                    checked={enableOnvif}
                    onChange={(e) => setEnableOnvif(e.target.checked)}
                    size="small"
                  />
                }
                label="Enable ONVIF (PTZ / Imaging / Device)"
              />

              <Accordion
                variant="outlined"
                expanded={advancedOpen}
                onChange={(_event, expanded) => setAdvancedOpen(expanded)}
                slotProps={{ transition: { unmountOnExit: true } }}
                data-testid="advanced-recording-ai-accordion"
              >
                <AccordionSummary expandIcon={<ChevronDown size={18} />}>
                  <Typography variant="subtitle2">
                    Advanced Recording &amp; AI
                  </Typography>
                </AccordionSummary>
                <AccordionDetails>
                  <Stack spacing={1.5}>
                    <Grid container spacing={2} alignItems="center">
                      <Grid size={{ xs: 12, sm: 5 }}>
                        <TextField
                          select
                          label="Motion Detector"
                          value={motionDetector}
                          onChange={(e) =>
                            setMotionDetectorOverride(
                              e.target
                                .value as BulkNvrPayload["motion_detector"],
                            )
                          }
                          fullWidth
                          size="small"
                        >
                          <MenuItem value="onvif">
                            ONVIF Camera / NVR Hardware Events (Ultra-Low CPU,
                            Auto-Fallback to MOG2)
                          </MenuItem>
                          <MenuItem value="mog2">
                            MOG2 (Local Hardware-Accelerated Video Analysis)
                          </MenuItem>
                          <MenuItem value="background_subtractor">
                            Background Subtractor (Local Video Analysis)
                          </MenuItem>
                          <MenuItem value="none">None</MenuItem>
                        </TextField>
                      </Grid>
                      <Grid size={{ xs: 12, sm: 7 }}>
                        <Stack spacing={0.25}>
                          <FormControlLabel
                            control={
                              <Switch
                                checked={useSubstream && hasAnySubstreamSource}
                                disabled={!hasAnySubstreamSource}
                                onChange={(e) =>
                                  setUseSubstream(e.target.checked)
                                }
                                size="small"
                              />
                            }
                            label="Use Substream for Detection & Auto Live Grid (recommended)"
                          />
                          <FormControlLabel
                            control={
                              <Switch
                                checked={enableYolo}
                                onChange={(e) =>
                                  setEnableYoloOverride(e.target.checked)
                                }
                                size="small"
                              />
                            }
                            label="Enable AI Detection (YOLO)"
                          />
                          <FormControlLabel
                            control={
                              <Switch
                                checked={triggerMotionRecording}
                                disabled={motionDetector === "none"}
                                onChange={(e) =>
                                  setTriggerMotionRecordingOverride(
                                    e.target.checked,
                                  )
                                }
                                size="small"
                              />
                            }
                            label="Record on Motion"
                          />
                          <FormControlLabel
                            control={
                              <Switch
                                checked={continuousRecording}
                                onChange={(e) =>
                                  setContinuousRecordingOverride(
                                    e.target.checked,
                                  )
                                }
                                size="small"
                              />
                            }
                            label="24/7 Continuous Recording"
                          />
                        </Stack>
                      </Grid>
                    </Grid>

                    {continuousRecording &&
                    recordingDefaults &&
                    !globalContinuousStorageEnabled ? (
                      <Alert severity="info">
                        Continuous Storage retention is currently off in
                        Settings → Recording &amp; Storage. Enable it there (and
                        restart TNS) for 24/7 continuous footage to be retained.
                      </Alert>
                    ) : null}
                  </Stack>
                </AccordionDetails>
              </Accordion>

              <Typography variant="caption" color="text.secondary">
                Everything starts Off for instant Live View — enable Recording,
                Motion, or AI anytime here or in Settings → Recording
              </Typography>
            </Stack>
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button
            onClick={handleClose}
            disabled={addNvrMutation.isPending || probeMutation.isPending}
          >
            Cancel
          </Button>
          <Button type="submit" variant="contained" disabled={!canSubmit}>
            {addNvrMutation.isPending
              ? "Adding Channels..."
              : `Add ${activeSelectedChannels.length} Channel${activeSelectedChannels.length === 1 ? "" : "s"}`}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
