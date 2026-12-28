import Alert from "@mui/material/Alert";
import FormControlLabel from "@mui/material/FormControlLabel";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import Typography from "@mui/material/Typography";

import { useRecordingSpace } from "lib/api/recording";
import { describeSpace, estimateSpace } from "lib/recordingSpace";

interface RecordAroundTheClockProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  /** Bitrate of the main stream of each new camera, null where it is unknown. */
  bitrates: Array<number | null>;
}

export function RecordAroundTheClock({
  checked,
  onChange,
  bitrates,
}: RecordAroundTheClockProps) {
  const space = useRecordingSpace();
  const shown = checked && bitrates.length > 0 && space.data;
  const estimate = shown ? estimateSpace(space.data, bitrates) : null;
  const text =
    shown && estimate
      ? describeSpace(space.data, estimate, bitrates.length)
      : null;

  return (
    <Stack spacing={0.5}>
      <FormControlLabel
        control={
          <Switch
            checked={checked}
            onChange={(event) => onChange(event.target.checked)}
            size="small"
          />
        }
        label="Record 24/7"
      />
      {text && !estimate?.enough ? (
        <Alert severity="warning">{text}</Alert>
      ) : null}
      {text && estimate?.enough ? (
        <Typography variant="caption" color="text.secondary">
          {text}
        </Typography>
      ) : null}
      {!checked ? (
        <Typography variant="caption" color="text.secondary">
          Without this, only live view works until you turn on another way to
          record.
        </Typography>
      ) : null}
    </Stack>
  );
}
