import {
  Activity,
  Book,
  Clean,
  Certificate,
  Cube,
  DataBlob,
  Demo,
  Hourglass,
  IntrusionPrevention,
  Locked,
  LogoDiscord,
  LogoGithub,
  Need,
  RecordingFilled,
  Script,
  SettingsAdjust,
  SettingsEdit,
  TableSplit,
  Trigger,
  UserActivity,
  UserMultiple,
  Video,
  VideoChat,
} from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Container from "@mui/material/Container";
import Divider from "@mui/material/Divider";
import Drawer from "@mui/material/Drawer";
import List from "@mui/material/List";
import ListItemButton from "@mui/material/ListItemButton";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import ListSubheader from "@mui/material/ListSubheader";
import Typography from "@mui/material/Typography";
import { useContext } from "react";
import { Link, Location, useLocation } from "react-router-dom";
import TnsLogo from "svg/tns-logo.svg?react";

import { usePermissions } from "hooks/usePermissions";
import { PERMISSIONS } from "lib/permissions";
import { ViseronContext } from "context/ViseronContext";
import { useCameras } from "lib/api/cameras";

type DrawerItemHeader = { type: "header"; title: string };

type DrawerItemLink = {
  type: "link";
  path: string;
  title: string;
  icon: React.ComponentType<{ size?: number | string }>;
  external?: boolean;
};

type DrawerItemDivider = { type: "divider" };

type DrawerItemTypes = DrawerItemHeader | DrawerItemLink | DrawerItemDivider;

type DrawerSections = {
  topItems: Array<DrawerItemTypes>;
  bottomItems: Array<DrawerItemTypes>;
};

export const getDrawerItems = (
  isAdmin: boolean,
  canPlayback: boolean,
  timelapseEnabled: boolean,
): DrawerSections => {
  const topItems: Array<DrawerItemTypes> = [
    { type: "header", title: "Pages" },
    ...(isAdmin
      ? [{ type: "link", title: "Cameras", icon: Video, path: "/" } as const]
      : []),
    ...(canPlayback
      ? [
          {
            type: "link",
            title: "Recordings",
            icon: Demo,
            path: "/recordings",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "Events",
            icon: IntrusionPrevention,
            path: "/events",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "Locked Recordings",
            icon: Locked,
            path: "/locked-recordings",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "Check a File",
            icon: Certificate,
            path: "/check-file",
          } as DrawerItemTypes,
        ]
      : []),
    {
      type: "link",
      title: "Live View",
      icon: VideoChat,
      path: "/live",
    },
    ...(canPlayback && timelapseEnabled
      ? [
          {
            type: "link",
            title: "Timelapse",
            icon: Hourglass,
            path: "/timelapse",
          } as DrawerItemTypes,
        ]
      : []),

    ...(isAdmin
      ? [
          {
            type: "link",
            title: "Entities",
            icon: TableSplit,
            path: "/entities",
          } as DrawerItemTypes,
          { type: "divider" } as DrawerItemTypes,
          { type: "header", title: "Administration" } as DrawerItemTypes,
          {
            type: "link",
            title: "Components",
            icon: Cube,
            path: "/components",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "Configuration",
            icon: SettingsEdit,
            path: "/settings/configuration",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "Users Management",
            icon: UserMultiple,
            path: "/settings/users",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "Activity Log",
            icon: UserActivity,
            path: "/settings/activity-log",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "Template Editor",
            icon: Script,
            path: "/settings/template-editor",
          } as DrawerItemTypes,
          { type: "divider" } as DrawerItemTypes,
          { type: "header", title: "Recording" } as DrawerItemTypes,
          {
            type: "link",
            title: "Recording & Storage",
            icon: RecordingFilled,
            path: "/settings/recording",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "Stream Encoder",
            icon: SettingsAdjust,
            path: "/settings/stream-encoder",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "Storage Cleanup",
            icon: Clean,
            path: "/settings/storage-cleanup",
          } as DrawerItemTypes,
          { type: "divider" } as DrawerItemTypes,
          { type: "header", title: "System" } as DrawerItemTypes,
          {
            type: "link",
            title: "System & Camera Health",
            icon: Activity,
            path: "/settings/health",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "System Events",
            icon: Trigger,
            path: "/settings/system-events",
          } as DrawerItemTypes,
          {
            type: "link",
            title: "Logs",
            icon: DataBlob,
            path: "/settings/logs",
          } as DrawerItemTypes,
        ]
      : []),
    { type: "divider" },
    { type: "header", title: "Links" },
    {
      type: "link",
      title: "GitHub",
      icon: LogoGithub,
      path: "https://github.com/roflcoopter/viseron",
      external: true,
    },
    {
      type: "link",
      title: "Documentation",
      icon: Book,
      path: "https://viseron.netlify.app",
      external: true,
    },
    {
      type: "link",
      title: "Discord",
      icon: LogoDiscord,
      path: "https://discord.gg/MxP5xpyvk7",
      external: true,
    },
    {
      type: "link",
      title: "Donations",
      icon: Need,
      path: "https://github.com/sponsors/roflcoopter",
      external: true,
    },
    { type: "divider" },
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
        alignItems: "center",
        justifyContent: "center",
        paddingX: 1.5,
        height: theme.headerHeight,
        borderBottom: `1px solid ${theme.palette.divider}`,
      })}
    >
      <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
        <TnsLogo
          height={22}
          style={{ width: "auto", display: "block", flexShrink: 0 }}
          role="img"
          aria-label="TNS Surveillance Logo"
        />
        <Box
          sx={{
            display: "flex",
            alignItems: "baseline",
            gap: 0.75,
            minWidth: 0,
          }}
        >
          <Typography
            variant="subtitle1"
            noWrap
            sx={{
              fontWeight: 600,
            }}
          >
            TNS Surveillance
          </Typography>
          {version && (
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{
                fontSize: "0.65rem",
                flexShrink: 0,
              }}
            >
              {version}
            </Typography>
          )}
        </Box>
      </Box>
    </Container>
  );
}

