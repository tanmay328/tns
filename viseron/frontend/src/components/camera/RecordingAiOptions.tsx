import { ChevronDown } from "@carbon/icons-react";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { ReactNode } from "react";

import { RecordAroundTheClock } from "components/camera/RecordAroundTheClock";
import { AddCameraPayload } from "lib/api/cameras";
import {
  MotionConnection,
  motionSourceLabel,
  noOwnDetectionReason,
} from "lib/motionSource";

export interface RecordingAiValues {
  motionDetector: AddCameraPayload["motion_detector"];
  enableYolo: boolean;
  triggerMotionRecording: boolean;
  continuousRecording: boolean;
}

interface RecordingAiOptionsProps {
  values: RecordingAiValues;
  onChange: (change: Partial<RecordingAiValues>) => void;
  expanded: boolean;
  onExpandedChange: (expanded: boolean) => void;
  connection: MotionConnection;
  /** The camera or NVR can report motion, because ONVIF is on. */
  ownDetection: boolean;
  /** Bitrate of the main stream of each new camera, null where it is unknown. */
  bitrates: Array<number | null>;
  /** Extra switches shown above the shared ones. */
  extraSwitches?: ReactNode;
}

export function RecordingAiOptions({
  values,
  onChange,
  expanded,
  onExpandedChange,
  connection,
  ownDetection,
  bitrates,
  extraSwitches = null,
}: RecordingAiOptionsProps) {
  return (
    <>
      <RecordAroundTheClock
        checked={values.continuousRecording}
        onChange={(continuousRecording) => onChange({ continuousRecording })}
        bitrates={bitrates}
      />
      <Accordion
        disableGutters
        variant="outlined"
        expanded={expanded}
        onChange={(_event, next) => onExpandedChange(next)}
        slotProps={{ transition: { unmountOnExit: true } }}
        data-testid="advanced-recording-ai-accordion"
      >
        <AccordionSummary expandIcon={<ChevronDown size={18} />}>
          <Typography variant="subtitle2">Motion &amp; AI</Typography>
        </AccordionSummary>
        <AccordionDetails>
          <Stack spacing={1.5}>
            <Grid container spacing={2} alignItems="center">
              <Grid size={{ xs: 12, sm: extraSwitches ? 5 : 6 }}>
                <TextField
                  select
                  label="Motion detected by"
                  value={
                    values.motionDetector === "onvif" && !ownDetection
                      ? "mog2"
                      : values.motionDetector
                  }
                  helperText={
                    ownDetection ? undefined : noOwnDetectionReason(connection)
                  }
                  onChange={(e) =>
                    onChange({
                      motionDetector: e.target
                        .value as RecordingAiValues["motionDetector"],
                    })
                  }
                  fullWidth
                  size="small"
                >
                  <MenuItem value="none">Nothing (off)</MenuItem>
                  {ownDetection ? (
                    <MenuItem value="onvif">
                      {motionSourceLabel("camera_first", connection)}
                    </MenuItem>
                  ) : null}
                  <MenuItem value="mog2">
                    {motionSourceLabel("tns", connection)}
                  </MenuItem>
                </TextField>
              </Grid>
              <Grid size={{ xs: 12, sm: extraSwitches ? 7 : 6 }}>
                <Stack spacing={0.25}>
                  {extraSwitches}
                  <FormControlLabel
                    control={
                      <Switch
                        checked={values.enableYolo}
                        onChange={(e) =>
                          onChange({ enableYolo: e.target.checked })
                        }
                        size="small"
                      />
                    }
                    label="Enable AI Detection (YOLO)"
                  />
                  <FormControlLabel
                    control={
                      <Switch
                        checked={values.triggerMotionRecording}
                        disabled={values.motionDetector === "none"}
                        onChange={(e) =>
                          onChange({ triggerMotionRecording: e.target.checked })
                        }
                        size="small"
                      />
                    }
                    label="Record on Motion"
                  />
                </Stack>
              </Grid>
            </Grid>
          </Stack>
        </AccordionDetails>
      </Accordion>

      <Typography variant="caption" color="text.secondary">
        Motion and AI detection start off. You can change all of this later in
        Settings → Recording.
      </Typography>
    </>
  );
}
