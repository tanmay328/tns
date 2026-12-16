import Box from "@mui/material/Box";
import Grid from "@mui/material/Grid";
import Typography from "@mui/material/Typography";
import ViseronLogo from "svg/viseron-logo.svg?react";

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
          ? {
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
            display="flex"
            justifyContent="center"
            alignItems="center"
            sx={{
              width: 160,
              height: 100,
              "& > *": {
                animation: "tns-pulse 2.2s cubic-bezier(0.4, 0, 0.6, 1) infinite",
                transformOrigin: "center center",
                display: "block",
              },
              "@keyframes tns-pulse": {
                "0%, 100%": { opacity: 1, transform: "scale(1)" },
                "50%": { opacity: 0.6, transform: "scale(0.96)" },
              },
            }}
          >
            <ViseronLogo
              width={150}
              height={70}
              role="img"
              aria-label="TNS Logo"
            />
          </Box>
        </Grid>
      )}
      <Grid>
        <Typography
          variant="h6"
          align="center"
          sx={{
            fontWeight: 600,
            fontSize: "1rem",
            letterSpacing: "0.02em",
            color: "text.secondary",
          }}
        >
          {text}
        </Typography>
      </Grid>
    </Grid>
  );
}