function getItem(index: number, location: Location, item: DrawerItemTypes) {
  const isSelected = (itemPath: string, currentLocation: Location) => {
    // Handle external URLs (skip selection logic for external links)
    if (itemPath.startsWith("http://") || itemPath.startsWith("https://")) {
      return false;
    }

    // Handle empty or invalid paths
    if (!itemPath || typeof itemPath !== "string") {
      return false;
    }

    try {
      // Parse the item path to extract pathname and search params
      const url = new URL(itemPath, "https://example.com");
      const itemPathname = url.pathname;
      const itemSearchParams = url.searchParams;

      // Check if pathname matches
      if (itemPathname !== currentLocation.pathname) {
        return false;
      }

      // If there are search params in item path, check if they match current location
      const currentSearchParams = new URLSearchParams(currentLocation.search);
      for (const [key, value] of itemSearchParams) {
        if (currentSearchParams.get(key) !== value) {
          return false;
        }
      }

      return true;
    } catch (error) {
      // Handle malformed URLs gracefully
      console.warn("Invalid URL in drawer item:", itemPath, error);
      return false;
    }
  };

  switch (item.type) {
    case "header":
      return (
        <ListSubheader key={index} sx={{ background: "transparent" }}>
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
          >
            <ListItemIcon sx={{ minWidth: 40 }}>
              <item.icon size={23} />
            </ListItemIcon>
            <ListItemText primary={item.title} />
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
            "&.Mui-selected": {
              backgroundColor: "action.selected",
              position: "relative",
              "&::before": {
                content: '""',
                position: "absolute",
                left: 0,
                top: 0,
                bottom: 0,
                width: "4px",
                backgroundColor: "primary.main",
              },
              "&:hover": {
                backgroundColor: "action.selected",
              },
            },
          }}
        >
          <ListItemIcon sx={{ minWidth: 40 }}>
            <item.icon size={23} />
          </ListItemIcon>
          <ListItemText primary={item.title} />
        </ListItemButton>
      );
    case "divider":
      return <Divider key={index} />;
    default:
      return null;
  }
}

export default function AppDrawer({
  drawerOpen,
  setDrawerOpen,
}: AppDrawerProps) {
  const { isAdmin, can } = usePermissions();
  const location = useLocation();
  const cameras = useCameras({});
  const timelapseEnabled = Object.values(cameras.data ?? {}).some(
    (camera) => camera.timelapse,
  );

  const { topItems, bottomItems } = getDrawerItems(
    isAdmin,
    can(PERMISSIONS.playbackView),
    timelapseEnabled,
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
        }}
      >
        <Box onClick={() => setDrawerOpen(false)} sx={{ flexGrow: 1 }}>
          {topItems.map((item: DrawerItemTypes, index: number) =>
            getItem(index, location, item),
          )}
        </Box>
        <Box onClick={() => setDrawerOpen(false)}>
          {bottomItems.map((item: DrawerItemTypes, index: number) =>
            getItem(index, location, item),
          )}
        </Box>
      </List>
    </Drawer>
  );
}
