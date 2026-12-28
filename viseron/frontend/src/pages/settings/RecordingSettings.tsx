import {
  Activity,
  Add,
  Camera,
  CheckmarkFilled,
  DataVolume,
  Folder,
  FolderOpen,
  Launch,
  MachineLearning,
  Movement,
  PlayFilledAlt,
  RecordingFilled,
  Reset,
  Restart,
  Save,
  Scan,
  Time,
  TrashCan,
  Video,
  VideoOff,
  WarningAlt,
} from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import AlertTitle from "@mui/material/AlertTitle";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardActionArea from "@mui/material/CardActionArea";
import CardContent from "@mui/material/CardContent";
import Checkbox from "@mui/material/Checkbox";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Container from "@mui/material/Container";
import Divider from "@mui/material/Divider";
import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import IconButton from "@mui/material/IconButton";
import LinearProgress from "@mui/material/LinearProgress";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Slider from "@mui/material/Slider";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { alpha, useTheme } from "@mui/material/styles";
import {
  ReactNode,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { Link } from "react-router-dom";

import { ErrorMessage } from "components/error/ErrorMessage";
import { Loading } from "components/loading/Loading";
import { AlertSettingsCard } from "components/recording/AlertSettingsCard";
import AnalyticsConfigCard from "components/recording/AnalyticsConfigCard";
import ComputeAcceleratorsPanel from "components/recording/ComputeAcceleratorsPanel";
import { DirectoryPickerDialog } from "components/recording/DirectoryPickerDialog";
import { RecordingScheduleSection } from "components/recording/RecordingScheduleSection";
import { SlowNetworkCard } from "components/recording/SlowNetworkCard";
import { ViseronContext } from "context/ViseronContext";
import { useTitle } from "hooks/UseTitle";
import { toastIds, useToast } from "hooks/UseToast";
import { useSystemHealth } from "lib/api/health";
import {
  AnalyticsConfig,
  CameraRecordingConfig,
  DEFAULT_ANALYTICS_CONFIG,
  DetectionSource,
  MotionDetectorConfig,
  MotionDetectorEngine,
  PlaybackSettings,
  PlaybackSpeed,
  PlaybackTab,
  RecorderSettingsConfig,
  RecordingFormat,
  RecordingFormatOption,
  RecordingModeId,
  RecordingModeOption,
  RecordingScheduleConfig,
  RecordingSettingsResponse,
  StorageRetentionConfig,
  YoloConfig,
  YoloLabelConfig,
  YoloWarmupStatus,
  applyDetectionSource,
  deriveDetectionSource,
  useBrowseNativeDirectory,
  useRecordingSettings,
  useTriggerYoloWarmup,
  useUpdateCameraRecording,
  useUpdatePlaybackSettings,
  useUpdateRecordingSettings,
  useYoloWarmupStatus,
} from "lib/api/recording";
import { commandErrorMessage, restartTns } from "lib/commands";
import {
  MotionConnection,
  motionInUseLabel,
  motionSourceLabel,
  noOwnDetectionReason,
  toMotionConnection,
} from "lib/motionSource";

const FALLBACK_MODES: RecordingModeOption[] = [
  {
    id: "off",
    label: "Off (Live View Only)",
    description:
      "Live view only; continuous and event-triggered recording are disabled.",
    continuous_recording: false,
    motion_trigger: false,
    yolo_enabled: false,
  },
  {
    id: "motion_only",
    label: "Motion Only",
    description: "Record video clips when pixel motion is detected.",
    continuous_recording: false,
    motion_trigger: true,
    yolo_enabled: false,
  },
  {
    id: "continuous_only",
    label: "24/7 Continuous Only",
    description:
      "Record 24/7 continuous footage without motion or AI event triggers.",
    continuous_recording: true,
    motion_trigger: false,
    yolo_enabled: false,
  },
  {
    id: "continuous_motion",
    label: "24/7 Continuous + Motion Events",
    description: "Record 24/7 footage and mark event clips on motion.",
    continuous_recording: true,
    motion_trigger: true,
    yolo_enabled: false,
  },
  {
    id: "ai_yolo",
    label: "AI Object Detection (YOLO)",
    description:
      "Record events only when tracked AI objects (e.g. person) are detected.",
    continuous_recording: false,
    motion_trigger: false,
    yolo_enabled: true,
  },
  {
    id: "continuous_ai",
    label: "24/7 Continuous + AI (YOLO)",
    description: "Record 24/7 footage and tag AI object events.",
    continuous_recording: true,
    motion_trigger: false,
    yolo_enabled: true,
  },
  {
    id: "motion_ai_hybrid",
    label: "Motion + AI Hybrid",
    description:
      "Trigger recording on either pixel motion or AI object detection.",
    continuous_recording: false,
    motion_trigger: true,
    yolo_enabled: true,
  },
];

const YOLO_MODEL_PRESETS = [
  "yolov8n.pt",
  "yolov8s.pt",
  "yolov8m.pt",
  "yolo11n.pt",
];

const COMMON_YOLO_LABELS = [
  "person",
  "car",
  "truck",
  "dog",
  "cat",
  "bicycle",
  "motorcycle",
  "bus",
  "bird",
];

const PC_METHOD_OPTIONS: Array<{
  value: MotionDetectorEngine;
  label: string;
}> = [
  { value: "mog2", label: "MOG2 (Recommended)" },
  { value: "background_subtractor", label: "Simple comparison of pictures" },
];

const PLAYBACK_SPEED_OPTIONS: Array<{ value: PlaybackSpeed; label: string }> = [
  { value: 0.5, label: "0.5x (Slow)" },
  { value: 1, label: "1x (Normal)" },
  { value: 2, label: "2x" },
  { value: 5, label: "5x" },
  { value: 10, label: "10x" },
];

const FALLBACK_RECORDING_FORMATS: RecordingFormatOption[] = [
  {
    id: "copy",
    label: "Stream Copy (Original)",
    description:
      "Recommended: remux the main (HD) camera stream with zero re-encoding. Does not change resolution. Live multi-grid stays on the SD substream.",
    codec: null,
  },
  {
    id: "mp4",
    label: "MP4 (H.264)",
    description:
      "Re-encode the main stream to H.264 MP4 for browser compatibility. Cameras that already send H.264 are copied as they are. Every other camera is encoded on the CPU, so use it for a few cameras only.",
    codec: "libx264",
  },
  {
    id: "h265",
    label: "H.265 (HEVC)",
    description:
      "Re-encode the main stream to H.265/HEVC for smaller files. Cameras that already send H.265 are copied as they are. Every other camera is encoded on the CPU; with many cameras, recordings lose video.",
    codec: "libx265",
  },
  {
    id: "h265_plus",
    label: "H.265+ (High Compression)",
    description:
      "Long-GOP H.265 re-encode of the main stream for maximum storage savings. Cameras that already send H.265 are copied as they are. Every other camera has the highest CPU cost; with many cameras, recordings lose video. Turning on H.265 in the camera itself costs nothing.",
    codec: "libx265",
  },
];

interface ProfileDraft {
  recorder: RecorderSettingsConfig;
  motion_detector: MotionDetectorConfig;
  yolo: YoloConfig;
  analytics: AnalyticsConfig;
  schedule: RecordingScheduleConfig;
}

function cloneAnalytics(analytics?: AnalyticsConfig | null): AnalyticsConfig {
  const src = analytics ?? DEFAULT_ANALYTICS_CONFIG;
  const direction =
    src.trespass.direction === "in" || src.trespass.direction === "out"
      ? src.trespass.direction
      : "both";
  return {
    trespass: {
      ...src.trespass,
      direction,
      line: (src.trespass.line || []).map((pt) => ({ ...pt })),
    },
    people_counter: { ...src.people_counter },
    lpr: { ...src.lpr },
  };
}

const yoloLabelKeyMap = new WeakMap<YoloLabelConfig, string>();
let yoloLabelKeyCounter = 0;

function getYoloLabelKey(entry: YoloLabelConfig): string {
  let key = yoloLabelKeyMap.get(entry);
  if (!key) {
    yoloLabelKeyCounter += 1;
    key = `yolo-label-${yoloLabelKeyCounter}`;
    yoloLabelKeyMap.set(entry, key);
  }
  return key;
}

function replaceYoloLabelWithSameKey(
  oldEntry: YoloLabelConfig,
  nextEntry: YoloLabelConfig,
): YoloLabelConfig {
  yoloLabelKeyMap.set(nextEntry, getYoloLabelKey(oldEntry));
  return nextEntry;
}

function cloneProfileFromSettings(
  settings: RecordingSettingsResponse,
): ProfileDraft {
  return {
    recorder: { ...settings.recorder },
    motion_detector: { ...settings.motion_detector },
    yolo: {
      ...settings.yolo,
      labels: settings.yolo.labels.map((lbl) => ({ ...lbl })),
    },
    analytics: cloneAnalytics(settings.analytics),
    schedule: {
      ...settings.schedule,
      events: settings.schedule.events.map((ev) => ({ ...ev })),
      continuous: settings.schedule.continuous.map((c) => ({ ...c })),
    },
  };
}

function cloneProfileFromCamera(camera: CameraRecordingConfig): ProfileDraft {
  return {
    recorder: {
      continuous_recording: camera.continuous_recording,
      lookback: camera.lookback,
      idle_timeout: camera.idle_timeout,
      max_recording_time: camera.max_recording_time,
      create_event_clip: camera.create_event_clip,
      save_thumbnail: camera.save_thumbnail,
    },
    motion_detector: { ...camera.motion_detector },
    yolo: {
      ...camera.yolo,
      labels: camera.yolo.labels.map((lbl) => ({ ...lbl })),
    },
    analytics: cloneAnalytics(camera.analytics),
    schedule: {
      ...camera.schedule,
      events: camera.schedule.events.map((ev) => ({ ...ev })),
      continuous: camera.schedule.continuous.map((c) => ({ ...c })),
    },
  };
}

function cloneStorageFromSettings(
  storage: StorageRetentionConfig,
): StorageRetentionConfig {
  return {
    ...storage,
    continuous: { ...storage.continuous },
    events: { ...storage.events },
    snapshots: { ...storage.snapshots },
    disk: { ...storage.disk },
  };
}

function inferProfileMode(
  profile: ProfileDraft,
  modes: RecordingModeOption[],
): { id: RecordingModeId; label: string } {
  const effMotion =
    profile.motion_detector.engine !== "none" &&
    profile.motion_detector.trigger_event_recording;
  const yoloHasTrigger = profile.yolo.labels.some(
    (lbl) => lbl.trigger_event_recording,
  );
  if (profile.yolo.enabled && !yoloHasTrigger) {
    return { id: "custom", label: "Custom" };
  }
  const effYolo = profile.yolo.enabled && yoloHasTrigger;

  const matched = modes.find(
    (preset) =>
      preset.continuous_recording === profile.recorder.continuous_recording &&
      preset.motion_trigger === effMotion &&
      preset.yolo_enabled === effYolo,
  );
  if (matched) {
    return { id: matched.id, label: matched.label };
  }
  return { id: "custom", label: "Custom" };
}

function applyPresetToProfile(
  current: ProfileDraft,
  preset: RecordingModeOption,
): ProfileDraft {
  const nextLabels =
    current.yolo.labels.length > 0
      ? current.yolo.labels.map((lbl) => ({ ...lbl }))
      : [
          {
            label: "person",
            confidence: 0.75,
            trigger_event_recording: true,
            require_motion: false,
            store: true,
          },
        ];

  if (
    preset.yolo_enabled &&
    !nextLabels.some((lbl) => lbl.trigger_event_recording)
  ) {
    nextLabels[0] = {
      ...nextLabels[0],
      trigger_event_recording: true,
    };
  }

  return {
    ...current,
    recorder: {
      ...current.recorder,
      continuous_recording: preset.continuous_recording,
    },
    motion_detector: {
      ...current.motion_detector,
      trigger_event_recording: preset.motion_trigger,
      engine: preset.motion_trigger
        ? current.motion_detector.engine === "none"
          ? "onvif"
          : current.motion_detector.engine
        : "none",
    },
    yolo: {
      ...current.yolo,
      enabled: preset.yolo_enabled,
      scan_on_motion_only:
        preset.id === "motion_ai_hybrid"
          ? true
          : preset.motion_trigger
            ? current.yolo.scan_on_motion_only
            : false,
      labels: nextLabels,
    },
  };
}

function getModeIcon(modeId: RecordingModeId): ReactNode {
  switch (modeId) {
    case "off":
      return <VideoOff size={20} />;
    case "motion_only":
      return <Movement size={20} />;
    case "continuous_only":
      return <Video size={20} />;
    case "continuous_motion":
      return <Activity size={20} />;
    case "ai_yolo":
      return <MachineLearning size={20} />;
    case "continuous_ai":
      return <RecordingFilled size={20} />;
    case "motion_ai_hybrid":
      return <Scan size={20} />;
    default:
      return <RecordingFilled size={20} />;
  }
}

function getModeChipColor(
  modeId: RecordingModeId,
): "default" | "primary" | "secondary" | "success" | "info" | "warning" {
  switch (modeId) {
    case "off":
      return "default";
    case "motion_only":
      return "info";
    case "continuous_only":
      return "primary";
    case "continuous_motion":
      return "primary";
    case "ai_yolo":
      return "secondary";
    case "continuous_ai":
      return "success";
    case "motion_ai_hybrid":
      return "info";
    case "custom":
      return "warning";
    default:
      return "default";
  }
}

function parseNonNegInt(raw: string, fallback: number): number {
  if (raw.trim() === "") return 0;
  const parsed = Number.parseInt(raw, 10);
  if (!Number.isFinite(parsed) || parsed < 0) return fallback;
  return parsed;
}

function parseNonNegFloat(raw: string, fallback: number): number {
  if (raw.trim() === "") return 0;
  const parsed = Number.parseFloat(raw);
  if (!Number.isFinite(parsed) || parsed < 0) return fallback;
  return parsed;
}

function clampFloat(val: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, Math.round(val * 100) / 100));
}

