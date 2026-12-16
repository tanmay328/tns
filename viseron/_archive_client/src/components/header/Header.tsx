import {
  Light,
  Logout,
  Moon,
  Restart,
  RightPanelClose,
  Settings,
  User,
} from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Container from "@mui/material/Container";
import Divider from "@mui/material/Divider";
import IconButton from "@mui/material/IconButton";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { styled, useTheme } from "@mui/material/styles";
import useMediaQuery from "@mui/material/useMediaQuery";
import { useCallback, useContext, useMemo, useRef, useState } from "react";
import { Link as RouterLink, useNavigate } from "react-router-dom";
import ViseronLogo from "svg/viseron-logo.svg?react";

import Breadcrumbs from "components/header/Breadcrumbs";
import Drawer from "components/header/Drawer";
import SetupErrorBanner from "components/header/SetupErrorBanner";
import { useAuthContext } from "context/AuthContext";
import { ColorModeContext } from "context/ColorModeContext";
import { ViseronContext } from "context/ViseronContext";
import { useResizeObserver } from "hooks/UseResizeObserver";
import { useScrollPosition } from "hooks/UseScrollPosition";
import { useToast } from "hooks/UseToast";
import { useAuthLogout } from "lib/api/auth";
import { useCamerasAll } from "lib/api/cameras";
import { useCameraRestart } from "lib/api/camera";
import * as types from "lib/types";

interface HeaderProps {
  showHeader: boolean;
}

const Header = styled("header", {
  shouldForwardProp: (prop) => prop !== "showHeader",
})<HeaderProps>(({ theme }) => ({
  position: "sticky",
  top: 0,
  zIndex: theme.zIndex.appBar,
  backdropFilter: "blur(20px) saturate(180%)",
  WebkitBackdropFilter: "blur(20px) saturate(180%)",
  boxShadow:
    theme.palette.mode === "dark"
      ? "0 4px 20px -2px rgba(0, 0, 0, 0.4), inset 0px -1px 0px rgba(255, 255, 255, 0.08)"
      : "0 4px 20px -2px rgba(0, 0, 0, 0.06), inset 0px -1px 0px rgba(0, 0, 0, 0.06)",
  backgroundColor:
    theme.palette.mode === "dark"
      ? "rgba(11, 17, 30, 0.85)"
      : "rgba(255, 255, 255, 0.85)",
  marginBottom: theme.headerMargin,
  transform: "translateY(-100%)",
  transition: "transform 260ms cubic-bezier(0.16, 1, 0.3, 1), background-color 200ms ease",
  variants: [
    {
      props: ({ showHeader }) => showHeader,
      style: {
        transform: "translateY(0)",
      },
    },
  ],
}));

