import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardHeader from "@mui/material/CardHeader";
import CircularProgress from "@mui/material/CircularProgress";
import Container from "@mui/material/Container";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Grid from "@mui/material/Grid";
import IconButton from "@mui/material/IconButton";
import { useTheme } from "@mui/material/styles";
import Typography from "@mui/material/Typography";
import { Link } from "react-router-dom";
import {
  Activity,
  ChevronRight,
  DataBlob,
  SettingsEdit,
  TrashCan,
  UserMultiple,
} from "@carbon/icons-react";

import { useAuthContext } from "context/AuthContext";
import { useTitle } from "hooks/UseTitle";
import { useContext, useState } from "react";
import { ViseronContext } from "context/ViseronContext";
import { useToast } from "hooks/UseToast";
import { RecordingStorageCard } from "./RecordingStorageCard";
import { RoomsCard } from "./RoomsCard";
import { NVRCard } from "./NVRCard";

function Settings() {
  useTitle("Settings");
  const theme = useTheme();
  const isDark = theme.palette.mode === "dark";

  const { auth, user } = useAuthContext();
  const { connection } = useContext(ViseronContext);
  const toast = useToast();
  const [openClearDialog, setOpenClearDialog] = useState(false);
  const [isClearing, setIsClearing] = useState(false);

  const handleClearPostgres = () => {
    setIsClearing(true);
    if (!connection) {
      toast.error("Not connected to TNS Surveillance server");
      setIsClearing(false);
      return;
    }

    connection
      .sendMessagePromise({ type: "clear_postgresql_data" })
      .then((response: any) => {
        setIsClearing(false);
        setOpenClearDialog(false);
        if (response?.error) {
          toast.error(`Failed to clear database: ${response.error.message}`);
        } else {
          toast.success("PostgreSQL tables cleared and vacuumed to free memory!");
        }
      })
      .catch((error: any) => {
        setIsClearing(false);
        setOpenClearDialog(false);
        toast.error(`Database clear error: ${error?.message || error}`);
      });
  };

  const settingsMenuItems = [
    {
      name: "Configuration YAML",
      description: "Manage cameras, detectors, zones, recorders, and integrations directly",
      path: "/settings/configuration",
      icon: <SettingsEdit size={22} />,
      color: "#0284c7",
      bgColor: "rgba(2, 132, 199, 0.12)",
      disabled: false,
      disabledReason: null,
    },
    {
      name: "User Management & RBAC",
      description: "Manage user roles, accounts, and secure access permissions",
      path: "/settings/users",
      icon: <UserMultiple size={22} />,
      color: "#10b981",
      bgColor: "rgba(16, 185, 129, 0.12)",
      disabled: !auth.enabled || user?.role !== "admin",
      disabledReason: !auth.enabled
        ? "Enable authentication to manage users"
        : "Only admins can manage users",
    },
    {
      name: "Real-time System Logs",
      description: "Monitor live diagnostics, subsystem status, and hardware acceleration logs",
      path: "/settings/logs",
      icon: <DataBlob size={22} />,
      color: "#f59e0b",
      bgColor: "rgba(245, 158, 11, 0.12)",
      disabled: false,
      disabledReason: null,
    },
    {
      name: "System Health",
      description: "CPU, RAM, disk usage, service heartbeats, and camera stream status at a glance",
      path: "/settings/health",
      icon: <Activity size={22} />,
      color: "#8b5cf6",
      bgColor: "rgba(139, 92, 246, 0.12)",
      disabled: false,
      disabledReason: null,
    },
  ];

  return (
    <Container maxWidth="lg" sx={{ py: 4, px: { xs: 2, md: 4 }, minHeight: "100%", pb: 10 }}>
      <Box sx={{ mb: 4, textAlign: { xs: "center", sm: "left" } }}>
        <Typography
          variant="h4"
          sx={{
            fontWeight: 800,
            letterSpacing: "-0.02em",
            mb: 0.5,
          }}
        >
          System Administration
        </Typography>
        <Typography variant="body1" color="text.secondary">
          Configure backend modules, storage management, security rules, and diagnostics.
        </Typography>
      </Box>

      <Grid container spacing={2.5}>
        {/* NVR / DVR Management Section */}
        <Grid size={{ xs: 12 }}>
          <NVRCard />
        </Grid>

        {/* Rooms Management Section */}
        <Grid size={{ xs: 12 }}>
          <RoomsCard />
        </Grid>

        {/* Recording Storage Section */}
        <Grid size={{ xs: 12 }}>
          <RecordingStorageCard />
        </Grid>

        {settingsMenuItems.map((item) => (
          <Grid size={{ xs: 12, md: 6 }} key={item.path}>
            <Card
              component={item.disabled ? "div" : Link}
              to={item.disabled ? undefined : item.path}
              sx={{
                display: "flex",
                alignItems: "center",
                textDecoration: "none",
                p: 2.5,
                height: "100%",
                borderRadius: 3,
                border: `1px solid ${
                  isDark ? "rgba(255, 255, 255, 0.08)" : "rgba(0, 0, 0, 0.08)"
                }`,
                backgroundColor: isDark
                  ? "rgba(15, 23, 42, 0.7)"
                  : "rgba(255, 255, 255, 0.9)",
                backdropFilter: "blur(16px)",
                transition: "all 0.22s cubic-bezier(0.16, 1, 0.3, 1)",
                opacity: item.disabled ? 0.5 : 1,
                cursor: item.disabled ? "not-allowed" : "pointer",
                ...(!item.disabled && {
                  "&:hover": {
                    transform: "translateY(-3px)",
                    boxShadow: isDark
                      ? "0 12px 28px -6px rgba(0, 0, 0, 0.6)"
                      : "0 12px 28px -6px rgba(0, 0, 0, 0.12)",
                    borderColor: item.color,
                  },
                }),
              }}
            >
              <Box
                sx={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  width: 52,
                  height: 52,
                  borderRadius: 2.5,
                  backgroundColor: item.bgColor,
                  color: item.color,
                  flexShrink: 0,
                  mr: 2,
                }}
              >
                {item.icon}
              </Box>

              <CardHeader
                title={
                  <Typography variant="h6" sx={{ fontWeight: 700, fontSize: "1.05rem" }}>
                    {item.name}
                  </Typography>
                }
                subheader={
                  <Typography
                    variant="body2"
                    color="text.secondary"
                    sx={{ mt: 0.5, lineHeight: 1.4 }}
                  >
                    {item.disabled && item.disabledReason
                      ? item.disabledReason
                      : item.description}
                  </Typography>
                }
                sx={{ p: 0, flexGrow: 1 }}
              />

              {!item.disabled && (
                <IconButton
                  size="small"
                  sx={{
                    ml: 1,
                    color: "text.secondary",
                    "&:hover": { color: "primary.main" },
                  }}
                >
                  <ChevronRight size={20} />
                </IconButton>
              )}
            </Card>
          </Grid>
        ))}

      {/* PostgreSQL Database Maintenance */}
      <Box sx={{ mt: 4, pt: 3, borderTop: 1, borderColor: "divider" }}>
        <Typography variant="h6" sx={{ fontWeight: 700, mb: 1, display: "flex", alignItems: "center", gap: 1 }}>
          <TrashCan size={20} color={theme.palette.error.main} />
          PostgreSQL Database Maintenance
        </Typography>
        <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
          Clear old detection events, motion contours, and metadata from PostgreSQL to free up memory and disk space.
        </Typography>
        <Button
          variant="contained"
          color="error"
          startIcon={<TrashCan size={18} />}
          onClick={() => setOpenClearDialog(true)}
          sx={{ fontWeight: 600, px: 3 }}
        >
          Clear PostgreSQL Data & Vacuum
        </Button>
      </Box>

      {/* Confirmation Dialog */}
      <Dialog open={openClearDialog} onClose={() => !isClearing && setOpenClearDialog(false)}>
        <DialogTitle sx={{ fontWeight: 700 }}>Confirm PostgreSQL Data Cleanup</DialogTitle>
        <DialogContent>
          <Typography variant="body2" sx={{ mb: 1 }}>
            This will truncate events, motion detections, object records, and run a <code>VACUUM</code> operation to reclaim PostgreSQL memory and disk storage.
          </Typography>
          <Typography variant="caption" color="text.secondary">
            Your camera settings, user accounts, and configuration will NOT be deleted.
          </Typography>
        </DialogContent>
        <DialogActions sx={{ p: 2, pt: 0 }}>
          <Button onClick={() => setOpenClearDialog(false)} disabled={isClearing}>
            Cancel
          </Button>
          <Button
            variant="contained"
            color="error"
            onClick={handleClearPostgres}
            disabled={isClearing}
            startIcon={isClearing ? <CircularProgress size={16} color="inherit" /> : <TrashCan size={16} />}
          >
            {isClearing ? "Clearing Database..." : "Clear Data Now"}
          </Button>
        </DialogActions>
      </Dialog>
    </Grid>
  </Container>
  );
}

export default Settings;
