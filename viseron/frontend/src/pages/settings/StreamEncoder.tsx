import { SettingsAdjust } from "@carbon/icons-react";
import { Card, CardContent, Container, Stack, Typography } from "@mui/material";

import { OnvifEncoderPanel } from "components/camera/OnvifEncoderDialog";
import { useTitle } from "hooks/UseTitle";

function StreamEncoder() {
  useTitle("Stream Encoder");

  return (
    <Container maxWidth="xl" sx={{ py: 2, px: { xs: 1.5, md: 3 } }}>
      <Card variant="outlined">
        <CardContent sx={{ p: { xs: 2, md: 3 } }}>
          <Stack spacing={2.5}>
            <Stack spacing={0.5}>
              <Stack direction="row" alignItems="center" spacing={1}>
                <SettingsAdjust size={22} />
                <Typography variant="h5" sx={{ fontWeight: 700 }}>
                  ONVIF Stream Encoder &amp; Substream Optimizer
                </Typography>
              </Stack>
              <Typography variant="body2" color="text.secondary">
                Inspect and tune NVR/DVR or camera I-frame interval (GOP),
                bitrate, FPS, and resolution directly from TNS over ONVIF.
              </Typography>
            </Stack>

            <OnvifEncoderPanel />
          </Stack>
        </CardContent>
      </Card>
    </Container>
  );
}

export default StreamEncoder;
