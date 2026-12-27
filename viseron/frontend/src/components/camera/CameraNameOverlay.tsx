import { CircleFill, VideoOff } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { SxProps, Theme } from "@mui/material/styles";

import {
  CameraNotificationsButton,
  pausedUntilText,
} from "components/camera/NotificationsPause";
import { useAuthContext } from "context/AuthContext";
import { useCamera } from "lib/api/camera";
import {
  type RecordingProblem,
  useRecordingProblem,
} from "lib/api/recordingQuality";
import * as types from "lib/types";

type CameraNameOverlayProps = {
  camera_identifier: string;
  extraStatusText?: string;
  /** Shown when pointing at that text, which gets a dotted line then. */
  extraStatusHint?: string | null;
  notificationsPause?: boolean;
  /** When true, omit Recording label and red rec dot (Live grid). */
  hideRecordingStatus?: boolean;
};

const overlayStyles: SxProps<Theme> = {
  position: "absolute",
  zIndex: 3,
  right: "0px",
  top: "0px",
  margin: "5px",
  padding: "2px 6px",
  borderRadius: 1,
  backgroundColor: "rgba(0, 0, 0, 0.55)",
  fontSize: "0.7rem",
  pointerEvents: "none",
  userSelect: "none",
};

const cameraNameStyles: SxProps<Theme> = {
  textShadow: "rgba(0, 0, 0, 0.88) 0px 0px 4px",
  color: "white",
};

const PROBLEM_LABELS: Record<NonNullable<RecordingProblem>, string> = {
  losing: "Losing video",
  not_saved: "Not recorded",
  sub_stream: "Recording sub stream",
};

function StatusIcon({
  camera,
  hideRecordingStatus,
}: {
  camera: types.Camera;
  hideRecordingStatus: boolean;
}) {
  const showRec = !hideRecordingStatus && camera.is_recording;
  return camera.is_on ? (
    <CircleFill
      size={12}
      style={{
        color: showRec ? "red" : camera.connected ? "green" : "gray",
        marginLeft: "4px",
      }}
    />
  ) : (
    <VideoOff
      size={12}
      style={{
        color: "white",
        marginLeft: "4px",
      }}
    />
  );
}

export function CameraNameOverlay({
  camera_identifier,
  extraStatusText,
  extraStatusHint,
  notificationsPause = false,
  hideRecordingStatus = false,
}: CameraNameOverlayProps) {
  const { auth, user } = useAuthContext();
  const cameraQuery = useCamera(camera_identifier);
  const problem = useRecordingProblem(camera_identifier);
  if (!cameraQuery.data) {
    return null;
  }
  const camera = cameraQuery.data;

  let statusText = null;
  if (camera.failed) {
    statusText = "Camera error";
  } else if (!hideRecordingStatus && camera.is_recording) {
    statusText = "Recording";
  } else if (!camera.is_on) {
    statusText = "Camera is off";
  } else if (!camera.connected) {
    statusText = "Disconnected";
  } else {
    statusText = null;
  }

  return (
    <Box
      sx={{
        ...overlayStyles,
        // Above the controls, or nobody can point at the text
        ...(extraStatusHint ? { zIndex: 901 } : null),
      }}
    >
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "flex-end",
        }}
      >
        <Typography variant="uppercase" sx={cameraNameStyles}>
          {camera.name}
        </Typography>
        {!camera.failed && (
          <StatusIcon
            camera={camera as types.Camera}
            hideRecordingStatus={hideRecordingStatus}
          />
        )}
      </Box>
      {statusText && (
        <Typography
          variant="body2"
          sx={{ ...cameraNameStyles, fontSize: "0.7rem", textAlign: "right" }}
        >
          {statusText}
        </Typography>
      )}
      {problem && !camera.failed && camera.is_on && camera.connected && (
        <Typography
          variant="body2"
          sx={{
            ...cameraNameStyles,
            color: problem === "sub_stream" ? "info.light" : "warning.light",
            fontSize: "0.7rem",
            textAlign: "right",
          }}
        >
          {PROBLEM_LABELS[problem]}
        </Typography>
      )}
      {!camera.failed &&
        (notificationsPause &&
        camera.notifications_configured &&
        (!auth.enabled || user?.role === "admin") ? (
          <Box sx={{ display: "flex", justifyContent: "flex-end" }}>
            <CameraNotificationsButton camera={camera as types.Camera} />
          </Box>
        ) : (
          camera.notifications_paused && (
            <Typography
              variant="body2"
              sx={{
                ...cameraNameStyles,
                fontSize: "0.7rem",
                textAlign: "right",
              }}
            >
              {pausedUntilText(camera as types.Camera)}
            </Typography>
          )
        ))}
      {extraStatusText && (
        <Typography
          variant="body2"
          sx={{ ...cameraNameStyles, fontSize: "0.7rem", textAlign: "right" }}
        >
          {extraStatusHint ? (
            <Tooltip title={extraStatusHint} describeChild>
              <Box
                component="span"
                sx={{
                  pointerEvents: "auto",
                  cursor: "help",
                  borderBottom: "1px dotted",
                }}
              >
                {extraStatusText}
              </Box>
            </Tooltip>
          ) : (
            extraStatusText
          )}
        </Typography>
      )}
    </Box>
  );
}
