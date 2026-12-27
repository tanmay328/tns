import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { ReactNode } from "react";

export interface ChecklistRow {
  key: string;
  title: string;
  detail: string;
  /** Why the row cannot be ticked. */
  disabledReason?: string;
  extra?: ReactNode;
}

export function CameraChecklist({
  rows,
  selected,
  onChange,
}: {
  rows: ChecklistRow[];
  selected: ReadonlySet<string>;
  onChange: (selected: Set<string>) => void;
}) {
  const enabled = rows.filter((row) => !row.disabledReason);
  const count = enabled.filter((row) => selected.has(row.key)).length;
  const toggle = (key: string) => {
    const next = new Set(selected);
    if (!next.delete(key)) {
      next.add(key);
    }
    onChange(next);
  };
  return (
    <Paper variant="outlined">
      <Box sx={{ px: 1.5, borderBottom: 1, borderColor: "divider" }}>
        <FormControlLabel
          control={
            <Checkbox
              size="small"
              checked={count > 0 && count === enabled.length}
              indeterminate={count > 0 && count < enabled.length}
              disabled={enabled.length === 0}
              onChange={() =>
                onChange(
                  count === enabled.length
                    ? new Set()
                    : new Set(enabled.map((row) => row.key)),
                )
              }
            />
          }
          label={
            <Typography variant="body2">
              {`${count} of ${rows.length} selected`}
            </Typography>
          }
        />
      </Box>
      <Box sx={{ maxHeight: 300, overflowY: "auto" }}>
        {rows.map((row) => (
          <Stack
            key={row.key}
            direction="row"
            alignItems="center"
            spacing={1}
            useFlexGap
            sx={{
              px: 1.5,
              py: 0.75,
              flexWrap: { xs: "wrap", sm: "nowrap" },
            }}
            data-testid={`checklist-row-${row.key}`}
          >
            <Checkbox
              size="small"
              checked={selected.has(row.key) && !row.disabledReason}
              disabled={Boolean(row.disabledReason)}
              onChange={() => toggle(row.key)}
              slotProps={{ input: { "aria-label": `Select ${row.title}` } }}
            />
            <Box sx={{ flex: 1, minWidth: { xs: "60%", sm: 0 } }}>
              <Typography variant="body2" fontWeight={600} noWrap>
                {row.title}
              </Typography>
              <Typography variant="caption" color="text.secondary">
                {row.disabledReason ?? row.detail}
              </Typography>
            </Box>
            {row.extra}
          </Stack>
        ))}
      </Box>
    </Paper>
  );
}
