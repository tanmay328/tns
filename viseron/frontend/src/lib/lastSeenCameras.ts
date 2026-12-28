import * as types from "lib/types";

type AnyCamera = types.Camera | types.FailedCamera;

/** Starting a camera again takes less, also if it does not answer. */
export const RESTART_TIME_MS = 2 * 60 * 1000;

const lastSeen = new Map<string, { camera: AnyCamera; at: number }>();

/** Remember what the server said, see isRestarting. */
export function rememberCameras(cameras: Record<string, AnyCamera>): void {
  const at = Date.now();
  Object.entries(cameras).forEach(([identifier, camera]) => {
    lastSeen.set(identifier, { camera, at });
  });
}

/** Cameras that the user removed do not come back. */
export function forgetCameras(identifiers: string[]): void {
  identifiers.forEach((identifier) => lastSeen.delete(identifier));
}

/**
 * The server lists running and failed cameras. One that is just being started again is
 * neither, so it would leave its place for a moment and all others would move.
 */
export function isRestarting(identifier: string, answeredAt: number): boolean {
  const seen = lastSeen.get(identifier);
  return seen !== undefined && answeredAt - seen.at <= RESTART_TIME_MS;
}

/** Return the camera as it was, but disconnected. */
export function lastSeenCamera(identifier: string): AnyCamera | null {
  const camera = lastSeen.get(identifier)?.camera ?? null;
  return camera && !camera.failed ? { ...camera, connected: false } : camera;
}
