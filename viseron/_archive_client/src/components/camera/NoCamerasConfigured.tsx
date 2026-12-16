import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Grid from "@mui/material/Grid";
import Link from "@mui/material/Link";
import Typography from "@mui/material/Typography";
import { useNavigate } from "react-router-dom";
import ViseronLogo from "svg/viseron-logo.svg?react";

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
        top: "-15%",
        bottom: 0,
        margin: "auto 0",
        width: "100%",
        px: 2,
      }}
    >
      <Grid>
        <Box
          display="flex"
          justifyContent="center"
          alignItems="center"
          sx={{
            width: 180,
            height: 90,
            p: 1.5,
            borderRadius: 3,
            background: "rgba(10, 111, 183, 0.08)",
            border: "1px solid rgba(10, 111, 183, 0.2)",
            boxShadow: "0 10px 30px -5px rgba(10, 111, 183, 0.2)",
          }}
        >
          <ViseronLogo
            width={150}
            height={60}
            role="img"
            aria-label="TNS Logo"
          />
        </Box>
      </Grid>
      <Grid>
        <Typography align="center" variant="h5" sx={{ fontWeight: 700 }}>
          No Cameras Configured
        </Typography>
      </Grid>
      <Grid>
        <Typography align="center" color="text.secondary" sx={{ maxWidth: 480 }}>
          Welcome to TNS Surveillance System. Connect an RTSP camera stream or ONVIF device in your <Box component="code" sx={{ px: 0.8, py: 0.2, borderRadius: 1, bgcolor: "action.hover" }}>config.yaml</Box> to activate live video monitoring and AI object detection.
        </Typography>
      </Grid>
      <Grid>
        <Box sx={{ display: "flex", gap: 2, justifyContent: "center", mt: 1 }}>
          <Button
            variant="contained"
            size="large"
            onClick={() => navigate("/settings/configuration")}
            sx={{ px: 3, py: 1.2, fontWeight: 700 }}
          >
            Launch Configuration Studio
          </Button>
          <Button
            variant="outlined"
            size="large"
            component={Link}
            target="_blank"
            href="https://viseron.netlify.app/docs/documentation/configuration"
            sx={{ px: 3, py: 1.2, fontWeight: 600 }}
          >
            Camera Setup Docs
          </Button>
        </Box>
      </Grid>
    </Grid>
  );
}
