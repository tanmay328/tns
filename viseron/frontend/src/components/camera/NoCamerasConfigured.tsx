import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Grid from "@mui/material/Grid";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import { useNavigate } from "react-router-dom";
import TnsLogo from "svg/tns-logo.svg?react";

export function NoCamerasConfigured() {
  const navigate = useNavigate();

  return (
    <Grid
      container
      spacing={2}
      alignItems="center"
      justifyContent="center"
      direction="column"
      sx={{
        position: "absolute",
        top: "-20%",
        bottom: 0,
        margin: "auto 0",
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
          Add a camera component to your <Box component="code">config.yaml</Box>{" "}
          to get started.
        </Typography>
      </Grid>
      <Grid>
        <Box sx={{ display: "flex", gap: 1, justifyContent: "center" }}>
          <Button
            variant="contained"
            onClick={() => navigate("/settings/configuration")}
          >
            Open Configuration Editor
          </Button>
          <Button
            variant="outlined"
            href="https://viseron.netlify.app/docs/documentation/configuration"
            target="_blank"
            rel="noopener noreferrer"
          >
            View Documentation
          </Button>
        </Box>
      </Grid>
      <Grid>
        <Typography align="center" variant="body2" color="text.secondary">
          Stuck? Ask for help on{" "}
          <Link
            href="https://discord.gg/MxP5xpyvk7"
            target="_blank"
            rel="noopener noreferrer"
          >
            Discord
          </Link>
          .
        </Typography>
      </Grid>
    </Grid>
  );
}
