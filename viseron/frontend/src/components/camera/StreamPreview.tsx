import { VideoOff } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Skeleton from "@mui/material/Skeleton";
import Typography from "@mui/material/Typography";
import { ReactNode } from "react";

import {
  ConfiguredPreviewTarget,
  PreviewTarget,
  useStreamPreview,
} from "lib/api/direct";

function PreviewFrame({ children }: { children: ReactNode }) {
  return (
    <Box
      sx={{
        position: "relative",
        width: "100%",
        aspectRatio: "16 / 9",
        borderRadius: 1,
        overflow: "hidden",
        bgcolor: "action.hover",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
      }}
    >
      {children}
    </Box>
  );
}

function NoPicture() {
  return (
    <Box sx={{ textAlign: "center", color: "text.secondary" }}>
      <VideoOff size={24} />
      <Typography variant="caption" sx={{ display: "block" }}>
        No picture yet
      </Typography>
    </Box>
  );
}

/** One live still, from a new camera or one TNS already has. */
export function StreamPreview({
  target,
  alt,
}: {
  target: PreviewTarget | ConfiguredPreviewTarget;
  alt: string;
}) {
  const preview = useStreamPreview(target);
  return (
    <PreviewFrame>
      {preview.isPending ? (
        <Skeleton variant="rectangular" width="100%" height="100%" />
      ) : preview.data ? (
        <Box
          component="img"
          src={preview.data}
          alt={alt}
          sx={{ width: "100%", height: "100%", objectFit: "cover" }}
        />
      ) : (
        <NoPicture />
      )}
    </PreviewFrame>
  );
}
