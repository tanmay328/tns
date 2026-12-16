import { useState } from "react";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Typography from "@mui/material/Typography";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import DialogActions from "@mui/material/DialogActions";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import IconButton from "@mui/material/IconButton";
import Grid from "@mui/material/Grid";
import CircularProgress from "@mui/material/CircularProgress";
import { useTheme } from "@mui/material/styles";
import { Link as RouterLink } from "react-router-dom";
import {
  Add,
  TrashCan,
  View,
  WifiBridgeAlt,
} from "@carbon/icons-react";

import { useNVRs, useDeleteNVR } from "lib/api/nvr";
import { AddNVRDialog } from "components/nvr/AddNVRDialog";
import { useToast } from "hooks/UseToast";

export function NVRCard() {
  const theme = useTheme();
  const isDark = theme.palette.mode === "dark";
  const toast = useToast();

  const { data: nvrs = [], isLoading } = useNVRs();
  const deleteNVRMutation = useDeleteNVR();

  const [addDialogOpen, setAddDialogOpen] = useState(false);
  const [deleteId, setDeleteId] = useState<string | null>(null);

  const handleDelete = () => {
    if (!deleteId) return;

    deleteNVRMutation.mutate(deleteId, {
      onSuccess: () => {
        toast.success("NVR and associated channels removed successfully.");
        setDeleteId(null);
      },
      onError: (err: any) => {
        toast.error(
          err?.response?.data?.error || "Failed to remove NVR device."
        );
      },
    });
  };

  const getBrandColor = (brand: string) => {
    switch (brand.toLowerCase()) {
      case "cp_plus":
        return "#f97316";
      case "hikvision":
        return "#ef4444";
      case "dahua":
        return "#3b82f6";
      case "uniview":
        return "#06b6d4";
      case "hanwha":
        return "#8b5cf6";
      default:
        return "#10b981";
    }
  };

  return (
    <>
      <Card
        sx={{
          borderRadius: 3,
          border: `1px solid ${
            isDark ? "rgba(255, 255, 255, 0.08)" : "rgba(0, 0, 0, 0.08)"
          }`,
          backgroundColor: isDark
            ? "rgba(15, 23, 42, 0.7)"
            : "rgba(255, 255, 255, 0.9)",
          backdropFilter: "blur(16px)",
          p: { xs: 2, sm: 2.5 },
        }}
      >
        <CardContent sx={{ p: "0 !important" }}>
          {/* Header */}
          <Box
            sx={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 1.5,
              mb: 2.5,
            }}
          >
            <Stack direction="row" spacing={1.5} alignItems="center">
              <Box
                sx={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  width: 44,
                  height: 44,
                  borderRadius: 2.5,
                  backgroundColor: "rgba(2, 132, 199, 0.12)",
                  color: "#0284c7",
                }}
              >
                <WifiBridgeAlt size={22} />
              </Box>
              <Box>
                <Typography variant="h6" sx={{ fontWeight: 800, fontSize: "1.1rem" }}>
                  NVR / DVR Management
                </Typography>
                <Typography variant="body2" color="text.secondary">
                  Connect and manage multi-channel surveillance recorders & stream gateways
                </Typography>
              </Box>
            </Stack>

            <Button
              variant="contained"
              startIcon={<Add size={18} />}
              onClick={() => setAddDialogOpen(true)}
              sx={{
                borderRadius: 2,
                textTransform: "none",
                fontWeight: 700,
                bgcolor: "#0284c7",
                "&:hover": { bgcolor: "#0369a1" },
              }}
            >
              Add NVR / DVR
            </Button>
          </Box>

          {/* Body */}
          {isLoading ? (
            <Box sx={{ display: "flex", justifyContent: "center", py: 4 }}>
              <CircularProgress size={30} />
            </Box>
          ) : nvrs.length === 0 ? (
            <Box
              sx={{
                py: 4,
                px: 2,
                textAlign: "center",
                borderRadius: 2,
                border: `1px dashed ${
                  isDark ? "rgba(255, 255, 255, 0.12)" : "rgba(0, 0, 0, 0.12)"
                }`,
                bgcolor: isDark ? "rgba(255, 255, 255, 0.02)" : "rgba(0, 0, 0, 0.01)",
              }}
            >
              <Typography variant="subtitle1" sx={{ fontWeight: 700, mb: 0.5 }}>
                No NVR or DVR Systems Connected
              </Typography>
              <Typography variant="body2" color="text.secondary" sx={{ mb: 2 }}>
                Click &apos;Add NVR / DVR&apos; to connect your CP Plus, Hikvision, Dahua, or UNV recorder.
              </Typography>
              <Button
                variant="outlined"
                startIcon={<Add size={18} />}
                onClick={() => setAddDialogOpen(true)}
                sx={{ borderRadius: 2, textTransform: "none", fontWeight: 600 }}
              >
                Connect First NVR / DVR
              </Button>
            </Box>
          ) : (
            <Grid container spacing={2}>
              {nvrs.map((nvr) => {
                const brandColor = getBrandColor(nvr.brand);
                return (
                  <Grid size={{ xs: 12, md: 6 }} key={nvr.id}>
                    <Box
                      sx={{
                        p: 2,
                        borderRadius: 2,
                        border: `1px solid ${
                          isDark ? "rgba(255, 255, 255, 0.08)" : "rgba(0, 0, 0, 0.08)"
                        }`,
                        bgcolor: isDark ? "rgba(15, 23, 42, 0.4)" : "rgba(248, 250, 252, 0.8)",
                        transition: "all 0.18s ease",
                        "&:hover": {
                          borderColor: "#0284c7",
                          boxShadow: "0 6px 18px rgba(0,0,0,0.1)",
                        },
                      }}
                    >
                      <Box
                        sx={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          mb: 1,
                        }}
                      >
                        <Stack direction="row" spacing={1} alignItems="center">
                          <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
                            {nvr.name}
                          </Typography>
                          <Chip
                            label={nvr.brand_name || nvr.brand.toUpperCase()}
                            size="small"
                            sx={{
                              bgcolor: `${brandColor}20`,
                              color: brandColor,
                              fontWeight: 800,
                              fontSize: "0.72rem",
                              border: `1px solid ${brandColor}40`,
                            }}
                          />
                        </Stack>

                        <IconButton
                          size="small"
                          color="error"
                          onClick={() => setDeleteId(nvr.id)}
                          title="Remove NVR"
                        >
                          <TrashCan size={18} />
                        </IconButton>
                      </Box>

                      <Typography
                        variant="caption"
                        sx={{
                          display: "block",
                          color: "text.secondary",
                          fontFamily: "monospace",
                          mb: 1.5,
                        }}
                      >
                        {nvr.host}:{nvr.port} • {nvr.username || "anonymous"}
                      </Typography>

                      <Box
                        sx={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          pt: 1,
                          borderTop: `1px solid ${
                            isDark ? "rgba(255, 255, 255, 0.06)" : "rgba(0, 0, 0, 0.06)"
                          }`,
                        }}
                      >
                        <Chip
                          label={`${nvr.camera_identifiers.length} Channels Active`}
                          size="small"
                          color="primary"
                          variant="outlined"
                          sx={{ fontWeight: 700, fontSize: "0.75rem" }}
                        />

                        <Button
                          size="small"
                          variant="contained"
                          component={RouterLink}
                          to={`/nvr/${nvr.id}`}
                          startIcon={<View size={16} />}
                          sx={{
                            borderRadius: 1.5,
                            textTransform: "none",
                            fontWeight: 700,
                            bgcolor: "#0284c7",
                            "&:hover": { bgcolor: "#0369a1" },
                          }}
                        >
                          Open NVR Grid
                        </Button>
                      </Box>
                    </Box>
                  </Grid>
                );
              })}
            </Grid>
          )}
        </CardContent>
      </Card>

      {/* Add NVR Dialog */}
      <AddNVRDialog
        open={addDialogOpen}
        onClose={() => setAddDialogOpen(false)}
      />

      {/* Delete Confirmation Dialog */}
      <Dialog
        open={Boolean(deleteId)}
        onClose={() => setDeleteId(null)}
        PaperProps={{ sx: { borderRadius: 3 } }}
      >
        <DialogTitle sx={{ fontWeight: 800 }}>Confirm Removing NVR</DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary">
            Are you sure you want to remove this NVR? All associated camera channels
            will be disconnected from the system and removed from rooms and grid views.
          </Typography>
        </DialogContent>
        <DialogActions sx={{ px: 3, pb: 2 }}>
          <Button
            onClick={() => setDeleteId(null)}
            sx={{ textTransform: "none" }}
          >
            Cancel
          </Button>
          <Button
            variant="contained"
            color="error"
            onClick={handleDelete}
            disabled={deleteNVRMutation.isPending}
            sx={{ textTransform: "none", fontWeight: 700 }}
          >
            {deleteNVRMutation.isPending ? "Removing..." : "Remove NVR"}
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
}
