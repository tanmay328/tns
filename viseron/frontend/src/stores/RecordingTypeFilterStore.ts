import { create } from "zustand";
import { persist } from "zustand/middleware";

import * as types from "lib/types";

export type RecordingTypeFilter =
  | "all"
  | "continuous"
  | "motion"
  | "ai"
  | "motion_ai";

export type RecordingTypeFilterCounts = Record<RecordingTypeFilter, number>;

export const RECORDING_TYPE_FILTER_LABELS: Record<RecordingTypeFilter, string> =
  {
    all: "All",
    continuous: "24/7 Continuous",
    motion: "Motion Events",
    ai: "AI Object Detection",
    motion_ai: "Motion + AI",
  };

const AI_TRIGGER_TYPES = new Set([
  "object",
  "license_plate_recognition",
  "face_recognition",
  "image_classification",
]);

interface RecordingTypeFilterStore {
  recordingTypeFilter: RecordingTypeFilter;
  setRecordingTypeFilter: (recordingTypeFilter: RecordingTypeFilter) => void;
  resetRecordingTypeFilter: () => void;
}

export const useRecordingTypeFilterStore = create<RecordingTypeFilterStore>()(
  persist(
    (set) => ({
      recordingTypeFilter: "all",
      setRecordingTypeFilter: (recordingTypeFilter) =>
        set({ recordingTypeFilter }),
      resetRecordingTypeFilter: () => set({ recordingTypeFilter: "all" }),
    }),
    {
      name: "recording-type-filter-store",
      version: 1,
    },
  ),
);

export function matchesEventRecordingType(
  recording: Pick<types.Recording, "trigger_type">,
  filter: RecordingTypeFilter,
): boolean {
  if (filter === "all") {
    return true;
  }
  if (filter === "continuous") {
    return false;
  }
  const normalizedTrigger = (recording.trigger_type ?? "").toLowerCase();
  if (filter === "motion") {
    return normalizedTrigger === "motion";
  }
  if (filter === "ai") {
    return AI_TRIGGER_TYPES.has(normalizedTrigger);
  }
  return (
    normalizedTrigger === "motion" || AI_TRIGGER_TYPES.has(normalizedTrigger)
  );
}

export function includesContinuousRecordings(
  filter: RecordingTypeFilter,
): boolean {
  return filter === "all" || filter === "continuous";
}

export function countRecordingsByType(
  eventRecordings: Pick<types.Recording, "trigger_type">[],
  continuousBlocks: types.ContinuousRecordingBlock[],
): RecordingTypeFilterCounts {
  let motion = 0;
  let ai = 0;
  let motionAi = 0;

  eventRecordings.forEach((recording) => {
    if (matchesEventRecordingType(recording, "motion")) {
      motion += 1;
    }
    if (matchesEventRecordingType(recording, "ai")) {
      ai += 1;
    }
    if (matchesEventRecordingType(recording, "motion_ai")) {
      motionAi += 1;
    }
  });

  return {
    all: eventRecordings.length + continuousBlocks.length,
    continuous: continuousBlocks.length,
    motion,
    ai,
    motion_ai: motionAi,
  };
}
