import { ChevronDown } from "@carbon/icons-react";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Alert from "@mui/material/Alert";
import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { ReactNode } from "react";

import { AddCameraPayload } from "lib/api/cameras";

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
  /** Continuous recording is on here but its storage tier is off globally. */
  showStorageHint: boolean;
  /** Extra switches shown above the shared ones. */
  extraSwitches?: ReactNode;
}

export function RecordingAiOptions({
  values,
  onChange,
  expanded,
  onExpandedChange,
  showStorageHint,
  extraSwitches = null,
}: RecordingAiOptionsProps) {
  return (
    <>
      <Accordion
        disableGutters
        variant="outlined"
        expanded={expanded}
        onChange={(_event, next) => onExpandedChange(next)}
        slotProps={{ transition: { unmountOnExit: true } }}
        data-testid="advanced-recording-ai-accordion"
      >
        <AccordionSummary expandIcon={<ChevronDown size={18} />}>
          <Typography variant="subtitle2">
            Advanced Recording &amp; AI
          </Typography>
        </AccordionSummary>
        <AccordionDetails>
          <Stack spacing={1.5}>
            <Grid container spacing={2} alignItems="center">
              <Grid size={{ xs: 12, sm: extraSwitches ? 5 : 6 }}>
                <TextField
                  select
                  label="Motion Detector"
                  value={values.motionDetector}
                  onChange={(e) =>
                    onChange({
                      motionDetector: e.target
                        .value as RecordingAiValues["motionDetector"],
                    })
                  }
                  fullWidth
                  size="small"
                >
                  <MenuItem value="onvif">
                    ONVIF Camera / NVR Hardware Events (Ultra-Low CPU,
                    Auto-Fallback to MOG2)
                  </MenuItem>
                  <MenuItem value="mog2">
                    MOG2 (Local Hardware-Accelerated Video Analysis)
                  </MenuItem>
                  <MenuItem value="background_subtractor">
                    Background Subtractor (Local Video Analysis)
                  </MenuItem>
                  <MenuItem value="none">None</MenuItem>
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
                  <FormControlLabel
                    control={
                      <Switch
                        checked={values.continuousRecording}
                        onChange={(e) =>
                          onChange({ continuousRecording: e.target.checked })
                        }
                        size="small"
                      />
                    }
                    label="24/7 Continuous Recording"
                  />
                </Stack>
              </Grid>
            </Grid>

            {showStorageHint ? (
              <Alert severity="info">
                Continuous Storage retention is currently off in Settings →
                Recording &amp; Storage. Enable it there (and restart TNS) for
                24/7 continuous footage to be retained.
              </Alert>
            ) : null}
          </Stack>
        </AccordionDetails>
      </Accordion>

      <Typography variant="caption" color="text.secondary">
        Everything starts Off for instant Live View — enable Recording, Motion,
        or AI anytime here or in Settings → Recording
      </Typography>
    </>
  );
}
