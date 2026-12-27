/** Mirrors `password_problem` in helpers/camera_provisioning.py. */
export const MIN_CAMERA_PASSWORD = 8;
export const MAX_CAMERA_PASSWORD = 16;
const ALLOWED_RE = /^[A-Za-z0-9!#$%()*+,\-./<=>?@[\]^_{|}~]+$/;

export function cameraPasswordProblem(password: string): string | null {
  if (
    password.length < MIN_CAMERA_PASSWORD ||
    password.length > MAX_CAMERA_PASSWORD
  ) {
    return `Use ${MIN_CAMERA_PASSWORD} to ${MAX_CAMERA_PASSWORD} characters`;
  }
  if (!ALLOWED_RE.test(password)) {
    return "Use only letters, digits and common symbols (no spaces or quotes)";
  }
  if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) {
    return "Use both letters and digits";
  }
  return null;
}
