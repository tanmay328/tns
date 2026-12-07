import Box from "@mui/material/Box";
import Grid from "@mui/material/Grid";
import Typography from "@mui/material/Typography";
import TnsLogo from "svg/tns-logo.svg?react";

export function NoCamerasConfigured() {
  return (
    <Grid
      container
      spacing={2}
      alignItems="center"
      justifyContent="center"
      direction="column"
      data-testid="no-cameras-configured"
      sx={{
        minHeight: "65vh",
        width: "100%",
      }}
    >
      <Grid>
        <Box
          display="flex"
          justifyContent="center"
          alignItems="center"
          sx={{ width: 210, maxWidth: "70vw" }}
        >
          <TnsLogo
            width="100%"
            style={{ height: "auto", display: "block" }}
            role="img"
            aria-label="TNS Surveillance Logo"
          />
        </Box>
      </Grid>
      <Grid>
        <Typography align="center" variant="h6">
          No cameras configured
        </Typography>
      </Grid>
      <Grid>
        <Typography align="center" color="text.secondary">
          Start with adding cameras or nvr/dvr
        </Typography>
      </Grid>
    </Grid>
  );
}
