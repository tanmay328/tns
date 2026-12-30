import { Download } from "@carbon/icons-react";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import IconButton from "@mui/material/IconButton";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Tooltip from "@mui/material/Tooltip";
import { SxProps, Theme } from "@mui/material/styles";
import { MouseEvent, useState } from "react";

import {
  EMPTY_TNS_VIDEO_CHOICE,
  TnsVideoOptions,
  tnsVideoProblem,
} from "components/recording/TnsVideoOptions";
import { useExportRecording } from "hooks/UseExportRecording";
import { useExportTnsVideo } from "hooks/UseExportTnsVideo";
import { usePlayerAvailable } from "lib/api/proof";

interface RecordingDownloadButtonProps {
  cameraIdentifier: string;
  /** Named in the messages; the identifier when unknown. */
  cameraName?: string;
  failed?: boolean;
  /** Disabled while there is no recording. */
  recordingId: number | undefined;
  ariaLabel: string;
  hidden?: boolean;
  iconSize?: number;
  size?: "small" | "medium";
  sx?: SxProps<Theme>;
}

const stop = (event: MouseEvent) => {
  event.stopPropagation();
  event.preventDefault();
};

/**
 * The download of one recording, of any kind. Every recording view uses this,
 * so each one offers every way to download (tests/components/recording/recordingDownloads.test.ts).
 */
export function RecordingDownloadButton({
  cameraIdentifier,
  cameraName,
  failed,
  recordingId,
  ariaLabel,
  hidden = false,
  iconSize = 20,
  size,
  sx,
}: RecordingDownloadButtonProps) {
  const exportRecording = useExportRecording();
  const exportTnsVideo = useExportTnsVideo();
  const playerAvailable = usePlayerAvailable().data ?? false;
  const [anchor, setAnchor] = useState<HTMLElement | null>(null);
  const [tnsOpen, setTnsOpen] = useState(false);
  const [choice, setChoice] = useState(EMPTY_TNS_VIDEO_CHOICE);
  const problem = tnsVideoProblem(choice);

  const closeTns = () => {
    setTnsOpen(false);
    // The password is not kept once the dialog is closed
    setChoice({
      ...EMPTY_TNS_VIDEO_CHOICE,
      includePlayer: choice.includePlayer,
    });
  };

  const startTns = () => {
    if (recordingId === undefined) {
      return;
    }
    const { password, includePlayer } = choice;
    closeTns();
    exportTnsVideo(cameraName ?? cameraIdentifier, {
      camera_identifier: cameraIdentifier,
      recording_id: recordingId,
      password: password || undefined,
      include_player: playerAvailable && includePlayer,
      failed,
    });
  };

  return (
    <>
      <Tooltip title="Download Recording">
        <span hidden={hidden}>
          <IconButton
            size={size}
            sx={sx}
            disabled={recordingId === undefined}
            aria-label={ariaLabel}
            aria-haspopup="menu"
            onClick={(event) => {
              stop(event);
              setAnchor(event.currentTarget);
            }}
          >
            <Download size={iconSize} />
          </IconButton>
        </span>
      </Tooltip>
      <Menu
        anchorEl={anchor}
        open={anchor !== null}
        onClose={() => setAnchor(null)}
        onClick={stop}
      >
        {[
          { label: "Download", proof: false },
          { label: "Download with proof", proof: true },
        ].map(({ label, proof }) => (
          <MenuItem
            key={label}
            onClick={() => {
              setAnchor(null);
              if (recordingId !== undefined) {
                exportRecording(cameraIdentifier, recordingId, proof);
              }
            }}
          >
            {label}
          </MenuItem>
        ))}
        <MenuItem
          data-testid="download-tns-video"
          onClick={() => {
            setAnchor(null);
            setTnsOpen(true);
          }}
        >
          Download as TNS Video…
        </MenuItem>
      </Menu>
      <Dialog
        open={tnsOpen}
        onClose={closeTns}
        onClick={(event) => event.stopPropagation()}
        maxWidth="xs"
        fullWidth
      >
        <DialogTitle>Download as TNS Video</DialogTitle>
        <DialogContent>
          <TnsVideoOptions
            value={choice}
            onChange={setChoice}
            playerAvailable={playerAvailable}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={closeTns}>Cancel</Button>
          <Button
            variant="contained"
            disabled={problem !== null}
            onClick={startTns}
            data-testid="tns-video-start"
          >
            Download
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
}
