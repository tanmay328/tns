import { create } from "zustand";
import { persist } from "zustand/middleware";

import * as types from "lib/types";

export type RecordingTypeFilter =
  | "all"
  | "continuous"
  | "motion"
  | "ai"
  | "motion_ai"
  | "trespass"
  | "license_plate";

export type RecordingTypeFilterCounts = Record<RecordingTypeFilter, number>;

export type TrespassFilterMode = "all" | "trespass_only";

export type TrespassDirectionFilter = "both" | "in" | "out";

const VALID_TRESPASS_DIRECTION_FILTERS = new Set<TrespassDirectionFilter>([
  "both",
  "in",
  "out",
]);

function normalizeTrespassDirectionFilter(
  value: unknown,
): TrespassDirectionFilter {
  if (
    typeof value === "string" &&
    VALID_TRESPASS_DIRECTION_FILTERS.has(value as TrespassDirectionFilter)
  ) {
    return value as TrespassDirectionFilter;
  }
  return "both";
}

export function matchesDirectionFilter(
  value: string | null | undefined,
  filter: TrespassDirectionFilter,
): boolean {
  if (filter === "both") {
    return true;
  }
  // Strict direction match: when the user picks IN they want only pure IN
  // crossings, and likewise for OUT. Legacy ``_both.jpg`` snapshots (frames
  // where two people crossed in opposite directions simultaneously) are no
  // longer emitted (one capture per crossing) — don't bleed them into the
  // single-direction view, since they visually show OUT people in the IN
  // filter and vice-versa.
  const normalized = (value ?? "").toLowerCase();
  return normalized === filter;
}

export const RECORDING_TYPE_FILTER_LABELS: Record<RecordingTypeFilter, string> =
  {
    all: "All",
    continuous: "24/7 Continuous",
    motion: "Motion Events",
    ai: "AI Detection",
    motion_ai: "Motion + AI",
    trespass: "Trespassing",
    license_plate: "License Plate",
  };

const VALID_RECORDING_TYPE_FILTERS = new Set<RecordingTypeFilter>([
  "all",
  "continuous",
  "motion",
  "ai",
  "motion_ai",
  "trespass",
  "license_plate",
]);

function normalizeRecordingTypeFilter(value: unknown): RecordingTypeFilter {
  if (
    typeof value === "string" &&
    VALID_RECORDING_TYPE_FILTERS.has(value as RecordingTypeFilter)
  ) {
    return value as RecordingTypeFilter;
  }
  return "all";
}

const AI_TRIGGER_TYPES = new Set([
  "object",
  "license_plate_recognition",
  "face_recognition",
  "image_classification",
]);

interface RecordingTypeFilterStore {
  recordingTypeFilter: RecordingTypeFilter;
  setRecordingTypeFilter: (recordingTypeFilter: RecordingTypeFilter) => void;
  trespassFilterMode: TrespassFilterMode;
  setTrespassFilterMode: (trespassFilterMode: TrespassFilterMode) => void;
  trespassDirectionFilter: TrespassDirectionFilter;
  setTrespassDirectionFilter: (
    trespassDirectionFilter: TrespassDirectionFilter,
  ) => void;
  resetRecordingTypeFilter: () => void;
}

export const useRecordingTypeFilterStore = create<RecordingTypeFilterStore>()(
  persist(
    (set) => ({
      recordingTypeFilter: "all",
      setRecordingTypeFilter: (recordingTypeFilter) =>
        set({ recordingTypeFilter }),
      trespassFilterMode: "all",
      setTrespassFilterMode: (trespassFilterMode) =>
        set({ trespassFilterMode }),
      trespassDirectionFilter: "both",
      setTrespassDirectionFilter: (trespassDirectionFilter) =>
        set({ trespassDirectionFilter }),
      resetRecordingTypeFilter: () =>
        set({
          recordingTypeFilter: "all",
          trespassFilterMode: "all",
          trespassDirectionFilter: "both",
        }),
    }),
    {
      name: "recording-type-filter-store",
      version: 4,
      migrate: (persistedState) => {
        if (!persistedState || typeof persistedState !== "object") {
          return persistedState as RecordingTypeFilterStore;
        }
        const state = persistedState as Partial<RecordingTypeFilterStore>;
        return {
          ...state,
          recordingTypeFilter: normalizeRecordingTypeFilter(
            state.recordingTypeFilter,
          ),
          trespassDirectionFilter: normalizeTrespassDirectionFilter(
            state.trespassDirectionFilter,
          ),
        } as RecordingTypeFilterStore;
      },
    },
  ),
);

export function matchesEventRecordingType(
  recording: Pick<
    types.Recording,
    "trigger_type" | "initial_trigger_type" | "trigger_direction"
  >,
  filter: RecordingTypeFilter,
  trespassFilterMode: TrespassFilterMode = "all",
  trespassDirectionFilter: TrespassDirectionFilter = "both",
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
  if (filter === "trespass") {
    if (trespassFilterMode === "trespass_only") {
      return (
        normalizedTrigger === "trespass" &&
        matchesDirectionFilter(
          recording.trigger_direction,
          trespassDirectionFilter,
        )
      );
    }
    return (
      normalizedTrigger === "trespass" ||
      AI_TRIGGER_TYPES.has(normalizedTrigger)
    );
  }
  if (filter === "license_plate") {
    return (
      normalizedTrigger === "license_plate" ||
      normalizedTrigger === "license_plate_recognition"
    );
  }
  if (filter === "ai") {
    return AI_TRIGGER_TYPES.has(normalizedTrigger);
  }
  return (
    normalizedTrigger === "motion" || AI_TRIGGER_TYPES.has(normalizedTrigger)
  );
}

