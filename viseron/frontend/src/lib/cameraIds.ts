export function slugifyCameraId(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
}

const MAX_CAMERA_ID_LENGTH = 48;

/** Return a valid camera ID based on `name` that is not in `taken`. */
export function uniqueCameraId(
  name: string,
  taken: ReadonlySet<string>,
): string {
  const base = slugifyCameraId(name).slice(0, MAX_CAMERA_ID_LENGTH) || "camera";
  if (!taken.has(base)) {
    return base;
  }
  let suffix = 2;
  while (taken.has(`${base}_${suffix}`)) {
    suffix += 1;
  }
  return `${base}_${suffix}`;
}
