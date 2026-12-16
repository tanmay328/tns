import { Add, Code, Time, TrashCan } from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Divider from "@mui/material/Divider";
import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import IconButton from "@mui/material/IconButton";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";

import { useProfileAvailableTimezones } from "lib/api/profile";
import { RecordingScheduleConfig, ScheduleEntry } from "lib/api/recording";

export interface RecordingScheduleSectionProps {
  schedule: RecordingScheduleConfig;
  onChange: (next: RecordingScheduleConfig) => void;
  continuousEnabled?: boolean;
}

type DayPreset = "*" | "mon-fri" | "sat-sun";

const DAY_PRESETS: Array<{ value: DayPreset; label: string }> = [
  { value: "*", label: "Every Day (*)" },
  { value: "mon-fri", label: "Weekdays (mon-fri)" },
  { value: "sat-sun", label: "Weekends (sat-sun)" },
];

const SIMPLE_CRON_RE = /^(\d{1,2})\s+(\d{1,2})\s+\*\s+\*\s+(\S+)$/i;

function padTwo(val: number): string {
  return String(val).padStart(2, "0");
}

function normalizeDayPreset(rawDow: string): DayPreset | null {
  const lower = rawDow.trim().toLowerCase();
  if (lower === "*") return "*";
  if (lower === "mon-fri" || lower === "1-5") return "mon-fri";
  if (
    lower === "sat-sun" ||
    lower === "sat,sun" ||
    lower === "0,6" ||
    lower === "6,0"
  ) {
    return "sat-sun";
  }
  return null;
}

function parseCronTime(
  expr: string,
): { time: string; dayPreset: DayPreset } | null {
  const match = SIMPLE_CRON_RE.exec(expr.trim());
  if (!match) return null;
  const minute = Number.parseInt(match[1], 10);
  const hour = Number.parseInt(match[2], 10);
  if (
    !Number.isInteger(minute) ||
    !Number.isInteger(hour) ||
    minute < 0 ||
    minute > 59 ||
    hour < 0 ||
    hour > 23
  ) {
    return null;
  }
  const dayPreset = normalizeDayPreset(match[3]);
  if (!dayPreset) return null;
  return {
    time: `${padTwo(hour)}:${padTwo(minute)}`,
    dayPreset,
  };
}

function parseVisualWindow(entry: ScheduleEntry): {
  isVisual: boolean;
  startTime: string;
  endTime: string;
  dayPreset: DayPreset;
} {
  const parsedStart = parseCronTime(entry.start);
  const parsedEnd = parseCronTime(entry.end);
  if (
    parsedStart &&
    parsedEnd &&
    parsedStart.dayPreset === parsedEnd.dayPreset
  ) {
    return {
      isVisual: true,
      startTime: parsedStart.time,
      endTime: parsedEnd.time,
      dayPreset: parsedStart.dayPreset,
    };
  }
  return {
    isVisual: false,
    startTime: parsedStart?.time ?? "08:00",
    endTime: parsedEnd?.time ?? "18:00",
    dayPreset: parsedStart?.dayPreset ?? "*",
  };
}

function buildCronExpression(timeStr: string, dayPreset: DayPreset): string {
  const [rawHour = "0", rawMinute = "0"] = timeStr.split(":");
  const hour = Math.max(0, Math.min(23, Number.parseInt(rawHour, 10) || 0));
  const minute = Math.max(0, Math.min(59, Number.parseInt(rawMinute, 10) || 0));
  return `${minute} ${hour} * * ${dayPreset}`;
}

function hasFiveCronFields(expr: string): boolean {
  const trimmed = expr.trim();
  if (!trimmed) return false;
  return trimmed.split(/\s+/).length === 5;
}

function createDefaultEntry(): ScheduleEntry {
  return {
    start: "0 8 * * *",
    end: "0 18 * * *",
  };
}

const entryKeyMap = new WeakMap<ScheduleEntry, string>();
let entryKeyCounter = 0;

function getEntryKey(entry: ScheduleEntry): string {
  let key = entryKeyMap.get(entry);
  if (!key) {
    entryKeyCounter += 1;
    key = `schedule-window-${entryKeyCounter}`;
    entryKeyMap.set(entry, key);
  }
  return key;
}

function replaceWithSameKey(
  oldEntry: ScheduleEntry,
  nextEntry: ScheduleEntry,
): ScheduleEntry {
  entryKeyMap.set(nextEntry, getEntryKey(oldEntry));
  return nextEntry;
}

interface ScheduleWindowListProps {
  title: string;
  description: string;
  entries: ScheduleEntry[];
  showRawCron: boolean;
  onUpdateEntries: (nextEntries: ScheduleEntry[]) => void;
}

