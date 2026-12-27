import {
  CheckmarkOutline,
  Notification,
  WarningAltFilled,
  WarningFilled,
} from "@carbon/icons-react";
import Badge from "@mui/material/Badge";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Divider from "@mui/material/Divider";
import IconButton from "@mui/material/IconButton";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import Popover from "@mui/material/Popover";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { useState } from "react";
import { Link as RouterLink } from "react-router-dom";

import { type SystemAlert, useAlerts, useDismissAlert } from "lib/api/alerts";
import {
  getDayjsFromDateTimeString,
  getDisplayDateStringFromDayjs,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";

const SHOWN_OLD_ALERTS = 10;

const when = (value: string) => {
  const date = getDayjsFromDateTimeString(value);
  return `${getDisplayDateStringFromDayjs(date)}, ${getTimeStringFromDayjs(date)}`;
};

function AlertItem({
  alert,
  isAdmin,
}: {
  alert: SystemAlert;
  isAdmin: boolean;
}) {
  const theme = useTheme();
  const dismiss = useDismissAlert();
  const over = alert.closed_at !== null;
  // It was over before anybody could be told
  const isReport = alert.kind === "pc_asleep";
  return (
    <ListItem alignItems="flex-start" data-testid={`alert-${alert.id}`}>
      <ListItemIcon sx={{ minWidth: 34, mt: 0.75 }}>
        {over ? (
          <CheckmarkOutline size={20} color={theme.palette.text.secondary} />
        ) : alert.critical ? (
          <WarningFilled size={20} color={theme.palette.error.main} />
        ) : (
          <WarningAltFilled size={20} color={theme.palette.warning.main} />
        )}
      </ListItemIcon>
      <ListItemText
        primary={alert.title}
        secondary={
          <>
            {over && !isReport ? null : alert.message}
            {isReport ? null : (
              <>
                {over ? null : <br />}
                {over && alert.closed_at
                  ? `${when(alert.opened_at)} – ${when(alert.closed_at)}`
                  : `Since ${when(alert.opened_at)}`}
              </>
            )}
          </>
        }
        slotProps={{
          primary: {
            sx: {
              fontWeight: over ? 400 : 600,
              color: over ? "text.secondary" : "text.primary",
            },
          },
        }}
      />
      {isReport && !over && isAdmin ? (
        <Button
          size="small"
          sx={{ flexShrink: 0, ml: 1 }}
          disabled={dismiss.isPending}
          onClick={() => dismiss.mutate(alert.id)}
        >
          Got it
        </Button>
      ) : null}
    </ListItem>
  );
}

/** A bell with everything that is wrong right now, and what was wrong before. */
export function AlertsMenu({ isAdmin }: { isAdmin: boolean }) {
  const { data, isError } = useAlerts();
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const alerts = data ?? [];
  const open = alerts.filter((alert) => alert.closed_at === null);
  const old = alerts
    .filter((alert) => alert.closed_at !== null)
    .slice(0, SHOWN_OLD_ALERTS);
  const label = open.length > 0 ? `Alerts: ${open.length} open` : "Alerts";
  const close = () => setAnchor(null);

  return (
    <>
      <Tooltip title={label} enterDelay={300}>
        <IconButton
          color="primary"
          aria-label={label}
          aria-haspopup="dialog"
          onClick={(event) => setAnchor(event.currentTarget)}
        >
          <Badge
            badgeContent={open.length}
            color={open.some((alert) => alert.critical) ? "error" : "warning"}
          >
            <Notification />
          </Badge>
        </IconButton>
      </Tooltip>
      <Popover
        open={Boolean(anchor)}
        anchorEl={anchor}
        onClose={close}
        anchorOrigin={{ vertical: "bottom", horizontal: "right" }}
        transformOrigin={{ vertical: "top", horizontal: "right" }}
        slotProps={{
          paper: { sx: { width: 420, maxWidth: "calc(100vw - 32px)" } },
        }}
      >
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            px: 2,
            pt: 1.5,
          }}
        >
          <Typography variant="h6">Alerts</Typography>
          {isAdmin ? (
            <Button
              size="small"
              component={RouterLink}
              to="/settings/recording"
              onClick={close}
            >
              Settings
            </Button>
          ) : null}
        </Box>
        {open.length > 0 ? (
          <List dense aria-label="Open alerts">
            {open.map((alert) => (
              <AlertItem key={alert.id} alert={alert} isAdmin={isAdmin} />
            ))}
          </List>
        ) : (
          <Typography color="text.secondary" sx={{ px: 2, py: 2 }}>
            {isError
              ? "The alerts could not be loaded."
              : "Everything is working."}
          </Typography>
        )}
        {old.length > 0 ? (
          <>
            <Divider />
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{ display: "block", px: 2, pt: 1 }}
            >
              Earlier
            </Typography>
            <List dense aria-label="Earlier alerts">
              {old.map((alert) => (
                <AlertItem key={alert.id} alert={alert} isAdmin={isAdmin} />
              ))}
            </List>
          </>
        ) : null}
      </Popover>
    </>
  );
}
