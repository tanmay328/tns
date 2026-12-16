import { useState } from "react";
import {
  Alert,
  Box,
  Button,
  Checkbox,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  Grid,
  IconButton,
  InputLabel,
  MenuItem,
  Select,
  Stack,
  TextField,
  Typography,
} from "@mui/material";
import { useTheme } from "@mui/material/styles";
import {
  Add,
  CheckmarkOutline,
  Close,
  Radar,
  Renew,
  WarningAlt,
  WifiBridgeAlt,
} from "@carbon/icons-react";

import { useToast } from "hooks/UseToast";
import { DiscoveredDevice, useAddNVR, useDiscoverDevices, useTestNVR, useNVRBrands } from "lib/api/nvr";
import { useRooms } from "lib/api/rooms";

interface AddNVRDialogProps {
  open: boolean;
  onClose: () => void;
  onSuccess?: (nvrId: string) => void;
}

const PRESET_BRANDS = [
  {
    id: "cp_plus",
    name: "CP Plus",
    default_port: 554,
    main_path: "/cam/realmonitor?channel={channel}&subtype=0",
    sub_path: "/cam/realmonitor?channel={channel}&subtype=1",
    description: "Standard CP Plus Orange & Indigo Series NVR & DVR",
  },
  {
    id: "hikvision",
    name: "Hikvision / Ezviz / HiLook",
    default_port: 554,
    main_path: "/Streaming/Channels/{channel}01",
    sub_path: "/Streaming/Channels/{channel}02",
    description: "Hikvision multi-channel format (Ch 1 is 101, Ch 2 is 201)",
  },
  {
    id: "dahua",
    name: "Dahua / EmpireTech",
    default_port: 554,
    main_path: "/cam/realmonitor?channel={channel}&subtype=0",
    sub_path: "/cam/realmonitor?channel={channel}&subtype=1",
    description: "Dahua standard RTSP monitor stream format",
  },
  {
    id: "uniview",
    name: "Uniview (UNV)",
    default_port: 554,
    main_path: "/unicast/c{channel}/s0/live",
    sub_path: "/unicast/c{channel}/s1/live",
    description: "Uniview UNV NVR/DVR unicast live stream",
  },
  {
    id: "hanwha",
    name: "Hanwha Techwin (Samsung / Wisenet)",
    default_port: 554,
    main_path: "/profile2/media.smp",
    sub_path: "/profile1/media.smp",
    description: "Hanwha / Samsung Wisenet multi-channel format",
  },
  {
    id: "tvt",
    name: "TVT / Rayharp",
    default_port: 554,
    main_path: "/ch{channel}/0",
    sub_path: "/ch{channel}/1",
    description: "TVT NVR format (/ch1/0 for main, /ch1/1 for sub)",
  },
  {
    id: "xiongmai",
    name: "Xiongmai (XM / Jovision)",
    default_port: 554,
    main_path: "/user={username}&password={password}&channel={channel}&stream=0.sdp",
    sub_path: "/user={username}&password={password}&channel={channel}&stream=1.sdp",
    description: "Xiongmai NetIP / RTSP NVR stream format",
  },
  {
    id: "custom",
    name: "Custom / Other Brand",
    default_port: 554,
    main_path: "",
    sub_path: "",
    description: "Custom RTSP template with {channel} placeholder",
  },
];