function ScheduleWindowList({
  title,
  description,
  entries,
  showRawCron,
  onUpdateEntries,
}: ScheduleWindowListProps) {
  const handleAdd = () => {
    onUpdateEntries([...entries, createDefaultEntry()]);
  };

  const handleRemove = (index: number) => {
    onUpdateEntries(entries.filter((_, idx) => idx !== index));
  };

  const handleChangeEntry = (index: number, nextEntry: ScheduleEntry) => {
    onUpdateEntries(
      entries.map((item, idx) =>
        idx === index ? replaceWithSameKey(item, nextEntry) : item,
      ),
    );
  };

  return (
    <Box>
      <Stack
        direction={{ xs: "column", sm: "row" }}
        justifyContent="space-between"
        alignItems={{ xs: "flex-start", sm: "center" }}
        spacing={1}
        sx={{ mb: 1.5 }}
      >
        <Box>
          <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>
            {title}
          </Typography>
          <Typography variant="caption" color="text.secondary">
            {description}
          </Typography>
        </Box>
        <Button
          size="small"
          variant="outlined"
          startIcon={<Add size={16} />}
          onClick={handleAdd}
        >
          Add Window
        </Button>
      </Stack>

      {entries.length === 0 ? (
        <Paper variant="outlined" sx={{ p: 2, textAlign: "center" }}>
          <Typography variant="body2" color="text.secondary">
            No time windows configured. Click &ldquo;Add Window&rdquo; to create
            a schedule window.
          </Typography>
        </Paper>
      ) : (
        <Stack spacing={1.5}>
          {entries.map((entry, idx) => {
            const parsed = parseVisualWindow(entry);
            const forceRaw = showRawCron || !parsed.isVisual;
            const startValid = hasFiveCronFields(entry.start);
            const endValid = hasFiveCronFields(entry.end);

            return (
              <Paper
                key={getEntryKey(entry)}
                variant="outlined"
                sx={{ p: 1.5 }}
              >
                <Stack spacing={1.25}>
                  <Grid container spacing={1.5} alignItems="center">
                    {!forceRaw ? (
                      <>
                        <Grid size={{ xs: 12, sm: 3 }}>
                          <TextField
                            fullWidth
                            size="small"
                            type="time"
                            label="Start Time"
                            value={parsed.startTime}
                            slotProps={{ inputLabel: { shrink: true } }}
                            onChange={(event) => {
                              const nextStart = buildCronExpression(
                                event.target.value,
                                parsed.dayPreset,
                              );
                              handleChangeEntry(idx, {
                                ...entry,
                                start: nextStart,
                              });
                            }}
                          />
                        </Grid>
                        <Grid size={{ xs: 12, sm: 3 }}>
                          <TextField
                            fullWidth
                            size="small"
                            type="time"
                            label="End Time"
                            value={parsed.endTime}
                            slotProps={{ inputLabel: { shrink: true } }}
                            onChange={(event) => {
                              const nextEnd = buildCronExpression(
                                event.target.value,
                                parsed.dayPreset,
                              );
                              handleChangeEntry(idx, {
                                ...entry,
                                end: nextEnd,
                              });
                            }}
                          />
                        </Grid>
                        <Grid size={{ xs: 10, sm: 5 }}>
                          <TextField
                            fullWidth
                            select
                            size="small"
                            label="Days"
                            value={parsed.dayPreset}
                            onChange={(event) => {
                              const nextPreset = event.target
                                .value as DayPreset;
                              handleChangeEntry(idx, {
                                start: buildCronExpression(
                                  parsed.startTime,
                                  nextPreset,
                                ),
                                end: buildCronExpression(
                                  parsed.endTime,
                                  nextPreset,
                                ),
                              });
                            }}
                          >
                            {DAY_PRESETS.map((preset) => (
                              <MenuItem key={preset.value} value={preset.value}>
                                {preset.label}
                              </MenuItem>
                            ))}
                          </TextField>
                        </Grid>
                      </>
                    ) : (
                      <>
                        <Grid size={{ xs: 12, sm: 5.5 }}>
                          <TextField
                            fullWidth
                            size="small"
                            label="Start Cron (M H DOM MON DOW)"
                            placeholder="0 8 * * mon-fri"
                            value={entry.start}
                            error={!startValid}
                            helperText={
                              startValid
                                ? undefined
                                : "Must be a 5-field cron expression"
                            }
                            onChange={(event) =>
                              handleChangeEntry(idx, {
                                ...entry,
                                start: event.target.value,
                              })
                            }
                          />
                        </Grid>
                        <Grid size={{ xs: 10, sm: 5.5 }}>
                          <TextField
                            fullWidth
                            size="small"
                            label="End Cron (M H DOM MON DOW)"
                            placeholder="0 18 * * mon-fri"
                            value={entry.end}
                            error={!endValid}
                            helperText={
                              endValid
                                ? undefined
                                : "Must be a 5-field cron expression"
                            }
                            onChange={(event) =>
                              handleChangeEntry(idx, {
                                ...entry,
                                end: event.target.value,
                              })
                            }
                          />
                        </Grid>
                      </>
                    )}

                    <Grid
                      size={{ xs: 2, sm: 1 }}
                      sx={{ display: "flex", justifyContent: "flex-end" }}
                    >
                      <Tooltip title="Remove window">
                        <IconButton
                          size="small"
                          color="error"
                          aria-label="Remove schedule window"
                          onClick={() => handleRemove(idx)}
                        >
                          <TrashCan size={18} />
                        </IconButton>
                      </Tooltip>
                    </Grid>
                  </Grid>

                  <Stack
                    direction="row"
                    spacing={1}
                    alignItems="center"
                    flexWrap="wrap"
                    useFlexGap
                  >
                    <Typography variant="caption" color="text.secondary">
                      Cron: <code>{entry.start || "(empty)"}</code> &rarr;{" "}
                      <code>{entry.end || "(empty)"}</code>
                    </Typography>
                    {!parsed.isVisual && (
                      <Chip
                        size="small"
                        variant="outlined"
                        label="Custom cron"
                      />
                    )}
                    {parsed.isVisual && parsed.endTime < parsed.startTime && (
                      <Chip
                        size="small"
                        variant="outlined"
                        color="info"
                        label="Overnight window"
                      />
                    )}
                  </Stack>
                </Stack>
              </Paper>
            );
          })}
        </Stack>
      )}
    </Box>
  );
}