function diskBarColor(percent: number): "primary" | "warning" | "error" {
  if (percent >= 90) return "error";
  if (percent >= 75) return "warning";
  return "primary";
}

interface YoloLabelsEditorProps {
  labels: YoloLabelConfig[];
  disabled?: boolean;
  onChange: (nextLabels: YoloLabelConfig[]) => void;
}

function YoloLabelsEditor({
  labels,
  disabled = false,
  onChange,
}: YoloLabelsEditorProps) {
  const [newLabelName, setNewLabelName] = useState("");

  const handleAddLabel = (labelToAdd: string) => {
    const clean = labelToAdd.trim().toLowerCase();
    if (!clean) return;
    if (labels.some((item) => item.label.toLowerCase() === clean)) {
      return;
    }
    onChange([
      ...labels,
      {
        label: clean,
        confidence: 0.75,
        trigger_event_recording: true,
        require_motion: false,
        store: true,
      },
    ]);
    setNewLabelName("");
  };

  const handleUpdateLabel = (index: number, nextEntry: YoloLabelConfig) => {
    onChange(
      labels.map((item, idx) =>
        idx === index ? replaceYoloLabelWithSameKey(item, nextEntry) : item,
      ),
    );
  };

  const handleRemoveLabel = (index: number) => {
    if (labels.length <= 1) return;
    onChange(labels.filter((_, idx) => idx !== index));
  };

  const existingNames = useMemo(
    () => new Set(labels.map((lbl) => lbl.label.toLowerCase())),
    [labels],
  );

  return (
    <Stack spacing={1.5}>
      <Stack
        direction="row"
        justifyContent="space-between"
        alignItems="center"
        flexWrap="wrap"
        useFlexGap
      >
        <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>
          Tracked Object Labels ({labels.length})
        </Typography>
        <Stack direction="row" spacing={0.5} flexWrap="wrap" useFlexGap>
          {COMMON_YOLO_LABELS.filter((name) => !existingNames.has(name))
            .slice(0, 6)
            .map((quickLabel) => (
              <Chip
                key={quickLabel}
                size="small"
                variant="outlined"
                icon={<Add size={12} />}
                label={quickLabel}
                disabled={disabled}
                onClick={() => handleAddLabel(quickLabel)}
              />
            ))}
        </Stack>
      </Stack>

      <Stack spacing={1}>
        {labels.map((entry, idx) => (
          <Paper
            key={getYoloLabelKey(entry)}
            variant="outlined"
            sx={{ p: 1.5, opacity: disabled ? 0.65 : 1 }}
          >
            <Grid container spacing={1.5} alignItems="center">
              <Grid size={{ xs: 12, sm: 3.5 }}>
                <Autocomplete
                  freeSolo
                  size="small"
                  disabled={disabled}
                  options={COMMON_YOLO_LABELS}
                  value={entry.label}
                  onChange={(_e, val) => {
                    const nextName =
                      typeof val === "string" ? val.trim() : entry.label;
                    if (nextName) {
                      handleUpdateLabel(idx, { ...entry, label: nextName });
                    }
                  }}
                  onInputChange={(_e, val, reason) => {
                    if (reason === "input") {
                      handleUpdateLabel(idx, { ...entry, label: val });
                    }
                  }}
                  renderInput={(params) => (
                    <TextField
                      {...params}
                      label="Object Label"
                      placeholder="person"
                    />
                  )}
                />
              </Grid>

              <Grid size={{ xs: 6, sm: 2 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="number"
                  label="Confidence"
                  disabled={disabled}
                  value={entry.confidence}
                  slotProps={{
                    htmlInput: { min: 0.05, max: 1.0, step: 0.05 },
                  }}
                  onChange={(event) => {
                    const parsed = Number.parseFloat(event.target.value);
                    const nextConf = Number.isFinite(parsed)
                      ? clampFloat(parsed, 0.05, 1.0)
                      : 0.75;
                    handleUpdateLabel(idx, { ...entry, confidence: nextConf });
                  }}
                />
              </Grid>

              <Grid size={{ xs: 6, sm: 2 }}>
                <FormControlLabel
                  control={
                    <Switch
                      size="small"
                      disabled={disabled}
                      checked={entry.trigger_event_recording}
                      onChange={(event) =>
                        handleUpdateLabel(idx, {
                          ...entry,
                          trigger_event_recording: event.target.checked,
                        })
                      }
                    />
                  }
                  label={<Typography variant="caption">Trigger Rec</Typography>}
                />
              </Grid>

              <Grid size={{ xs: 6, sm: 2 }}>
                <FormControlLabel
                  control={
                    <Switch
                      size="small"
                      disabled={disabled}
                      checked={entry.require_motion}
                      onChange={(event) =>
                        handleUpdateLabel(idx, {
                          ...entry,
                          require_motion: event.target.checked,
                        })
                      }
                    />
                  }
                  label={<Typography variant="caption">Req Motion</Typography>}
                />
              </Grid>

              <Grid size={{ xs: 4, sm: 1.5 }}>
                <FormControlLabel
                  control={
                    <Switch
                      size="small"
                      disabled={disabled}
                      checked={entry.store}
                      onChange={(event) =>
                        handleUpdateLabel(idx, {
                          ...entry,
                          store: event.target.checked,
                        })
                      }
                    />
                  }
                  label={<Typography variant="caption">Snapshot</Typography>}
                />
              </Grid>

              <Grid
                size={{ xs: 2, sm: 1 }}
                sx={{ display: "flex", justifyContent: "flex-end" }}
              >
                <Tooltip
                  title={
                    labels.length <= 1
                      ? "At least one tracked label is required"
                      : "Remove label"
                  }
                >
                  <span>
                    <IconButton
                      size="small"
                      color="error"
                      aria-label={`Remove ${entry.label} label`}
                      disabled={disabled || labels.length <= 1}
                      onClick={() => handleRemoveLabel(idx)}
                    >
                      <TrashCan size={16} />
                    </IconButton>
                  </span>
                </Tooltip>
              </Grid>
            </Grid>
          </Paper>
        ))}
      </Stack>

      <Stack direction={{ xs: "column", sm: "row" }} spacing={1}>
        <TextField
          size="small"
          fullWidth
          disabled={disabled}
          label="Add Custom YOLO Label"
          placeholder="e.g. package, bicycle, motorcycle"
          value={newLabelName}
          onChange={(event) => setNewLabelName(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              handleAddLabel(newLabelName);
            }
          }}
        />
        <Button
          variant="outlined"
          size="small"
          startIcon={<Add size={16} />}
          disabled={disabled || !newLabelName.trim()}
          onClick={() => handleAddLabel(newLabelName)}
          sx={{ whiteSpace: "nowrap" }}
        >
          Add Label
        </Button>
      </Stack>
    </Stack>
  );
}

interface MotionDetectorCardProps {
  motion: MotionDetectorConfig;
  onChange: (next: MotionDetectorConfig) => void;
  connection: MotionConnection;
  /** The camera or NVR can report motion, because ONVIF is on. */
  ownDetection?: boolean;
  /** What detects motion right now; not known for a setting of all cameras. */
  inUse?: string;
}

const MOTION_OFF = "off";

function motionSourceHelp(
  source: DetectionSource | null,
  connection: MotionConnection,
  ownDetection: boolean,
): string | undefined {
  if (!ownDetection) {
    return noOwnDetectionReason(connection);
  }
  if (connection === "any") {
    return "For cameras without settings of their own. Where ONVIF is off, this PC looks for motion.";
  }
  if (source === "camera_first") {
    return "Uses almost no processor time.";
  }
  return source === "tns"
    ? "Works with every camera, but needs processor time."
    : undefined;
}

function MotionDetectorCard({
  motion,
  onChange,
  connection,
  ownDetection = true,
  inUse,
}: MotionDetectorCardProps) {
  const isDisabled = motion.engine === "none";
  const chosen = deriveDetectionSource(motion);
  const source = chosen && !ownDetection ? "tns" : chosen;
  const sources: DetectionSource[] = ownDetection
    ? ["camera_first", "camera_only", "tns"]
    : ["tns"];

  return (
    <Card variant="outlined" sx={{ borderRadius: 2, height: "100%" }}>
      <CardContent sx={{ p: 2.5 }}>
        <Stack spacing={2}>
          <Stack
            direction="row"
            justifyContent="space-between"
            alignItems="center"
          >
            <Stack direction="row" spacing={1} alignItems="center">
              <Movement size={20} />
              <Typography variant="h6" sx={{ fontWeight: 700 }}>
                Motion Detector
              </Typography>
            </Stack>
            <Chip
              size="small"
              color={isDisabled ? "default" : "info"}
              variant={isDisabled ? "outlined" : "filled"}
              label={isDisabled ? "Off" : "On"}
            />
          </Stack>

          <TextField
            select
            fullWidth
            size="small"
            label="Motion detected by"
            data-testid="detection-source-select"
            value={source ?? MOTION_OFF}
            helperText={
              isDisabled
                ? undefined
                : motionSourceHelp(source, connection, ownDetection)
            }
            onChange={(event) =>
              onChange(
                event.target.value === MOTION_OFF
                  ? {
                      ...motion,
                      engine: "none",
                      trigger_event_recording: false,
                    }
                  : applyDetectionSource(
                      motion,
                      event.target.value as DetectionSource,
                    ),
              )
            }
          >
            {sources.map((option) => (
              <MenuItem key={option} value={option}>
                {motionSourceLabel(option, connection)}
              </MenuItem>
            ))}
            <MenuItem value={MOTION_OFF}>Nothing (off)</MenuItem>
          </TextField>

          {inUse && !isDisabled ? (
            <Typography variant="body2" color="text.secondary">
              {`Right now: ${motionInUseLabel(inUse, connection)}`}
            </Typography>
          ) : null}

          {source === "tns" ? (
            <TextField
              select
              fullWidth
              size="small"
              label="Method on this PC (advanced)"
              value={motion.engine === "onvif" ? "mog2" : motion.engine}
              onChange={(event) =>
                onChange({
                  ...motion,
                  engine: event.target.value as MotionDetectorEngine,
                })
              }
            >
              {PC_METHOD_OPTIONS.map((option) => (
                <MenuItem key={option.value} value={option.value}>
                  {option.label}
                </MenuItem>
              ))}
            </TextField>
          ) : null}

          <FormControlLabel
            control={
              <Switch
                disabled={isDisabled}
                checked={motion.trigger_event_recording}
                onChange={(event) =>
                  onChange({
                    ...motion,
                    trigger_event_recording: event.target.checked,
                  })
                }
              />
            }
            label="Trigger Event Recording on Motion"
          />

          <Grid container spacing={2}>
            <Grid size={{ xs: 12, sm: 6 }}>
              <TextField
                fullWidth
                size="small"
                type="number"
                label="Motion Analysis FPS"
                disabled={isDisabled}
                value={motion.fps}
                slotProps={{ htmlInput: { min: 0.1, max: 30, step: 0.5 } }}
                onChange={(event) => {
                  const val = Number.parseFloat(event.target.value);
                  onChange({
                    ...motion,
                    fps: Number.isFinite(val) && val > 0 ? val : 1,
                  });
                }}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6 }}>
              <TextField
                fullWidth
                size="small"
                type="number"
                label="Max Keepalive (s)"
                disabled={isDisabled || !motion.recorder_keepalive}
                value={motion.max_recorder_keepalive}
                slotProps={{ htmlInput: { min: 0, step: 1 } }}
                onChange={(event) =>
                  onChange({
                    ...motion,
                    max_recorder_keepalive: parseNonNegInt(
                      event.target.value,
                      motion.max_recorder_keepalive,
                    ),
                  })
                }
              />
            </Grid>
          </Grid>

          <Box>
            <Stack
              direction="row"
              justifyContent="space-between"
              alignItems="center"
              sx={{ mb: 0.5 }}
            >
              <Typography variant="body2" sx={{ fontWeight: 500 }}>
                Area Sensitivity (0.01 – 1.0)
              </Typography>
              <TextField
                size="small"
                type="number"
                aria-label="Area Sensitivity Numeric"
                disabled={isDisabled}
                value={motion.area}
                sx={{ width: 100 }}
                slotProps={{ htmlInput: { min: 0.01, max: 1.0, step: 0.01 } }}
                onChange={(event) => {
                  const val = Number.parseFloat(event.target.value);
                  if (Number.isFinite(val)) {
                    onChange({
                      ...motion,
                      area: clampFloat(val, 0.01, 1.0),
                    });
                  }
                }}
              />
            </Stack>
            <Slider
              aria-label="Area Sensitivity"
              disabled={isDisabled}
              value={motion.area}
              min={0.01}
              max={1.0}
              step={0.01}
              valueLabelDisplay="auto"
              onChange={(_event, val) => {
                if (typeof val === "number") {
                  onChange({
                    ...motion,
                    area: clampFloat(val, 0.01, 1.0),
                  });
                }
              }}
            />
            <Typography variant="caption" color="text.secondary">
              Smaller values detect subtle movement; larger values require
              bigger motion areas.
            </Typography>
          </Box>

          <FormControlLabel
            control={
              <Switch
                disabled={isDisabled}
                checked={motion.recorder_keepalive}
                onChange={(event) =>
                  onChange({
                    ...motion,
                    recorder_keepalive: event.target.checked,
                  })
                }
              />
            }
            label="Recorder Keepalive (extend clip while motion continues)"
          />
        </Stack>
      </CardContent>
    </Card>
  );
}