export function AddNVRDialog({ open, onClose, onSuccess }: AddNVRDialogProps) {
  const theme = useTheme();
  const isDark = theme.palette.mode === "dark";
  const toast = useToast();

  const { data: serverBrands = [] } = useNVRBrands();
  const { data: rooms = [] } = useRooms();
  const brandsList = serverBrands.length > 0 ? serverBrands : PRESET_BRANDS;

  const addNVRMutation = useAddNVR();
  const testNVRMutation = useTestNVR();
  const discoverMutation = useDiscoverDevices();
  const [discovered, setDiscovered] = useState<DiscoveredDevice[]>([]);
  const [hasScanned, setHasScanned] = useState(false);

  // Form States
  const [selectedBrand, setSelectedBrand] = useState("cp_plus");
  const [name, setName] = useState("");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("554");
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [streamQuality, setStreamQuality] = useState<"main" | "sub">("main");
  const [customPath, setCustomPath] = useState("");
  const [channelCount, setChannelCount] = useState<number>(8);
  const [selectedChannels, setSelectedChannels] = useState<number[]>([
    1, 2, 3, 4, 5, 6, 7, 8,
  ]);
  const [roomAction, setRoomAction] = useState<"new_room" | "existing_room" | "none">(
    "new_room"
  );
  const [selectedRoomId, setSelectedRoomId] = useState("");
  const [skipVerification, setSkipVerification] = useState(false);

  // Diagnostic states
  const [testResult, setTestResult] = useState<{
    tested: boolean;
    success: boolean;
    message: string;
    streamPath?: string;
  } | null>(null);
  const [exactError, setExactError] = useState<string | null>(null);

  // Active brand info
  const activeBrandInfo =
    brandsList.find((b) => b.id === selectedBrand) || brandsList[0];

  const streamPreview =
    selectedBrand === "custom"
      ? customPath || "Please specify custom stream path with {channel}"
      : streamQuality === "main"
      ? activeBrandInfo.main_path
      : activeBrandInfo.sub_path;

  // Sync channels on channel count preset click
  const handleSetChannelCount = (count: number) => {
    setChannelCount(count);
    const newChans = Array.from({ length: count }, (_, i) => i + 1);
    setSelectedChannels(newChans);
  };

  const handleToggleChannel = (ch: number) => {
    if (selectedChannels.includes(ch)) {
      if (selectedChannels.length <= 1) {
        toast.error("At least one channel must remain selected.");
        return;
      }
      setSelectedChannels(selectedChannels.filter((c) => c !== ch));
    } else {
      setSelectedChannels([...selectedChannels, ch].sort((a, b) => a - b));
    }
  };

  const handleSelectAllChannels = () => {
    const all = Array.from({ length: channelCount }, (_, i) => i + 1);
    setSelectedChannels(all);
  };

  const handleClearChannels = () => {
    setSelectedChannels([1]);
  };

  const resetForm = () => {
    setSelectedBrand("cp_plus");
    setName("");
    setHost("");
    setPort("554");
    setUsername("admin");
    setPassword("");
    setStreamQuality("main");
    setCustomPath("");
    setChannelCount(8);
    setSelectedChannels([1, 2, 3, 4, 5, 6, 7, 8]);
    setRoomAction("new_room");
    setSelectedRoomId("");
    setSkipVerification(false);
    setTestResult(null);
    setExactError(null);
  };

  const handleClose = () => {
    resetForm();
    onClose();
  };

  // Run Test Connection & Diagnosis
  const handleTestConnection = () => {
    if (!host.trim()) {
      setExactError("Host / IP Address is required to test the connection.");
      return;
    }

    setExactError(null);
    setTestResult(null);

    testNVRMutation.mutate(
      {
        host: host.trim(),
        port: parseInt(port, 10) || 554,
        username: username.trim(),
        password: password.trim(),
        brand: selectedBrand,
        channel: selectedChannels[0] || 1,
        stream_quality: streamQuality,
        path: customPath.trim(),
      },
      {
        onSuccess: (data) => {
          setTestResult({
            tested: true,
            success: true,
            message: data.message,
            streamPath: data.stream_path,
          });
          toast.success("RTSP Connection & handshake successful!");
        },
        onError: (err: any) => {
          const reason =
            err?.response?.data?.error ||
            err?.response?.data?.reason ||
            err?.message ||
            "Unable to connect to NVR.";
          setTestResult({
            tested: true,
            success: false,
            message: reason,
          });
          setExactError(reason);
        },
      }
    );
  };

  // Submit and Add NVR
  const handleSubmit = () => {
    if (!name.trim()) {
      setExactError("Please give your NVR / DVR a recognizable display name.");
      return;
    }
    if (!host.trim()) {
      setExactError("Please enter the NVR IP Address or Hostname.");
      return;
    }
    if (selectedBrand === "custom" && !customPath.trim()) {
      setExactError(
        "For Custom brands, please specify the RTSP stream path pattern (e.g. /stream/{channel})."
      );
      return;
    }
    if (selectedChannels.length === 0) {
      setExactError("Please select at least one channel to import.");
      return;
    }

    setExactError(null);

    addNVRMutation.mutate(
      {
        name: name.trim(),
        host: host.trim(),
        brand: selectedBrand,
        port: parseInt(port, 10) || 554,
        username: username.trim(),
        password: password.trim(),
        channel_count: channelCount,
        channels: selectedChannels,
        stream_quality: streamQuality,
        custom_path: customPath.trim(),
        skip_verification: skipVerification,
        room_action: roomAction,
        room_id: selectedRoomId,
      },
      {
        onSuccess: (newNvr) => {
          toast.success(
            `NVR '${name.trim()}' successfully connected! ${newNvr.camera_identifiers.length} channels imported.`
          );
          if (onSuccess) {
            onSuccess(newNvr.id);
          }
          handleClose();
        },
        onError: (err: any) => {
          const reason =
            err?.response?.data?.error ||
            err?.response?.data?.reason ||
            err?.message ||
            "Failed to add NVR.";
          setExactError(reason);
          toast.error("Failed to connect NVR. See exact reason below.");
        },
      }
    );
  };

  return (
    <Dialog
      open={open}
      onClose={handleClose}
      maxWidth="md"
      fullWidth
      PaperProps={{
        sx: {
          borderRadius: 3,
          backgroundColor: isDark ? "rgba(15, 23, 42, 0.95)" : "#ffffff",
          backdropFilter: "blur(20px)",
          border: `1px solid ${
            isDark ? "rgba(255, 255, 255, 0.1)" : "rgba(0, 0, 0, 0.1)"
          }`,
        },
      }}
    >
      <DialogTitle
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          pb: 1.5,
          borderBottom: `1px solid ${
            isDark ? "rgba(255, 255, 255, 0.08)" : "rgba(0, 0, 0, 0.08)"
          }`,
        }}
      >
        <Stack direction="row" spacing={1.5} alignItems="center">
          <Box
            sx={{
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              width: 42,
              height: 42,
              borderRadius: "10px",
              backgroundColor: "rgba(2, 132, 199, 0.15)",
              color: "#0284c7",
            }}
          >
            <WifiBridgeAlt size={24} />
          </Box>
          <Box>
            <Typography variant="h6" sx={{ fontWeight: 800, lineHeight: 1.2 }}>
              Add NVR / DVR Device
            </Typography>
            <Typography variant="caption" color="text.secondary">
              Connect multi-channel NVR or DVR surveillance systems directly
            </Typography>
          </Box>
        </Stack>
        <IconButton size="small" onClick={handleClose}>
          <Close size={20} />
        </IconButton>
      </DialogTitle>

      <DialogContent sx={{ py: 2.5, px: { xs: 2, sm: 3 } }}>
        {/* Wi-Fi / LAN Auto-Discovery Bar */}
        <Box sx={{ mb: 2.5, p: 1.5, borderRadius: 2, border: "1px solid", borderColor: "divider" }}>
          <Stack direction="row" alignItems="center" justifyContent="space-between" spacing={1}>
            <Typography variant="body2" color="text.secondary">
              Scan your connected Wi-Fi/LAN to auto-detect NVRs, DVRs & IP cameras:
            </Typography>
            <Button
              size="small"
              variant="outlined"
              startIcon={
                discoverMutation.isPending ? (
                  <CircularProgress size={14} color="inherit" />
                ) : (
                  <Radar size={16} />
                )
              }
              disabled={discoverMutation.isPending}
              onClick={() => {
                discoverMutation.mutate(undefined, {
                  onSuccess: (res) => {
                    setDiscovered(res.devices || []);
                    setHasScanned(true);
                  },
                  onError: (err: any) => {
                    toast.error(err?.message || "Failed to scan Wi-Fi network");
                  },
                });
              }}
              sx={{ flexShrink: 0, fontWeight: 600 }}
            >
              {discoverMutation.isPending ? "Scanning..." : "Scan Wi-Fi / LAN"}
            </Button>
          </Stack>

          {hasScanned && (
            <Box sx={{ mt: 1.5 }}>
              <Typography variant="caption" sx={{ fontWeight: 700, display: "block", mb: 1 }}>
                {discovered.length > 0
                  ? `Found ${discovered.length} device(s) on network — click to auto-fill:`
                  : "No NVR/DVR devices auto-detected on this Wi-Fi subnet. Enter IP manually below."}
              </Typography>
              {discovered.length > 0 && (
                <Stack direction="row" flexWrap="wrap" gap={1}>
                  {discovered.map((d) => (
                    <Chip
                      key={d.ip}
                      label={`${d.ip}:${d.port} (${d.device_type})`}
                      size="small"
                      color={host === d.ip ? "primary" : "default"}
                      variant={host === d.ip ? "filled" : "outlined"}
                      clickable
                      onClick={() => {
                        setHost(d.ip);
                        setPort(String(d.port || 554));
                        if (d.brand_hint && brandsList.some((b) => b.id === d.brand_hint)) {
                          setSelectedBrand(d.brand_hint);
                        }
                        if (!name.trim()) {
                          setName(`NVR ${d.ip}`);
                        }
                      }}
                    />
                  ))}
                </Stack>
              )}
            </Box>
          )}
        </Box>

        {/* Exact Error Alert */}
        {exactError && (
          <Alert
            severity="error"
            icon={<WarningAlt size={22} />}
            sx={{ mb: 2.5, borderRadius: 2 }}
            onClose={() => setExactError(null)}
          >
            <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 0.3 }}>
              Connection Error Diagnosis:
            </Typography>
            <Typography variant="body2" sx={{ wordBreak: "break-word" }}>
              {exactError}
            </Typography>
          </Alert>
        )}

        {/* Test Result Success Alert */}
        {testResult && testResult.success && (
          <Alert
            severity="success"
            icon={<CheckmarkOutline size={22} />}
            sx={{ mb: 2.5, borderRadius: 2 }}
            onClose={() => setTestResult(null)}
          >
            <Typography variant="subtitle2" sx={{ fontWeight: 700 }}>
              Device Reachable & Verified!
            </Typography>
            <Typography variant="body2">
              {testResult.message} Stream path: <code>{testResult.streamPath}</code>
            </Typography>
          </Alert>
        )}

        <Stack spacing={2.5}>
          {/* SECTION 1: NVR BRAND SELECTION */}
          <Box
            sx={{
              p: 2,
              borderRadius: 2,
              backgroundColor: isDark
                ? "rgba(255, 255, 255, 0.03)"
                : "rgba(0, 0, 0, 0.02)",
              border: `1px solid ${
                isDark ? "rgba(255, 255, 255, 0.06)" : "rgba(0, 0, 0, 0.06)"
              }`,
            }}
          >
            <Typography
              variant="caption"
              sx={{
                fontWeight: 800,
                color: "primary.main",
                letterSpacing: 0.8,
                textTransform: "uppercase",
                display: "block",
                mb: 1.5,
              }}
            >
              1. NVR / DVR Company & Stream Preset
            </Typography>

            <Grid container spacing={2}>
              <Grid size={{ xs: 12, sm: 6 }}>
                <FormControl fullWidth size="small">
                  <InputLabel id="nvr-brand-select-label">
                    NVR Company / Brand
                  </InputLabel>
                  <Select
                    labelId="nvr-brand-select-label"
                    value={selectedBrand}
                    label="NVR Company / Brand"
                    onChange={(e) => {
                      const brandKey = e.target.value;
                      setSelectedBrand(brandKey);
                      setTestResult(null);
                      setExactError(null);
                    }}
                  >
                    {brandsList.map((brand) => (
                      <MenuItem key={brand.id} value={brand.id}>
                        {brand.name}
                      </MenuItem>
                    ))}
                  </Select>
                </FormControl>
              </Grid>

              <Grid size={{ xs: 12, sm: 6 }}>
                <FormControl fullWidth size="small">
                  <InputLabel id="stream-quality-select-label">
                    Stream Quality Profile
                  </InputLabel>
                  <Select
                    labelId="stream-quality-select-label"
                    value={streamQuality}
                    label="Stream Quality Profile"
                    onChange={(e) =>
                      setStreamQuality(e.target.value as "main" | "sub")
                    }
                  >
                    <MenuItem value="main">
                      Main Stream (High Resolution 1080p/4K)
                    </MenuItem>
                    <MenuItem value="sub">
                      Sub Stream (Low CPU / Smooth Grid View)
                    </MenuItem>
                  </Select>
                </FormControl>
              </Grid>

              {/* Stream Path Preview / Custom Input */}
              <Grid size={12}>
                {selectedBrand === "custom" ? (
                  <TextField
                    fullWidth
                    size="small"
                    label="Custom RTSP Stream Path Template"
                    placeholder="/live/ch{channel} or /Streaming/Channels/{channel}01"
                    value={customPath}
                    onChange={(e) => setCustomPath(e.target.value)}
                    helperText="Use {channel} placeholder for channel numbers (e.g. /cam/live?channel={channel})"
                  />
                ) : (
                  <Box
                    sx={{
                      p: 1.2,
                      borderRadius: 1.5,
                      backgroundColor: isDark
                        ? "rgba(0,0,0,0.3)"
                        : "rgba(0,0,0,0.04)",
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      flexWrap: "wrap",
                      gap: 1,
                    }}
                  >
                    <Stack direction="row" spacing={1} alignItems="center">
                      <Chip
                        label="Auto-Configured Path"
                        size="small"
                        color="primary"
                        sx={{ fontWeight: 700, fontSize: "0.75rem" }}
                      />
                      <Typography
                        variant="body2"
                        sx={{
                          fontFamily: "monospace",
                          color: isDark ? "#38bdf8" : "#0284c7",
                          fontWeight: 600,
                        }}
                      >
                        {streamPreview}
                      </Typography>
                    </Stack>
                    <Typography variant="caption" color="text.secondary">
                      {activeBrandInfo.description}
                    </Typography>
                  </Box>
                )}
              </Grid>
            </Grid>
          </Box>

          {/* SECTION 2: CONNECTION PARAMETERS */}
          <Box
            sx={{
              p: 2,
              borderRadius: 2,
              backgroundColor: isDark
                ? "rgba(255, 255, 255, 0.03)"
                : "rgba(0, 0, 0, 0.02)",
              border: `1px solid ${
                isDark ? "rgba(255, 255, 255, 0.06)" : "rgba(0, 0, 0, 0.06)"
              }`,
            }}
          >
            <Typography
              variant="caption"
              sx={{
                fontWeight: 800,
                color: "primary.main",
                letterSpacing: 0.8,
                textTransform: "uppercase",
                display: "block",
                mb: 1.5,
              }}
            >
              2. Device Details & Credentials
            </Typography>

            <Grid container spacing={2}>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  fullWidth
                  size="small"
                  label="NVR / DVR Display Name"
                  placeholder="e.g. Office Main NVR"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  required
                />
              </Grid>

              <Grid size={{ xs: 12, sm: 4 }}>
                <TextField
                  fullWidth
                  size="small"
                  label="IP Address / Hostname"
                  placeholder="e.g. 192.168.1.100"
                  value={host}
                  onChange={(e) => setHost(e.target.value)}
                  required
                />
              </Grid>

              <Grid size={{ xs: 12, sm: 2 }}>
                <TextField
                  fullWidth
                  size="small"
                  label="RTSP Port"
                  placeholder="554"
                  value={port}
                  onChange={(e) => setPort(e.target.value)}
                />
              </Grid>

              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  fullWidth
                  size="small"
                  label="Username"
                  placeholder="admin"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                />
              </Grid>

              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="password"
                  label="Password"
                  placeholder="••••••••"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </Grid>
            </Grid>
          </Box>

          {/* SECTION 3: CHANNEL SELECTION */}
          <Box
            sx={{
              p: 2,
              borderRadius: 2,
              backgroundColor: isDark
                ? "rgba(255, 255, 255, 0.03)"
                : "rgba(0, 0, 0, 0.02)",
              border: `1px solid ${
                isDark ? "rgba(255, 255, 255, 0.06)" : "rgba(0, 0, 0, 0.06)"
              }`,
            }}
          >
            <Box
              sx={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                flexWrap: "wrap",
                gap: 1,
                mb: 1.5,
              }}
            >
              <Typography
                variant="caption"
                sx={{
                  fontWeight: 800,
                  color: "primary.main",
                  letterSpacing: 0.8,
                  textTransform: "uppercase",
                }}
              >
                3. Channels to Import ({selectedChannels.length} Selected)
              </Typography>

              {/* Quick Preset Buttons */}
              <Stack direction="row" spacing={1}>
                {[4, 8, 16, 32].map((cnt) => (
                  <Chip
                    key={cnt}
                    label={`${cnt} Ch`}
                    size="small"
                    clickable
                    color={channelCount === cnt ? "primary" : "default"}
                    onClick={() => handleSetChannelCount(cnt)}
                    sx={{ fontWeight: 600 }}
                  />
                ))}
                <Button
                  size="small"
                  variant="text"
                  onClick={handleSelectAllChannels}
                  sx={{ textTransform: "none", fontSize: "0.75rem", p: 0.5 }}
                >
                  Select All
                </Button>
                <Button
                  size="small"
                  variant="text"
                  color="warning"
                  onClick={handleClearChannels}
                  sx={{ textTransform: "none", fontSize: "0.75rem", p: 0.5 }}
                >
                  Reset
                </Button>
              </Stack>
            </Box>

            {/* Channel Checkbox Grid */}
            <Box
              sx={{
                display: "grid",
                gridTemplateColumns: {
                  xs: "repeat(4, 1fr)",
                  sm: "repeat(8, 1fr)",
                  md: "repeat(16, 1fr)",
                },
                gap: 1,
                maxHeight: 160,
                overflowY: "auto",
                p: 1,
                borderRadius: 1.5,
                bgcolor: isDark ? "rgba(0,0,0,0.25)" : "rgba(0,0,0,0.03)",
              }}
            >
              {Array.from({ length: channelCount }, (_, i) => i + 1).map((ch) => {
                const isSelected = selectedChannels.includes(ch);
                return (
                  <Box
                    key={ch}
                    onClick={() => handleToggleChannel(ch)}
                    sx={{
                      p: 0.8,
                      borderRadius: 1,
                      textAlign: "center",
                      cursor: "pointer",
                      border: `1px solid ${
                        isSelected
                          ? theme.palette.primary.main
                          : isDark
                          ? "rgba(255,255,255,0.08)"
                          : "rgba(0,0,0,0.1)"
                      }`,
                      bgcolor: isSelected
                        ? isDark
                          ? "rgba(2, 132, 199, 0.2)"
                          : "rgba(2, 132, 199, 0.1)"
                        : "transparent",
                      color: isSelected ? "primary.main" : "text.secondary",
                      fontWeight: isSelected ? 800 : 500,
                      fontSize: "0.8rem",
                      transition: "all 0.15s ease",
                      "&:hover": {
                        borderColor: theme.palette.primary.main,
                      },
                    }}
                  >
                    Ch {ch}
                  </Box>
                );
              })}
            </Box>
          </Box>

          {/* SECTION 4: ROOM ASSIGNMENT & OPTIONS */}
          <Box
            sx={{
              p: 2,
              borderRadius: 2,
              backgroundColor: isDark
                ? "rgba(255, 255, 255, 0.03)"
                : "rgba(0, 0, 0, 0.02)",
              border: `1px solid ${
                isDark ? "rgba(255, 255, 255, 0.06)" : "rgba(0, 0, 0, 0.06)"
              }`,
            }}
          >
            <Typography
              variant="caption"
              sx={{
                fontWeight: 800,
                color: "primary.main",
                letterSpacing: 0.8,
                textTransform: "uppercase",
                display: "block",
                mb: 1.5,
              }}
            >
              4. Room Layout & Save Options
            </Typography>

            <Grid container spacing={2} alignItems="center">
              <Grid size={{ xs: 12, sm: 6 }}>
                <FormControl fullWidth size="small">
                  <InputLabel id="room-action-label">Room Layout Grouping</InputLabel>
                  <Select
                    labelId="room-action-label"
                    value={roomAction}
                    label="Room Layout Grouping"
                    onChange={(e) =>
                      setRoomAction(
                        e.target.value as "new_room" | "existing_room" | "none"
                      )
                    }
                  >
                    <MenuItem value="new_room">
                      Auto-create dedicated Room for this NVR
                    </MenuItem>
                    <MenuItem value="existing_room" disabled={rooms.length === 0}>
                      Add channels to an existing Room
                    </MenuItem>
                    <MenuItem value="none">
                      Do not assign to Room (NVR View Only)
                    </MenuItem>
                  </Select>
                </FormControl>
              </Grid>

              {roomAction === "existing_room" && (
                <Grid size={{ xs: 12, sm: 6 }}>
                  <FormControl fullWidth size="small">
                    <InputLabel id="existing-room-label">Select Room</InputLabel>
                    <Select
                      labelId="existing-room-label"
                      value={selectedRoomId}
                      label="Select Room"
                      onChange={(e) => setSelectedRoomId(e.target.value)}
                    >
                      {rooms.map((r) => (
                        <MenuItem key={r.id} value={r.id}>
                          {r.name} ({r.camera_identifiers.length} cams)
                        </MenuItem>
                      ))}
                    </Select>
                  </FormControl>
                </Grid>
              )}

              <Grid size={12}>
                <FormControlLabel
                  control={
                    <Checkbox
                      checked={skipVerification}
                      onChange={(e) => setSkipVerification(e.target.checked)}
                      size="small"
                      color="warning"
                    />
                  }
                  label={
                    <Typography variant="body2" color="text.secondary">
                      Skip connection verification (check this only if setting up an offline NVR)
                    </Typography>
                  }
                />
              </Grid>
            </Grid>
          </Box>
        </Stack>
      </DialogContent>

      <DialogActions
        sx={{
          px: 3,
          py: 2,
          borderTop: `1px solid ${
            isDark ? "rgba(255, 255, 255, 0.08)" : "rgba(0, 0, 0, 0.08)"
          }`,
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: 1.5,
        }}
      >
        <Button
          variant="outlined"
          color="info"
          startIcon={
            testNVRMutation.isPending ? (
              <CircularProgress size={16} color="inherit" />
            ) : (
              <Renew size={18} />
            )
          }
          disabled={testNVRMutation.isPending || !host.trim()}
          onClick={handleTestConnection}
          sx={{ borderRadius: 2, textTransform: "none", fontWeight: 600 }}
        >
          {testNVRMutation.isPending ? "Testing RTSP..." : "Test Connection"}
        </Button>

        <Stack direction="row" spacing={1.5}>
          <Button
            variant="text"
            onClick={handleClose}
            sx={{ borderRadius: 2, textTransform: "none" }}
          >
            Cancel
          </Button>

          <Button
            variant="contained"
            startIcon={
              addNVRMutation.isPending ? (
                <CircularProgress size={16} color="inherit" />
              ) : (
                <Add size={18} />
              )
            }
            disabled={addNVRMutation.isPending || !name.trim() || !host.trim()}
            onClick={handleSubmit}
            sx={{
              borderRadius: 2,
              textTransform: "none",
              fontWeight: 700,
              bgcolor: "#0284c7",
              "&:hover": { bgcolor: "#0369a1" },
            }}
          >
            {addNVRMutation.isPending
              ? "Connecting & Importing..."
              : `Add NVR (${selectedChannels.length} Channels)`}
          </Button>
        </Stack>
      </DialogActions>
    </Dialog>
  );
}
