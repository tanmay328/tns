import { DataBase, Network_2 as NetworkIcon } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Paper from "@mui/material/Paper";
import Radio from "@mui/material/Radio";
import RadioGroup from "@mui/material/RadioGroup";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { ReactNode, useState } from "react";

export type AddDevicesMode = "nvr" | "direct" | "single";

const CHOICES: Array<{
  value: "nvr" | "direct";
  icon: ReactNode;
  title: string;
  description: string;
}> = [
  {
    value: "nvr",
    icon: <DataBase size={32} />,
    title: "Through an NVR / DVR",
    description:
      "The cameras are plugged into a recorder. TNS adds the recorder's channels.",
  },
  {
    value: "direct",
    icon: <NetworkIcon size={32} />,
    title: "Direct to IP cameras",
    description:
      "No recorder needed. TNS finds the cameras on your network and connects to each one.",
  },
];

export function AddDevicesDialog({
  onClose,
  onContinue,
}: {
  onClose: () => void;
  onContinue: (mode: AddDevicesMode) => void;
}) {
  const [choice, setChoice] = useState<"nvr" | "direct">("nvr");

  return (
    <Dialog open onClose={onClose} maxWidth="sm" fullWidth>
      <DialogTitle>Add Devices</DialogTitle>
      <DialogContent>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          How are the cameras at this site connected?
        </Typography>
        <RadioGroup
          aria-label="How cameras are connected"
          value={choice}
          onChange={(e) => setChoice(e.target.value as "nvr" | "direct")}
        >
          <Stack direction={{ xs: "column", sm: "row" }} spacing={2}>
            {CHOICES.map(({ value, icon, title, description }) => {
              const selected = choice === value;
              return (
                <Paper
                  key={value}
                  component="label"
                  variant="outlined"
                  sx={{
                    flex: 1,
                    p: 2,
                    cursor: "pointer",
                    borderRadius: 2,
                    borderColor: selected ? "primary.main" : "divider",
                    bgcolor: selected ? "action.selected" : "transparent",
                    "&:hover": { borderColor: "primary.main" },
                    "&:focus-within": { borderColor: "primary.main" },
                  }}
                >
                  <Stack
                    direction="row"
                    justifyContent="space-between"
                    alignItems="flex-start"
                  >
                    <Box
                      sx={{
                        color: selected ? "primary.main" : "text.secondary",
                      }}
                    >
                      {icon}
                    </Box>
                    <Radio
                      value={value}
                      size="small"
                      sx={{ p: 0 }}
                      slotProps={{ input: { "aria-label": title } }}
                    />
                  </Stack>
                  <Typography sx={{ fontWeight: 600, mt: 1 }}>
                    {title}
                  </Typography>
                  <Typography variant="body2" color="text.secondary">
                    {description}
                  </Typography>
                </Paper>
              );
            })}
          </Stack>
        </RadioGroup>
        <Button
          size="small"
          onClick={() => onContinue("single")}
          sx={{ mt: 2, textTransform: "none" }}
        >
          Add one camera by its RTSP address
        </Button>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="contained" onClick={() => onContinue(choice)}>
          Continue
        </Button>
      </DialogActions>
    </Dialog>
  );
}
