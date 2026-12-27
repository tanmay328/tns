/** Picture shape used while a camera's own one is unknown. */
const DEFAULT_ASPECT_RATIO = 16 / 9;

/**
 * How far a box of the auto layout may differ from a camera's shape. The picture
 * fills its box, so two cameras side by side on a wide screen would otherwise be
 * stretched to twice their height.
 */
export const MAX_AUTO_STRETCH = 1.5;

export type AutoGrid = {
  columns: number;
  rows: number;
  /** Size of every box in px, null while the container is not measured. */
  box: { width: number; height: number } | null;
};

type CameraShape = { mainstream: { width: number; height: number } };

/** Return the middle picture shape, so one odd camera does not decide for all. */
export function typicalAspectRatio(cameras: CameraShape[]): number {
  const ratios = cameras
    .map(({ mainstream }) => mainstream.width / mainstream.height)
    .filter((ratio) => Number.isFinite(ratio) && ratio > 0)
    .sort((a, b) => a - b);
  return ratios[Math.floor(ratios.length / 2)] ?? DEFAULT_ASPECT_RATIO;
}

/** Return the grid with the largest pictures for a container of this size. */
export function calculateAutoGrid(
  width: number,
  height: number,
  count: number,
  aspectRatio: number,
): AutoGrid {
  if (!(width > 0 && height > 0)) {
    const columns = Math.max(1, Math.ceil(Math.sqrt(count)));
    return {
      columns,
      rows: Math.max(1, Math.ceil(count / columns)),
      box: null,
    };
  }

  let columns = 1;
  let largest = 0;
  for (let candidate = 1; candidate <= count; candidate++) {
    const pictureWidth = Math.min(
      width / candidate,
      (height / Math.ceil(count / candidate)) * aspectRatio,
    );
    if (pictureWidth > largest) {
      largest = pictureWidth;
      columns = candidate;
    }
  }

  const rows = Math.max(1, Math.ceil(count / columns));
  const cell = { width: width / columns, height: height / rows };
  return {
    columns,
    rows,
    box: {
      width: Math.floor(
        Math.min(cell.width, cell.height * aspectRatio * MAX_AUTO_STRETCH),
      ),
      height: Math.floor(
        Math.min(cell.height, (cell.width / aspectRatio) * MAX_AUTO_STRETCH),
      ),
    },
  };
}
