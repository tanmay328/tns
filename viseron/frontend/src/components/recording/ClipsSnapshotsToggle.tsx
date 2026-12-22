import { Pedestrian, Reset } from "@carbon/icons-react";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";

import type {
  TrespassDirectionFilter,
  TrespassFilterMode,
} from "stores/RecordingTypeFilterStore";

export type RecordingsMediaMode = "clips" | "snapshots";

type ClipsSnapshotsToggleProps = {
  mode: RecordingsMediaMode;
  onChange: (mode: RecordingsMediaMode) => void;
  showTrespassScopeToggle?: boolean;
  trespassFilterMode?: TrespassFilterMode;
  onTrespassFilterModeChange?: (mode: TrespassFilterMode) => void;
  trespassDirectionFilter?: TrespassDirectionFilter;
  onTrespassDirectionFilterChange?: (next: TrespassDirectionFilter) => void;
  peopleCounterCount?: number;
  peopleCounterLoading?: boolean;
  onResetPeopleCounter?: () => void;
  resetPeopleCounterPending?: boolean;
};

export function TrespassScopeToggle({
  value,
  onChange,
}: {
  value: TrespassFilterMode;
  onChange: (next: TrespassFilterMode) => void;
}) {
  const trespassOnly = value === "trespass_only";
  return (
    <Stack
      direction="row"
      alignItems="center"
      spacing={1}
      data-testid="trespass-scope-toggle"
      sx={{
        px: 1.25,
        py: 0.4,
        borderRadius: 1,
        border: 1,
        borderColor: trespassOnly ? "primary.main" : "divider",
        bgcolor: trespassOnly ? "action.selected" : "background.paper",
      }}
    >
      <Typography
        variant="caption"
        data-testid="trespass-scope-all"
        onClick={() => onChange("all")}
        sx={{
          cursor: "pointer",
          fontWeight: trespassOnly ? 500 : 700,
          color: trespassOnly ? "text.secondary" : "text.primary",
          userSelect: "none",
        }}
      >
        All Detection Events
      </Typography>
      <FormControlLabel
        sx={{ m: 0 }}
        control={
          <Switch
            size="small"
            checked={trespassOnly}
            onChange={(event) =>
              onChange(event.target.checked ? "trespass_only" : "all")
            }
            inputProps={{
              "aria-label":
                "Toggle between All Detection Events and Trespassed Events Only",
            }}
            data-testid="trespass-scope-switch"
          />
        }
        label=""
      />
      <Typography
        variant="caption"
        data-testid="trespass-scope-only"
        onClick={() => onChange("trespass_only")}
        sx={{
          cursor: "pointer",
          fontWeight: trespassOnly ? 700 : 500,
          color: trespassOnly ? "primary.main" : "text.secondary",
          userSelect: "none",
        }}
      >
        Trespassed Events Only
      </Typography>
    </Stack>
  );
}

export default function ClipsSnapshotsToggle({
  mode,
  onChange,
  showTrespassScopeToggle = false,
  trespassFilterMode = "all",
  onTrespassFilterModeChange,
  trespassDirectionFilter = "both",
  onTrespassDirectionFilterChange,
  peopleCounterCount,
  peopleCounterLoading = false,
  onResetPeopleCounter,
  resetPeopleCounterPending = false,
}: ClipsSnapshotsToggleProps) {
  const showTrespassDetails =
    showTrespassScopeToggle && trespassFilterMode === "trespass_only";

  return (
    <Stack
      direction="row"
      alignItems="center"
      flexWrap="wrap"
      spacing={1.5}
      useFlexGap
      sx={{ mb: 1.5 }}
    >
      <ToggleButtonGroup
        exclusive
        size="small"
        value={mode}
        onChange={(_event, next) => {
          if (next === "clips" || next === "snapshots") {
            onChange(next);
          }
        }}
        data-testid="clips-snapshots-toggle"
      >
        <ToggleButton value="clips" data-testid="clips-mode-button">
          Clips
        </ToggleButton>
        <ToggleButton value="snapshots" data-testid="snapshots-mode-button">
          Snapshots
        </ToggleButton>
      </ToggleButtonGroup>

      {showTrespassScopeToggle && onTrespassFilterModeChange ? (
        <TrespassScopeToggle
          value={trespassFilterMode}
          onChange={onTrespassFilterModeChange}
        />
      ) : null}

      {showTrespassDetails ? (
        <Stack direction="row" alignItems="center" spacing={0.5}>
          <Chip
            icon={<Pedestrian size={16} />}
            label={`People counter: ${
              peopleCounterLoading ? "…" : (peopleCounterCount ?? 0)
            }`}
            size="small"
            variant="outlined"
            color="primary"
            data-testid="trespass-people-counter"
            sx={{ fontWeight: 700, height: 32 }}
          />
          {onResetPeopleCounter ? (
            <Tooltip title="Reset people counter (IN, OUT, BOTH)">
              <span>
                <IconButton
                  size="small"
                  color="primary"
                  onClick={onResetPeopleCounter}
                  disabled={resetPeopleCounterPending || peopleCounterLoading}
                  aria-label="Reset people counter"
                  data-testid="reset-people-counter-button"
                  sx={{
                    width: 32,
                    height: 32,
                    border: 1,
                    borderColor: "divider",
                    borderRadius: 1,
                  }}
                >
                  {resetPeopleCounterPending ? (
                    <CircularProgress size={14} color="inherit" />
                  ) : (
                    <Reset size={16} />
                  )}
                </IconButton>
              </span>
            </Tooltip>
          ) : null}
        </Stack>
      ) : null}

      {showTrespassDetails && onTrespassDirectionFilterChange ? (
        <TextField
          select
          size="small"
          value={trespassDirectionFilter}
          onChange={(event) =>
            onTrespassDirectionFilterChange(
              event.target.value as TrespassDirectionFilter,
            )
          }
          inputProps={{
            "aria-label": "Filter trespassed events by direction",
          }}
          data-testid="trespass-direction-filter-select"
          sx={{
            minWidth: 100,
            "& .MuiInputBase-root": { height: 32, fontSize: "0.8125rem" },
          }}
        >
          <MenuItem value="both">BOTH</MenuItem>
          <MenuItem value="in">IN</MenuItem>
          <MenuItem value="out">OUT</MenuItem>
        </TextField>
      ) : null}
    </Stack>
  );
}
