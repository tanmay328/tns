import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import { styled, useTheme } from "@mui/material/styles";
import { useContext } from "react";
import { useLocation } from "react-router-dom";

import { ViseronContext } from "context/ViseronContext";

const Footer = styled("footer")(() => ({
  position: "relative",
  left: 0,
  bottom: 0,
  paddingBottom: "24px",
}));

export default function AppFooter() {
  const theme = useTheme();
  const location = useLocation();
  const { version, gitCommit } = useContext(ViseronContext);
  const showFooter = ![
    "/events",
    "/live",
    "/settings/configuration",
    "/settings/logs",
  ].includes(location.pathname);
  const isCameras = location.pathname.startsWith("/cameras");
  const isSettings = ["/settings"].includes(location.pathname);

  return showFooter ? (
    <Footer
      sx={{
        paddingTop: isSettings
          ? { xs: 0, md: "24px", lg: "32px", xxl: "48px" }
          : isCameras
            ? { xs: "24px", md: "24px", lg: "20px", xxl: "22px" }
            : "48px",
      }}
    >
      <Box
        sx={{
          display: "flex",
          justifyContent: "center",
          alignItems: "center",
          flexDirection: { xs: "column", sm: "row" },
          flexWrap: "wrap",
          gap: { xs: 1.5, sm: 3 },
          px: 2,
        }}
      >
        {/* Version info only - no external links */}
        <Typography
          variant="body2"
          fontWeight={600}
          color={theme.palette.text.secondary}
          sx={{
            display: "flex",
            alignItems: "center",
            gap: 1,
          }}
        >
          <Box
            component="span"
            sx={{
              fontWeight: 800,
              background: "linear-gradient(135deg, #38bdf8 0%, #0a6fb7 100%)",
              WebkitBackgroundClip: "text",
              WebkitTextFillColor: "transparent",
            }}
          >
            TNS Surveillance System
          </Box>
          <Box component="span" sx={{ opacity: 0.5 }}>•</Box>
          <Box component="span" sx={{ fontSize: "0.8rem", opacity: 0.8 }}>
            v{version || "2.0"} {gitCommit ? `(${gitCommit.slice(0, 7)})` : ""}
          </Box>
        </Typography>
      </Box>
    </Footer>
  ) : null;
}
