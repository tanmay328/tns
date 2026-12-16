import { useState, useEffect } from "react";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Typography from "@mui/material/Typography";
import TextField from "@mui/material/TextField";
import Button from "@mui/material/Button";
import Switch from "@mui/material/Switch";
import FormControlLabel from "@mui/material/FormControlLabel";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import DialogActions from "@mui/material/DialogActions";
import List from "@mui/material/List";
import ListItemButton from "@mui/material/ListItemButton";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import CircularProgress from "@mui/material/CircularProgress";
import Alert from "@mui/material/Alert";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import { useTheme } from "@mui/material/styles";
import { Folder, FolderAdd, Save, ArrowLeft } from "@carbon/icons-react";

import {
  useRecordingStorageSettings,
  useUpdateRecordingStorageSettings,
  browseDirectory,
  DirectoryItem,
} from "lib/api/storage";

export function RecordingStorageCard() {
  const theme = useTheme();
  const isDark = theme.palette.mode === "dark";

  const { data: storageSettings, isLoading } = useRecordingStorageSettings();
  const updateSettings = useUpdateRecordingStorageSettings();

  const [basePath, setBasePath] = useState("");
  const [continuousEnabled, setContinuousEnabled] = useState(true);
  const [separateEnabled, setSeparateEnabled] = useState(true);

  // Browse dialog states
  const [browseOpen, setBrowseOpen] = useState(false);
  const [browseLoading, setBrowseLoading] = useState(false);
  const [currentBrowsePath, setCurrentBrowsePath] = useState("");
  const [parentBrowsePath, setParentBrowsePath] = useState<string | null>(null);
  const [directoryList, setDirectoryList] = useState<DirectoryItem[]>([]);
  const [browseError, setBrowseError] = useState<string | null>(null);

  useEffect(() => {
    if (storageSettings) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setBasePath(storageSettings.base_path || "");
      setContinuousEnabled(storageSettings.continuous_recording_enabled ?? true);
      setSeparateEnabled(storageSettings.separate_recording_enabled ?? true);
    }
  }, [storageSettings]);

  const handleOpenBrowse = async (path?: string) => {
    setBrowseOpen(true);
    setBrowseLoading(true);
    setBrowseError(null);
    try {
      const data = await browseDirectory(path || basePath || undefined);
      setCurrentBrowsePath(data.current_path);
      setParentBrowsePath(data.parent_path);
      setDirectoryList(data.directories);
    } catch (err: any) {
      setBrowseError(err?.response?.data?.error || "Error loading directory listing");
    } finally {
      setBrowseLoading(false);
    }
  };

  const handleNavigateDir = async (path: string) => {
    setBrowseLoading(true);
    setBrowseError(null);
    try {
      const data = await browseDirectory(path);
      setCurrentBrowsePath(data.current_path);
      setParentBrowsePath(data.parent_path);
      setDirectoryList(data.directories);
    } catch (err: any) {
      setBrowseError(err?.response?.data?.error || "Could not open directory");
    } finally {
      setBrowseLoading(false);
    }
  };

  const handleSelectCurrentBrowsePath = () => {
    if (currentBrowsePath) {
      setBasePath(currentBrowsePath);
    }
    setBrowseOpen(false);
  };

  const handleSave = () => {
    updateSettings.mutate({
      base_path: basePath.trim(),
      continuous_recording_enabled: continuousEnabled,
      separate_recording_enabled: separateEnabled,
    });
  };

  if (isLoading) {
    return (
      <Box sx={{ display: "flex", justifyContent: "center", py: 3 }}>
        <CircularProgress size={28} />
      </Box>
    );
  }

  return (
    <Card
      sx={{
        borderRadius: 3,
        border: `1px solid ${
          isDark ? "rgba(255, 255, 255, 0.08)" : "rgba(0, 0, 0, 0.08)"
        }`,
        backgroundColor: isDark
          ? "rgba(15, 23, 42, 0.7)"
          : "rgba(255, 255, 255, 0.9)",
        boxShadow: "0 4px 20px rgba(0, 0, 0, 0.05)",
        overflow: "visible",
      }}
    >
      <CardContent sx={{ p: 3 }}>
        <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, mb: 1.5 }}>
          <Box
            sx={{
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              width: 40,
              height: 40,
              borderRadius: "10px",
              backgroundColor: "rgba(56, 189, 248, 0.15)",
              color: "#0284c7",
            }}
          >
            <Folder size={22} />
          </Box>
          <Box>
            <Typography variant="h6" sx={{ fontWeight: 700, fontSize: "1.1rem" }}>
              Recording Storage
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Pick a base folder on your machine for saving recordings. The system auto-manages two distinct folders.
            </Typography>
          </Box>
        </Box>

        <Box sx={{ mt: 2.5 }}>
          <Typography variant="subtitle2" sx={{ fontWeight: 600, mb: 1 }}>
            Base Storage Directory
          </Typography>
          <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
            <TextField
              fullWidth
              size="small"
              value={basePath}
              onChange={(e) => setBasePath(e.target.value)}
              placeholder="e.g. /mnt/recordings or D:\Recordings"
              helperText="New recordings will be saved here without deleting existing files."
            />
            <Button
              variant="outlined"
              startIcon={<FolderAdd size={18} />}
              onClick={() => handleOpenBrowse()}
              sx={{ minWidth: 120, height: 40 }}
            >
              Browse
            </Button>
          </Stack>
        </Box>

        {/* Subfolder Information note */}
        <Box
          sx={{
            mt: 2.5,
            p: 2,
            borderRadius: 2,
            backgroundColor: isDark ? "rgba(255, 255, 255, 0.03)" : "rgba(0, 0, 0, 0.02)",
            border: `1px dashed ${
              isDark ? "rgba(255, 255, 255, 0.12)" : "rgba(0, 0, 0, 0.12)"
            }`,
          }}
        >
          <Typography variant="caption" sx={{ fontWeight: 700, textTransform: "uppercase", color: "text.secondary", display: "block", mb: 1 }}>
            Auto-created subfolders inside base directory:
          </Typography>
          <Stack spacing={1}>
            <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 1 }}>
              <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                <Chip size="small" label="1" color="primary" sx={{ height: 20, width: 20, fontSize: "0.75rem", p: 0 }} />
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                  live recordings
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  Continuous 24/7 video segments and event clips
                </Typography>
              </Box>
              <FormControlLabel
                control={
                  <Switch
                    size="small"
                    checked={continuousEnabled}
                    onChange={(e) => setContinuousEnabled(e.target.checked)}
                  />
                }
                label={<Typography variant="caption">Active</Typography>}
              />
            </Box>

            <Box sx={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 1 }}>
              <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                <Chip size="small" label="2" color="secondary" sx={{ height: 20, width: 20, fontSize: "0.75rem", p: 0 }} />
                <Typography variant="body2" sx={{ fontWeight: 600 }}>
                  seprate recording
                </Typography>
                <Typography variant="caption" color="text.secondary">
                  Manual clips recorded by pressing Record in Live View
                </Typography>
              </Box>
              <FormControlLabel
                control={
                  <Switch
                    size="small"
                    checked={separateEnabled}
                    onChange={(e) => setSeparateEnabled(e.target.checked)}
                  />
                }
                label={<Typography variant="caption">Active</Typography>}
              />
            </Box>
          </Stack>
        </Box>

        <Box sx={{ mt: 3, display: "flex", justifyContent: "flex-end" }}>
          <Button
            variant="contained"
            color="primary"
            startIcon={
              updateSettings.isPending ? (
                <CircularProgress size={16} color="inherit" />
              ) : (
                <Save size={18} />
              )
            }
            onClick={handleSave}
            disabled={updateSettings.isPending}
            sx={{ fontWeight: 700, px: 3 }}
          >
            {updateSettings.isPending ? "Saving..." : "Save Recording Storage"}
          </Button>
        </Box>
      </CardContent>

      {/* Directory Browser Modal */}
      <Dialog
        open={browseOpen}
        onClose={() => setBrowseOpen(false)}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle sx={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 1 }}>
          <Folder size={20} />
          Select Recording Directory
        </DialogTitle>
        <DialogContent dividers sx={{ p: 2 }}>
          {browseError && (
            <Alert severity="error" sx={{ mb: 2 }}>
              {browseError}
            </Alert>
          )}

          <Typography
            variant="caption"
            sx={{
              display: "block",
              mb: 1.5,
              wordBreak: "break-all",
              fontWeight: 600,
              backgroundColor: isDark ? "rgba(255,255,255,0.05)" : "rgba(0,0,0,0.05)",
              p: 1,
              borderRadius: 1,
            }}
          >
            Location: {currentBrowsePath || "Select Drive / Root"}
          </Typography>

          {parentBrowsePath && (
            <Button
              size="small"
              startIcon={<ArrowLeft size={16} />}
              onClick={() => handleNavigateDir(parentBrowsePath)}
              sx={{ mb: 1 }}
            >
              Go to Parent Folder
            </Button>
          )}

          {browseLoading ? (
            <Box sx={{ display: "flex", justifyContent: "center", py: 4 }}>
              <CircularProgress size={30} />
            </Box>
          ) : directoryList.length === 0 ? (
            <Typography variant="body2" color="text.secondary" sx={{ py: 2, textAlign: "center" }}>
              No subdirectories found here. You can select this folder.
            </Typography>
          ) : (
            <List dense sx={{ maxHeight: 320, overflowY: "auto" }}>
              {directoryList.map((dir) => (
                <ListItemButton
                  key={dir.path}
                  onClick={() => handleNavigateDir(dir.path)}
                >
                  <ListItemIcon sx={{ minWidth: 32 }}>
                    <Folder size={18} />
                  </ListItemIcon>
                  <ListItemText
                    primary={dir.name}
                    primaryTypographyProps={{ fontSize: "0.875rem", fontWeight: 500 }}
                  />
                </ListItemButton>
              ))}
            </List>
          )}
        </DialogContent>
        <DialogActions sx={{ p: 2 }}>
          <Button onClick={() => setBrowseOpen(false)}>Cancel</Button>
          <Button
            variant="contained"
            onClick={handleSelectCurrentBrowsePath}
            disabled={!currentBrowsePath}
          >
            Select Current Folder
          </Button>
        </DialogActions>
      </Dialog>
    </Card>
  );
}
