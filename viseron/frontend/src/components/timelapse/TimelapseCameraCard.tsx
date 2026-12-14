import { ImageCopy } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardActionArea from "@mui/material/CardActionArea";
import CardActions from "@mui/material/CardActions";
import CardMedia from "@mui/material/CardMedia";
import Chip from "@mui/material/Chip";
import Typography from "@mui/material/Typography";
import { useState } from "react";
import { Link } from "react-router-dom";

import { formatDuration, formatTimestamp } from "components/timelapse/utils";
import * as types from "lib/types";

type TimelapseCameraCardProps = {
  camera: types.Camera;
  summary: types.TimelapseCameraSummary | undefined;
};

export function TimelapseCameraCard({
  camera,
  summary,
}: TimelapseCameraCardProps) {
  // The latest frame can be pruned right after the summary is fetched
  const [failedPath, setFailedPath] = useState<string | null>(null);
  const latestFrame = summary?.latest_frame;
  const count = summary?.count ?? 0;
  const aspectRatio = "16 / 9";

  return (
    <Card
      variant="outlined"
      sx={{
        height: "100%",
        display: "flex",
        flexDirection: "column",
        justifyContent: "space-between",
        position: "relative",
      }}
    >
      <CardActionArea
        component={Link}
        to={`/timelapse/${camera.identifier}`}
        sx={{
          height: "100%",
          display: "flex",
          flexDirection: "column",
          alignItems: "stretch",
        }}
      >
        <Box sx={{ position: "relative", width: "100%" }}>
          <Chip
            label={`${count} ${count === 1 ? "frame" : "frames"}`}
            size="small"
            variant="outlined"
            color="info"
            sx={{
              position: "absolute",
              top: 8,
              left: 8,
              zIndex: 3,
              pointerEvents: "none",
              height: 22,
              fontSize: "0.7rem",
              fontWeight: 600,
              bgcolor: "rgba(18, 22, 30, 0.78)",
            }}
          />
          <Box
            sx={{
              position: "absolute",
              zIndex: 3,
              right: "0px",
              top: "0px",
              margin: "5px",
              fontSize: "0.7rem",
              pointerEvents: "none",
              userSelect: "none",
            }}
          >
            <Typography
              variant="uppercase"
              sx={{
                textShadow: "rgba(0, 0, 0, 0.88) 0px 0px 4px",
                color: "white",
              }}
            >
              {camera.name}
            </Typography>
          </Box>
          <CardMedia>
            {latestFrame && failedPath !== latestFrame.path ? (
              <Box
                component="img"
                src={latestFrame.path}
                alt={`Latest timelapse frame of ${camera.name}`}
                onError={() => setFailedPath(latestFrame.path)}
                sx={{
                  display: "block",
                  width: "100%",
                  aspectRatio,
                  objectFit: "cover",
                }}
              />
            ) : (
              <Box
                sx={{
                  width: "100%",
                  aspectRatio,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  backgroundColor: "background.default",
                }}
              >
                <ImageCopy size={44} style={{ opacity: 0.5 }} />
              </Box>
            )}
          </CardMedia>
        </Box>
        <CardActions sx={{ px: 1.25, py: 0.75, mt: "auto" }}>
          {summary?.first_timestamp && summary.last_timestamp ? (
            <Typography variant="caption" color="text.secondary">
              {formatTimestamp(summary.first_timestamp, false)} –{" "}
              {formatTimestamp(summary.last_timestamp, false)} (
              {formatDuration(summary.last_timestamp - summary.first_timestamp)}
              )
            </Typography>
          ) : (
            <Typography variant="caption" color="text.secondary">
              No frames yet
            </Typography>
          )}
        </CardActions>
      </CardActionArea>
    </Card>
  );
}
