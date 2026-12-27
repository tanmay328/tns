import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import FormGroup from "@mui/material/FormGroup";
import MenuItem from "@mui/material/MenuItem";
import Radio from "@mui/material/Radio";
import RadioGroup from "@mui/material/RadioGroup";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useState } from "react";

import {
  type DiskAction,
  useAlertSettings,
  useSendTestAlert,
  useUpdateAlertSettings,
} from "lib/api/alerts";

const OFFLINE_CHOICES = [
  { seconds: 0, label: "Right away" },
  { seconds: 30, label: "30 seconds" },
  { seconds: 60, label: "1 minute" },
  { seconds: 120, label: "2 minutes" },
  { seconds: 300, label: "5 minutes" },
  { seconds: 900, label: "15 minutes" },
];

const DISK_CHOICES: Array<{
  value: DiskAction;
  title: string;
  description: string;
}> = [
  {
    value: "warn",
    title: "Only warn me",
    description: "Recording stops when the drive is full.",
  },
  {
    value: "delete_oldest",
    title: "Delete the oldest continuous recordings (recommended)",
    description:
      "Recording goes on. Only as much is deleted as needed, never event clips and never files that TNS did not record.",
  },
];

const channelName = (channel: string) =>
  channel === "mqtt"
    ? "MQTT"
    : channel.charAt(0).toUpperCase() + channel.slice(1);

/** Saves every change at once, like the card for slow networks. */
export function AlertSettingsCard() {
  const { data } = useAlertSettings();
  const update = useUpdateAlertSettings();
  const test = useSendTestAlert();
  const [reserve, setReserve] = useState<string | null>(null);
  if (!data) {
    return null;
  }
  const settings = { ...data, ...(update.isPending ? update.variables : null) };
  const choices = OFFLINE_CHOICES.some(
    ({ seconds }) => seconds === settings.offline_after_seconds,
  )
    ? OFFLINE_CHOICES
    : [
        ...OFFLINE_CHOICES,
        {
          seconds: settings.offline_after_seconds,
          label: `${settings.offline_after_seconds} seconds`,
        },
      ];
  const reserveText = reserve ?? settings.disk_reserve_gb?.toString() ?? "";
  const reserveValue = reserveText.trim() === "" ? null : Number(reserveText);
  const reserveIsValid =
    reserveValue === null || (reserveValue >= 1 && reserveValue <= 100_000);
  const saveReserve = () => {
    if (reserve === null || !reserveIsValid) {
      return;
    }
    setReserve(null);
    if (reserveValue !== settings.disk_reserve_gb) {
      update.mutate({ disk_reserve_gb: reserveValue });
    }
  };
  const usedChannels = settings.channels.filter((channel) =>
    data.available_channels.includes(channel),
  );

  return (
    <Card
      variant="outlined"
      sx={{ borderRadius: 2 }}
      data-testid="alert-settings-card"
    >
      <CardContent sx={{ p: 2.5 }}>
        <Typography variant="h6" sx={{ fontWeight: 700 }}>
          Alerts
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          The bell in the top bar shows within seconds when a camera is offline,
          and also when video gets lost, detection gets no pictures, a drive
          gets full, or this PC was asleep. Changes here are saved at once.
        </Typography>

        <Typography sx={{ fontWeight: 600 }}>Also send alerts to</Typography>
        {data.available_channels.length > 0 ? (
          <>
            <FormGroup row>
              {data.available_channels.map((channel) => (
                <FormControlLabel
                  key={channel}
                  disabled={update.isPending}
                  control={
                    <Checkbox
                      checked={settings.channels.includes(channel)}
                      onChange={(event) =>
                        update.mutate({
                          channels: event.target.checked
                            ? [...settings.channels, channel]
                            : settings.channels.filter(
                                (item) => item !== channel,
                              ),
                        })
                      }
                    />
                  }
                  label={channelName(channel)}
                />
              ))}
            </FormGroup>
            <TextField
              select
              size="small"
              label="Send a message when a camera is offline for"
              sx={{ minWidth: 340, my: 1.5, display: "flex", maxWidth: 340 }}
              disabled={update.isPending}
              value={settings.offline_after_seconds}
              helperText="Longer times mean fewer messages when the network is weak."
              onChange={(event) =>
                update.mutate({
                  offline_after_seconds: Number(event.target.value),
                })
              }
            >
              {choices.map(({ seconds, label }) => (
                <MenuItem key={seconds} value={seconds}>
                  {label}
                </MenuItem>
              ))}
            </TextField>
            <Button
              size="small"
              variant="outlined"
              disabled={
                usedChannels.length === 0 || update.isPending || test.isPending
              }
              onClick={() => test.mutate()}
            >
              Send a test alert
            </Button>
          </>
        ) : (
          <Typography variant="body2" color="text.secondary">
            Set up Telegram, Discord, Gotify or MQTT in the configuration to get
            alerts on your phone. A webhook can use the events alert/opened and
            alert/closed.
          </Typography>
        )}

        <Typography sx={{ mt: 2.5, fontWeight: 600 }}>
          When a recording drive is almost full
        </Typography>
        <RadioGroup
          aria-label="When a recording drive is almost full"
          value={settings.disk_action}
          onChange={(event) =>
            update.mutate({ disk_action: event.target.value as DiskAction })
          }
        >
          {DISK_CHOICES.map(({ value, title, description }) => (
            <FormControlLabel
              key={value}
              value={value}
              disabled={update.isPending}
              control={<Radio sx={{ alignSelf: "flex-start" }} />}
              label={
                <>
                  <Typography sx={{ mt: 1 }}>{title}</Typography>
                  <Typography variant="body2" color="text.secondary">
                    {description}
                  </Typography>
                </>
              }
            />
          ))}
        </RadioGroup>
        <Box sx={{ mt: 2 }}>
          <TextField
            size="small"
            type="number"
            label="Keep free (GB)"
            placeholder="Automatic"
            sx={{ minWidth: 260 }}
            disabled={update.isPending}
            value={reserveText}
            error={!reserveIsValid}
            helperText={
              reserveIsValid
                ? "Empty: 5 % of the drive, between 2 and 50 GB."
                : "Enter at least 1 GB, or leave it empty."
            }
            slotProps={{
              inputLabel: { shrink: true },
              htmlInput: { min: 1, step: 1 },
            }}
            onChange={(event) => setReserve(event.target.value)}
            onBlur={saveReserve}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                saveReserve();
              }
            }}
          />
        </Box>
      </CardContent>
    </Card>
  );
}
