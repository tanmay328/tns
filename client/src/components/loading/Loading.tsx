import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import Grid from "@mui/material/Grid";
import Typography from "@mui/material/Typography";
import TnsLogo from "svg/tns-logo.svg?react";

interface LoadingProps {
  text: string;
  fullScreen?: boolean;
}

export function Loading({ text, fullScreen = true }: LoadingProps) {
  return (
    <Grid
      container
      spacing={2}
      alignItems="center"
      justifyContent="center"
      direction="column"
      sx={
        fullScreen
          ? // Absolute positioning so loader does not move when header is shown
            {
              position: "absolute",
              top: "-20%",
              bottom: 0,
              margin: "auto 0",
              width: "100%",
            }
          : { marginTop: "10px" }
      }
    >
      {fullScreen && (
        <Grid>
          <Box
            sx={{
              width: 220,
              maxWidth: "70vw",
              display: "flex",
              justifyContent: "center",
              alignItems: "center",
              "& > *": {
                animation: "tns-pulse 2.4s ease-in-out infinite",
                display: "block",
              },
              "@keyframes tns-pulse": {
                "0%, 100%": { opacity: 1, transform: "scale(1)" },
                "50%": { opacity: 0.78, transform: "scale(0.97)" },
              },
            }}
          >
            {/* SVG will inherit animation from parent Box */}
            <TnsLogo
              width="100%"
              style={{ height: "auto" }}
              role="img"
              aria-label="TNS Surveillance Logo"
            />
          </Box>
        </Grid>
      )}
      <Grid>
        <Box display="flex" justifyContent="center" alignItems="center">
          <CircularProgress enableTrackSlot />
        </Box>
      </Grid>
      <Grid>
        <Box>
          <Typography align="center">{text}</Typography>
        </Box>
      </Grid>
    </Grid>
  );
}