export default function AppHeader() {
  const colorMode = useContext(ColorModeContext);
  const theme = useTheme();
  const mediaQuerySmall = useMediaQuery(theme.breakpoints.up("sm"));
  const [showHeader, setShowHeader] = useState(true);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const lastTogglePos = useRef(0);
  const headerRef = useRef<HTMLElement>(null);
  const { auth, user } = useAuthContext();
  const { safeMode, connected } = useContext(ViseronContext);

  const handleHeaderResize = useCallback<ResizeObserverCallback>((entries) => {
    if (entries.length > 0) {
      const entry = entries[0];
      const borderBoxSize = entry.borderBoxSize;
      const blockSize = Array.isArray(borderBoxSize)
        ? borderBoxSize[0]?.blockSize
        : null;
      const headerHeight = blockSize ?? entry.contentRect.height;

      document.documentElement.style.setProperty(
        "--header-height",
        `${headerHeight}px`,
      );
    }
  }, []);

  useResizeObserver(headerRef, handleHeaderResize);

  useScrollPosition((prevPos: any, currPos: any) => {
    if (currPos.y <= theme.headerHeight || lastTogglePos.current === 0) {
      lastTogglePos.current = currPos.y;
      setShowHeader(true);
      return;
    }

    const relativePosition = currPos.y - lastTogglePos.current;
    if (relativePosition > -20 && relativePosition < 20) {
      return;
    }

    if (currPos.y > prevPos.y) {
      lastTogglePos.current = currPos.y;
      setShowHeader(false);
    } else if (currPos.y < prevPos.y) {
      lastTogglePos.current = currPos.y;
      setShowHeader(true);
    }
  });

  const logout = useAuthLogout();
  const navigate = useNavigate();
  const toast = useToast();
  const { combinedData } = useCamerasAll();
  const cameraRestart = useCameraRestart();
  const [offlineAnchorEl, setOfflineAnchorEl] = useState<null | HTMLElement>(null);
  const [retryingCam, setRetryingCam] = useState<string | null>(null);

  const totalCameras = combinedData ? Object.keys(combinedData).length : 0;

  const disconnected: (types.Camera | types.FailedCamera)[] = useMemo(() => {
    if (!combinedData) return [];
    return (Object.values(combinedData) as (types.Camera | types.FailedCamera)[]).filter(
      (c) => ("failed" in c && c.failed) || ("connected" in c && !c.connected),
    );
  }, [combinedData]);

  return (
    <>
      <Drawer drawerOpen={drawerOpen} setDrawerOpen={setDrawerOpen} />
      <Header ref={headerRef} showHeader={showHeader}>
        <Container
          maxWidth={false}
          sx={{
            display: "flex",
            alignItems: "center",
            minHeight: theme.headerHeight,
            paddingX: { xs: 1.5, md: 3 },
          }}
        >
          <Stack
            direction="row"
            spacing={1.5}
            justifyContent="left"
            alignItems="center"
            sx={{
              width: !mediaQuerySmall ? "auto" : undefined,
              flexShrink: 0,
            }}
          >
            <Tooltip title="Navigation Drawer" enterDelay={300}>
              <IconButton
                color="primary"
                onClick={() => {
                  setDrawerOpen(true);
                }}
              >
                <RightPanelClose />
              </IconButton>
            </Tooltip>
            <Tooltip title="TNS Surveillance Home" enterDelay={300}>
              <Box
                component={RouterLink}
                to="/"
                aria-label="TNS Surveillance Home"
                sx={{
                  display: "flex",
                  alignItems: "center",
                  gap: 1.2,
                  textDecoration: "none",
                  marginLeft: "8px",
                  padding: "4px 8px",
                  borderRadius: "8px",
                  transition: "opacity 0.2s ease",
                  "&:hover": {
                    opacity: 0.85,
                  },
                }}
              >
                <ViseronLogo
                  width={34}
                  height={18}
                  style={{ display: "block" }}
                />
                <Box sx={{ display: { xs: "none", sm: "flex" }, flexDirection: "column" }}>
                  
                  <Typography
                    variant="caption"
                    sx={{
                      fontSize: "0.62rem",
                      fontWeight: 600,
                      letterSpacing: "0.06em",
                      color: "text.secondary",
                      textTransform: "uppercase",
                      lineHeight: 1,
                      mt: "2px",
                    }}
                  >
                    Surveillance
                  </Typography>
                </Box>
              </Box>
            </Tooltip>
          </Stack>
          <Box
            sx={{
              width: mediaQuerySmall ? undefined : "100%",
              flex: mediaQuerySmall ? 1 : undefined,
              marginLeft: mediaQuerySmall ? 2 : 1,
              pointerEvents: mediaQuerySmall ? undefined : "none",
            }}
          >
            <Breadcrumbs />
          </Box>
          <Stack
            direction="row"
            spacing={1.2}
            justifyContent="end"
            alignItems="center"
            sx={{
              width: !mediaQuerySmall ? "auto" : { marginLeft: "auto" },
              flexShrink: 0,
            }}
          >
            {/* Live system status indicator pill / disconnected camera status */}
            {!connected ? (
              <Tooltip title="Connecting to surveillance server...">
                <Box
                  sx={{
                    display: { xs: "none", md: "inline-flex" },
                    alignItems: "center",
                    gap: 0.8,
                    px: 1.4,
                    py: 0.5,
                    borderRadius: "9999px",
                    fontSize: "0.75rem",
                    fontWeight: 600,
                    backgroundColor: "rgba(245, 158, 11, 0.12)",
                    color: "#f59e0b",
                    border: "1px solid rgba(245, 158, 11, 0.3)",
                  }}
                >
                  <Box
                    sx={{
                      width: 7,
                      height: 7,
                      borderRadius: "50%",
                      backgroundColor: "#f59e0b",
                    }}
                  />
                  SYNCING
                </Box>
              </Tooltip>
            ) : disconnected.length === 0 ? (
              <Tooltip title="All Cameras Connected & Active">
                <Box
                  sx={{
                    display: { xs: "none", md: "inline-flex" },
                    alignItems: "center",
                    gap: 0.8,
                    px: 1.4,
                    py: 0.5,
                    borderRadius: "9999px",
                    fontSize: "0.75rem",
                    fontWeight: 600,
                    backgroundColor: "rgba(16, 185, 129, 0.12)",
                    color: "#10b981",
                    border: "1px solid rgba(16, 185, 129, 0.3)",
                  }}
                >
                  <Box
                    sx={{
                      width: 7,
                      height: 7,
                      borderRadius: "50%",
                      backgroundColor: "#10b981",
                      boxShadow: "0 0 8px #10b981",
                    }}
                  />
                  LIVE
                </Box>
              </Tooltip>
            ) : (
              <>
                <Tooltip title={`${disconnected.length} of ${totalCameras} cameras offline — click to inspect`}>
                  <Button
                    size="small"
                    onClick={(e) => setOfflineAnchorEl(e.currentTarget)}
                    sx={{
                      display: { xs: "none", md: "inline-flex" },
                      alignItems: "center",
                      gap: 0.8,
                      px: 1.4,
                      py: 0.4,
                      borderRadius: "9999px",
                      fontSize: "0.75rem",
                      fontWeight: 600,
                      textTransform: "none",
                      backgroundColor: "rgba(239, 68, 68, 0.12)",
                      color: "#ef4444",
                      border: "1px solid rgba(239, 68, 68, 0.3)",
                      "&:hover": {
                        backgroundColor: "rgba(239, 68, 68, 0.2)",
                      },
                    }}
                  >
                    <Box
                      sx={{
                        width: 7,
                        height: 7,
                        borderRadius: "50%",
                        backgroundColor: "#ef4444",
                        boxShadow: "0 0 8px #ef4444",
                      }}
                    />
                    {`${disconnected.length} / ${totalCameras} Offline`}
                  </Button>
                </Tooltip>
                <Menu
                  anchorEl={offlineAnchorEl}
                  open={Boolean(offlineAnchorEl)}
                  onClose={() => setOfflineAnchorEl(null)}
                  PaperProps={{
                    sx: {
                      mt: 1,
                      minWidth: 300,
                      borderRadius: 2,
                      boxShadow: "0 10px 30px rgba(0,0,0,0.5)",
                      p: 1,
                    },
                  }}
                >
                  <Typography
                    variant="caption"
                    sx={{
                      px: 2,
                      py: 0.5,
                      fontWeight: 700,
                      color: "text.secondary",
                      display: "block",
                    }}
                  >
                    Disconnected Cameras ({disconnected.length})
                  </Typography>
                  <Divider sx={{ my: 0.5 }} />
                  {disconnected.map((cam: any) => (
                    <MenuItem
                      key={cam.identifier}
                      disableRipple
                      sx={{
                        display: "flex",
                        justifyContent: "space-between",
                        alignItems: "center",
                        gap: 1.5,
                        py: 1,
                        px: 1.5,
                        cursor: "default",
                        "&:hover": { backgroundColor: "transparent" },
                      }}
                    >
                      <Box sx={{ minWidth: 0, flex: 1 }}>
                        <Typography variant="body2" sx={{ fontWeight: 600 }} noWrap>
                          {cam.name || cam.identifier}
                        </Typography>
                        <Chip
                          label="Offline"
                          size="small"
                          color="error"
                          variant="outlined"
                          sx={{ height: 18, fontSize: "0.68rem" }}
                        />
                      </Box>
                      <Button
                        size="small"
                        variant="outlined"
                        color="warning"
                        startIcon={
                          retryingCam === cam.identifier ? (
                            <CircularProgress size={12} color="inherit" />
                          ) : (
                            <Restart size={14} />
                          )
                        }
                        disabled={retryingCam === cam.identifier}
                        onClick={() => {
                          setRetryingCam(cam.identifier);
                          cameraRestart.mutate(
                            { cameraIdentifier: cam.identifier },
                            {
                              onSettled: () => setRetryingCam(null),
                            },
                          );
                        }}
                        sx={{
                          textTransform: "none",
                          fontSize: "0.72rem",
                          py: 0.2,
                          px: 1,
                          minWidth: 64,
                        }}
                      >
                        Retry
                      </Button>
                    </MenuItem>
                  ))}
                </Menu>
              </>
            )}

            <Tooltip
              title={
                theme.palette.mode === "dark"
                  ? "Switch to Light Theme"
                  : "Switch to Dark Theme"
              }
              enterDelay={300}
            >
              <IconButton color="primary" onClick={colorMode.toggleColorMode}>
                {theme.palette.mode === "dark" ? <Light /> : <Moon />}
              </IconButton>
            </Tooltip>
            {!auth.enabled || (auth.enabled && user?.role) === "admin" ? (
              <Tooltip title="Administration Settings" enterDelay={300}>
                <IconButton
                  component={RouterLink}
                  color="primary"
                  to="/settings"
                >
                  <Settings />
                </IconButton>
              </Tooltip>
            ) : null}
            {auth.enabled && (
              <Tooltip title="My Profile" enterDelay={300}>
                <IconButton
                  component={RouterLink}
                  color="primary"
                  to="/profile"
                >
                  <User />
                </IconButton>
              </Tooltip>
            )}
            {auth.enabled && (
              <Tooltip title="Logout" enterDelay={300}>
                <IconButton
                  color="primary"
                  onClick={() =>
                    logout.mutate(undefined, {
                      onSuccess: async (_data, _variables, _context) => {
                        toast.success("Successfully logged out");
                        navigate("/login");
                      },
                    })
                  }
                >
                  <Logout />
                </IconButton>
              </Tooltip>
            )}
          </Stack>
        </Container>
        {safeMode ? (
          <Box
            sx={{
              display: "flex",
              flexDirection: "column",
              justifyContent: "center",
              alignItems: "center",
              gap: 2,
              backgroundColor: theme.palette.error.main,
            }}
          >
            <Typography
              align="center"
              style={{
                textShadow: "rgba(0, 0, 0, 1) 0px 0px 4px",
                margin: "5px",
                color: "#fff",
              }}
            >
              TNS is running in safe mode. Cameras are not loaded and no
              recordings are made. Please check the logs for more information.
            </Typography>
          </Box>
        ) : null}
        <SetupErrorBanner />
      </Header>
    </>
  );
}
