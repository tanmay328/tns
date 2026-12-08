import {
  getDayjsFromDateTimeString,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";
import * as types from "lib/types";

export function formatDuration(seconds: number): string {
  const safeSeconds = Math.max(0, Math.round(seconds));
  const hours = Math.floor(safeSeconds / 3600);
  const minutes = Math.floor((safeSeconds % 3600) / 60);
  const secs = safeSeconds % 60;

  if (hours > 0) {
    return minutes > 0 ? `${hours}h ${minutes}m` : `${hours}h`;
  }
  if (minutes > 0) {
    return `${minutes}m`;
  }
  return `${secs}s`;
}

export function formatContinuousHours(totalSeconds: number): string {
  const safeSeconds = Math.max(0, totalSeconds);
  if (safeSeconds >= 3600) {
    const hours = safeSeconds / 3600;
    const rounded = Math.round(hours * 10) / 10;
    return `${rounded} ${rounded === 1 ? "hr" : "hrs"}`;
  }
  if (safeSeconds >= 60) {
    const minutes = Math.round(safeSeconds / 60);
    return `${minutes} ${minutes === 1 ? "min" : "mins"}`;
  }
  return `${Math.round(safeSeconds)}s`;
}

export function formatBlockTimeRange(
  block: types.ContinuousRecordingBlock,
): string {
  const start = getDayjsFromDateTimeString(block.start_time);
  const end = getDayjsFromDateTimeString(block.end_time);
  return `${getTimeStringFromDayjs(start, false)} – ${getTimeStringFromDayjs(end, false)}`;
}

export function getLatestContinuousBlock(
  data?: types.ContinuousRecordingsByDate,
): types.ContinuousRecordingBlock | undefined {
  if (!data) {
    return undefined;
  }
  let latest: types.ContinuousRecordingBlock | undefined;
  Object.values(data).forEach((blocks) => {
    blocks.forEach((block) => {
      if (
        !latest ||
        block.end_timestamp > latest.end_timestamp ||
        (block.end_timestamp === latest.end_timestamp &&
          block.start_timestamp > latest.start_timestamp)
      ) {
        latest = block;
      }
    });
  });
  return latest;
}

export function getAllContinuousBlocks(
  data?: types.ContinuousRecordingsByDate,
): types.ContinuousRecordingBlock[] {
  if (!data) {
    return [];
  }
  return Object.values(data).flat();
}

export function summarizeContinuousBlocks(
  blocks: types.ContinuousRecordingBlock[],
) {
  return blocks.reduce(
    (acc, block) => ({
      totalDurationSeconds: acc.totalDurationSeconds + block.duration_seconds,
      totalSizeBytes: acc.totalSizeBytes + block.size_bytes,
      totalSegments: acc.totalSegments + block.segment_count,
      blockCount: acc.blockCount + 1,
    }),
    {
      totalDurationSeconds: 0,
      totalSizeBytes: 0,
      totalSegments: 0,
      blockCount: 0,
    },
  );
}
