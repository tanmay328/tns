import {
  ArrowUp,
  CheckmarkFilled,
  ChevronRight,
  Folder,
  FolderAdd,
  FolderOpen,
  Home,
  Renew,
  VmdkDisk,
  WarningAlt,
} from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Breadcrumbs from "@mui/material/Breadcrumbs";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardActionArea from "@mui/material/CardActionArea";
import CardContent from "@mui/material/CardContent";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Divider from "@mui/material/Divider";
import Grid from "@mui/material/Grid";
import IconButton from "@mui/material/IconButton";
import LinearProgress from "@mui/material/LinearProgress";
import List from "@mui/material/List";
import ListItemButton from "@mui/material/ListItemButton";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { FormEvent, useMemo, useState } from "react";

import {
  RootLocationEntry,
  useBrowseDirectories,
  useBrowseNativeDirectory,
  useCreateDirectory,
} from "lib/api/recording";

export interface DirectoryPickerDialogProps {
  open: boolean;
  initialPath?: string;
  onClose: () => void;
  onSelect: (path: string) => void;
}

interface PathBreadcrumb {
  label: string;
  path: string;
}

function buildPathBreadcrumbs(rawPath: string): PathBreadcrumb[] {
  const trimmed = rawPath.trim();
  if (!trimmed) {
    return [];
  }

  // Windows drive path, e.g. C:\ or C:\Users\ACER\Videos
  const winDriveMatch = /^([A-Za-z]:)(?:\\|\/)?(.*)$/.exec(trimmed);
  if (winDriveMatch) {
    const driveRoot = `${winDriveMatch[1].toUpperCase()}\\`;
    const rest = winDriveMatch[2].replace(/\//g, "\\");
    const crumbs: PathBreadcrumb[] = [{ label: driveRoot, path: driveRoot }];
    const segments = rest.split("\\").filter(Boolean);
    let accum = driveRoot;
    segments.forEach((segment) => {
      accum = accum.endsWith("\\")
        ? `${accum}${segment}`
        : `${accum}\\${segment}`;
      crumbs.push({ label: segment, path: accum });
    });
    return crumbs;
  }

  // Windows UNC path, e.g. \\server\share\folder
  if (trimmed.startsWith("\\\\")) {
    const parts = trimmed.slice(2).split("\\").filter(Boolean);
    if (parts.length >= 2) {
      const shareRoot = `\\\\${parts[0]}\\${parts[1]}`;
      const crumbs: PathBreadcrumb[] = [{ label: shareRoot, path: shareRoot }];
      let accum = shareRoot;
      parts.slice(2).forEach((segment) => {
        accum = `${accum}\\${segment}`;
        crumbs.push({ label: segment, path: accum });
      });
      return crumbs;
    }
  }

  // POSIX path, e.g. / or /mnt/cctv/recordings
  if (trimmed.startsWith("/")) {
    const crumbs: PathBreadcrumb[] = [{ label: "/", path: "/" }];
    const segments = trimmed.split("/").filter(Boolean);
    let accum = "";
    segments.forEach((segment) => {
      accum = `${accum}/${segment}`;
      crumbs.push({ label: segment, path: accum });
    });
    return crumbs;
  }

  return [{ label: trimmed, path: trimmed }];
}

function diskProgressColor(percent: number): "primary" | "warning" | "error" {
  if (percent >= 90) return "error";
  if (percent >= 75) return "warning";
  return "primary";
}

function isPosixRoots(roots: RootLocationEntry[]): boolean {
  return (
    roots.length > 0 &&
    roots.every(
      (root) => root.path.startsWith("/") && !/^[A-Za-z]:/.test(root.path),
    )
  );
}

interface DirectoryPickerContentProps {
  initialPath: string;
  onClose: () => void;
  onSelect: (path: string) => void;
}

function DirectoryPickerContent({
  initialPath,
  onClose,
  onSelect,
}: DirectoryPickerContentProps) {
  const [currentPath, setCurrentPath] = useState(initialPath);
  const [pathInput, setPathInput] = useState(initialPath);
  const [newFolderName, setNewFolderName] = useState("");
  const [nativeBrowseError, setNativeBrowseError] = useState<string | null>(
    null,
  );

  const browseQuery = useBrowseDirectories(currentPath, true);
  const browseNativeDirectory = useBrowseNativeDirectory();
  const createDirectory = useCreateDirectory();

  const data = browseQuery.data;
  const roots = useMemo(() => data?.roots ?? [], [data?.roots]);
  const quickPaths = useMemo(
    () => data?.quick_paths ?? [],
    [data?.quick_paths],
  );
  const posixHost = useMemo(() => isPosixRoots(roots), [roots]);
  const rootLabel = posixHost ? "Root" : "This PC / Drives";

  const breadcrumbs = useMemo(
    () => buildPathBreadcrumbs(data?.current_path || currentPath),
    [currentPath, data?.current_path],
  );

  const navigateTo = (targetPath: string) => {
    setCurrentPath(targetPath);
    setPathInput(targetPath);
  };

  const handleBrowseNative = async () => {
    setNativeBrowseError(null);
    const initialDir = (data?.current_path || currentPath).trim();
    try {
      const result = await browseNativeDirectory.mutateAsync(
        initialDir ? { initial_dir: initialDir } : {},
      );
      if (!result.supported) {
        setNativeBrowseError(
          result.error ||
            "Native OS file explorer is unavailable on this host. Browse folders below instead.",
        );
        return;
      }
      if (result.error) {
        setNativeBrowseError(result.error);
        return;
      }
      if (!result.cancelled && result.path) {
        navigateTo(result.path);
      }
    } catch {
      // Error toast handled by useBrowseNativeDirectory
    }
  };

  const handleGoSubmit = (event: FormEvent) => {
    event.preventDefault();
    navigateTo(pathInput.trim());
  };

  const handleCreateFolder = async (event: FormEvent) => {
    event.preventDefault();
    if (!data || data.is_root || !data.current_path || !newFolderName.trim()) {
      return;
    }
    try {
      const created = await createDirectory.mutateAsync({
        parent_path: data.current_path,
        folder_name: newFolderName.trim(),
      });
      setNewFolderName("");
      navigateTo(created.path);
    } catch {
      // Error toast handled by useCreateDirectory
    }
  };

  const handleUpClick = () => {
    if (!data || data.is_root) return;
    if (data.parent_path) {
      navigateTo(data.parent_path);
    } else {
      navigateTo("");
    }
  };

  const canCreateFolder =
    Boolean(data) &&
    !data?.is_root &&
    Boolean(data?.writable) &&
    !data?.is_reserved &&
    !createDirectory.isPending;

  const canSelectCurrent =
    Boolean(data) &&
    !data?.is_root &&
    Boolean(data?.current_path) &&
    !data?.is_reserved &&
    Boolean(data?.writable);

  const browseErrorMessage =
    browseQuery.error?.response?.data?.error ??
    browseQuery.error?.message ??
    null;

  return (
    <>
      <DialogTitle>Select Storage Folder</DialogTitle>
      <DialogContent dividers>
        <Stack spacing={2}>
          {/* Navigation toolbar: Root reset, Up button, Direct path jump */}
          <Stack
            component="form"
            onSubmit={handleGoSubmit}
            direction={{ xs: "column", sm: "row" }}
            spacing={1}
            alignItems={{ xs: "stretch", sm: "center" }}
          >
            <Stack direction="row" spacing={1}>
              <Button
                variant={currentPath === "" ? "contained" : "outlined"}
                size="small"
                startIcon={<Home size={16} />}
                onClick={() => navigateTo("")}
                sx={{ whiteSpace: "nowrap" }}
              >
                {rootLabel}
              </Button>
              <Tooltip title="Parent folder">
                <span>
                  <IconButton
                    size="small"
                    aria-label="Go to parent folder"
                    disabled={!data || data.is_root}
                    onClick={handleUpClick}
                  >
                    <ArrowUp size={18} />
                  </IconButton>
                </span>
              </Tooltip>
              <Tooltip title="Refresh folder">
                <span>
                  <IconButton
                    size="small"
                    aria-label="Refresh folder"
                    disabled={browseQuery.isFetching}
                    onClick={() => browseQuery.refetch()}
                  >
                    <Renew size={18} />
                  </IconButton>
                </span>
              </Tooltip>
            </Stack>
            <TextField
              size="small"
              fullWidth
              label="Folder Path"
              placeholder={
                posixHost ? "/mnt/cctv/recordings" : "D:\\TNS-Recordings"
              }
              value={pathInput}
              onChange={(event) => setPathInput(event.target.value)}
            />
            <Button
              type="submit"
              variant="outlined"
              size="small"
              sx={{ minWidth: 68, flexShrink: 0 }}
            >
              Go
            </Button>
            <Tooltip title="Open native OS File Explorer">
              <span>
                <Button
                  type="button"
                  variant="outlined"
                  size="small"
                  data-testid="dialog-browse-native-button"
                  disabled={browseNativeDirectory.isPending}
                  startIcon={
                    browseNativeDirectory.isPending ? (
                      <CircularProgress size={14} color="inherit" />
                    ) : (
                      <FolderOpen size={16} />
                    )
                  }
                  onClick={handleBrowseNative}
                  sx={{ whiteSpace: "nowrap", flexShrink: 0 }}
                >
                  {browseNativeDirectory.isPending ? "Opening..." : "Browse"}
                </Button>
              </span>
            </Tooltip>
          </Stack>

          {/* Native OS file explorer error / unsupported alert */}
          {nativeBrowseError && (
            <Alert
              severity="warning"
              data-testid="dialog-native-browse-error"
              onClose={() => setNativeBrowseError(null)}
            >
              {nativeBrowseError}
            </Alert>
          )}

          {/* Quick Access chips */}
          {quickPaths.length > 0 && (
            <Stack
              direction="row"
              spacing={1}
              alignItems="center"
              flexWrap="wrap"
              useFlexGap
            >
              <Typography variant="caption" color="text.secondary">
                Quick Access:
              </Typography>
              {quickPaths.map((qp) => {
                const isActive =
                  data?.current_path.toLowerCase() ===
                  qp.browse_path.toLowerCase();
                return (
                  <Tooltip key={qp.label} title={qp.path}>
                    <Chip
                      size="small"
                      label={qp.exists ? qp.label : `${qp.label} (missing)`}
                      color={isActive ? "primary" : "default"}
                      variant={isActive ? "filled" : "outlined"}
                      onClick={() => navigateTo(qp.browse_path)}
                    />
                  </Tooltip>
                );
              })}
            </Stack>
          )}

          {/* Clickable path breadcrumbs */}
          {breadcrumbs.length > 0 && (
            <Box
              sx={{
                px: 1.5,
                py: 0.75,
                borderRadius: 1,
                bgcolor: "action.hover",
              }}
            >
              <Breadcrumbs
                maxItems={6}
                aria-label="Folder breadcrumbs"
                separator={<ChevronRight size={14} />}
              >
                <Button
                  size="small"
                  variant="text"
                  color="inherit"
                  sx={{
                    minWidth: 0,
                    px: 0.5,
                    py: 0,
                    textTransform: "none",
                    fontWeight: 400,
                  }}
                  onClick={() => navigateTo("")}
                >
                  {rootLabel}
                </Button>
                {breadcrumbs.map((crumb, idx) => {
                  const isLast = idx === breadcrumbs.length - 1;
                  return isLast ? (
                    <Typography
                      key={crumb.path}
                      variant="body2"
                      color="text.primary"
                      sx={{ fontWeight: 600 }}
                    >
                      {crumb.label}
                    </Typography>
                  ) : (
                    <Button
                      key={crumb.path}
                      size="small"
                      variant="text"
                      color="inherit"
                      sx={{
                        minWidth: 0,
                        px: 0.5,
                        py: 0,
                        textTransform: "none",
                        fontWeight: 400,
                      }}
                      onClick={() => navigateTo(crumb.path)}
                    >
                      {crumb.label}
                    </Button>
                  );
                })}
              </Breadcrumbs>
            </Box>
          )}

          {/* Error alert */}
          {browseQuery.isError && browseErrorMessage && (
            <Alert
              severity="error"
              action={
                <Button
                  color="inherit"
                  size="small"
                  onClick={() => navigateTo("")}
                >
                  Back to {rootLabel}
                </Button>
              }
            >
              {browseErrorMessage}
            </Alert>
          )}

          {/* Loading state */}
          {browseQuery.isLoading && !data && (
            <Box sx={{ display: "flex", justifyContent: "center", py: 5 }}>
              <CircularProgress size={32} />
            </Box>
          )}

          {/* Root drive cards */}
          {data?.is_root && (
            <Box>
              <Typography
                variant="subtitle2"
                color="text.secondary"
                sx={{ mb: 1 }}
              >
                {posixHost ? "Mount Locations" : "Available Drives"}
              </Typography>
              <Grid container spacing={1.5}>
                {roots.map((root) => (
                  <Grid key={root.path} size={{ xs: 12, sm: 6 }}>
                    <Card variant="outlined">
                      <CardActionArea onClick={() => navigateTo(root.path)}>
                        <CardContent sx={{ py: 1.5 }}>
                          <Stack
                            direction="row"
                            justifyContent="space-between"
                            alignItems="center"
                            sx={{ mb: 1 }}
                          >
                            <Stack
                              direction="row"
                              spacing={1}
                              alignItems="center"
                            >
                              <VmdkDisk size={20} />
                              <Typography
                                variant="subtitle2"
                                sx={{ fontWeight: 600 }}
                              >
                                {root.name}
                              </Typography>
                            </Stack>
                            <Chip
                              size="small"
                              label={root.writable ? "Writable" : "Read-Only"}
                              color={root.writable ? "success" : "warning"}
                              variant="outlined"
                            />
                          </Stack>
                          <LinearProgress
                            variant="determinate"
                            value={Math.min(100, Math.max(0, root.percent))}
                            color={diskProgressColor(root.percent)}
                            sx={{ height: 6, borderRadius: 3, mb: 0.75 }}
                          />
                          <Typography variant="caption" color="text.secondary">
                            {root.free_gb.toFixed(1)} GB free of{" "}
                            {root.total_gb.toFixed(1)} GB (
                            {root.percent.toFixed(0)}% used)
                          </Typography>
                        </CardContent>
                      </CardActionArea>
                    </Card>
                  </Grid>
                ))}
              </Grid>
            </Box>
          )}

          {/* Directory contents + New Folder creation */}
          {data && !data.is_root && (
            <>
              <Box
                sx={{
                  border: 1,
                  borderColor: "divider",
                  borderRadius: 1,
                  maxHeight: 260,
                  overflowY: "auto",
                }}
              >
                {data.directories.length === 0 ? (
                  <Box sx={{ p: 3, textAlign: "center" }}>
                    <Typography variant="body2" color="text.secondary">
                      No subfolders inside this directory. You can select this
                      folder or create a new subfolder below.
                    </Typography>
                  </Box>
                ) : (
                  <List dense disablePadding>
                    {data.directories.map((dir) => (
                      <ListItemButton
                        key={dir.path}
                        divider
                        onClick={() => navigateTo(dir.path)}
                      >
                        <ListItemIcon sx={{ minWidth: 34 }}>
                          <Folder size={18} />
                        </ListItemIcon>
                        <ListItemText
                          primary={dir.name}
                          primaryTypographyProps={{
                            variant: "body2",
                            noWrap: true,
                          }}
                        />
                        <ChevronRight size={16} />
                      </ListItemButton>
                    ))}
                  </List>
                )}
              </Box>

              {/* Inline New Folder form */}
              <Stack
                component="form"
                onSubmit={handleCreateFolder}
                direction={{ xs: "column", sm: "row" }}
                spacing={1}
                alignItems={{ xs: "stretch", sm: "center" }}
              >
                <TextField
                  size="small"
                  fullWidth
                  label="New Folder"
                  placeholder="Enter new folder name"
                  value={newFolderName}
                  disabled={!canCreateFolder}
                  onChange={(event) => setNewFolderName(event.target.value)}
                />
                <Button
                  type="submit"
                  variant="outlined"
                  size="small"
                  startIcon={<FolderAdd size={16} />}
                  disabled={!canCreateFolder || !newFolderName.trim()}
                  sx={{ whiteSpace: "nowrap" }}
                >
                  {createDirectory.isPending ? "Creating..." : "Create"}
                </Button>
              </Stack>
            </>
          )}

          <Divider />

          {/* Selected folder disk metrics & writability status */}
          <Stack
            direction={{ xs: "column", sm: "row" }}
            justifyContent="space-between"
            alignItems={{ xs: "flex-start", sm: "center" }}
            spacing={1}
          >
            <Box sx={{ minWidth: 0 }}>
              <Typography variant="caption" color="text.secondary">
                {data?.is_root
                  ? "Select a drive or mount location to browse folders"
                  : `Selected: ${data?.current_path ?? currentPath}`}
              </Typography>
              {data?.disk && (
                <Typography
                  variant="body2"
                  color="text.secondary"
                  sx={{ mt: 0.25 }}
                >
                  Disk space: {data.disk.free_gb.toFixed(1)} GB free /{" "}
                  {data.disk.used_gb.toFixed(1)} GB used (
                  {data.disk.total_gb.toFixed(1)} GB total)
                </Typography>
              )}
            </Box>

            {data && !data.is_root && (
              <Stack direction="row" spacing={1}>
                {data.is_reserved ? (
                  <Chip
                    size="small"
                    color="error"
                    icon={<WarningAlt size={14} />}
                    label="Reserved Path"
                  />
                ) : data.writable ? (
                  <Chip
                    size="small"
                    color="success"
                    icon={<CheckmarkFilled size={14} />}
                    label="Writable"
                  />
                ) : (
                  <Chip
                    size="small"
                    color="warning"
                    icon={<WarningAlt size={14} />}
                    label="Read-Only"
                  />
                )}
              </Stack>
            )}
          </Stack>
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>Cancel</Button>
        <Button
          variant="contained"
          disabled={!canSelectCurrent}
          onClick={() => {
            if (data?.current_path) {
              onSelect(data.current_path);
              onClose();
            }
          }}
        >
          Select This Folder
        </Button>
      </DialogActions>
    </>
  );
}

export function DirectoryPickerDialog({
  open,
  initialPath = "",
  onClose,
  onSelect,
}: DirectoryPickerDialogProps) {
  return (
    <Dialog open={open} onClose={onClose} fullWidth maxWidth="md">
      {open ? (
        <DirectoryPickerContent
          key={initialPath}
          initialPath={initialPath}
          onClose={onClose}
          onSelect={onSelect}
        />
      ) : null}
    </Dialog>
  );
}