interface RecorderTimingCardProps {
  recorder: RecorderSettingsConfig;
  onChange: (next: RecorderSettingsConfig) => void;
}

function RecorderTimingCard({ recorder, onChange }: RecorderTimingCardProps) {
  return (
    <Card variant="outlined" sx={{ borderRadius: 2, height: "100%" }}>
      <CardContent sx={{ p: 2.5 }}>
        <Stack spacing={2}>
          <Stack direction="row" spacing={1} alignItems="center">
            <Time size={20} />
            <Typography variant="h6" sx={{ fontWeight: 700 }}>
              Recorder Timing &amp; Clips
            </Typography>
          </Stack>

          <FormControlLabel
            control={
              <Switch
                checked={recorder.continuous_recording}
                onChange={(event) =>
                  onChange({
                    ...recorder,
                    continuous_recording: event.target.checked,
                  })
                }
              />
            }
            label="24/7 Continuous Recording"
          />

          <Grid container spacing={2}>
            <Grid size={{ xs: 12, sm: 4 }}>
              <TextField
                fullWidth
                size="small"
                type="number"
                label="Lookback Pre-Roll (s)"
                value={recorder.lookback}
                slotProps={{ htmlInput: { min: 0, step: 1 } }}
                helperText="Seconds buffered before event start"
                onChange={(event) =>
                  onChange({
                    ...recorder,
                    lookback: parseNonNegInt(
                      event.target.value,
                      recorder.lookback,
                    ),
                  })
                }
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 4 }}>
              <TextField
                fullWidth
                size="small"
                type="number"
                label="Idle Timeout (s)"
                value={recorder.idle_timeout}
                slotProps={{ htmlInput: { min: 0, step: 1 } }}
                helperText="Seconds recorded after triggers stop"
                onChange={(event) =>
                  onChange({
                    ...recorder,
                    idle_timeout: parseNonNegInt(
                      event.target.value,
                      recorder.idle_timeout,
                    ),
                  })
                }
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 4 }}>
              <TextField
                fullWidth
                size="small"
                type="number"
                label="Max Recording Time (s)"
                value={recorder.max_recording_time}
                slotProps={{ htmlInput: { min: 0, step: 10 } }}
                helperText="Maximum single event duration"
                onChange={(event) =>
                  onChange({
                    ...recorder,
                    max_recording_time: parseNonNegInt(
                      event.target.value,
                      recorder.max_recording_time,
                    ),
                  })
                }
              />
            </Grid>
          </Grid>

          <Divider />

          <FormControlLabel
            control={
              <Switch
                checked={recorder.create_event_clip}
                onChange={(event) =>
                  onChange({
                    ...recorder,
                    create_event_clip: event.target.checked,
                  })
                }
              />
            }
            label="Create Concatenated Event MP4 Clip"
          />
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ pl: 6, mt: -1 }}
          >
            When on, each motion/AI event also writes a playable MP4 under{" "}
            <code>event_clips/&#123;camera&#125;/&#123;date&#125;/</code>{" "}
            (stream-copy from continuous segments). Continuous 24/7 video still
            lives in <code>segments/</code>. Keep this on for on-disk event
            files that match the UI.
          </Typography>

          <FormControlLabel
            control={
              <Switch
                checked={recorder.save_thumbnail}
                onChange={(event) =>
                  onChange({
                    ...recorder,
                    save_thumbnail: event.target.checked,
                  })
                }
              />
            }
            label="Save Latest Thumbnail"
          />
        </Stack>
      </CardContent>
    </Card>
  );
}

interface YoloConfigCardProps {
  yolo: YoloConfig;
  motionEngine: MotionDetectorEngine;
  showModelAndDevice?: boolean;
  onChange: (next: YoloConfig) => void;
}

function YoloConfigCard({
  yolo,
  motionEngine,
  showModelAndDevice = true,
  onChange,
}: YoloConfigCardProps) {
  const [customModelOpen, setCustomModelOpen] = useState(false);

  const isPresetModel = YOLO_MODEL_PRESETS.includes(yolo.model_path);
  const showCustomModelInput = customModelOpen || !isPresetModel;
  const modelSelectValue = showCustomModelInput
    ? "__custom__"
    : yolo.model_path;

  return (
    <Card variant="outlined" sx={{ borderRadius: 2 }}>
      <CardContent sx={{ p: 2.5 }}>
        <Stack spacing={2}>
          <Stack
            direction={{ xs: "column", sm: "row" }}
            justifyContent="space-between"
            alignItems={{ xs: "flex-start", sm: "center" }}
            spacing={1}
          >
            <Stack
              direction="row"
              spacing={1}
              alignItems="center"
              flexWrap="wrap"
              useFlexGap
            >
              <MachineLearning size={20} />
              <Typography variant="h6" sx={{ fontWeight: 700 }}>
                AI Object Detection (YOLO)
              </Typography>
            </Stack>
            <FormControlLabel
              control={
                <Switch
                  checked={yolo.enabled}
                  onChange={(event) =>
                    onChange({
                      ...yolo,
                      enabled: event.target.checked,
                    })
                  }
                />
              }
              label={yolo.enabled ? "YOLO Enabled" : "YOLO Disabled"}
            />
          </Stack>

          <Grid container spacing={2}>
            {showModelAndDevice && (
              <>
                <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                  <TextField
                    select
                    fullWidth
                    size="small"
                    label="Model Path"
                    disabled={!yolo.enabled}
                    value={modelSelectValue}
                    onChange={(event) => {
                      const val = event.target.value;
                      if (val === "__custom__") {
                        setCustomModelOpen(true);
                      } else {
                        setCustomModelOpen(false);
                        onChange({ ...yolo, model_path: val });
                      }
                    }}
                  >
                    {YOLO_MODEL_PRESETS.map((preset) => (
                      <MenuItem key={preset} value={preset}>
                        {preset}
                      </MenuItem>
                    ))}
                    <MenuItem value="__custom__">Custom Model Path...</MenuItem>
                  </TextField>
                </Grid>

                {showCustomModelInput && (
                  <Grid size={{ xs: 12, sm: 6, md: 3 }}>
                    <TextField
                      fullWidth
                      size="small"
                      label="Custom YOLO Model Path"
                      placeholder="yolov8n.pt or C:\\models\\custom.pt"
                      disabled={!yolo.enabled}
                      value={yolo.model_path}
                      onChange={(event) =>
                        onChange({
                          ...yolo,
                          model_path: event.target.value,
                        })
                      }
                    />
                  </Grid>
                )}

                <Grid size={{ xs: 12 }}>
                  <Typography variant="caption" color="text.secondary">
                    Inference device is configured under the{" "}
                    <strong>Compute &amp; Accelerators</strong> tab.
                  </Typography>
                </Grid>
              </>
            )}

            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <TextField
                fullWidth
                size="small"
                type="number"
                label="AI Detection FPS"
                disabled={!yolo.enabled}
                value={yolo.fps}
                slotProps={{ htmlInput: { min: 0.1, max: 30, step: 0.5 } }}
                onChange={(event) => {
                  const val = Number.parseFloat(event.target.value);
                  onChange({
                    ...yolo,
                    fps: Number.isFinite(val) && val > 0 ? val : 1,
                  });
                }}
              />
            </Grid>
            <Grid size={{ xs: 12, sm: 6, md: 3 }}>
              <TextField
                select
                fullWidth
                size="small"
                label="AI Watches"
                disabled={!yolo.enabled}
                value={yolo.stream ?? "main"}
                helperText={
                  yolo.stream === "sub"
                    ? "Needs less computing power. AI pictures are small, and people far away are missed more often."
                    : "Finds more, and saves AI pictures in HD."
                }
                onChange={(event) =>
                  onChange({
                    ...yolo,
                    stream: event.target.value === "sub" ? "sub" : "main",
                  })
                }
              >
                <MenuItem value="main">HD stream (Default)</MenuItem>
                <MenuItem value="sub">Small stream</MenuItem>
              </TextField>
            </Grid>
          </Grid>

          <Stack
            direction={{ xs: "column", sm: "row" }}
            spacing={2}
            alignItems={{ xs: "flex-start", sm: "center" }}
          >
            <FormControlLabel
              control={
                <Switch
                  disabled={!yolo.enabled}
                  checked={yolo.scan_on_motion_only}
                  onChange={(event) =>
                    onChange({
                      ...yolo,
                      scan_on_motion_only: event.target.checked,
                    })
                  }
                />
              }
              label="Scan on Motion Only (saves CPU/GPU when scene is idle)"
            />
            {yolo.enabled &&
              yolo.scan_on_motion_only &&
              motionEngine === "none" && (
                <Chip
                  size="small"
                  color="warning"
                  variant="outlined"
                  label="Motion Engine is None — YOLO will scan continuously"
                />
              )}
          </Stack>

          <Divider />

          <YoloLabelsEditor
            labels={yolo.labels}
            disabled={!yolo.enabled}
            onChange={(nextLabels) =>
              onChange({
                ...yolo,
                labels: nextLabels,
              })
            }
          />
        </Stack>
      </CardContent>
    </Card>
  );
}

