import { useState } from "react";
import Box from "@mui/material/Box";
import Grid from "@mui/material/Grid";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import CardActions from "@mui/material/CardActions";
import Typography from "@mui/material/Typography";
import Button from "@mui/material/Button";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import DialogActions from "@mui/material/DialogActions";
import Alert from "@mui/material/Alert";
import Tooltip from "@mui/material/Tooltip";
import CircularProgress from "@mui/material/CircularProgress";
import { Download, TrashCan, Play, Video, Folder } from "@carbon/icons-react";

import {
  useSeparateRecordingsFiles,
  useDeleteSeparateRecordingFile,
  SeparateRecordingFile,
} from "lib/api/storage";

function formatBytes(bytes: number, decimals = 2) {
  if (bytes === 0) return "0 Bytes";
  const k = 1024;
  const dm = decimals < 0 ? 0 : decimals;
  const sizes = ["Bytes", "KB", "MB", "GB", "TB"];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return `${parseFloat((bytes / k ** i).toFixed(dm))} ${sizes[i]}`;
}

export function SeparateRecordingsView() {
  const { data, isLoading, refetch } = useSeparateRecordingsFiles();
  const deleteMutation = useDeleteSeparateRecordingFile();

  const [previewFile, setPreviewFile] = useState<SeparateRecordingFile | null>(null);
  const [deleteCandidate, setDeleteCandidate] = useState<SeparateRecordingFile | null>(null);

  const files = data?.files || [];
  const folder = data?.folder || "";

  const handleDeleteConfirm = async () => {
    if (!deleteCandidate) return;
    await deleteMutation.mutateAsync({ filename: deleteCandidate.filename });
    setDeleteCandidate(null);
    refetch();
  };

  const handleDownload = (file: SeparateRecordingFile) => {
    const link = document.createElement("a");
    link.href = `/files${file.path}`;
    link.download = file.filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  if (isLoading) {
    return (
      <Box sx={{ display: "flex", justifyContent: "center", py: 8 }}>
        <CircularProgress />
      </Box>
    );
  }

  return (
    <Box sx={{ width: "100%", mt: 1 }}>
      {folder && (
        <Alert
          icon={<Folder size={20} />}
          severity="info"
          sx={{ mb: 3, borderRadius: 2 }}
        >
          Files stored under: <strong>{folder}</strong>
        </Alert>
      )}

      {files.length === 0 ? (
        <Box
          sx={{
            textAlign: "center",
            py: 8,
            px: 2,
            border: "2px dashed",
            borderColor: "divider",
            borderRadius: 3,
            backgroundColor: "background.paper",
          }}
        >
          <Video size={48} style={{ opacity: 0.4, marginBottom: 16 }} />
          <Typography variant="h6" fontWeight={700} gutterBottom>
            No Separate Recordings Found
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ maxWidth: 460, mx: "auto" }}>
            Clips manually recorded from the Live View Record button will appear here once saved to the{" "}
            <code>seprate recording</code> folder.
          </Typography>
        </Box>
      ) : (
        <Grid container spacing={2}>
          {files.map((file) => {
            // Extract camera name if possible: <camera>_<YYYY-MM-DD_HH-MM-SS>.mp4
            const cameraPart = file.filename.split("_")[0] || "Camera";
            const dateStr = new Date(file.modified_at * 1000).toLocaleString();

            return (
              <Grid size={{ xs: 12, sm: 6, md: 4, lg: 3 }} key={file.filename}>
                <Card
                  variant="outlined"
                  sx={{
                    borderRadius: 2.5,
                    display: "flex",
                    flexDirection: "column",
                    height: "100%",
                    transition: "transform 0.15s ease-in-out, box-shadow 0.15s ease-in-out",
                    "&:hover": {
                      transform: "translateY(-2px)",
                      boxShadow: "0 6px 16px rgba(0,0,0,0.12)",
                    },
                  }}
                >
                  <CardContent sx={{ pb: 1, flexGrow: 1 }}>
                    <Stack direction="row" justifyContent="space-between" alignItems="center" sx={{ mb: 1.5 }}>
                      <Chip
                        label="Separate Recording"
                        size="small"
                        sx={{
                          backgroundColor: "#7c3aed",
                          color: "white",
                          fontWeight: 700,
                          fontSize: "0.7rem",
                          height: 22,
                        }}
                      />
                      <Typography variant="caption" color="text.secondary" fontWeight={600}>
                        {formatBytes(file.size)}
                      </Typography>
                    </Stack>

                    <Typography variant="subtitle2" fontWeight={700} noWrap title={file.filename}>
                      {cameraPart.toUpperCase()}
                    </Typography>
                    <Typography variant="caption" color="text.secondary" display="block" noWrap title={file.filename}>
                      {file.filename}
                    </Typography>
                    <Typography variant="caption" color="text.secondary" display="block" sx={{ mt: 0.5 }}>
                      {dateStr}
                    </Typography>
                  </CardContent>

                  <CardActions sx={{ px: 2, pb: 1.5, pt: 0, justifyContent: "space-between" }}>
                    <Button
                      size="small"
                      variant="outlined"
                      startIcon={<Play size={16} />}
                      onClick={() => setPreviewFile(file)}
                    >
                      Play
                    </Button>
                    <Stack direction="row" spacing={0.5}>
                      <Tooltip title="Download Clip">
                        <IconButton size="small" onClick={() => handleDownload(file)}>
                          <Download size={18} />
                        </IconButton>
                      </Tooltip>
                      <Tooltip title="Delete Clip">
                        <IconButton
                          size="small"
                          color="error"
                          onClick={() => setDeleteCandidate(file)}
                        >
                          <TrashCan size={18} />
                        </IconButton>
                      </Tooltip>
                    </Stack>
                  </CardActions>
                </Card>
              </Grid>
            );
          })}
        </Grid>
      )}

      {/* Video Preview Modal */}
      {previewFile && (
        <Dialog
          open={Boolean(previewFile)}
          onClose={() => setPreviewFile(null)}
          maxWidth="md"
          fullWidth
          PaperProps={{ sx: { borderRadius: 3 } }}
        >
          <DialogTitle sx={{ pb: 1 }}>
            <Typography variant="h6" fontWeight={700}>
              {previewFile.filename}
            </Typography>
          </DialogTitle>
          <DialogContent dividers sx={{ p: 1.5, backgroundColor: "black" }}>
            <video
              src={`/files${previewFile.path}`}
              controls
              autoPlay
              style={{
                width: "100%",
                maxHeight: 480,
                objectFit: "contain",
              }}
            />
          </DialogContent>
          <DialogActions sx={{ p: 2, justifyContent: "space-between" }}>
            <Typography variant="caption" color="text.secondary">
              Size: {formatBytes(previewFile.size)}
            </Typography>
            <Stack direction="row" spacing={1}>
              <Button
                variant="outlined"
                startIcon={<Download size={18} />}
                onClick={() => handleDownload(previewFile)}
              >
                Download
              </Button>
              <Button variant="contained" onClick={() => setPreviewFile(null)}>
                Close
              </Button>
            </Stack>
          </DialogActions>
        </Dialog>
      )}

      {/* Delete Confirmation Modal */}
      {deleteCandidate && (
        <Dialog
          open={Boolean(deleteCandidate)}
          onClose={() => setDeleteCandidate(null)}
          maxWidth="xs"
          fullWidth
        >
          <DialogTitle>Delete Separate Recording?</DialogTitle>
          <DialogContent>
            <Typography variant="body2" color="text.secondary">
              Are you sure you want to permanently delete <strong>{deleteCandidate.filename}</strong>? This action cannot be undone.
            </Typography>
          </DialogContent>
          <DialogActions sx={{ p: 2 }}>
            <Button onClick={() => setDeleteCandidate(null)}>Cancel</Button>
            <Button
              color="error"
              variant="contained"
              disabled={deleteMutation.isPending}
              onClick={handleDeleteConfirm}
            >
              {deleteMutation.isPending ? <CircularProgress size={16} color="inherit" /> : "Delete"}
            </Button>
          </DialogActions>
        </Dialog>
      )}
    </Box>
  );
}
