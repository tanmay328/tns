import { ErrorFilled, WarningAltFilled } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import Divider from "@mui/material/Divider";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { alpha, useTheme } from "@mui/material/styles";
import { useContext } from "react";

import { ViseronContext } from "context/ViseronContext";
import type { SetupError } from "lib/types";

const SOURCE_LABELS: Record<string, string> = {
  validation: "Setting not valid",
  setup: "Did not start",
  setup_domains: "Did not start",
  domain: "Trying again",
  import: "Part missing",
};

function ErrorItem({ error }: { error: SetupError }) {
  const theme = useTheme();
  const isRetrying = error.source === "domain";
  const place = [error.domain, error.identifier].filter(Boolean).join(" / ");

  return (
    <Box sx={{ py: 1.25 }}>
      <Stack direction="row" spacing={1} alignItems="center" sx={{ mb: 0.5 }}>
        {isRetrying ? (
          <WarningAltFilled size={16} color={theme.palette.warning.main} />
        ) : (
          <ErrorFilled size={16} color={theme.palette.error.main} />
        )}
        <Typography variant="body2" sx={{ fontWeight: 700 }}>
          {error.component_name || "Unknown"}
        </Typography>
        <Chip
          size="small"
          variant="outlined"
          color={isRetrying ? "warning" : "error"}
          label={SOURCE_LABELS[error.source] ?? error.source}
        />
      </Stack>
      {place ? (
        <Typography variant="caption" color="text.secondary" component="div">
          {place}
        </Typography>
      ) : null}
      <Typography
        variant="body2"
        color="text.secondary"
        sx={{ wordBreak: "break-word" }}
      >
        {error.message}
      </Typography>
    </Box>
  );
}

export function SetupErrors() {
  const theme = useTheme();
  const { setupStatus } = useContext(ViseronContext);

  const errors = setupStatus.components.flatMap((component): SetupError[] => [
    ...component.errors,
    ...(component.validation_error
      ? [
          {
            source: "validation",
            message: component.validation_error,
            component_name: component.name,
          },
        ]
      : []),
  ]);

  if (errors.length === 0) {
    return null;
  }

  return (
    <Card
      variant="outlined"
      sx={{ mb: 3, borderColor: alpha(theme.palette.error.main, 0.4) }}
    >
      <CardContent>
        <Typography variant="h6" component="h2" sx={{ fontWeight: 700 }}>
          Setup Errors ({errors.length})
        </Typography>
        <Stack divider={<Divider />}>
          {errors.map((error) => (
            <ErrorItem
              key={`${error.component_name}-${error.domain}-${error.identifier}-${error.source}-${error.message}`}
              error={error}
            />
          ))}
        </Stack>
      </CardContent>
    </Card>
  );
}
