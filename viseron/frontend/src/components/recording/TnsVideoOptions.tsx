import Box from "@mui/material/Box";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { KeyboardEvent } from "react";

import { MIN_EXPORT_PASSWORD } from "lib/api/recordings";

export interface TnsVideoChoice {
  password: string;
  confirm: string;
  includePlayer: boolean;
}

export const EMPTY_TNS_VIDEO_CHOICE: TnsVideoChoice = {
  password: "",
  confirm: "",
  includePlayer: true,
};

/** Returns why the export cannot start yet, or null. */
export function tnsVideoProblem({ password, confirm }: TnsVideoChoice) {
  if (!password && !confirm) {
    return null;
  }
  if (password.length < MIN_EXPORT_PASSWORD) {
    return `The password needs at least ${MIN_EXPORT_PASSWORD} characters`;
  }
  if (password !== confirm) {
    return "The passwords are not the same";
  }
  return null;
}

interface TnsVideoOptionsProps {
  value: TnsVideoChoice;
  onChange: (value: TnsVideoChoice) => void;
  /** False when no TNS Player is installed on this TNS. */
  playerAvailable: boolean;
}

// The menu around these fields would otherwise jump to items by the typed letters
const keepKeys = (event: KeyboardEvent) => event.stopPropagation();

export function TnsVideoOptions({
  value,
  onChange,
  playerAvailable,
}: TnsVideoOptionsProps) {
  const problem = tnsVideoProblem(value);
  return (
    <Box
      sx={{ mt: 1, display: "grid", gap: 1 }}
      data-testid="tns-video-options"
    >
      <TextField
        size="small"
        type="password"
        label="Password (optional)"
        autoComplete="new-password"
        value={value.password}
        onChange={(event) =>
          onChange({ ...value, password: event.target.value })
        }
        onKeyDown={keepKeys}
        slotProps={{ htmlInput: { "data-testid": "tns-video-password" } }}
      />
      <TextField
        size="small"
        type="password"
        label="Confirm password"
        autoComplete="new-password"
        value={value.confirm}
        disabled={!value.password}
        error={problem !== null}
        helperText={problem ?? " "}
        onChange={(event) =>
          onChange({ ...value, confirm: event.target.value })
        }
        onKeyDown={keepKeys}
        slotProps={{ htmlInput: { "data-testid": "tns-video-confirm" } }}
      />
      <Tooltip
        title={
          playerAvailable
            ? "Downloads a ZIP file with the video and TNS Player, so it plays on a computer without TNS."
            : "TNS Player is not installed on this TNS, so only the video is exported."
        }
      >
        <FormControlLabel
          control={
            <Checkbox
              size="small"
              checked={playerAvailable && value.includePlayer}
              disabled={!playerAvailable}
              onChange={(event) =>
                onChange({ ...value, includePlayer: event.target.checked })
              }
              slotProps={{
                input: {
                  // @ts-expect-error data attributes are passed to the input
                  "data-testid": "tns-video-include-player",
                },
              }}
            />
          }
          label="Include TNS Player"
        />
      </Tooltip>
      <Typography
        variant="caption"
        color="text.secondary"
        sx={{ maxWidth: 320 }}
      >
        Plays only in TNS Player and is always signed. Without a password anyone
        with TNS Player can open it.
      </Typography>
    </Box>
  );
}