export function matchesAnalyticsSnapshotScope(
  snapshot: {
    trigger_type?: string | null;
    initial_trigger_type?: string | null;
    direction?: string | null;
  },
  kind: "trespass" | "people_counter" | "license_plate",
  trespassFilterMode: TrespassFilterMode = "all",
  trespassDirectionFilter: TrespassDirectionFilter = "both",
): boolean {
  if (kind !== "trespass" || trespassFilterMode !== "trespass_only") {
    return true;
  }
  if (
    snapshot.trigger_type &&
    snapshot.trigger_type.toLowerCase() !== "trespass"
  ) {
    return false;
  }
  return matchesDirectionFilter(snapshot.direction, trespassDirectionFilter);
}

export function includesContinuousRecordings(
  filter: RecordingTypeFilter,
): boolean {
  return filter === "all" || filter === "continuous";
}

export function isAnalyticsRecordingFilter(
  filter: RecordingTypeFilter,
): filter is "trespass" | "license_plate" {
  return filter === "trespass" || filter === "license_plate";
}

export type RecordingEventSectionKey =
  | "motion"
  | "ai"
  | "trespass"
  | "license_plate"
  | "other";

export interface RecordingEventSection<
  T extends Pick<types.Recording, "trigger_type" | "initial_trigger_type">,
> {
  key: RecordingEventSectionKey;
  title: string;
  recordings: T[];
}

function classifyEventRecordingSection(
  recording: Pick<types.Recording, "trigger_type">,
): RecordingEventSectionKey {
  const normalizedTrigger = (recording.trigger_type ?? "").toLowerCase();
  if (normalizedTrigger === "motion") {
    return "motion";
  }
  if (normalizedTrigger === "trespass") {
    return "trespass";
  }
  if (
    normalizedTrigger === "license_plate" ||
    normalizedTrigger === "license_plate_recognition"
  ) {
    return "license_plate";
  }
  if (AI_TRIGGER_TYPES.has(normalizedTrigger)) {
    return "ai";
  }
  return "other";
}

export function groupEventRecordingsByType<
  T extends Pick<types.Recording, "trigger_type" | "initial_trigger_type">,
>(
  recordings: T[],
  filter: RecordingTypeFilter,
): RecordingEventSection<T>[] {
  if (filter === "motion_ai") {
    const motion: T[] = [];
    const ai: T[] = [];
    recordings.forEach((recording) => {
      if (matchesEventRecordingType(recording, "motion")) {
        motion.push(recording);
      } else if (matchesEventRecordingType(recording, "ai")) {
        ai.push(recording);
      }
    });
    const sections: RecordingEventSection<T>[] = [];
    if (motion.length > 0) {
      sections.push({
        key: "motion",
        title: RECORDING_TYPE_FILTER_LABELS.motion,
        recordings: motion,
      });
    }
    if (ai.length > 0) {
      sections.push({
        key: "ai",
        title: RECORDING_TYPE_FILTER_LABELS.ai,
        recordings: ai,
      });
    }
    return sections;
  }

  if (filter === "all") {
    const buckets: Record<RecordingEventSectionKey, T[]> = {
      motion: [],
      ai: [],
      trespass: [],
      license_plate: [],
      other: [],
    };
    recordings.forEach((recording) => {
      buckets[classifyEventRecordingSection(recording)].push(recording);
    });
    const orderedSpecs: Array<{
      key: RecordingEventSectionKey;
      title: string;
    }> = [
      { key: "motion", title: RECORDING_TYPE_FILTER_LABELS.motion },
      { key: "ai", title: RECORDING_TYPE_FILTER_LABELS.ai },
      { key: "trespass", title: RECORDING_TYPE_FILTER_LABELS.trespass },
      {
        key: "license_plate",
        title: RECORDING_TYPE_FILTER_LABELS.license_plate,
      },
      { key: "other", title: "Event Recordings" },
    ];
    return orderedSpecs
      .filter((spec) => buckets[spec.key].length > 0)
      .map((spec) => ({
        key: spec.key,
        title: spec.title,
        recordings: buckets[spec.key],
      }));
  }

  return [];
}

export function countRecordingsByType(
  eventRecordings: Pick<
    types.Recording,
    "trigger_type" | "initial_trigger_type" | "trigger_direction"
  >[],
  continuousBlocks: types.ContinuousRecordingBlock[],
  trespassFilterMode: TrespassFilterMode = "all",
  trespassDirectionFilter: TrespassDirectionFilter = "both",
): RecordingTypeFilterCounts {
  let motion = 0;
  let ai = 0;
  let motionAi = 0;
  let trespass = 0;
  let licensePlate = 0;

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
    if (
      matchesEventRecordingType(
        recording,
        "trespass",
        trespassFilterMode,
        trespassDirectionFilter,
      )
    ) {
      trespass += 1;
    }
    if (matchesEventRecordingType(recording, "license_plate")) {
      licensePlate += 1;
    }
  });

  return {
    all: eventRecordings.length + continuousBlocks.length,
    continuous: continuousBlocks.length,
    motion,
    ai,
    motion_ai: motionAi,
    trespass,
    license_plate: licensePlate,
  };
}
