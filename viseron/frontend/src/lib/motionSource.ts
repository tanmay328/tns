import { DetectionSource } from "lib/api/recording";

/** How a camera reaches TNS; "any" where a setting applies to several cameras. */
export type MotionConnection = "nvr" | "camera" | "any";

const DEVICE = { nvr: "NVR", camera: "camera", any: "camera or NVR" };
const OWN_DETECTION = {
  nvr: "NVR's motion detection",
  camera: "Camera's own motion detection",
  any: "Motion detection of the camera or NVR",
};

export function toMotionConnection(sourceType?: string): MotionConnection {
  return sourceType === "nvr" || sourceType === "camera" ? sourceType : "any";
}

/** Name of a choice, for what detects motion. */
export function motionSourceLabel(
  source: DetectionSource,
  connection: MotionConnection,
): string {
  if (source === "tns") {
    return "This PC";
  }
  return source === "camera_first"
    ? `${OWN_DETECTION[connection]}, or this PC if it is silent (Recommended)`
    : `Only the ${DEVICE[connection]}, never this PC`;
}

/** Why a camera can not detect motion itself. */
export function noOwnDetectionReason(connection: MotionConnection): string {
  return connection === "nvr"
    ? "ONVIF is off for this camera, so the NVR can't report motion. This PC looks for it instead."
    : "ONVIF is off for this camera, so it can't report motion itself. This PC looks for it instead.";
}

/** Name of what detects motion right now. */
export function motionInUseLabel(
  inUse: string,
  connection: MotionConnection,
): string {
  switch (inUse) {
    case "onvif":
      return OWN_DETECTION[connection];
    case "mog2_fallback":
      return `This PC, because the ${DEVICE[connection]} sends no events`;
    case "silent":
      return `Nothing, because the ${DEVICE[connection]} sends no events`;
    case "mog2":
    case "background_subtractor":
      return "This PC";
    case "mqtt":
      return "MQTT";
    case "none":
      return "Nothing";
    default:
      return inUse;
  }
}
