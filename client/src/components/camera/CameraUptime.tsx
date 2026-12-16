import { NetworkTimeProtocol } from "@carbon/icons-react";
import Chip from "@mui/material/Chip";

import { useCameraUptime } from "hooks/UseCameraUptime";

interface CameraUptimeProps {
  cameraIdentifier: string;
  isConnected: boolean;
  connectedSince?: number | null;
}

export function CameraUptime({
  cameraIdentifier,
  isConnected,
  connectedSince,
}: CameraUptimeProps) {
  const { uptime } = useCameraUptime(
    cameraIdentifier,
    isConnected,
    connectedSince,
  );

  // Force "Offline" display when disconnected regardless of uptime value
  const displayText = isConnected ? uptime : "Offline";

  return (
    <Chip
      icon={
        <NetworkTimeProtocol
          style={{
            width: "clamp(16px, 3vw, 20px)",
            height: "clamp(16px, 3vw, 20px)",
          }}
        />
      }
      label={displayText}
      size="small"
      color={isConnected ? "default" : "error"}
      sx={{
        fontSize: "0.75rem",
        height: 30,
        borderRadius: 1.2,
        px: 0.5,
        py: 1,
      }}
    />
  );
}
