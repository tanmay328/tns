import { View, ViewOff } from "@carbon/icons-react";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import { useState } from "react";

import { cameraPasswordProblem } from "lib/cameraPassword";

export interface NewPassword {
  password: string;
  repeat: string;
}

export function isNewPasswordValid({ password, repeat }: NewPassword): boolean {
  return cameraPasswordProblem(password) === null && password === repeat;
}

/** New password typed twice, with the rules all supported cameras share. */
export function NewCameraPassword({
  value,
  onChange,
}: {
  value: NewPassword;
  onChange: (value: NewPassword) => void;
}) {
  const [visible, setVisible] = useState(false);
  const problem = value.password ? cameraPasswordProblem(value.password) : null;
  const mismatch = Boolean(value.repeat) && value.repeat !== value.password;
  return (
    <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
      <TextField
        label="New password"
        size="small"
        fullWidth
        type={visible ? "text" : "password"}
        autoComplete="new-password"
        value={value.password}
        error={problem !== null}
        helperText={problem ?? "8 to 16 characters with letters and digits"}
        onChange={(e) => onChange({ ...value, password: e.target.value })}
        slotProps={{
          input: {
            endAdornment: (
              <InputAdornment position="end">
                <IconButton
                  size="small"
                  aria-label={visible ? "Hide password" : "Show password"}
                  onClick={() => setVisible(!visible)}
                >
                  {visible ? <ViewOff size={16} /> : <View size={16} />}
                </IconButton>
              </InputAdornment>
            ),
          },
        }}
      />
      <TextField
        label="Repeat password"
        size="small"
        fullWidth
        type={visible ? "text" : "password"}
        autoComplete="new-password"
        value={value.repeat}
        error={mismatch}
        helperText={mismatch ? "The passwords are different" : " "}
        onChange={(e) => onChange({ ...value, repeat: e.target.value })}
      />
    </Stack>
  );
}
