import {
  Activity,
  Camera,
  ChevronDown,
  ChevronUp,
  DataBlob,
  Demo,
  Grid,
  Hourglass,
  IntrusionPrevention,
  Settings,
  UserMultiple,
  WifiBridgeAlt,
} from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Collapse from "@mui/material/Collapse";
import Container from "@mui/material/Container";
import Divider from "@mui/material/Divider";
import Drawer from "@mui/material/Drawer";
import List from "@mui/material/List";
import ListItemButton from "@mui/material/ListItemButton";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import ListSubheader from "@mui/material/ListSubheader";
import Typography from "@mui/material/Typography";
import { useContext, useState } from "react";
import { Link, Location, useLocation } from "react-router-dom";
import ViseronLogo from "svg/viseron-logo.svg?react";

import { useAuthContext } from "context/AuthContext";
import { ViseronContext } from "context/ViseronContext";
import { useCameras } from "lib/api/cameras";
import { useRooms, Room } from "lib/api/rooms";
import { useNVRs } from "lib/api/nvr";
import * as types from "lib/types";

type DrawerItemHeader = { type: "header"; title: string };

type DrawerItemLink = {
  type: "link";
  path: string;
  title: string;
  icon: React.ComponentType<{ size?: number | string }>;
  external?: boolean;
};

type DrawerItemNVR = {
  type: "nvr";
  nvr: types.NVR;
};

type DrawerItemDivider = { type: "divider" };

type DrawerItemTypes =
  | DrawerItemHeader
  | DrawerItemLink
  | DrawerItemDivider
  | DrawerItemNVR;

type DrawerSections = {
  topItems: Array<DrawerItemTypes>;
  bottomItems: Array<DrawerItemTypes>;
};

const getDrawerItems = (
  auth: types.AuthEnabledResponse,
  user: types.AuthUserResponse | null,
  timelapseEnabled: boolean,
  rooms: Room[] = [],
  nvrs: types.NVR[] = [],
): DrawerSections => {
  const isSuperAdmin = !auth.enabled || user?.role === "admin";
  const canPlayback = !auth.enabled || user?.role === "admin" || user?.role === "write";

  const topItems: Array<DrawerItemTypes> = [
    { type: "header", title: "Surveillance & Feeds" },
    {
      type: "link",
      title: "Grid Layout",
      icon: Grid,
      path: "/",
    },
    ...(nvrs.length > 0
      ? [
          { type: "divider" } as DrawerItemTypes,
          { type: "header", title: "NVRs & DVRs" } as DrawerItemTypes,
          ...nvrs.map((nvr) => ({
            type: "nvr" as const,
            nvr,
          })),
        ]
      : []),
    ...(rooms.length > 0
      ? [
          { type: "divider" } as DrawerItemTypes,
          { type: "header", title: "Rooms" } as DrawerItemTypes,
          ...rooms.map((room) => ({
            type: "link" as const,
            title: room.name,
            icon: Camera,
            path: `/room/${room.id}`,
          })),
        ]
      : []),
    ...(canPlayback
      ? [
          { type: "divider" } as DrawerItemTypes,
          {
            type: "link",
            title: "Recordings Archive",
            icon: Demo,
            path: "/recordings",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "Detections & Events",
            icon: IntrusionPrevention,
            path: "/events?tab=events",
          } as DrawerItemTypes,
          ...(timelapseEnabled
            ? [
                {
                  type: "link",
                  title: "Timelapse Studio",
                  icon: Hourglass,
                  path: "/timelapse",
                } as DrawerItemTypes,
              ]
            : []),
        ]
      : []),
    ...(isSuperAdmin
      ? [
          { type: "divider" } as DrawerItemTypes,
          { type: "header", title: "System Administration" } as DrawerItemTypes,
          {
            type: "link",
            title: "All Settings",
            icon: Settings,
            path: "/settings",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "User Management",
            icon: UserMultiple,
            path: "/settings/users",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "System Logs",
            icon: DataBlob,
            path: "/settings/logs",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "System Health",
            icon: Activity,
            path: "/settings/health",
          } as DrawerItemTypes,
        ]
      : []),
  ];

  const bottomItems: Array<DrawerItemTypes> = [];

  return { topItems, bottomItems };
};

