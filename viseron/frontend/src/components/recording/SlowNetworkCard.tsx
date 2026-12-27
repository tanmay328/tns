import Autocomplete from "@mui/material/Autocomplete";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import FormControlLabel from "@mui/material/FormControlLabel";
import Radio from "@mui/material/Radio";
import RadioGroup from "@mui/material/RadioGroup";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";

import {
  type SlowNetworkAction,
  useSlowNetworkSettings,
  useUpdateSlowNetworkSettings,
} from "lib/api/recording";

const CHOICES: Array<{
  value: SlowNetworkAction;
  title: string;
  description: string;
}> = [
  {
    value: "warn",
    title: "Only warn me",
    description:
      "Recordings keep their full quality, but parts of the video can be missing.",
  },
  {
    value: "sub_stream",
    title: "Record the sub stream until the network recovers",
    description:
      "Less detail, but fewer gaps. TNS switches one camera at a time, and only as many as needed. It tries full quality again after about 10 good minutes. Every switch costs a second or two of video.",
  },
];

/** Saves every change at once, because it has nothing to do with the recording mode. */
export function SlowNetworkCard({
  cameras,
}: {
  cameras: Record<string, { name: string }>;
}) {
  const { data } = useSlowNetworkSettings();
  const update = useUpdateSlowNetworkSettings();
  if (!data) {
    return null;
  }
  const { action, full_quality, without_sub_stream } = {
    ...data,
    ...(update.isPending ? update.variables : null),
  };
  const nameOf = (identifier: string) =>
    cameras[identifier]?.name ?? identifier;
  const choices = Object.keys(cameras).filter(
    (identifier) => !without_sub_stream.includes(identifier),
  );

  return (
    <Card
      variant="outlined"
      sx={{ borderRadius: 2 }}
      data-testid="slow-network-card"
    >
      <CardContent sx={{ p: 2.5 }}>
        <Typography variant="h6" sx={{ fontWeight: 700 }}>
          When the Network Is Too Slow
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 1.5 }}>
          TNS always warns you when video gets lost on its way from the cameras.
          Changes here are saved at once.
        </Typography>
        <RadioGroup
          aria-label="When the network is too slow"
          value={action}
          onChange={(event) =>
            update.mutate({ action: event.target.value as SlowNetworkAction })
          }
        >
          {CHOICES.map(({ value, title, description }) => (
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
        {action === "sub_stream" ? (
          <>
            <Autocomplete
              multiple
              disableCloseOnSelect
              size="small"
              sx={{ mt: 2 }}
              disabled={update.isPending}
              options={choices}
              getOptionLabel={nameOf}
              value={full_quality.filter((camera) => choices.includes(camera))}
              onChange={(_event, value) =>
                update.mutate({ full_quality: value })
              }
              renderInput={(params) => (
                <TextField
                  {...params}
                  label="Always full quality"
                  helperText="These cameras never switch, even if parts of their video get lost."
                />
              )}
            />
            {without_sub_stream.length > 0 ? (
              <Typography
                variant="body2"
                color="text.secondary"
                sx={{ mt: 1.5 }}
              >
                No sub stream, so always full quality:{" "}
                {without_sub_stream.map(nameOf).join(", ")}
              </Typography>
            ) : null}
          </>
        ) : null}
      </CardContent>
    </Card>
  );
}
