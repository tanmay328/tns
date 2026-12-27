import { DataBase, Grid, Video } from "@carbon/icons-react";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import type { SxProps, Theme } from "@mui/material/styles";
import { SourceFilter, useSourceFilterStore } from "stores/SourceFilterStore";

export interface SourceFilterToggleProps {
  cameraCount?: number;
  nvrCount?: number;
  sx?: SxProps<Theme>;
}

export function SourceFilterToggle({
  cameraCount,
  nvrCount,
  sx,
}: SourceFilterToggleProps) {
  const sourceFilter = useSourceFilterStore((state) => state.sourceFilter);
  const setSourceFilter = useSourceFilterStore(
    (state) => state.setSourceFilter,
  );

  return (
    <ToggleButtonGroup
      exclusive
      size="small"
      color="primary"
      value={sourceFilter}
      onChange={(_event, nextValue: SourceFilter | null) => {
        if (nextValue !== null) {
          setSourceFilter(nextValue);
        }
      }}
      aria-label="Filter by camera source"
      data-testid="source-filter-toggle"
      sx={{
        flexShrink: 0,
        "& .MuiToggleButton-root": {
          textTransform: "none",
          fontWeight: 600,
          whiteSpace: "nowrap",
          px: 1.5,
          py: 0.45,
          gap: 0.75,
        },
        ...sx,
      }}
    >
      <ToggleButton value="camera" data-testid="source-filter-camera">
        <Video size={16} />
        {cameraCount !== undefined
          ? `Show Cameras (${cameraCount})`
          : "Show Cameras"}
      </ToggleButton>
      <ToggleButton value="nvr" data-testid="source-filter-nvr">
        <DataBase size={16} />
        {nvrCount !== undefined
          ? `Show NVR / DVR (${nvrCount})`
          : "Show NVR / DVR"}
      </ToggleButton>
      <ToggleButton value="all" data-testid="source-filter-all">
        <Grid size={16} />
        {cameraCount !== undefined && nvrCount !== undefined
          ? `Show All (${cameraCount + nvrCount})`
          : "Show All"}
      </ToggleButton>
    </ToggleButtonGroup>
  );
}