export default function RecordingSettings() {
  useTitle("Recording & Storage");
  const theme = useTheme();
  const toast = useToast();
  const viseron = useContext(ViseronContext);

  const settingsQuery = useRecordingSettings();
  const yoloWarmupStatusQuery = useYoloWarmupStatus(
    Boolean(settingsQuery.data),
  );
  const triggerYoloWarmup = useTriggerYoloWarmup();
  const healthQuery = useSystemHealth(false);
  const updateRecordingSettings = useUpdateRecordingSettings();
  const updatePlaybackSettings = useUpdatePlaybackSettings();
  const browseNativeDirectory = useBrowseNativeDirectory();

  const [activeTab, setActiveTab] = useState(0);
  const [selectedCameraId, setSelectedCameraId] = useState("");
  const [applyToAllCameras, setApplyToAllCameras] = useState(false);
  const [restartRequired, setRestartRequired] = useState(false);
  const [restartPending, setRestartPending] = useState(false);

  const [profileDraft, setProfileDraft] = useState<ProfileDraft | null>(null);
  const [storageDraft, setStorageDraft] =
    useState<StorageRetentionConfig | null>(null);
  const [recordingFormatDraft, setRecordingFormatDraft] =
    useState<RecordingFormat | null>(null);
  const [nativeBrowseError, setNativeBrowseError] = useState<string | null>(
    null,
  );
  const [cameraDrafts, setCameraDrafts] = useState<
    Record<string, ProfileDraft>
  >({});
  const [playbackDraft, setPlaybackDraft] = useState<PlaybackSettings | null>(
    null,
  );

  const [pickerOpen, setPickerOpen] = useState(false);

  const settings = settingsQuery.data;
  const yoloWarmupStatus = yoloWarmupStatusQuery.data ?? settings?.yolo_status;
  const prevYoloWarmupStatusRef = useRef<YoloWarmupStatus["status"] | null>(
    null,
  );

  useEffect(() => {
    const nextStatus = yoloWarmupStatus?.status;
    if (!nextStatus) return;
    const prevStatus = prevYoloWarmupStatusRef.current;
    prevYoloWarmupStatusRef.current = nextStatus;

    if (nextStatus === "warming_up" && prevStatus !== "warming_up") {
      toast.info("Warming up YOLO model...", {
        toastId: toastIds.yoloWarmup,
        autoClose: false,
      });
    } else if (prevStatus === "warming_up" && nextStatus === "ready") {
      toast.dismiss(toastIds.yoloWarmup);
      toast.success("YOLO model ready.", {
        toastId: `${toastIds.yoloWarmup}-ready`,
        autoClose: 4000,
      });
    } else if (prevStatus === "warming_up" && nextStatus === "failed") {
      toast.dismiss(toastIds.yoloWarmup);
      toast.error(
        yoloWarmupStatus.error
          ? `YOLO warmup failed: ${yoloWarmupStatus.error}`
          : "YOLO warmup failed.",
        {
          toastId: `${toastIds.yoloWarmup}-failed`,
          autoClose: 6000,
        },
      );
    }
  }, [toast, yoloWarmupStatus?.error, yoloWarmupStatus?.status]);

  const triggerWarmupIfNeeded = (
    prevEnabled: boolean,
    nextYolo: YoloConfig,
    prevModelPath?: string,
  ) => {
    const turnedOn = !prevEnabled && nextYolo.enabled;
    const modelChangedWhileOn =
      prevEnabled &&
      nextYolo.enabled &&
      typeof prevModelPath === "string" &&
      nextYolo.model_path.trim() !== "" &&
      nextYolo.model_path.trim() !== prevModelPath.trim();
    if (!turnedOn && !modelChangedWhileOn) return;
    prevYoloWarmupStatusRef.current = "warming_up";
    toast.info("Warming up YOLO model...", {
      toastId: toastIds.yoloWarmup,
      autoClose: false,
    });
    triggerYoloWarmup.mutate({
      model_path: nextYolo.model_path || settings?.yolo.model_path || null,
      device: nextYolo.device ?? settings?.yolo.device ?? null,
    });
  };
  const modes = useMemo(
    () =>
      settings?.modes && settings.modes.length > 0
        ? settings.modes
        : FALLBACK_MODES,
    [settings?.modes],
  );
  const recordingFormats =
    settings?.recording_formats && settings.recording_formats.length > 0
      ? settings.recording_formats
      : FALLBACK_RECORDING_FORMATS;

  const cameraList = useMemo(
    () => (settings ? Object.values(settings.cameras) : []),
    [settings],
  );

  const effectiveCameraId = useMemo(() => {
    if (!settings || cameraList.length === 0) return "";
    if (selectedCameraId && settings.cameras[selectedCameraId]) {
      return selectedCameraId;
    }
    return cameraList[0].identifier;
  }, [cameraList, selectedCameraId, settings]);

  const updateCameraRecording = useUpdateCameraRecording(
    effectiveCameraId || "__none__",
  );

  if (settingsQuery.isLoading && !settings) {
    return <Loading text="Loading Recording & Storage settings" />;
  }

  if (settingsQuery.isError || !settings) {
    return (
      <ErrorMessage
        text="Failed to load recording settings"
        subtext={
          settingsQuery.error?.response?.data?.error ||
          settingsQuery.error?.message
        }
      />
    );
  }

  const activeProfile = profileDraft ?? cloneProfileFromSettings(settings);
  const activeStorage =
    storageDraft ?? cloneStorageFromSettings(settings.storage);
  const serverRecordingFormat: RecordingFormat =
    settings.recording_format ?? settings.recorder.recording_format ?? "copy";
  const activeRecordingFormat: RecordingFormat =
    recordingFormatDraft ?? serverRecordingFormat;
  const selectedFormatOption =
    recordingFormats.find((opt) => opt.id === activeRecordingFormat) ??
    recordingFormats[0];
  const hasStorageTabChanges =
    Boolean(storageDraft) || recordingFormatDraft !== null;
  const activePlayback = playbackDraft ?? { ...settings.playback };

  const selectedServerCamera = effectiveCameraId
    ? settings.cameras[effectiveCameraId]
    : undefined;
  const activeCameraProfile = selectedServerCamera
    ? (cameraDrafts[effectiveCameraId] ??
      cloneProfileFromCamera(selectedServerCamera))
    : null;

  const liveGlobalMode = inferProfileMode(activeProfile, modes);
  const liveCameraMode = activeCameraProfile
    ? inferProfileMode(activeCameraProfile, modes)
    : null;
  const health = healthQuery.data;
  const isNonCudaHost =
    health !== undefined && !health.hardware?.cuda_available;
  const isGlobalNonstopAi =
    liveGlobalMode.id === "ai_yolo" ||
    liveGlobalMode.id === "continuous_ai" ||
    (activeProfile.yolo.enabled && !activeProfile.yolo.scan_on_motion_only);
  const showGlobalCpuYoloGuardrail =
    isNonCudaHost && cameraList.length > 4 && isGlobalNonstopAi;
  const isCameraNonstopAi = activeCameraProfile
    ? liveCameraMode?.id === "ai_yolo" ||
      liveCameraMode?.id === "continuous_ai" ||
      (activeCameraProfile.yolo.enabled &&
        !activeCameraProfile.yolo.scan_on_motion_only)
    : false;
  const showCameraCpuYoloGuardrail =
    isNonCudaHost && cameraList.length > 4 && isCameraNonstopAi;
  const motionAiHybridPreset = modes.find(
    (preset) => preset.id === "motion_ai_hybrid",
  );

  const handleRestartNow = async () => {
    if (!viseron.connection) {
      toast.error(
        "WebSocket is not connected. Restart TNS Surveillance from the host service manager.",
      );
      return;
    }
    setRestartPending(true);
    toast.info("Restarting TNS Surveillance...");
    try {
      await restartTns(viseron.connection);
      setRestartRequired(false);
    } catch (error) {
      toast.error(
        `Failed to restart TNS Surveillance: ${commandErrorMessage(error)}`,
      );
      setRestartPending(false);
    }
  };

  const handleSaveRecordingProfile = async () => {
    if (activeProfile.yolo.enabled && !activeProfile.yolo.model_path.trim()) {
      toast.error("YOLO Model Path cannot be empty when YOLO is enabled.");
      return;
    }
    try {
      const response = await updateRecordingSettings.mutateAsync({
        mode: liveGlobalMode.id,
        recorder: activeProfile.recorder,
        motion_detector: activeProfile.motion_detector,
        yolo: activeProfile.yolo,
        analytics: activeProfile.analytics,
        schedule: activeProfile.schedule,
        apply_to_all_cameras: applyToAllCameras,
      });
      setProfileDraft(null);
      if (applyToAllCameras) {
        setCameraDrafts({});
      }
      if (response.restart_required || response.storage_changed) {
        setRestartRequired(true);
      }
    } catch {
      // Error toast handled by useUpdateRecordingSettings
    }
  };

  const handleBrowseNativeDirectory = async () => {
    setNativeBrowseError(null);
    const initialDir = activeStorage.recorder_path.trim();
    try {
      const result = await browseNativeDirectory.mutateAsync(
        initialDir ? { initial_dir: initialDir } : {},
      );
      if (!result.supported) {
        setNativeBrowseError(
          result.error ||
            "Native OS file explorer is not available on this host. Use 'Browse Server Folders...' instead.",
        );
        return;
      }
      if (result.error) {
        setNativeBrowseError(result.error);
        return;
      }
      if (!result.cancelled && result.path) {
        setStorageDraft({
          ...activeStorage,
          recorder_path: result.path,
          snapshots_path: result.path,
          sync_snapshots_path: true,
          snapshots_same_as_recorder: true,
          writable:
            typeof result.writable === "boolean"
              ? result.writable
              : activeStorage.writable,
          disk: result.disk ?? activeStorage.disk,
        });
      }
    } catch {
      // Error toast handled by useBrowseNativeDirectory
    }
  };

  const handleSaveStorageSettings = async () => {
    const trimmedRecorderPath = activeStorage.recorder_path.trim();
    if (!trimmedRecorderPath) {
      toast.error("Recording directory path cannot be empty.");
      return;
    }
    try {
      const response = await updateRecordingSettings.mutateAsync({
        ...(recordingFormatDraft !== null
          ? { recording_format: activeRecordingFormat }
          : {}),
        storage: {
          recorder_path: trimmedRecorderPath,
          snapshots_path: trimmedRecorderPath,
          sync_snapshots_path: true,
          snapshots_same_as_recorder: true,
          continuous: activeStorage.continuous,
          events: activeStorage.events,
          snapshots: activeStorage.snapshots,
        },
      });
      setStorageDraft(null);
      setRecordingFormatDraft(null);
      if (response.restart_required || response.storage_changed) {
        setRestartRequired(true);
      }
    } catch {
      // Error toast handled by useUpdateRecordingSettings
    }
  };

  const handleSaveCameraOverride = async () => {
    if (!selectedServerCamera || !activeCameraProfile) return;
    try {
      await updateCameraRecording.mutateAsync({
        mode: liveCameraMode?.id ?? "custom",
        continuous_recording: activeCameraProfile.recorder.continuous_recording,
        lookback: activeCameraProfile.recorder.lookback,
        idle_timeout: activeCameraProfile.recorder.idle_timeout,
        max_recording_time: activeCameraProfile.recorder.max_recording_time,
        create_event_clip: activeCameraProfile.recorder.create_event_clip,
        save_thumbnail: activeCameraProfile.recorder.save_thumbnail,
        motion_detector: activeCameraProfile.motion_detector,
        yolo: {
          enabled: activeCameraProfile.yolo.enabled,
          fps: activeCameraProfile.yolo.fps,
          stream: activeCameraProfile.yolo.stream,
          scan_on_motion_only: activeCameraProfile.yolo.scan_on_motion_only,
          labels: activeCameraProfile.yolo.labels,
        },
        analytics: activeCameraProfile.analytics,
        schedule: activeCameraProfile.schedule,
      });
      setCameraDrafts((prev) => {
        const next = { ...prev };
        delete next[selectedServerCamera.identifier];
        return next;
      });
    } catch {
      // Error toast handled by useUpdateCameraRecording
    }
  };

  const handleResetCameraToDefaults = async () => {
    if (!selectedServerCamera) return;
    try {
      await updateCameraRecording.mutateAsync({
        reset_to_defaults: true,
      });
      setCameraDrafts((prev) => {
        const next = { ...prev };
        delete next[selectedServerCamera.identifier];
        return next;
      });
    } catch {
      // Error toast handled by useUpdateCameraRecording
    }
  };

  const handleSaveComputeSettings = async (
    payload: import("lib/api/recording").UpdateComputePayload,
  ) => {
    try {
      const response = await updateRecordingSettings.mutateAsync({
        compute: payload,
      });
      toast.success(
        response.restart_required
          ? "Compute settings saved. Restart may be required for some AI components."
          : "Compute settings saved.",
      );
    } catch {
      // Error toast handled by useUpdateRecordingSettings
    }
  };

  const handleSavePlaybackSettings = async () => {
    try {
      await updatePlaybackSettings.mutateAsync(activePlayback);
      setPlaybackDraft(null);
    } catch {
      // Error toast handled by useUpdatePlaybackSettings
    }
  };

  const continuousRetentionActive =
    activeStorage.continuous.enabled ||
    activeProfile.recorder.continuous_recording;
  const recorderPathChanged =
    activeStorage.recorder_path.trim() !==
    settings.storage.recorder_path.trim();

  return (
    <Container maxWidth="lg" sx={{ py: 3, px: { xs: 2, md: 3 }, pb: 8 }}>
      {/* Page Header */}
      <Stack
        direction={{ xs: "column", lg: "row" }}
        justifyContent="space-between"
        alignItems={{ xs: "flex-start", lg: "center" }}
        spacing={2}
        sx={{ mb: 3 }}
      >
        <Box sx={{ minWidth: 0 }}>
          <Stack
            direction="row"
            spacing={1.5}
            alignItems="center"
            sx={{ mb: 0.5 }}
          >
            <RecordingFilled size={26} color={theme.palette.primary.main} />
            <Typography variant="h5" sx={{ fontWeight: 800 }}>
              Recording &amp; Storage
            </Typography>
          </Stack>
          <Typography variant="body2" color="text.secondary">
            Configure recording modes (24/7, Motion, YOLO AI), storage
            directory, retention quotas, per-camera overrides, and playback
            defaults.
          </Typography>
        </Box>

        <Stack
          direction="row"
          alignItems="center"
          flexWrap="wrap"
          spacing={1}
          useFlexGap
          data-testid="recording-header-chips"
          sx={{ flexShrink: 0 }}
        >
          <Chip
            size="small"
            color={getModeChipColor(liveGlobalMode.id)}
            label={`Active Mode: ${liveGlobalMode.label}`}
            sx={{ fontWeight: 600 }}
          />
          {liveGlobalMode.id === "custom" && (
            <Chip
              size="small"
              color="warning"
              variant="outlined"
              label="Custom"
              sx={{ fontWeight: 700 }}
            />
          )}
          <Chip
            size="small"
            variant="outlined"
            icon={<Folder size={14} />}
            label={settings.storage.recorder_path}
          />
        </Stack>
      </Stack>

      {/* Actionable Restart Required Banner */}
      {restartRequired && (
        <Alert
          severity="warning"
          sx={{ mb: 3 }}
          action={
            <Button
              color="warning"
              variant="contained"
              size="small"
              startIcon={
                restartPending ? (
                  <CircularProgress size={14} color="inherit" />
                ) : (
                  <Restart size={16} />
                )
              }
              disabled={restartPending || !viseron.connection}
              onClick={handleRestartNow}
              sx={{ whiteSpace: "nowrap", fontWeight: 700 }}
            >
              {restartPending ? "Restarting..." : "Restart TNS Now"}
            </Button>
          }
        >
          <AlertTitle sx={{ fontWeight: 700 }}>Restart Required</AlertTitle>
          Storage directory or retention tier changes have been written to{" "}
          <code>config.yaml</code>. Restart TNS Surveillance for the updated
          storage paths and retention rules to take effect.
          {!viseron.connection &&
            " (WebSocket disconnected — restart TNS Surveillance manually.)"}
        </Alert>
      )}

      <Alert
        severity="info"
        variant="outlined"
        data-testid="view-first-idle-tip"
        sx={{ mb: 2.5 }}
      >
        Cameras and NVR channels stay in <strong>View-First Idle</strong>{" "}
        (&quot;Live Only&quot;) when Recording, Motion, and AI are Off. Enabling
        Recording, Motion, or AI automatically wakes those channels across
        restarts.
      </Alert>

      {/* Navigation Tabs */}
      <Box sx={{ borderBottom: 1, borderColor: "divider", mb: 3 }}>
        <Tabs
          value={activeTab}
          onChange={(_event, val: number) => setActiveTab(val)}
          variant="scrollable"
          scrollButtons="auto"
        >
          <Tab
            id="recording-tab-0"
            aria-controls="recording-tabpanel-0"
            icon={<RecordingFilled size={18} />}
            iconPosition="start"
            label={
              profileDraft
                ? "Recording Mode & Triggers *"
                : "Recording Mode & Triggers"
            }
          />
          <Tab
            id="recording-tab-1"
            aria-controls="recording-tabpanel-1"
            icon={<DataVolume size={18} />}
            iconPosition="start"
            label={
              hasStorageTabChanges
                ? "Storage Directory & Retention *"
                : "Storage Directory & Retention"
            }
          />
          <Tab
            id="recording-tab-2"
            aria-controls="recording-tabpanel-2"
            icon={<Camera size={18} />}
            iconPosition="start"
            label={`Per-Camera Overrides (${cameraList.length})`}
          />
          <Tab
            id="recording-tab-3"
            aria-controls="recording-tabpanel-3"
            icon={<PlayFilledAlt size={18} />}
            iconPosition="start"
            label={
              playbackDraft
                ? "Playback Window Settings *"
                : "Playback Window Settings"
            }
          />
          <Tab
            id="recording-tab-4"
            aria-controls="recording-tabpanel-4"
            icon={<MachineLearning size={18} />}
            iconPosition="start"
            label="Compute & Accelerators"
          />
        </Tabs>
      </Box>

      {/* TAB 0: RECORDING MODE & TRIGGERS */}
      {activeTab === 0 && (
        <Box
          id="recording-tabpanel-0"
          role="tabpanel"
          aria-labelledby="recording-tab-0"
        >
          <Stack spacing={3}>
            {/* 7 Recording Mode Preset Cards */}
            <Box>
              <Stack
                direction={{ xs: "column", sm: "row" }}
                justifyContent="space-between"
                alignItems={{ xs: "flex-start", sm: "center" }}
                spacing={1}
                sx={{ mb: 1.5 }}
              >
                <Box>
                  <Typography variant="h6" sx={{ fontWeight: 700 }}>
                    Recording Mode Presets
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    Choose a preset to configure 24/7 continuous recording,
                    motion triggers, and YOLO AI object detection together.
                  </Typography>
                </Box>
                <Stack direction="row" spacing={1} alignItems="center">
                  {liveGlobalMode.id === "custom" ? (
                    <Chip
                      color="warning"
                      size="small"
                      label="Custom"
                      sx={{ fontWeight: 700 }}
                    />
                  ) : (
                    <Chip
                      color={getModeChipColor(liveGlobalMode.id)}
                      size="small"
                      label={`Preset: ${liveGlobalMode.label}`}
                      sx={{ fontWeight: 600 }}
                    />
                  )}
                </Stack>
              </Stack>

              <Grid container spacing={1.5}>
                {modes.map((preset) => {
                  const selected = liveGlobalMode.id === preset.id;
                  return (
                    <Grid
                      key={preset.id}
                      size={{ xs: 12, sm: 6, md: 4, lg: 3 }}
                    >
                      <Card
                        variant="outlined"
                        sx={{
                          height: "100%",
                          borderRadius: 2,
                          borderWidth: selected ? 2 : 1,
                          borderColor: selected ? "primary.main" : "divider",
                          bgcolor: selected
                            ? alpha(theme.palette.primary.main, 0.06)
                            : "background.paper",
                        }}
                      >
                        <CardActionArea
                          onClick={() => {
                            const nextProfile = applyPresetToProfile(
                              activeProfile,
                              preset,
                            );
                            triggerWarmupIfNeeded(
                              activeProfile.yolo.enabled,
                              nextProfile.yolo,
                            );
                            setProfileDraft(nextProfile);
                          }}
                          sx={{
                            height: "100%",
                            display: "flex",
                            flexDirection: "column",
                            alignItems: "stretch",
                            justifyContent: "flex-start",
                          }}
                        >
                          <CardContent sx={{ p: 2, width: "100%" }}>
                            <Stack
                              direction="row"
                              justifyContent="space-between"
                              alignItems="center"
                              sx={{ mb: 1 }}
                            >
                              <Box
                                sx={{
                                  color: selected
                                    ? "primary.main"
                                    : "text.secondary",
                                }}
                              >
                                {getModeIcon(preset.id)}
                              </Box>
                              {selected && (
                                <Chip
                                  size="small"
                                  color="primary"
                                  label="Selected"
                                  sx={{ fontWeight: 700, height: 22 }}
                                />
                              )}
                            </Stack>
                            <Typography
                              variant="subtitle2"
                              sx={{ fontWeight: 700, mb: 0.5 }}
                            >
                              {preset.label}
                            </Typography>
                            <Typography
                              variant="caption"
                              color="text.secondary"
                              sx={{ display: "block", mb: 1.5 }}
                            >
                              {preset.description}
                            </Typography>
                            <Stack
                              direction="row"
                              spacing={0.5}
                              flexWrap="wrap"
                              useFlexGap
                            >
                              {preset.continuous_recording && (
                                <Chip
                                  size="small"
                                  variant="outlined"
                                  label="24/7"
                                />
                              )}
                              {preset.motion_trigger && (
                                <Chip
                                  size="small"
                                  variant="outlined"
                                  label="Motion"
                                />
                              )}
                              {preset.yolo_enabled && (
                                <Chip
                                  size="small"
                                  variant="outlined"
                                  label="YOLO AI"
                                />
                              )}
                              {!preset.continuous_recording &&
                                !preset.motion_trigger &&
                                !preset.yolo_enabled && (
                                  <Chip
                                    size="small"
                                    variant="outlined"
                                    label="Live Only"
                                  />
                                )}
                            </Stack>
                          </CardContent>
                        </CardActionArea>
                      </Card>
                    </Grid>
                  );
                })}
              </Grid>
            </Box>

            {showGlobalCpuYoloGuardrail && (
              <Alert
                severity="warning"
                data-testid="cpu-yolo-capacity-guardrail"
                action={
                  motionAiHybridPreset ? (
                    <Button
                      color="warning"
                      variant="outlined"
                      size="small"
                      onClick={() =>
                        setProfileDraft(
                          applyPresetToProfile(
                            activeProfile,
                            motionAiHybridPreset,
                          ),
                        )
                      }
                      sx={{ whiteSpace: "nowrap", fontWeight: 700 }}
                    >
                      Use Motion + AI Hybrid
                    </Button>
                  ) : undefined
                }
              >
                <AlertTitle sx={{ fontWeight: 700 }}>
                  CPU / iGPU AI Capacity Guardrail ({cameraList.length} Cameras)
                </AlertTitle>
                No NVIDIA CUDA GPU was detected on this host. Running nonstop
                un-gated YOLO across more than 4 cameras can saturate CPU cores
                and degrade Live View. Select{" "}
                <strong>Motion + AI Hybrid</strong> (
                <code>scan_on_motion_only: true</code>) with ONVIF hardware
                motion events for smooth 24/7 Live View on CPU/iGPU systems.
              </Alert>
            )}

            {/* Motion Detector & Recorder Timing Cards */}
            <Grid container spacing={3}>
              <Grid size={{ xs: 12, md: 6 }}>
                <MotionDetectorCard
                  connection="any"
                  motion={activeProfile.motion_detector}
                  onChange={(nextMotion) =>
                    setProfileDraft({
                      ...activeProfile,
                      motion_detector: nextMotion,
                    })
                  }
                />
              </Grid>
              <Grid size={{ xs: 12, md: 6 }}>
                <RecorderTimingCard
                  recorder={activeProfile.recorder}
                  onChange={(nextRecorder) =>
                    setProfileDraft({
                      ...activeProfile,
                      recorder: nextRecorder,
                    })
                  }
                />
              </Grid>
            </Grid>

            {/* AI Object Detection (YOLO) Card */}
            <YoloConfigCard
              yolo={activeProfile.yolo}
              motionEngine={activeProfile.motion_detector.engine}
              onChange={(nextYolo) => {
                triggerWarmupIfNeeded(
                  activeProfile.yolo.enabled,
                  nextYolo,
                  activeProfile.yolo.model_path,
                );
                setProfileDraft({
                  ...activeProfile,
                  yolo: nextYolo,
                });
              }}
            />

            {/* Recording Schedule */}
            <Card variant="outlined" sx={{ borderRadius: 2 }}>
              <CardContent sx={{ p: 2.5 }}>
                <Typography variant="h6" sx={{ fontWeight: 700, mb: 1.5 }}>
                  Recording Schedule
                </Typography>
                <RecordingScheduleSection
                  schedule={activeProfile.schedule}
                  continuousEnabled={
                    activeProfile.recorder.continuous_recording
                  }
                  onChange={(nextSchedule) =>
                    setProfileDraft({
                      ...activeProfile,
                      schedule: nextSchedule,
                    })
                  }
                />
              </CardContent>
            </Card>

            {/* Apply Scope & Save Bar */}
            <Paper variant="outlined" sx={{ p: 2, borderRadius: 2 }}>
              <Stack
                direction={{ xs: "column", sm: "row" }}
                justifyContent="space-between"
                alignItems={{ xs: "flex-start", sm: "center" }}
                spacing={2}
              >
                <Box>
                  <FormControlLabel
                    control={
                      <Checkbox
                        checked={applyToAllCameras}
                        onChange={(event) =>
                          setApplyToAllCameras(event.target.checked)
                        }
                      />
                    }
                    label="Apply mode & triggers to all existing cameras"
                  />
                  {applyToAllCameras ? (
                    <Typography
                      variant="caption"
                      color="warning.main"
                      sx={{ display: "block", ml: 4 }}
                    >
                      Warning: Saving will overwrite per-camera mode, motion,
                      and YOLO settings on every camera. Existing per-camera
                      analytics (tripwire / trespass / people counter / LPR)
                      overrides are preserved.
                    </Typography>
                  ) : (
                    <Typography
                      variant="caption"
                      color="text.secondary"
                      sx={{ display: "block", ml: 4 }}
                    >
                      Only updates Global defaults. Existing per-camera YOLO and
                      analytics overrides remain unchanged.
                    </Typography>
                  )}
                  {activeProfile.recorder.continuous_recording &&
                    !settings.storage.continuous.enabled && (
                      <Typography
                        variant="caption"
                        color="warning.main"
                        sx={{ display: "block", ml: 4 }}
                      >
                        Enabling 24/7 Continuous recording will also enable the
                        continuous storage tier and require a TNS restart.
                      </Typography>
                    )}
                </Box>

                <Stack direction="row" spacing={1}>
                  {profileDraft && (
                    <Button
                      variant="outlined"
                      onClick={() => setProfileDraft(null)}
                      disabled={updateRecordingSettings.isPending}
                    >
                      Discard Changes
                    </Button>
                  )}
                  <Button
                    variant="contained"
                    startIcon={
                      updateRecordingSettings.isPending ? (
                        <CircularProgress size={16} color="inherit" />
                      ) : (
                        <Save size={18} />
                      )
                    }
                    disabled={updateRecordingSettings.isPending}
                    onClick={handleSaveRecordingProfile}
                  >
                    {updateRecordingSettings.isPending
                      ? "Saving..."
                      : "Save Recording Settings"}
                  </Button>
                </Stack>
              </Stack>
            </Paper>

            <SlowNetworkCard cameras={settings.cameras} />
            <AlertSettingsCard />
          </Stack>
        </Box>
      )}

      {/* TAB 1: STORAGE DIRECTORY & RETENTION */}
      {activeTab === 1 && (
        <Box
          id="recording-tabpanel-1"
          role="tabpanel"
          aria-labelledby="recording-tab-1"
        >
          <Stack spacing={3}>
            {/* Active Storage Directory Card */}
            <Card variant="outlined" sx={{ borderRadius: 2 }}>
              <CardContent sx={{ p: 2.5 }}>
                <Stack spacing={2}>
                  <Stack
                    direction={{ xs: "column", sm: "row" }}
                    justifyContent="space-between"
                    alignItems={{ xs: "flex-start", sm: "center" }}
                    spacing={1}
                  >
                    <Stack direction="row" spacing={1} alignItems="center">
                      <Folder size={20} />
                      <Typography variant="h6" sx={{ fontWeight: 700 }}>
                        Recording Storage Directory
                      </Typography>
                    </Stack>
                    <Stack direction="row" spacing={1}>
                      {recorderPathChanged ? (
                        <Chip
                          size="small"
                          color="warning"
                          icon={<WarningAlt size={14} />}
                          label="Pending Save & Restart"
                        />
                      ) : settings.storage.writable ? (
                        <Chip
                          size="small"
                          color="success"
                          icon={<CheckmarkFilled size={14} />}
                          label="Writable"
                        />
                      ) : (
                        <Chip
                          size="small"
                          color="error"
                          icon={<WarningAlt size={14} />}
                          label={
                            settings.storage.exists
                              ? "Read-Only"
                              : "Directory Missing"
                          }
                        />
                      )}
                    </Stack>
                  </Stack>

                  <Stack
                    direction={{ xs: "column", sm: "row" }}
                    spacing={1.5}
                    alignItems={{ xs: "stretch", sm: "flex-start" }}
                    data-testid="recording-directory-row"
                  >
                    <TextField
                      fullWidth
                      size="small"
                      label="Active Recording Directory"
                      value={activeStorage.recorder_path}
                      onChange={(event) =>
                        setStorageDraft({
                          ...activeStorage,
                          recorder_path: event.target.value,
                        })
                      }
                      helperText={`Currently running path: ${settings.storage.recorder_path}`}
                    />
                    <Tooltip title="Open native OS File Explorer">
                      <span>
                        <Button
                          variant="outlined"
                          data-testid="recording-browse-native-button"
                          disabled={browseNativeDirectory.isPending}
                          startIcon={
                            browseNativeDirectory.isPending ? (
                              <CircularProgress size={16} color="inherit" />
                            ) : (
                              <FolderOpen size={18} />
                            )
                          }
                          onClick={handleBrowseNativeDirectory}
                          sx={{
                            whiteSpace: "nowrap",
                            height: 40,
                            px: 2,
                            flexShrink: 0,
                            minWidth: "fit-content",
                          }}
                        >
                          {browseNativeDirectory.isPending
                            ? "Opening..."
                            : "Browse"}
                        </Button>
                      </span>
                    </Tooltip>
                    <Button
                      variant="outlined"
                      startIcon={<Folder size={18} />}
                      onClick={() => setPickerOpen(true)}
                      sx={{
                        whiteSpace: "nowrap",
                        height: 40,
                        px: 2,
                        flexShrink: 0,
                        minWidth: "fit-content",
                      }}
                    >
                      Browse Server Folders...
                    </Button>
                  </Stack>

                  {nativeBrowseError && (
                    <Alert
                      severity="warning"
                      data-testid="recording-native-browse-error"
                      onClose={() => setNativeBrowseError(null)}
                    >
                      {nativeBrowseError}
                    </Alert>
                  )}

                  {/* Disk capacity bar */}
                  <Box>
                    <Stack
                      direction="row"
                      justifyContent="space-between"
                      alignItems="center"
                      sx={{ mb: 0.5 }}
                    >
                      <Typography variant="body2" sx={{ fontWeight: 600 }}>
                        Disk Capacity
                      </Typography>
                      <Typography variant="body2" color="text.secondary">
                        {activeStorage.disk.used_gb.toFixed(1)} GB /{" "}
                        {activeStorage.disk.total_gb.toFixed(1)} GB used (
                        {activeStorage.disk.free_gb.toFixed(1)} GB free)
                      </Typography>
                    </Stack>
                    <LinearProgress
                      variant="determinate"
                      value={Math.min(
                        100,
                        Math.max(0, activeStorage.disk.percent),
                      )}
                      color={diskBarColor(activeStorage.disk.percent)}
                      sx={{ height: 8, borderRadius: 4 }}
                    />
                  </Box>

                  <Divider />

                  {/* Recording Format selector */}
                  <Stack spacing={1}>
                    <Stack
                      direction="row"
                      justifyContent="space-between"
                      alignItems="center"
                      flexWrap="wrap"
                      useFlexGap
                    >
                      <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
                        Recording Format
                      </Typography>
                      {selectedFormatOption?.codec ? (
                        <Chip
                          size="small"
                          variant="outlined"
                          label={`Codec: ${selectedFormatOption.codec}`}
                        />
                      ) : (
                        <Chip
                          size="small"
                          variant="outlined"
                          label="Zero re-encoding"
                        />
                      )}
                    </Stack>
                    <TextField
                      select
                      fullWidth
                      size="small"
                      label="Recording Format"
                      value={activeRecordingFormat}
                      onChange={(event) =>
                        setRecordingFormatDraft(
                          event.target.value as RecordingFormat,
                        )
                      }
                      helperText={`${selectedFormatOption?.description ?? ""} Format picks codec only (not Live quality). Keep Stream Copy for HD disk recordings and smooth Live. Completed hours merge into one 1-hour .mp4 (the current hour keeps rolling segments).`}
                    >
                      {recordingFormats.map((option) => (
                        <MenuItem key={option.id} value={option.id}>
                          {option.label}
                        </MenuItem>
                      ))}
                    </TextField>
                  </Stack>
                </Stack>
              </CardContent>
            </Card>

            {/* Retention & Quotas Cards */}
            <Grid container spacing={2.5}>
              {/* Continuous (24/7) Retention */}
              <Grid size={{ xs: 12, md: 4 }}>
                <Card
                  variant="outlined"
                  sx={{
                    height: "100%",
                    borderRadius: 2,
                    borderWidth: continuousRetentionActive ? 2 : 1,
                    borderColor: continuousRetentionActive
                      ? "primary.main"
                      : "divider",
                    bgcolor: continuousRetentionActive
                      ? alpha(theme.palette.primary.main, 0.04)
                      : "background.paper",
                  }}
                >
                  <CardContent sx={{ p: 2.5 }}>
                    <Stack spacing={2}>
                      <Stack
                        direction="row"
                        justifyContent="space-between"
                        alignItems="center"
                      >
                        <Typography
                          variant="subtitle1"
                          sx={{ fontWeight: 700 }}
                        >
                          Continuous (24/7) Retention
                        </Typography>
                        <Chip
                          size="small"
                          color={
                            activeStorage.continuous.enabled
                              ? "primary"
                              : "default"
                          }
                          variant={
                            activeStorage.continuous.enabled
                              ? "filled"
                              : "outlined"
                          }
                          label={
                            activeStorage.continuous.enabled
                              ? "Active"
                              : "Inactive"
                          }
                        />
                      </Stack>

                      <FormControlLabel
                        control={
                          <Switch
                            checked={activeStorage.continuous.enabled}
                            onChange={(event) => {
                              const nextEnabled = event.target.checked;
                              setStorageDraft({
                                ...activeStorage,
                                continuous: {
                                  ...activeStorage.continuous,
                                  enabled: nextEnabled,
                                  max_age_days:
                                    nextEnabled &&
                                    activeStorage.continuous.max_age_days ===
                                      0 &&
                                    activeStorage.continuous.max_age_hours ===
                                      0 &&
                                    activeStorage.continuous.max_size_gb === 0
                                      ? 7
                                      : activeStorage.continuous.max_age_days,
                                },
                              });
                            }}
                          />
                        }
                        label="Enable Continuous Tier"
                      />

                      <TextField
                        fullWidth
                        size="small"
                        type="number"
                        label="Max Age (Days)"
                        value={activeStorage.continuous.max_age_days}
                        slotProps={{ htmlInput: { min: 0, step: 1 } }}
                        onChange={(event) => {
                          const days = parseNonNegInt(
                            event.target.value,
                            activeStorage.continuous.max_age_days,
                          );
                          setStorageDraft({
                            ...activeStorage,
                            continuous: {
                              ...activeStorage.continuous,
                              enabled:
                                days > 0 ||
                                activeStorage.continuous.max_age_hours > 0 ||
                                activeStorage.continuous.max_size_gb > 0
                                  ? true
                                  : activeStorage.continuous.enabled,
                              max_age_days: days,
                            },
                          });
                        }}
                      />

                      <TextField
                        fullWidth
                        size="small"
                        type="number"
                        label="Max Age (Hours)"
                        value={activeStorage.continuous.max_age_hours}
                        slotProps={{ htmlInput: { min: 0, max: 23, step: 1 } }}
                        onChange={(event) => {
                          const hours = parseNonNegInt(
                            event.target.value,
                            activeStorage.continuous.max_age_hours,
                          );
                          setStorageDraft({
                            ...activeStorage,
                            continuous: {
                              ...activeStorage.continuous,
                              enabled:
                                hours > 0 ||
                                activeStorage.continuous.max_age_days > 0 ||
                                activeStorage.continuous.max_size_gb > 0
                                  ? true
                                  : activeStorage.continuous.enabled,
                              max_age_hours: hours,
                            },
                          });
                        }}
                      />

                      <TextField
                        fullWidth
                        size="small"
                        type="number"
                        label="Max Size (GB)"
                        value={activeStorage.continuous.max_size_gb}
                        slotProps={{ htmlInput: { min: 0, step: 1 } }}
                        helperText="Set to 0 to disable size cap"
                        onChange={(event) => {
                          const gb = parseNonNegFloat(
                            event.target.value,
                            activeStorage.continuous.max_size_gb,
                          );
                          setStorageDraft({
                            ...activeStorage,
                            continuous: {
                              ...activeStorage.continuous,
                              enabled:
                                gb > 0 ||
                                activeStorage.continuous.max_age_days > 0 ||
                                activeStorage.continuous.max_age_hours > 0
                                  ? true
                                  : activeStorage.continuous.enabled,
                              max_size_gb: gb,
                            },
                          });
                        }}
                      />
                    </Stack>
                  </CardContent>
                </Card>
              </Grid>

              {/* Event Recordings Retention */}
              <Grid size={{ xs: 12, md: 4 }}>
                <Card
                  variant="outlined"
                  sx={{ height: "100%", borderRadius: 2 }}
                >
                  <CardContent sx={{ p: 2.5 }}>
                    <Stack spacing={2}>
                      <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
                        Event Recordings Retention
                      </Typography>

                      <TextField
                        fullWidth
                        size="small"
                        type="number"
                        label="Max Age (Days)"
                        value={activeStorage.events.max_age_days}
                        slotProps={{ htmlInput: { min: 0, step: 1 } }}
                        onChange={(event) =>
                          setStorageDraft({
                            ...activeStorage,
                            events: {
                              ...activeStorage.events,
                              max_age_days: parseNonNegInt(
                                event.target.value,
                                activeStorage.events.max_age_days,
                              ),
                            },
                          })
                        }
                      />

                      <TextField
                        fullWidth
                        size="small"
                        type="number"
                        label="Max Age (Hours)"
                        value={activeStorage.events.max_age_hours}
                        slotProps={{ htmlInput: { min: 0, max: 23, step: 1 } }}
                        onChange={(event) =>
                          setStorageDraft({
                            ...activeStorage,
                            events: {
                              ...activeStorage.events,
                              max_age_hours: parseNonNegInt(
                                event.target.value,
                                activeStorage.events.max_age_hours,
                              ),
                            },
                          })
                        }
                      />

                      <TextField
                        fullWidth
                        size="small"
                        type="number"
                        label="Max Size (GB)"
                        value={activeStorage.events.max_size_gb}
                        slotProps={{ htmlInput: { min: 0, step: 1 } }}
                        helperText="0 defaults to 7 days if age is also 0"
                        onChange={(event) =>
                          setStorageDraft({
                            ...activeStorage,
                            events: {
                              ...activeStorage.events,
                              max_size_gb: parseNonNegFloat(
                                event.target.value,
                                activeStorage.events.max_size_gb,
                              ),
                            },
                          })
                        }
                      />
                    </Stack>
                  </CardContent>
                </Card>
              </Grid>

              {/* Snapshots Retention */}
              <Grid size={{ xs: 12, md: 4 }}>
                <Card
                  variant="outlined"
                  sx={{ height: "100%", borderRadius: 2 }}
                >
                  <CardContent sx={{ p: 2.5 }}>
                    <Stack spacing={2}>
                      <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
                        Snapshots Retention
                      </Typography>

                      <TextField
                        fullWidth
                        size="small"
                        type="number"
                        label="Max Age (Days)"
                        value={activeStorage.snapshots.max_age_days}
                        slotProps={{ htmlInput: { min: 0, step: 1 } }}
                        onChange={(event) =>
                          setStorageDraft({
                            ...activeStorage,
                            snapshots: {
                              ...activeStorage.snapshots,
                              max_age_days: parseNonNegInt(
                                event.target.value,
                                activeStorage.snapshots.max_age_days,
                              ),
                            },
                          })
                        }
                      />

                      <TextField
                        fullWidth
                        size="small"
                        type="number"
                        label="Max Size (GB)"
                        value={activeStorage.snapshots.max_size_gb}
                        slotProps={{ htmlInput: { min: 0, step: 0.5 } }}
                        helperText="0 defaults to 7 days if age is also 0"
                        onChange={(event) =>
                          setStorageDraft({
                            ...activeStorage,
                            snapshots: {
                              ...activeStorage.snapshots,
                              max_size_gb: parseNonNegFloat(
                                event.target.value,
                                activeStorage.snapshots.max_size_gb,
                              ),
                            },
                          })
                        }
                      />
                    </Stack>
                  </CardContent>
                </Card>
              </Grid>
            </Grid>

            {/* Storage Save Bar */}
            <Paper variant="outlined" sx={{ p: 2, borderRadius: 2 }}>
              <Stack
                direction={{ xs: "column", sm: "row" }}
                justifyContent="space-between"
                alignItems={{ xs: "flex-start", sm: "center" }}
                spacing={2}
              >
                <Typography variant="body2" color="text.secondary">
                  Storage directory and retention tier changes update{" "}
                  <code>config.yaml</code> and require restarting TNS.
                </Typography>

                <Stack direction="row" spacing={1}>
                  {hasStorageTabChanges && (
                    <Button
                      variant="outlined"
                      onClick={() => {
                        setStorageDraft(null);
                        setRecordingFormatDraft(null);
                      }}
                      disabled={updateRecordingSettings.isPending}
                    >
                      Discard Changes
                    </Button>
                  )}
                  <Button
                    variant="contained"
                    startIcon={
                      updateRecordingSettings.isPending ? (
                        <CircularProgress size={16} color="inherit" />
                      ) : (
                        <Save size={18} />
                      )
                    }
                    disabled={updateRecordingSettings.isPending}
                    onClick={handleSaveStorageSettings}
                  >
                    {updateRecordingSettings.isPending
                      ? "Saving..."
                      : "Save Storage & Retention"}
                  </Button>
                </Stack>
              </Stack>
            </Paper>
          </Stack>
        </Box>
      )}

      {/* TAB 2: PER-CAMERA OVERRIDES */}
      {activeTab === 2 && (
        <Box
          id="recording-tabpanel-2"
          role="tabpanel"
          aria-labelledby="recording-tab-2"
        >
          {cameraList.length === 0 ? (
            <Alert severity="info">
              No cameras are currently configured in <code>config.yaml</code>.
              Add cameras on the Cameras page to configure per-camera recording
              overrides.
            </Alert>
          ) : (
            selectedServerCamera &&
            activeCameraProfile && (
              <Stack spacing={3}>
                {/* Camera Selector + Quick Mode Badges */}
                <Card variant="outlined" sx={{ borderRadius: 2 }}>
                  <CardContent sx={{ p: 2.5 }}>
                    <Stack spacing={2}>
                      <Stack
                        direction={{ xs: "column", sm: "row" }}
                        spacing={2}
                        alignItems={{ xs: "stretch", sm: "flex-start" }}
                      >
                        <TextField
                          select
                          fullWidth
                          size="small"
                          label="Select Camera"
                          value={effectiveCameraId}
                          onChange={(event) =>
                            setSelectedCameraId(event.target.value)
                          }
                          sx={{ flex: 1, minWidth: 0 }}
                        >
                          {cameraList.map((cam) => (
                            <MenuItem
                              key={cam.identifier}
                              value={cam.identifier}
                            >
                              {cam.name} ({cam.mode_label})
                            </MenuItem>
                          ))}
                        </TextField>
                        <TextField
                          select
                          fullWidth
                          size="small"
                          label="Recording Mode Preset"
                          value={liveCameraMode?.id ?? ""}
                          onChange={(event) => {
                            const preset = modes.find(
                              (mode) => mode.id === event.target.value,
                            );
                            if (!preset) {
                              return;
                            }
                            const nextCamProfile = applyPresetToProfile(
                              activeCameraProfile,
                              preset,
                            );
                            triggerWarmupIfNeeded(
                              activeCameraProfile.yolo.enabled,
                              nextCamProfile.yolo,
                            );
                            setCameraDrafts((prev) => ({
                              ...prev,
                              [selectedServerCamera.identifier]: nextCamProfile,
                            }));
                          }}
                          sx={{ flex: 1, minWidth: 0 }}
                        >
                          {liveCameraMode?.id === "custom" && (
                            <MenuItem value="custom" disabled>
                              Custom
                            </MenuItem>
                          )}
                          {modes.map((preset) => (
                            <MenuItem key={preset.id} value={preset.id}>
                              {preset.label}
                            </MenuItem>
                          ))}
                        </TextField>
                      </Stack>

                      <Divider />

                      <Stack
                        direction={{ xs: "column", sm: "row" }}
                        justifyContent="space-between"
                        alignItems={{ xs: "flex-start", sm: "center" }}
                        spacing={1}
                      >
                        <Stack direction="row" spacing={1} alignItems="center">
                          <Typography
                            variant="subtitle1"
                            sx={{ fontWeight: 700 }}
                          >
                            {selectedServerCamera.name}
                          </Typography>
                          <Typography
                            variant="caption"
                            color="text.secondary"
                            sx={{ fontFamily: "monospace" }}
                          >
                            ({selectedServerCamera.identifier})
                          </Typography>
                          {liveCameraMode && (
                            <Chip
                              size="small"
                              color={getModeChipColor(liveCameraMode.id)}
                              label={liveCameraMode.label}
                              sx={{ fontWeight: 600 }}
                            />
                          )}
                          {selectedServerCamera.source_type && (
                            <Chip
                              size="small"
                              variant="outlined"
                              label={
                                selectedServerCamera.source_type === "nvr"
                                  ? "Via NVR"
                                  : "Direct"
                              }
                            />
                          )}
                        </Stack>
                        <Chip
                          size="small"
                          color="success"
                          variant="outlined"
                          label="Zero-restart hot reload"
                        />
                      </Stack>

                      {activeCameraProfile.recorder.continuous_recording &&
                        !settings.storage.continuous.enabled && (
                          <Alert severity="info">
                            Continuous storage retention tier is currently
                            disabled globally. Enable Continuous Retention in
                            the Storage Directory &amp; Retention tab (and
                            restart TNS) for 24/7 segments to persist on disk.
                          </Alert>
                        )}
                      {showCameraCpuYoloGuardrail && (
                        <Alert
                          severity="warning"
                          data-testid="camera-cpu-yolo-capacity-guardrail"
                          action={
                            motionAiHybridPreset ? (
                              <Button
                                color="warning"
                                variant="outlined"
                                size="small"
                                onClick={() => {
                                  const nextCamProfile = applyPresetToProfile(
                                    activeCameraProfile,
                                    motionAiHybridPreset,
                                  );
                                  triggerWarmupIfNeeded(
                                    activeCameraProfile.yolo.enabled,
                                    nextCamProfile.yolo,
                                  );
                                  setCameraDrafts((prev) => ({
                                    ...prev,
                                    [selectedServerCamera.identifier]:
                                      nextCamProfile,
                                  }));
                                }}
                                sx={{ whiteSpace: "nowrap", fontWeight: 700 }}
                              >
                                Use Motion + AI Hybrid
                              </Button>
                            ) : undefined
                          }
                        >
                          <AlertTitle sx={{ fontWeight: 700 }}>
                            CPU / iGPU AI Capacity Guardrail (
                            {cameraList.length} Cameras)
                          </AlertTitle>
                          No NVIDIA CUDA GPU was detected on this host. Running
                          nonstop un-gated YOLO across more than 4 cameras can
                          saturate CPU cores. Switch to{" "}
                          <strong>Motion + AI Hybrid</strong> (
                          <code>scan_on_motion_only: true</code>) for smooth
                          24/7 Live View on CPU/iGPU systems.
                        </Alert>
                      )}
                    </Stack>
                  </CardContent>
                </Card>

                {/* Camera Motion & Timing */}
                <Grid container spacing={3}>
                  <Grid size={{ xs: 12, md: 6 }}>
                    <MotionDetectorCard
                      connection={toMotionConnection(
                        selectedServerCamera.source_type,
                      )}
                      ownDetection={
                        selectedServerCamera.detection_source_available ?? true
                      }
                      inUse={selectedServerCamera.motion_in_use}
                      motion={activeCameraProfile.motion_detector}
                      onChange={(nextMotion) =>
                        setCameraDrafts((prev) => ({
                          ...prev,
                          [selectedServerCamera.identifier]: {
                            ...activeCameraProfile,
                            motion_detector: nextMotion,
                          },
                        }))
                      }
                    />
                  </Grid>
                  <Grid size={{ xs: 12, md: 6 }}>
                    <RecorderTimingCard
                      recorder={activeCameraProfile.recorder}
                      onChange={(nextRecorder) =>
                        setCameraDrafts((prev) => ({
                          ...prev,
                          [selectedServerCamera.identifier]: {
                            ...activeCameraProfile,
                            recorder: nextRecorder,
                          },
                        }))
                      }
                    />
                  </Grid>
                </Grid>

                {/* Camera YOLO Override */}
                <YoloConfigCard
                  yolo={activeCameraProfile.yolo}
                  motionEngine={activeCameraProfile.motion_detector.engine}
                  showModelAndDevice={false}
                  onChange={(nextYolo) => {
                    triggerWarmupIfNeeded(
                      activeCameraProfile.yolo.enabled,
                      nextYolo,
                    );
                    setCameraDrafts((prev) => ({
                      ...prev,
                      [selectedServerCamera.identifier]: {
                        ...activeCameraProfile,
                        yolo: nextYolo,
                      },
                    }));
                  }}
                />

                <AnalyticsConfigCard
                  analytics={activeCameraProfile.analytics}
                  cameraIdentifier={selectedServerCamera.identifier}
                  detectionFps={
                    activeCameraProfile.yolo.enabled
                      ? activeCameraProfile.yolo.fps
                      : null
                  }
                  onChange={(nextAnalytics) => {
                    const needsYolo =
                      Boolean(nextAnalytics.trespass.enabled) ||
                      Boolean(nextAnalytics.people_counter.enabled) ||
                      Boolean(nextAnalytics.lpr.enabled);
                    if (needsYolo) {
                      triggerWarmupIfNeeded(activeCameraProfile.yolo.enabled, {
                        ...activeCameraProfile.yolo,
                        enabled: true,
                      });
                    }
                    setCameraDrafts((prev) => ({
                      ...prev,
                      [selectedServerCamera.identifier]: {
                        ...activeCameraProfile,
                        analytics: nextAnalytics,
                      },
                    }));
                  }}
                />

                {/* Camera Schedule Override */}
                <Card variant="outlined" sx={{ borderRadius: 2 }}>
                  <CardContent sx={{ p: 2.5 }}>
                    <Typography variant="h6" sx={{ fontWeight: 700, mb: 1.5 }}>
                      Camera Recording Schedule
                    </Typography>
                    <RecordingScheduleSection
                      schedule={activeCameraProfile.schedule}
                      continuousEnabled={
                        activeCameraProfile.recorder.continuous_recording
                      }
                      onChange={(nextSchedule) =>
                        setCameraDrafts((prev) => ({
                          ...prev,
                          [selectedServerCamera.identifier]: {
                            ...activeCameraProfile,
                            schedule: nextSchedule,
                          },
                        }))
                      }
                    />
                  </CardContent>
                </Card>

                {/* Camera Save / Reset Bar */}
                <Paper variant="outlined" sx={{ p: 2, borderRadius: 2 }}>
                  <Stack
                    direction={{ xs: "column", sm: "row" }}
                    justifyContent="space-between"
                    alignItems={{ xs: "flex-start", sm: "center" }}
                    spacing={2}
                  >
                    <Button
                      variant="outlined"
                      color="secondary"
                      startIcon={<Reset size={16} />}
                      disabled={updateCameraRecording.isPending}
                      onClick={handleResetCameraToDefaults}
                    >
                      Reset to Global Defaults
                    </Button>

                    <Stack direction="row" spacing={1}>
                      {cameraDrafts[selectedServerCamera.identifier] && (
                        <Button
                          variant="outlined"
                          disabled={updateCameraRecording.isPending}
                          onClick={() =>
                            setCameraDrafts((prev) => {
                              const next = { ...prev };
                              delete next[selectedServerCamera.identifier];
                              return next;
                            })
                          }
                        >
                          Discard Changes
                        </Button>
                      )}
                      <Button
                        variant="contained"
                        startIcon={
                          updateCameraRecording.isPending ? (
                            <CircularProgress size={16} color="inherit" />
                          ) : (
                            <Save size={18} />
                          )
                        }
                        disabled={updateCameraRecording.isPending}
                        onClick={handleSaveCameraOverride}
                      >
                        {updateCameraRecording.isPending
                          ? "Saving..."
                          : "Save Camera Override"}
                      </Button>
                    </Stack>
                  </Stack>
                </Paper>
              </Stack>
            )
          )}
        </Box>
      )}

      {/* TAB 3: PLAYBACK WINDOW SETTINGS */}
      {activeTab === 3 && (
        <Box
          id="recording-tabpanel-3"
          role="tabpanel"
          aria-labelledby="recording-tab-3"
        >
          <Grid container spacing={3}>
            <Grid size={{ xs: 12, md: 8 }}>
              <Card variant="outlined" sx={{ borderRadius: 2 }}>
                <CardContent sx={{ p: 2.5 }}>
                  <Stack spacing={2.5}>
                    <Stack direction="row" spacing={1} alignItems="center">
                      <PlayFilledAlt size={20} />
                      <Typography variant="h6" sx={{ fontWeight: 700 }}>
                        Playback Window Preferences
                      </Typography>
                    </Stack>

                    <Grid container spacing={2}>
                      <Grid size={{ xs: 12, sm: 6 }}>
                        <TextField
                          select
                          fullWidth
                          size="small"
                          label="Default Events Window Tab"
                          value={activePlayback.default_tab}
                          onChange={(event) =>
                            setPlaybackDraft({
                              ...activePlayback,
                              default_tab: event.target.value as PlaybackTab,
                            })
                          }
                        >
                          <MenuItem value="events">Events List</MenuItem>
                          <MenuItem value="timeline">24h Timeline</MenuItem>
                        </TextField>
                      </Grid>

                      <Grid size={{ xs: 12, sm: 6 }}>
                        <TextField
                          select
                          fullWidth
                          size="small"
                          label="Default Playback Speed"
                          value={activePlayback.default_playback_speed}
                          onChange={(event) =>
                            setPlaybackDraft({
                              ...activePlayback,
                              default_playback_speed: Number(
                                event.target.value,
                              ) as PlaybackSpeed,
                            })
                          }
                        >
                          {PLAYBACK_SPEED_OPTIONS.map((opt) => (
                            <MenuItem key={opt.value} value={opt.value}>
                              {opt.label}
                            </MenuItem>
                          ))}
                        </TextField>
                      </Grid>
                    </Grid>

                    <Divider />

                    <FormControlLabel
                      control={
                        <Switch
                          checked={activePlayback.lookback_adjust}
                          onChange={(event) =>
                            setPlaybackDraft({
                              ...activePlayback,
                              lookback_adjust: event.target.checked,
                            })
                          }
                        />
                      }
                      label="Adjust for Lookback by Default"
                    />

                    <FormControlLabel
                      control={
                        <Switch
                          checked={activePlayback.group_cameras}
                          onChange={(event) =>
                            setPlaybackDraft({
                              ...activePlayback,
                              group_cameras: event.target.checked,
                            })
                          }
                        />
                      }
                      label="Group Nearby Cameras by Default"
                    />

                    <FormControlLabel
                      control={
                        <Switch
                          checked={activePlayback.show_mode_banner}
                          onChange={(event) =>
                            setPlaybackDraft({
                              ...activePlayback,
                              show_mode_banner: event.target.checked,
                            })
                          }
                        />
                      }
                      label="Show Active Mode & Retention Banner on Playback Pages"
                    />

                    <TextField
                      type="number"
                      size="small"
                      label="Max analytics snapshots per view"
                      value={activePlayback.max_analytics_snapshots ?? 500}
                      onChange={(event) => {
                        const raw = event.target.value;
                        const parsed = Number.parseInt(raw, 10);
                        setPlaybackDraft({
                          ...activePlayback,
                          max_analytics_snapshots:
                            Number.isFinite(parsed) && parsed >= 1 ? parsed : 1,
                        });
                      }}
                      inputProps={{ min: 1, step: 1 }}
                      helperText="Maximum annotated snapshots loaded in Recordings → Snapshots (positive integer, no fixed cap)."
                      sx={{ maxWidth: 320 }}
                      data-testid="max-analytics-snapshots-input"
                    />

                    <Stack
                      direction={{ xs: "column", sm: "row" }}
                      justifyContent="flex-end"
                      spacing={1}
                    >
                      {playbackDraft && (
                        <Button
                          variant="outlined"
                          onClick={() => setPlaybackDraft(null)}
                          disabled={updatePlaybackSettings.isPending}
                        >
                          Discard Changes
                        </Button>
                      )}
                      <Button
                        variant="contained"
                        startIcon={
                          updatePlaybackSettings.isPending ? (
                            <CircularProgress size={16} color="inherit" />
                          ) : (
                            <Save size={18} />
                          )
                        }
                        disabled={updatePlaybackSettings.isPending}
                        onClick={handleSavePlaybackSettings}
                      >
                        {updatePlaybackSettings.isPending
                          ? "Saving..."
                          : "Save Playback Settings"}
                      </Button>
                    </Stack>
                  </Stack>
                </CardContent>
              </Card>
            </Grid>

            <Grid size={{ xs: 12, md: 4 }}>
              <Card variant="outlined" sx={{ borderRadius: 2 }}>
                <CardContent sx={{ p: 2.5 }}>
                  <Stack spacing={2}>
                    <Typography variant="h6" sx={{ fontWeight: 700 }}>
                      Quick Playback Links
                    </Typography>
                    <Typography variant="body2" color="text.secondary">
                      Playback preferences take effect immediately without
                      restarting TNS. Jump directly to playback windows to test
                      your defaults:
                    </Typography>
                    <Button
                      component={Link}
                      to="/recordings"
                      variant="outlined"
                      endIcon={<Launch size={16} />}
                      fullWidth
                    >
                      Open Recordings
                    </Button>
                    <Button
                      component={Link}
                      to="/events"
                      variant="outlined"
                      endIcon={<Launch size={16} />}
                      fullWidth
                    >
                      Open Events &amp; Timeline
                    </Button>
                  </Stack>
                </CardContent>
              </Card>
            </Grid>
          </Grid>
        </Box>
      )}

      {/* TAB 4: COMPUTE & ACCELERATORS */}
      {activeTab === 4 && (
        <Box
          id="recording-tabpanel-4"
          role="tabpanel"
          aria-labelledby="recording-tab-4"
        >
          <ComputeAcceleratorsPanel
            inventory={settings.compute}
            saving={updateRecordingSettings.isPending}
            onSave={handleSaveComputeSettings}
          />
        </Box>
      )}

      {/* Server Directory Picker Dialog */}
      <DirectoryPickerDialog
        open={pickerOpen}
        initialPath={activeStorage.recorder_path}
        onClose={() => setPickerOpen(false)}
        onSelect={(selectedPath) => {
          setStorageDraft({
            ...activeStorage,
            recorder_path: selectedPath,
            snapshots_path: selectedPath,
            sync_snapshots_path: true,
            snapshots_same_as_recorder: true,
          });
          setPickerOpen(false);
        }}
      />
    </Container>
  );
}
