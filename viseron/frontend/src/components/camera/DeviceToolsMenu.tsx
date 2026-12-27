import {
  ChevronDown,
  Locked,
  Network_2 as NetworkIcon,
  Password,
  SearchLocate,
  Time,
  Tools,
} from "@carbon/icons-react";
import Button from "@mui/material/Button";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import { ReactElement, useState } from "react";

import {
  ActivateCamerasDialog,
  ActivatedCameras,
} from "components/camera/ActivateCamerasDialog";
import {
  DeviceTool,
  DeviceToolDialog,
} from "components/camera/DeviceToolDialog";
import { FindMovedDialog } from "components/camera/FindMovedDialog";

type Tool = DeviceTool | "activate" | "moved";

const TOOLS: Array<{
  tool: Tool;
  icon: ReactElement;
  label: string;
  detail: string;
}> = [
  {
    tool: "activate",
    icon: <Locked size={18} />,
    label: "Set up new cameras",
    detail: "Give factory-new cameras their first password",
  },
  {
    tool: "password",
    icon: <Password size={18} />,
    label: "Change password",
    detail: "On the camera and in TNS together",
  },
  {
    tool: "network",
    icon: <NetworkIcon size={18} />,
    label: "Change IP address",
    detail: "Give cameras fixed addresses",
  },
  {
    tool: "time",
    icon: <Time size={18} />,
    label: "Set clocks",
    detail: "Correct the time shown in the picture",
  },
  {
    tool: "moved",
    icon: <SearchLocate size={18} />,
    label: "Find moved cameras",
    detail: "Reconnect cameras whose address changed",
  },
];

/** Tools that change the cameras themselves, not only their TNS entry. */
export function DeviceToolsMenu({
  onAddActivated,
}: {
  onAddActivated: (activated: ActivatedCameras) => void;
}) {
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [open, setOpen] = useState<Tool | null>(null);
  const close = () => setOpen(null);

  return (
    <>
      <Button
        variant="outlined"
        size="small"
        startIcon={<Tools size={16} />}
        endIcon={<ChevronDown size={16} />}
        aria-haspopup="menu"
        onClick={(e) => setAnchor(e.currentTarget)}
      >
        Device tools
      </Button>
      <Menu
        anchorEl={anchor}
        open={anchor !== null}
        onClose={() => setAnchor(null)}
      >
        {TOOLS.map(({ tool, icon, label, detail }) => (
          <MenuItem
            key={tool}
            onClick={() => {
              setAnchor(null);
              setOpen(tool);
            }}
          >
            <ListItemIcon>{icon}</ListItemIcon>
            <ListItemText primary={label} secondary={detail} />
          </MenuItem>
        ))}
      </Menu>
      {open === "activate" ? (
        <ActivateCamerasDialog
          onClose={close}
          onAdd={(activated) => {
            close();
            onAddActivated(activated);
          }}
        />
      ) : null}
      {open === "moved" ? <FindMovedDialog onClose={close} /> : null}
      {open === "password" || open === "network" || open === "time" ? (
        <DeviceToolDialog tool={open} onClose={close} />
      ) : null}
    </>
  );
}
