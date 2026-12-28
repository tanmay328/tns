import { RecordingSpace } from "lib/api/recording";
import { formatBytes } from "lib/helpers";

const SECONDS_PER_DAY = 86400;
/** For a camera that does not tell, on a system that has recorded nothing yet. */
const ASSUMED_KBPS = 4000;

export const kbpsToBytesPerDay = (kbps: number) =>
  (kbps * 1000 * SECONDS_PER_DAY) / 8;

export interface SpaceEstimate {
  newPerDay: number;
  /** Days until the oldest recordings have to make room. */
  days: number;
  enough: boolean;
}

/** Estimate from the bitrates of new cameras, null for each that did not tell. */
export function estimateSpace(
  space: RecordingSpace,
  bitrates: Array<number | null>,
): SpaceEstimate {
  const typical =
    space.typical_bytes_per_day ?? kbpsToBytesPerDay(ASSUMED_KBPS);
  const sum = (values: number[]) => values.reduce((a, b) => a + b, 0);
  const newPerDay = sum(
    bitrates.map((kbps) => (kbps ? kbpsToBytesPerDay(kbps) : typical)),
  );
  const perDay =
    newPerDay +
    sum(Object.values(space.bytes_per_day).map((bytes) => bytes ?? typical));
  const room = Math.min(
    space.usable_bytes,
    space.size_limit_bytes ?? Number.POSITIVE_INFINITY,
  );
  const days = perDay > 0 ? room / perDay : Number.POSITIVE_INFINITY;
  return {
    newPerDay,
    days,
    enough: space.keep_days > 0 && days >= space.keep_days,
  };
}

function duration(days: number): string {
  if (days >= 2) {
    return `${Math.floor(days)} days`;
  }
  const hours = Math.floor(days * 24);
  return hours === 1 ? "1 hour" : `${hours} hours`;
}

export function describeSpace(
  space: RecordingSpace,
  estimate: SpaceEstimate,
  count: number,
): string {
  const needs = `${count === 1 ? "This camera needs" : `These ${count} cameras need`} about ${formatBytes(estimate.newPerDay)} a day.`;
  if (estimate.enough) {
    return `${needs} Recordings are kept for ${duration(space.keep_days)}, and there is enough space for that.`;
  }
  const room =
    estimate.days * 24 < 1
      ? "Together with all other cameras there is space for less than an hour"
      : `Together with all other cameras there is space for about ${duration(estimate.days)}`;
  return `${needs} ${room} in ${space.path}. ${
    space.deletes_oldest || space.size_limit_bytes
      ? "After that TNS deletes the oldest recordings."
      : "After that the drive is full. TNS warns you before."
  }`;
}