interface AppDrawerProps {
  drawerOpen: boolean;
  setDrawerOpen: React.Dispatch<React.SetStateAction<boolean>>;
}

function AppDrawerHeader() {
  const { version } = useContext(ViseronContext);

  return (
    <Container
      fixed
      disableGutters
      sx={(theme) => ({
        display: "flex",
        flexDirection: "column",
        alignItems: "flex-start",
        justifyContent: "center",
        px: 2.5,
        height: theme.headerHeight,
        borderBottom: `1px solid ${theme.palette.divider}`,
        background:
          theme.palette.mode === "dark"
            ? "rgba(10, 111, 183, 0.05)"
            : "rgba(10, 111, 183, 0.03)",
      })}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, width: "100%" }}>
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            width: 44,
            height: 44,
            borderRadius: "10px",
            background: "rgba(10, 111, 183, 0.12)",
            border: "1px solid rgba(10, 111, 183, 0.25)",
            p: 0.5,
          }}
        >
          <ViseronLogo width={36} height={20} />
        </Box>
        <Box sx={{ display: "flex", flexDirection: "column" }}>
          <Typography
            variant="h6"
            sx={{
              fontWeight: 800,
              fontSize: "1.05rem",
              lineHeight: 1.1,
              letterSpacing: "-0.02em",
              background: "linear-gradient(135deg, #38bdf8 0%, #0a6fb7 100%)",
              WebkitBackgroundClip: "text",
              WebkitTextFillColor: "transparent",
            }}
          >
            TNS
          </Typography>
          <Typography
            variant="caption"
            sx={{
              fontSize: "0.68rem",
              fontWeight: 600,
              color: "text.secondary",
              letterSpacing: "0.04em",
              textTransform: "uppercase",
            }}
          >
            Surveillance System
          </Typography>
        </Box>
        {version && (
          <Box
            sx={{
              ml: "auto",
              fontSize: "0.65rem",
              fontWeight: 700,
              px: 0.8,
              py: 0.2,
              borderRadius: "4px",
              backgroundColor: "rgba(10, 111, 183, 0.15)",
              color: "primary.main",
            }}
          >
            v{version}
          </Box>
        )}
      </Box>
    </Container>
  );
}

