import { Locked } from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useEffect, useRef } from "react";

import {
  type AiModel,
  useAiModels,
  useMeasureAiModels,
} from "lib/api/recording";

function cameras(count: number) {
  return `${count} ${count === 1 ? "camera" : "cameras"}`;
}

/** What a model can do on this PC, in one line. */
export function describeAiModel(model: AiModel, measured: boolean): string {
  if (model.locked) return "Licence needed";
  if (!model.installed) return "Its file is missing. Install TNS again.";
  const facts = `Accuracy: ${model.accuracy}. Speed: ${model.speed}.`;
  if (model.cameras_counting === null) return facts;
  const about = measured ? "Handles" : "Handles about";
  return model.cameras_counting === 0
    ? `${facts} Too slow for this PC.`
    : `${facts} ${about} ${cameras(model.cameras_counting)} here.`;
}

interface AiModelInUseProps {
  /** The saved model, for a PC on which no camera uses AI yet. */
  saved: string;
  onChange: () => void;
}

/** The AI model on the page of one camera, where it cannot be chosen. */
export function AiModelInUse({ saved, onChange }: AiModelInUseProps) {
  const { data } = useAiModels();
  if (!data) return null;
  const id = data.in_use ?? saved;
  const model =
    data.models.find((one) => one.id === id) ??
    data.models.find((one) => one.locked);

  return (
    <Stack
      direction="row"
      spacing={1}
      useFlexGap
      sx={{ alignItems: "center", flexWrap: "wrap" }}
    >
      <Typography variant="body2">
        AI model: <strong>{model?.title ?? id}</strong> (same for all cameras)
      </Typography>
      <Button size="small" aria-label="Change AI model" onClick={onChange}>
        Change
      </Button>
    </Stack>
  );
}

interface AiModelSelectProps {
  value: string;
  /** Show it to somebody who came here to change the model. */
  focused?: boolean;
  onChange: (model: string) => void;
}

/** Choose the AI model of this PC. TNS suggests one, and never changes it by itself. */
export function AiModelSelect({
  value,
  focused = false,
  onChange,
}: AiModelSelectProps) {
  const { data } = useAiModels();
  const measure = useMeasureAiModels();
  const models = data?.models ?? [];
  const measuring = measure.isPending || (data?.measuring ?? false);
  // Whoever has YOLO from before keeps it until a free model is chosen
  const isOld =
    data !== undefined && !models.some((m) => !m.locked && m.id === value);
  const selected = isOld ? models.find((model) => model.locked)?.id : value;
  const current = models.find((model) => model.id === selected);
  const listRef = useRef<HTMLDivElement>(null);
  const loaded = data !== undefined;

  useEffect(() => {
    if (!focused || !loaded) return;
    const list =
      listRef.current?.querySelector<HTMLElement>('[role="combobox"]');
    list?.scrollIntoView({ block: "center" });
    list?.focus({ preventScroll: true });
  }, [focused, loaded]);

  return (
    <Stack spacing={1}>
      <TextField
        ref={listRef}
        select
        fullWidth
        size="small"
        label="AI Model"
        disabled={!loaded}
        value={data === undefined ? "" : (selected ?? "")}
        helperText={
          current && !current.locked
            ? `${current.summary} The same model is used for all cameras.`
            : undefined
        }
        onChange={(event) => onChange(event.target.value)}
        slotProps={{
          select: {
            renderValue: () => current?.title ?? "",
          },
        }}
      >
        {models.map((model) => (
          <MenuItem
            key={model.id}
            value={model.id}
            disabled={model.locked || !model.installed}
          >
            <Box sx={{ whiteSpace: "normal" }}>
              <Stack direction="row" spacing={1} alignItems="center">
                {model.locked && <Locked size={16} aria-label="Locked" />}
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                  {model.title}
                </Typography>
                {model.suggested && (
                  <Chip
                    size="small"
                    color="success"
                    label="Suggested for this PC"
                  />
                )}
              </Stack>
              <Typography variant="caption" color="text.secondary">
                {describeAiModel(model, data?.measured ?? false)}
              </Typography>
            </Box>
          </MenuItem>
        ))}
      </TextField>
      {isOld && (
        <Alert severity="info">
          YOLO goes on for now, but it needs a licence. Choose one of the free
          models. Lines, labels and counters stay as they are.
        </Alert>
      )}
      {data?.chip_untested && (
        <Alert severity="warning">
          The AI has not been tested on {data.chip} yet. TNS checks it at every
          start and uses the processor if it does not work.
        </Alert>
      )}
      <Stack direction="row" spacing={1} alignItems="center">
        <Button
          size="small"
          variant="outlined"
          disabled={measuring || data === undefined}
          startIcon={measuring ? <CircularProgress size={14} /> : undefined}
          onClick={() => measure.mutate()}
        >
          {measuring ? "Measuring..." : "Measure on this PC"}
        </Button>
        <Typography variant="caption" color="text.secondary">
          {data?.measured
            ? `Measured on ${data.chip}.`
            : "The number of cameras is an estimate. Measuring takes less than a minute."}
        </Typography>
      </Stack>
    </Stack>
  );
}
