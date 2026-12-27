import Alert, { type AlertColor } from "@mui/material/Alert";
import AlertTitle from "@mui/material/AlertTitle";
import Button from "@mui/material/Button";
import type { SxProps, Theme } from "@mui/material/styles";
import { useState } from "react";
import { Link } from "react-router-dom";

import { useAuthContext } from "context/AuthContext";
import { useCamerasAll } from "lib/api/cameras";
import {
  type RecordingQuality,
  type VideoLossCause,
  useRecordingQuality,
} from "lib/api/recordingQuality";
import { namedCameras } from "lib/helpers/cameraNames";

const ADVICE: Record<VideoLossCause, { reason: string; advice: string }> = {
  camera: {
    reason: "Other cameras are fine, so the problem is at this camera.",
    advice: "Check its cable, Wi-Fi signal and power.",
  },
  camera_or_network: {
    reason: "It is either the camera or the network of this PC.",
    advice: "Check the camera's cable, and connect this PC with a cable.",
  },
  host: {
    reason:
      "All affected cameras come from one recorder. Other cameras are fine.",
    advice: "Check the recorder and its network cable.",
  },
  host_or_network: {
    reason: "It is either the recorder or the network of this PC.",
    advice:
      "Check the recorder's cable, and connect this PC with a cable instead of Wi-Fi.",
  },
  network: {
    reason:
      "Cameras in different places are affected, so the network of this PC is probably too slow.",
    advice:
      "Connect this PC with a cable instead of Wi-Fi, or lower the bitrate of the cameras.",
  },
  wifi_interrupted: {
    reason: "The Wi-Fi of this PC is interrupted again and again.",
    advice:
      "This happens when a program searches for devices. Close windows for wireless displays, printers or phones, or connect this PC with a cable.",
  },
  behind_router: {
    reason:
      "Cameras in different places are affected, but the connection of this PC to the router is fine.",
    advice:
      "Check the network switches and cables between the router and them.",
  },
  cpu: {
    reason: "This PC is overloaded.",
    advice:
      "Close other programs, or turn off object detection on some cameras.",
  },
  saving: {
    reason: "The video arrives, but this PC can not save it.",
    advice: "Check the free space and the folder for recordings.",
  },
};

type Topic = VideoLossCause | "sub_stream" | "late";

/** The cause of lost video, or that some recordings have less detail instead. */
function topicOf(quality: RecordingQuality): Topic | null {
  if (quality.poor?.length && quality.cause) {
    return quality.cause;
  }
  if (quality.on_sub_stream?.length) {
    return "sub_stream";
  }
  return quality.late?.length ? "late" : null;
}

const camerasAre = (names: string[]) =>
  `${namedCameras(names)} ${names.length === 1 ? "is" : "are"}`;

function describe(
  topic: Topic,
  {
    poor,
    reconnecting = [],
    late = [],
    on_sub_stream: switched = [],
    hosts = [],
  }: RecordingQuality,
): { severity: AlertColor; title: string; text: string } {
  if (topic === "late") {
    return {
      severity: "info",
      title: `Video of ${namedCameras(late)} arrives late`,
      text: "Nothing is lost in the recordings, but live view can stand still for some seconds.",
    };
  }
  if (topic === "sub_stream") {
    return {
      severity: "info",
      title: `${camerasAre(switched)} recording the sub stream`,
      text: "The network was too slow for full quality. TNS tries it again after some good minutes.",
    };
  }
  const notSaved = topic === "saving";
  const sentences = [
    !notSaved &&
      (reconnecting.length > 0
        ? `The connection to ${namedCameras(reconnecting)} breaks. Live view can freeze and recordings have gaps.`
        : "Pictures get lost on the way. Live view can freeze and recordings have gaps."),
    ADVICE[topic].reason,
    ADVICE[topic].advice,
    switched.length > 0 &&
      `${camerasAre(switched)} recording the sub stream until the network recovers.`,
    hosts.length > 0 && `Affected: ${hosts.join(", ")}.`,
  ];
  return {
    severity: notSaved ? "error" : "warning",
    title: `${camerasAre(poor)} ${notSaved ? "not being recorded" : "losing video"}`,
    text: sentences.filter(Boolean).join(" "),
  };
}

function VideoLossAlert({
  quality,
  hint,
  link,
  onClose,
  sx,
}: {
  quality: RecordingQuality;
  hint?: string;
  link?: { to: string; label: string };
  onClose?: () => void;
  sx?: SxProps<Theme>;
}) {
  const { combinedData } = useCamerasAll();
  const topic = topicOf(quality);
  if (!topic) {
    return null;
  }
  const nameOf = (identifier: string) =>
    combinedData[identifier]?.name ?? identifier;
  const { severity, title, text } = describe(topic, {
    ...quality,
    poor: quality.poor.map(nameOf),
    on_sub_stream: quality.on_sub_stream?.map(nameOf),
    reconnecting: quality.reconnecting?.map(nameOf),
    late: quality.late?.map(nameOf),
  });
  return (
    <Alert
      severity={severity}
      variant="outlined"
      onClose={onClose}
      sx={sx}
      data-testid="video-loss-alert"
    >
      <AlertTitle sx={{ mb: 0.25 }}>{title}</AlertTitle>
      {text}
      {hint && severity === "warning" ? ` ${hint}` : null}
      {link ? (
        <Button
          component={Link}
          to={link.to}
          size="small"
          color="inherit"
          sx={{ ml: 1, py: 0, textDecoration: "underline" }}
        >
          {link.label}
        </Button>
      ) : null}
    </Alert>
  );
}

/** Warning on pages where people watch video. Closing it lasts until the topic changes. */
export function VideoLossBanner({
  hint,
  sx,
}: {
  /** What helps on this page. Only shown while video gets lost on its way to TNS. */
  hint?: string;
  sx?: SxProps<Theme>;
}) {
  const { auth, user } = useAuthContext();
  const { data } = useRecordingQuality();
  const [closedTopic, setClosedTopic] = useState<Topic | null>(null);

  const topic = data ? topicOf(data) : null;
  if (!data || !topic || topic === closedTopic) {
    return null;
  }
  return (
    <VideoLossAlert
      quality={data}
      hint={hint}
      link={
        !auth.enabled || user?.role === "admin"
          ? { to: "/settings/health", label: "Details" }
          : undefined
      }
      onClose={() => setClosedTopic(topic)}
      sx={sx}
    />
  );
}

export { VideoLossAlert };