function DrawerNVRItem({
  nvr,
  location,
  onCloseDrawer,
}: {
  nvr: types.NVR;
  location: Location;
  onCloseDrawer: () => void;
}) {
  const [open, setOpen] = useState(false);
  const nvrPath = `/nvr/${nvr.id}`;
  const isSelected = location.pathname === nvrPath;

  return (
    <Box sx={{ mx: 1, my: 0.2 }}>
      <ListItemButton
        component={Link}
        to={nvrPath}
        onClick={onCloseDrawer}
        selected={isSelected}
        sx={{
          borderRadius: 2,
          py: 0.8,
          transition: "all 0.18s ease",
          "&.Mui-selected": {
            backgroundColor: "rgba(10, 111, 183, 0.15)",
            color: "primary.main",
            position: "relative",
            "&::before": {
              content: '""',
              position: "absolute",
              left: 0,
              top: "15%",
              bottom: "15%",
              width: "3px",
              borderRadius: "3px",
              backgroundColor: "#0a6fb7",
            },
            "& .MuiListItemIcon-root": {
              color: "#0a6fb7",
            },
          },
          "&:hover": {
            transform: "translateX(3px)",
          },
        }}
      >
        <ListItemIcon sx={{ minWidth: 38, color: "text.secondary" }}>
          <WifiBridgeAlt size={20} />
        </ListItemIcon>
        <ListItemText
          primary={nvr.name}
          primaryTypographyProps={{
            fontSize: "0.88rem",
            fontWeight: isSelected ? 700 : 500,
            noWrap: true,
          }}
        />
        <Chip
          label={`${nvr.camera_identifiers.length} Ch`}
          size="small"
          sx={{
            height: 19,
            fontSize: "0.68rem",
            fontWeight: 700,
            mr: 0.5,
            bgcolor: isSelected ? "primary.main" : "action.selected",
            color: isSelected ? "#fff" : "text.secondary",
          }}
        />
        <Box
          component="span"
          onClick={(e) => {
            e.preventDefault();
            e.stopPropagation();
            setOpen((prev) => !prev);
          }}
          sx={{
            display: "inline-flex",
            alignItems: "center",
            justifyContent: "center",
            p: 0.4,
            borderRadius: 1,
            cursor: "pointer",
            "&:hover": { bgcolor: "action.hover" },
          }}
          title={open ? "Collapse channels" : "Expand channels"}
        >
          {open ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
        </Box>
      </ListItemButton>

      <Collapse in={open} timeout="auto" unmountOnExit>
        <List component="div" disablePadding sx={{ pl: 4, pr: 1, py: 0.5 }}>
          <ListItemButton
            component={Link}
            to={nvrPath}
            onClick={onCloseDrawer}
            sx={{
              borderRadius: 1.5,
              py: 0.4,
              px: 1,
              mb: 0.4,
              bgcolor: "rgba(2, 132, 199, 0.08)",
              "&:hover": { bgcolor: "rgba(2, 132, 199, 0.16)" },
            }}
          >
            <ListItemIcon sx={{ minWidth: 26, color: "primary.main" }}>
              <Grid size={15} />
            </ListItemIcon>
            <ListItemText
              primary="Open NVR Grid View"
              primaryTypographyProps={{
                fontSize: "0.78rem",
                fontWeight: 700,
                color: "primary.main",
              }}
            />
          </ListItemButton>

          {nvr.camera_identifiers.slice(0, 16).map((camId) => {
            const chNum = camId.match(/_ch(\d+)$/)?.[1] || camId;
            return (
              <ListItemButton
                key={camId}
                component={Link}
                to={`${nvrPath}?camera=${camId}`}
                onClick={onCloseDrawer}
                sx={{
                  borderRadius: 1,
                  py: 0.2,
                  px: 1,
                  my: 0.1,
                  "&:hover": { bgcolor: "action.hover" },
                }}
              >
                <ListItemText
                  primary={`Channel ${chNum}`}
                  primaryTypographyProps={{
                    fontSize: "0.75rem",
                    color: "text.secondary",
                  }}
                />
              </ListItemButton>
            );
          })}
        </List>
      </Collapse>
    </Box>
  );
}

function getItem(
  index: number,
  location: Location,
  item: DrawerItemTypes,
  onCloseDrawer: () => void,
) {
  const isSelected = (itemPath: string, currentLocation: Location) => {
    if (itemPath.startsWith("http://") || itemPath.startsWith("https://")) {
      return false;
    }

    if (!itemPath || typeof itemPath !== "string") {
      return false;
    }

    try {
      const url = new URL(itemPath, "https://example.com");
      const itemPathname = url.pathname;
      const itemSearchParams = url.searchParams;

      if (itemPathname !== currentLocation.pathname) {
        return false;
      }

      const currentSearchParams = new URLSearchParams(currentLocation.search);
      for (const [key, value] of itemSearchParams) {
        if (currentSearchParams.get(key) !== value) {
          return false;
        }
      }

      return true;
    } catch (error) {
      console.warn("Invalid URL in drawer item:", itemPath, error);
      return false;
    }
  };

  switch (item.type) {
    case "header":
      return (
        <ListSubheader
          key={index}
          sx={{
            background: "transparent",
            fontSize: "0.7rem",
            fontWeight: 800,
            textTransform: "uppercase",
            letterSpacing: "0.08em",
            color: "text.secondary",
            lineHeight: "36px",
            mt: 1,
          }}
        >
          {item.title}
        </ListSubheader>
      );
    case "link":
      if (item.external) {
        return (
          <ListItemButton
            key={index}
            component="a"
            href={item.path}
            target="_blank"
            rel="noopener"
            sx={{
              borderRadius: 2,
              mx: 1,
              my: 0.2,
              py: 0.8,
              transition: "all 0.18s ease",
              "&:hover": {
                backgroundColor: "action.hover",
                transform: "translateX(3px)",
              },
            }}
          >
            <ListItemIcon sx={{ minWidth: 38, color: "text.secondary" }}>
              <item.icon size={20} />
            </ListItemIcon>
            <ListItemText
              primary={item.title}
              primaryTypographyProps={{ fontSize: "0.88rem", fontWeight: 500 }}
            />
          </ListItemButton>
        );
      }
      return (
        <ListItemButton
          key={index}
          component={Link}
          to={item.path}
          selected={isSelected(item.path, location)}
          sx={{
            borderRadius: 2,
            mx: 1,
            my: 0.2,
            py: 0.8,
            transition: "all 0.18s ease",
            "&.Mui-selected": {
              backgroundColor: "rgba(10, 111, 183, 0.15)",
              color: "primary.main",
              position: "relative",
              "&::before": {
                content: '""',
                position: "absolute",
                left: 0,
                top: "15%",
                bottom: "15%",
                width: "3px",
                borderRadius: "3px",
                backgroundColor: "#0a6fb7",
              },
              "& .MuiListItemIcon-root": {
                color: "#0a6fb7",
              },
              "&:hover": {
                backgroundColor: "rgba(10, 111, 183, 0.22)",
              },
            },
            "&:hover": {
              transform: "translateX(3px)",
            },
          }}
        >
          <ListItemIcon sx={{ minWidth: 38, color: "text.secondary" }}>
            <item.icon size={20} />
          </ListItemIcon>
          <ListItemText
            primary={item.title}
            primaryTypographyProps={{
              fontSize: "0.88rem",
              fontWeight: isSelected(item.path, location) ? 700 : 500,
            }}
          />
        </ListItemButton>
      );
    case "nvr":
      return (
        <DrawerNVRItem
          key={`nvr-${item.nvr.id}`}
          nvr={item.nvr}
          location={location}
          onCloseDrawer={onCloseDrawer}
        />
      );
    case "divider":
      return <Divider key={index} sx={{ my: 1, mx: 2, opacity: 0.6 }} />;
    default:
      return null;
  }
}

export default function AppDrawer({
  drawerOpen,
  setDrawerOpen,
}: AppDrawerProps) {
  const { auth, user } = useAuthContext();
  const location = useLocation();
  const cameras = useCameras({});
  const { data: rooms = [] } = useRooms();
  const { data: nvrs = [] } = useNVRs();
  const timelapseEnabled = Object.values(cameras.data ?? {}).some(
    (camera) => camera.timelapse,
  );

  const { topItems, bottomItems } = getDrawerItems(
    auth,
    user,
    timelapseEnabled,
    rooms,
    nvrs,
  );

  return (
    <Drawer
      anchor="left"
      open={drawerOpen}
      onClose={() => setDrawerOpen(false)}
      color="primary"
      ModalProps={{
        keepMounted: true,
      }}
      sx={{
        "& .MuiDrawer-paper": {
          width: 270,
          borderTop: "none !important",
          borderBottom: "none !important",
          borderLeft: "none !important",
        },
      }}
    >
      <AppDrawerHeader />
      <List
        sx={{
          display: "flex",
          flexDirection: "column",
          height: "100%",
          px: 0.5,
          py: 1,
        }}
      >
        <Box sx={{ flexGrow: 1 }}>
          {topItems.map((item: DrawerItemTypes, index: number) =>
            getItem(index, location, item, () => setDrawerOpen(false)),
          )}
        </Box>
        <Box>
          {bottomItems.map((item: DrawerItemTypes, index: number) =>
            getItem(index, location, item, () => setDrawerOpen(false)),
          )}
        </Box>
      </List>
    </Drawer>
  );
}
