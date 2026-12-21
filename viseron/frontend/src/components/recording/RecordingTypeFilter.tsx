import {
  Car,
  MachineLearningModel,
  Movement,
  Scan,
  Time,
  Video,
  WarningAlt,
} from "@carbon/icons-react";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import type { SxProps, Theme } from "@mui/material/styles";
import type { ReactNode } from "react";
import {
  RECORDING_TYPE_FILTER_LABELS,
  type RecordingTypeFilter as RecordingTypeFilterValue,
  countRecordingsByType,
  includesContinuousRecordings,
  matchesEventRecordingType,
  useRecordingTypeFilterStore,
} from "stores/RecordingTypeFilterStore";

export {
  RECORDING_TYPE_FILTER_LABELS,
  countRecordingsByType,
  includesContinuousRecordings,
  matchesEventRecordingType,
  useRecordingTypeFilterStore,
};
export type { RecordingTypeFilterCounts } from "stores/RecordingTypeFilterStore";
export type RecordingTypeFilterMode = RecordingTypeFilterValue;

export interface RecordingTypeFilterProps {
  value?: RecordingTypeFilterValue;
  onChange?: (nextValue: RecordingTypeFilterValue) => void;
  counts?: Partial<Record<RecordingTypeFilterValue, number>>;
  sx?: SxProps<Theme>;
}

const FILTER_OPTIONS: Array<{
  value: RecordingTypeFilterValue;
  label: string;
  icon: ReactNode;
}> = [
  {
    value: "all",
    label: RECORDING_TYPE_FILTER_LABELS.all,
    icon: <Video size={16} />,
  },
  {
    value: "continuous",
    label: RECORDING_TYPE_FILTER_LABELS.continuous,
    icon: <Time size={16} />,
  },
  {
    value: "motion",
    label: RECORDING_TYPE_FILTER_LABELS.motion,
    icon: <Movement size={16} />,
  },
  {
    value: "ai",
    label: RECORDING_TYPE_FILTER_LABELS.ai,
    icon: <MachineLearningModel size={16} />,
  },
  {
    value: "motion_ai",
    label: RECORDING_TYPE_FILTER_LABELS.motion_ai,
    icon: <Scan size={16} />,
  },
  {
    value: "trespass",
    label: RECORDING_TYPE_FILTER_LABELS.trespass,
    icon: <WarningAlt size={16} />,
  },
  {
    value: "license_plate",
    label: RECORDING_TYPE_FILTER_LABELS.license_plate,
    icon: <Car size={16} />,
  },
];

export function RecordingTypeFilter({
  value,
  onChange,
  counts,
  sx,
}: RecordingTypeFilterProps) {
  const storeValue = useRecordingTypeFilterStore(
    (state) => state.recordingTypeFilter,
  );
  const setStoreValue = useRecordingTypeFilterStore(
    (state) => state.setRecordingTypeFilter,
  );

  const activeValue = value ?? storeValue;
  const handleChange = onChange ?? setStoreValue;

  return (
    <ToggleButtonGroup
      exclusive
      size="small"
      color="primary"
      value={activeValue}
      onChange={(_event, nextValue: RecordingTypeFilterValue | null) => {
        if (nextValue !== null) {
          handleChange(nextValue);
        }
      }}
      aria-label="Filter by recording type"
      data-testid="recording-type-filter"
      sx={{
        flexWrap: "wrap",
        "& .MuiToggleButton-root": {
          textTransform: "none",
          fontWeight: 600,
          whiteSpace: "nowrap",
          px: 1.25,
          py: 0.45,
          gap: 0.75,
        },
        ...sx,
      }}
    >
      {FILTER_OPTIONS.map((option) => {
        const count = counts?.[option.value];
        return (
          <ToggleButton
            key={option.value}
            value={option.value}
            data-testid={`recording-type-filter-${option.value}`}
          >
            {option.icon}
            {count !== undefined ? `${option.label} (${count})` : option.label}
          </ToggleButton>
        );
      })}
    </ToggleButtonGroup>
  );
}
