import { DocumentDownload } from "@carbon/icons-react";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Stack from "@mui/material/Stack";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Typography from "@mui/material/Typography";
import { DateTimePicker } from "@mui/x-date-pickers/DateTimePicker";
import { Dayjs } from "dayjs";
import { useState } from "react";

import { useFilteredCameras } from "components/camera/useCameraStore";
import { IncludeProof } from "components/recording/IncludeProof";
import {
  EMPTY_TNS_VIDEO_CHOICE,
  TnsVideoOptions,
  tnsVideoProblem,
} from "components/recording/TnsVideoOptions";
import { useExportTimespan } from "hooks/UseExportTimespan";
import { useExportTnsVideo } from "hooks/UseExportTnsVideo";
import { usePlayerAvailable } from "lib/api/proof";
import { getDisplayDateTimeFormat, is12HourFormat } from "lib/helpers/dates";

type ExportDialogProps = {
  open: boolean;
  setOpen: (open: boolean) => void;
};

export function ExportDialog({ open, setOpen }: ExportDialogProps) {
  const [startDate, setStartDate] = useState<Dayjs | null>(null);
  const [endDate, setEndDate] = useState<Dayjs | null>(null);

  const [includeProof, setIncludeProof] = useState(false);
  const [tnsVideo, setTnsVideo] = useState(false);
  const [choice, setChoice] = useState(EMPTY_TNS_VIDEO_CHOICE);

  const filteredCameras = useFilteredCameras();
  const exportTimespan = useExportTimespan();
  const exportTnsVideo = useExportTnsVideo();
  const playerAvailable = usePlayerAvailable().data ?? false;

  const handleClose = () => {
    setOpen(false);
    // The password is not kept once the dialog is closed
    setChoice({
      ...EMPTY_TNS_VIDEO_CHOICE,
      includePlayer: choice.includePlayer,
    });
  };

  const handleStartDate = (newValue: Dayjs | null) => {
    setStartDate(newValue);
  };

  const handleEndDate = (newValue: Dayjs | null) => {
    setEndDate(newValue);
  };

  const handleExport = () => {
    if (!startDate || !endDate) return;
    if (tnsVideo) {
      const { password, includePlayer } = choice;
      Object.values(filteredCameras).forEach((camera) => {
        exportTnsVideo(camera.name, {
          camera_identifier: camera.identifier,
          start_timestamp: startDate.unix(),
          end_timestamp: endDate.unix(),
          format: "copy",
          password: password || undefined,
          include_player: playerAvailable && includePlayer,
          failed: camera.failed,
        });
      });
    } else {
      exportTimespan(
        Object.keys(filteredCameras),
        startDate.unix(),
        endDate.unix(),
        includeProof,
      );
    }
    handleClose();
  };

  const isExportDisabled =
    !startDate ||
    !endDate ||
    endDate.isBefore(startDate) ||
    (tnsVideo && tnsVideoProblem(choice) !== null);
  return (
    <Dialog
      fullWidth
      maxWidth="xs"
      open={open}
      onClose={handleClose}
      scroll="paper"
      sx={{
        "& .MuiDialog-container": {
          alignItems: "flex-start",
          paddingTop: { xs: "25vh", lg: "10vh", xl: "10vh", xxl: "25vh" },
        },
      }}
    >
      <DialogTitle>
        <Stack direction="row" alignItems="center" spacing={1}>
          <DocumentDownload size={24} />
          <Typography variant="h6">Download Recording</Typography>
        </Stack>
      </DialogTitle>
      <DialogContent>
        <Stack spacing={3} sx={{ mt: 1 }}>
          <DateTimePicker
            label="Start Date & Time"
            views={["year", "month", "day", "hours", "minutes", "seconds"]}
            value={startDate}
            onAccept={handleStartDate}
            onChange={handleStartDate}
            closeOnSelect={false}
            ampm={is12HourFormat()}
            format={getDisplayDateTimeFormat()}
          />
          <DateTimePicker
            label="End Date & Time"
            views={["year", "month", "day", "hours", "minutes", "seconds"]}
            value={endDate}
            onAccept={handleEndDate}
            onChange={handleEndDate}
            closeOnSelect={false}
            ampm={is12HourFormat()}
            minDateTime={startDate || undefined}
            format={getDisplayDateTimeFormat()}
          />
          <ToggleButtonGroup
            exclusive
            size="small"
            value={tnsVideo ? "tnsv" : "video"}
            onChange={(_event, value) => {
              if (value) setTnsVideo(value === "tnsv");
            }}
            aria-label="File type"
          >
            <ToggleButton value="video">Video</ToggleButton>
            <ToggleButton value="tnsv" data-testid="export-dialog-tns-video">
              TNS Video
            </ToggleButton>
          </ToggleButtonGroup>
          {tnsVideo ? (
            <TnsVideoOptions
              value={choice}
              onChange={setChoice}
              playerAvailable={playerAvailable}
            />
          ) : (
            <IncludeProof checked={includeProof} onChange={setIncludeProof} />
          )}
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={handleClose}>Cancel</Button>
        <Button
          onClick={handleExport}
          disabled={isExportDisabled}
          variant="contained"
        >
          Download
        </Button>
      </DialogActions>
    </Dialog>
  );
}
