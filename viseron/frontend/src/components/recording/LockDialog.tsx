import Autocomplete from "@mui/material/Autocomplete";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogContentText from "@mui/material/DialogContentText";
import DialogTitle from "@mui/material/DialogTitle";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import { DatePicker } from "@mui/x-date-pickers/DatePicker";
import { DateTimePicker } from "@mui/x-date-pickers/DateTimePicker";
import { Dayjs } from "dayjs";
import { useState } from "react";

import { MAX_LOCK_REASON, useAddLocks } from "lib/api/locks";
import { joinNames } from "lib/helpers/cameraNames";
import {
  getDayjs,
  getDayjsFromUnixTimestamp,
  getDisplayDateFormat,
  getDisplayDateStringFromDayjs,
  getDisplayDateTimeFormat,
  getTimeStringFromDayjs,
  is12HourFormat,
} from "lib/helpers/dates";

export function formatPeriod(start: number, end: number): string {
  const from = getDayjsFromUnixTimestamp(start);
  const to = getDayjsFromUnixTimestamp(end);
  const day = getDisplayDateStringFromDayjs(from);
  const lastDay = getDisplayDateStringFromDayjs(to);
  return `${day}, ${getTimeStringFromDayjs(from)} to ${
    day === lastDay ? "" : `${lastDay}, `
  }${getTimeStringFromDayjs(to)}`;
}

interface LockDialogProps {
  onClose: () => void;
  cameras: Array<{ identifier: string; name: string }>;
  /** Without it, the user chooses the time. In seconds since 1970. */
  period?: { start: number; end: number };
  /** Begin with none of the cameras, and let the user choose. */
  canChooseCameras?: boolean;
}

/** Render it only while it is open, so it always begins empty. */
export function LockDialog({
  onClose,
  cameras: offered,
  period,
  canChooseCameras = false,
}: LockDialogProps) {
  const [cameras, setCameras] = useState(canChooseCameras ? [] : offered);
  const [start, setStart] = useState<Dayjs | null>(null);
  const [end, setEnd] = useState<Dayjs | null>(null);
  const [reason, setReason] = useState("");
  const [until, setUntil] = useState<Dayjs | null>(null);
  const addLocks = useAddLocks();
  const chosen =
    period ??
    (start?.isValid() && end?.isValid()
      ? { start: start.unix(), end: end.unix() }
      : null);
  const isUntilWrong =
    until !== null && !(until.isValid() && until.endOf("day").isAfter());
  const isReady =
    chosen !== null &&
    chosen.end > chosen.start &&
    reason.trim() !== "" &&
    !isUntilWrong &&
    cameras.length > 0;

  const pickers = [
    { label: "From", value: start, onChange: setStart, min: undefined },
    { label: "To", value: end, onChange: setEnd, min: start ?? undefined },
  ];

  return (
    <Dialog open onClose={onClose} maxWidth="xs" fullWidth>
      <DialogTitle>Lock recordings</DialogTitle>
      <DialogContent>
        <DialogContentText>
          {cameras.length > 0
            ? `TNS does not delete these recordings of ${joinNames(
                cameras.map(({ name }) => name),
              )} until they are unlocked.`
            : "Select a camera first."}
        </DialogContentText>
        <Stack spacing={2.5} sx={{ mt: 2 }}>
          {canChooseCameras ? (
            <Autocomplete
              multiple
              size="small"
              options={offered}
              value={cameras}
              onChange={(_event, value) => setCameras(value)}
              getOptionLabel={({ name }) => name}
              getOptionKey={({ identifier }) => identifier}
              isOptionEqualToValue={(a, b) => a.identifier === b.identifier}
              renderInput={(params) => (
                <TextField {...params} label="Cameras" />
              )}
            />
          ) : null}
          {period ? (
            <DialogContentText color="text.primary">
              {formatPeriod(period.start, period.end)}
            </DialogContentText>
          ) : (
            pickers.map(({ label, value, onChange, min }) => (
              <DateTimePicker
                key={label}
                label={label}
                views={["year", "month", "day", "hours", "minutes", "seconds"]}
                value={value}
                onChange={onChange}
                closeOnSelect={false}
                ampm={is12HourFormat()}
                minDateTime={min}
                maxDateTime={getDayjs()}
                format={getDisplayDateTimeFormat()}
              />
            ))
          )}
          <TextField
            label="Reason"
            required
            autoFocus
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            placeholder="For example: break-in, for the police"
            slotProps={{ htmlInput: { maxLength: MAX_LOCK_REASON } }}
          />
          <DatePicker
            label="Unlock after (optional)"
            value={until}
            onChange={setUntil}
            disablePast
            format={getDisplayDateFormat()}
            slotProps={{
              field: { clearable: true },
              textField: {
                helperText: "Empty: locked until a Super Admin unlocks it",
              },
            }}
          />
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose} disabled={addLocks.isPending}>
          Cancel
        </Button>
        <Button
          variant="contained"
          disabled={!isReady}
          loading={addLocks.isPending}
          onClick={() => {
            if (!chosen) return;
            addLocks.mutate(
              {
                cameras,
                start_timestamp: chosen.start,
                end_timestamp: chosen.end,
                reason: reason.trim(),
                expires_at: until ? until.endOf("day").unix() : null,
              },
              { onSuccess: onClose },
            );
          }}
        >
          Lock
        </Button>
      </DialogActions>
    </Dialog>
  );
}
