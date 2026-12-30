import { Power, Renew } from "@carbon/icons-react";
import Alert, { type AlertColor } from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogContentText from "@mui/material/DialogContentText";
import DialogTitle from "@mui/material/DialogTitle";
import Link from "@mui/material/Link";
import Stack from "@mui/material/Stack";
import { useContext, useState } from "react";
import { Link as RouterLink } from "react-router-dom";

import { ViseronContext } from "context/ViseronContext";
import { reloadConfig, restartTns } from "lib/commands";

type Notice = { severity: AlertColor; text: string };

export function SystemControls() {
  const { connection, connected, safeMode } = useContext(ViseronContext);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);

  const handleReload = async () => {
    if (!connection) {
      return;
    }
    setBusy(true);
    setNotice(null);
    try {
      const result = await reloadConfig(connection);
      if (!result.success) {
        setNotice({
          severity: "error",
          text: "The settings were not loaded, because some of them are not valid. See Setup Errors.",
        });
      } else if (result.restart_required) {
        setNotice({
          severity: "warning",
          text: "The settings are loaded. Some of them need a restart of TNS.",
        });
      } else {
        setNotice({ severity: "success", text: "The settings are loaded." });
      }
    } catch (error) {
      setNotice({
        severity: "error",
        text: `The settings were not loaded: ${(error as Error).message}`,
      });
    } finally {
      setBusy(false);
    }
  };

  const handleRestart = async () => {
    setConfirmOpen(false);
    if (!connection) {
      return;
    }
    setNotice({
      severity: "info",
      text: "TNS restarts. This page connects again by itself.",
    });
    try {
      await restartTns(connection);
    } catch (error) {
      // The connection may end before the answer arrives
      if (connection.connected) {
        setNotice({
          severity: "error",
          text: `TNS was not restarted: ${(error as Error).message}`,
        });
      }
    }
  };

  return (
    <Stack spacing={2} sx={{ mb: 3 }}>
      {safeMode ? (
        <Alert severity="error">
          TNS runs in safe mode, because its settings could not be read. Cameras
          are not recorded. The reason is in the{" "}
          <Link component={RouterLink} to="/settings/logs">
            logs
          </Link>
          .
        </Alert>
      ) : null}
      <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
        <Button
          variant="outlined"
          size="small"
          startIcon={<Renew size={16} />}
          onClick={handleReload}
          disabled={!connected || busy}
        >
          Reload Settings
        </Button>
        <Button
          variant="outlined"
          size="small"
          color="warning"
          startIcon={<Power size={16} />}
          onClick={() => setConfirmOpen(true)}
          disabled={!connected || busy}
        >
          Restart TNS
        </Button>
      </Stack>
      {notice ? (
        <Alert severity={notice.severity} onClose={() => setNotice(null)}>
          {notice.text}
        </Alert>
      ) : null}
      <Dialog
        open={confirmOpen}
        onClose={() => setConfirmOpen(false)}
        aria-labelledby="restart-tns-title"
      >
        <DialogTitle id="restart-tns-title">Restart TNS?</DialogTitle>
        <DialogContent>
          <DialogContentText>
            Live view and recording of all cameras stop until TNS runs again.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setConfirmOpen(false)}>Cancel</Button>
          <Button color="warning" onClick={handleRestart} autoFocus>
            Restart
          </Button>
        </DialogActions>
      </Dialog>
    </Stack>
  );
}