export function RecordingScheduleSection({
  schedule,
  onChange,
  continuousEnabled = true,
}: RecordingScheduleSectionProps) {
  const [showRawCron, setShowRawCron] = useState(false);
  const timezonesQuery = useProfileAvailableTimezones();
  const timezoneOptions = useMemo(
    () => timezonesQuery.data?.timezones ?? [],
    [timezonesQuery.data?.timezones],
  );

  const handleToggleEnabled = (checked: boolean) => {
    if (
      checked &&
      schedule.events.length === 0 &&
      schedule.continuous.length === 0
    ) {
      onChange({
        ...schedule,
        enabled: true,
        events: [createDefaultEntry()],
      });
      return;
    }
    onChange({
      ...schedule,
      enabled: checked,
    });
  };

  const hasAnyWindows =
    schedule.events.length > 0 || schedule.continuous.length > 0;

  return (
    <Stack spacing={2}>
      <Stack
        direction={{ xs: "column", sm: "row" }}
        justifyContent="space-between"
        alignItems={{ xs: "flex-start", sm: "center" }}
        spacing={1}
      >
        <FormControlLabel
          control={
            <Switch
              checked={schedule.enabled}
              onChange={(event) => handleToggleEnabled(event.target.checked)}
            />
          }
          label={
            <Stack direction="row" spacing={1} alignItems="center">
              <Time size={18} />
              <Typography variant="body1" sx={{ fontWeight: 500 }}>
                Restrict Recording to Schedule
              </Typography>
            </Stack>
          }
        />

        {schedule.enabled && (
          <FormControlLabel
            control={
              <Switch
                size="small"
                checked={showRawCron}
                onChange={(event) => setShowRawCron(event.target.checked)}
              />
            }
            label={
              <Stack direction="row" spacing={0.5} alignItems="center">
                <Code size={16} />
                <Typography variant="body2">Show Raw Cron</Typography>
              </Stack>
            }
          />
        )}
      </Stack>

      {!schedule.enabled && (
        <Typography variant="body2" color="text.secondary">
          Recording is active 24 hours a day according to the selected recording
          mode. Enable schedule restrictions to record only within specific days
          and time windows.
        </Typography>
      )}

      {schedule.enabled && (
        <Stack spacing={2.5}>
          {!hasAnyWindows && (
            <Alert severity="warning">
              Add at least one Event or Continuous recording time window,
              otherwise schedule restrictions will remain inactive on save.
            </Alert>
          )}

          <Autocomplete
            freeSolo
            size="small"
            options={timezoneOptions}
            value={schedule.timezone ?? ""}
            onChange={(_event, newValue) => {
              const trimmed =
                typeof newValue === "string" ? newValue.trim() : "";
              onChange({
                ...schedule,
                timezone: trimmed || null,
              });
            }}
            onInputChange={(_event, newInputValue, reason) => {
              if (reason === "input" || reason === "clear") {
                const trimmed = newInputValue.trim();
                onChange({
                  ...schedule,
                  timezone: trimmed || null,
                });
              }
            }}
            renderInput={(params) => (
              <TextField
                {...params}
                label="Schedule Timezone"
                placeholder="Server Local Time"
                helperText="Leave empty to use the server's local system timezone (or pick an IANA timezone)."
              />
            )}
          />

          <ScheduleWindowList
            title="Event Recording Windows"
            description="Motion and AI object events only trigger recordings inside these windows."
            entries={schedule.events}
            showRawCron={showRawCron}
            onUpdateEntries={(nextEvents) =>
              onChange({
                ...schedule,
                events: nextEvents,
              })
            }
          />

          {(continuousEnabled || schedule.continuous.length > 0) && (
            <>
              <Divider />
              <ScheduleWindowList
                title="Continuous Recording Windows"
                description="24/7 continuous segments only record inside these windows when continuous mode is enabled."
                entries={schedule.continuous}
                showRawCron={showRawCron}
                onUpdateEntries={(nextContinuous) =>
                  onChange({
                    ...schedule,
                    continuous: nextContinuous,
                  })
                }
              />
            </>
          )}
        </Stack>
      )}
    </Stack>
  );
}
