import {
  Light,
  Logout,
  Moon,
  RightPanelClose,
  Settings,
  User,
} from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { alpha, styled, useTheme } from "@mui/material/styles";
import useMediaQuery from "@mui/material/useMediaQuery";
import { useCallback, useContext, useMemo, useRef, useState } from "react";
import { Link as RouterLink, useNavigate } from "react-router-dom";
import TnsLogo from "svg/tns-logo.svg?react";

import { AlertsMenu } from "components/header/AlertsMenu";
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
import { joinNames } from "lib/helpers/cameraNames";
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
  backdropFilter: "blur(20px)",
  boxShadow: `inset 0px -1px 1px ${theme.palette.grey[300]}`,
  backgroundColor: "rgba(255,255,255,0.72)",
  marginBottom: theme.headerMargin,
  transform: "translateY(-100%)",
  transition: "transform 300ms ease-in",
  ...theme.applyStyles("dark", {
    boxShadow: `inset 0px -1px 1px ${theme.palette.primary[900]}`,
    backgroundColor: alpha(theme.palette.background.default, 0.72),
  }),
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
    // Always show header if we haven't scrolled down more than theme.headerHeight
    if (currPos.y <= theme.headerHeight || lastTogglePos.current === 0) {
      lastTogglePos.current = currPos.y;
      setShowHeader(true);
      return;
    }

    // Dont toggle header visibility unless we scrolled up or down more than 20px
    const relativePosition = currPos.y - lastTogglePos.current;
    if (relativePosition > -20 && relativePosition < 20) {
      return;
    }

    if (currPos.y > prevPos.y) {
      // Scrolling down
      lastTogglePos.current = currPos.y;
      setShowHeader(false);
    } else if (currPos.y < prevPos.y) {
      // Scrolling up
      lastTogglePos.current = currPos.y;
      setShowHeader(true);
    }
  });

  const logout = useAuthLogout();
  const navigate = useNavigate();
  const toast = useToast();
  const { combinedData } = useCamerasAll();

  const totalCameras = combinedData ? Object.keys(combinedData).length : 0;
  const offline = useMemo(() => {
    if (!combinedData) return [];
    return (
      Object.values(combinedData) as (types.Camera | types.FailedCamera)[]
    )
      .filter(
        (c) =>
          ("failed" in c && c.failed) || ("connected" in c && !c.connected),
      )
      .map((c) => c.name);
  }, [combinedData]);
  const onlineCount = Math.max(0, totalCameras - offline.length);
  const noneOnline = totalCameras > 0 && onlineCount === 0;
  const isAdmin = !auth.enabled || user?.role === "admin";
  const statusBadgeTarget = isAdmin ? "/settings/health" : "/";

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
            paddingX: { xs: 1, md: 2 },
          }}
        >
          <Stack
            direction="row"
            spacing={1}
            justifyContent="left"
            alignItems="center"
            sx={{
              width: !mediaQuerySmall ? "auto" : undefined,
              flexShrink: 0,
            }}
          >
            <Tooltip title="Menu" enterDelay={300}>
              <IconButton
                color="primary"
                onClick={() => {
                  setDrawerOpen(true);
                }}
              >
                <RightPanelClose />
              </IconButton>
            </Tooltip>
            <Tooltip title="Home" enterDelay={300}>
              <Box
                component={RouterLink}
                to="/"
                aria-label="Home"
                sx={{ marginLeft: "16px" }}
              >
                <TnsLogo
                  height={28}
                  style={{ width: "auto", marginTop: "4px", display: "block" }}
                  role="img"
                  aria-label="TNS Surveillance Logo"
                />
              </Box>
            </Tooltip>
          </Stack>
          <Box
            sx={{
              width: mediaQuerySmall ? undefined : "100%",
              flex: mediaQuerySmall ? 1 : undefined,
              marginLeft: mediaQuerySmall ? undefined : 1,
              pointerEvents: mediaQuerySmall ? undefined : "none",
            }}
          >
            <Breadcrumbs />
          </Box>
          <Stack
            direction="row"
            spacing={1}
            justifyContent="end"
            alignItems="center"
            sx={{
              width: !mediaQuerySmall ? "auto" : { marginLeft: "auto" },
              flexShrink: 0,
            }}
          >
            <Tooltip
              title={
                connected
                  ? "Surveillance server connected"
                  : "Connecting to surveillance server..."
              }
            >
              <Box
                sx={{
                  display: { xs: "none", md: "inline-flex" },
                  alignItems: "center",
                  gap: 0.7,
                  px: 1.2,
                  py: 0.4,
                  borderRadius: "9999px",
                  fontSize: "0.72rem",
                  fontWeight: 700,
                  backgroundColor: connected
                    ? "rgba(16, 185, 129, 0.12)"
                    : "rgba(245, 158, 11, 0.12)",
                  color: connected ? "#10b981" : "#f59e0b",
                  border: connected
                    ? "1px solid rgba(16, 185, 129, 0.3)"
                    : "1px solid rgba(245, 158, 11, 0.3)",
                }}
              >
                <Box
                  sx={{
                    width: 7,
                    height: 7,
                    borderRadius: "50%",
                    backgroundColor: connected ? "#10b981" : "#f59e0b",
                  }}
                />
                {connected ? "LIVE" : "SYNCING"}
              </Box>
            </Tooltip>
            {totalCameras > 0 && (
              <Tooltip
                title={`${onlineCount} of ${totalCameras} cameras online${offline.length > 0 ? `. Offline: ${joinNames(offline, 12)}` : ""} — click to inspect`}
              >
                <Button
                  component={RouterLink}
                  to={statusBadgeTarget}
                  size="small"
                  aria-label={`${onlineCount} of ${totalCameras} cameras online`}
                  sx={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 0.7,
                    px: 1.2,
                    py: 0.35,
                    minWidth: "auto",
                    borderRadius: "9999px",
                    fontSize: "0.72rem",
                    fontWeight: 700,
                    textTransform: "none",
                    backgroundColor: noneOnline
                      ? "rgba(245, 158, 11, 0.12)"
                      : "rgba(16, 185, 129, 0.12)",
                    color: noneOnline ? "#f59e0b" : "#10b981",
                    border: noneOnline
                      ? "1px solid rgba(245, 158, 11, 0.3)"
                      : "1px solid rgba(16, 185, 129, 0.3)",
                    "&:hover": {
                      backgroundColor: noneOnline
                        ? "rgba(245, 158, 11, 0.2)"
                        : "rgba(16, 185, 129, 0.2)",
                    },
                  }}
                >
                  <Box
                    sx={{
                      width: 7,
                      height: 7,
                      borderRadius: "50%",
                      backgroundColor: noneOnline ? "#f59e0b" : "#10b981",
                    }}
                  />
                  {`${onlineCount} / ${totalCameras} Online`}
                </Button>
              </Tooltip>
            )}
            <AlertsMenu isAdmin={isAdmin} />
            <Tooltip
              title={
                theme.palette.mode === "dark"
                  ? "In a Light mood today?"
                  : "Join the Dark Side"
              }
              enterDelay={300}
            >
              <IconButton color="primary" onClick={colorMode.toggleColorMode}>
                {theme.palette.mode === "dark" ? <Light /> : <Moon />}
              </IconButton>
            </Tooltip>
            {!auth.enabled || (auth.enabled && user?.role) === "admin" ? (
              <Tooltip title="Recording & Storage" enterDelay={300}>
                <IconButton
                  component={RouterLink}
                  color="primary"
                  to="/settings/recording"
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
              }}
            >
              TNS Surveillance is running in safe mode. Cameras are not loaded
              and no recordings are made. Please check the logs for more
              information.
            </Typography>
          </Box>
        ) : null}
        <SetupErrorBanner />
      </Header>
    </>
  );
}
