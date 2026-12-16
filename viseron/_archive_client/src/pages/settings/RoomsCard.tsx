import { useState } from "react";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardContent from "@mui/material/CardContent";
import Typography from "@mui/material/Typography";
import TextField from "@mui/material/TextField";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import DialogActions from "@mui/material/DialogActions";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import IconButton from "@mui/material/IconButton";
import Grid from "@mui/material/Grid";
import Checkbox from "@mui/material/Checkbox";
import FormControlLabel from "@mui/material/FormControlLabel";
import FormGroup from "@mui/material/FormGroup";
import CircularProgress from "@mui/material/CircularProgress";
import { useTheme } from "@mui/material/styles";
import { Link as RouterLink } from "react-router-dom";
import {
  Add,
  TrashCan,
  Edit,
  View,
  Camera,
} from "@carbon/icons-react";

import {
  useRooms,
  useCreateRoom,
  useUpdateRoom,
  useDeleteRoom,
  Room,
} from "lib/api/rooms";
import { useCameras } from "lib/api/cameras";

export function RoomsCard() {
  const theme = useTheme();
  const isDark = theme.palette.mode === "dark";

  const { data: rooms = [], isLoading } = useRooms();
  const { data: cameras = {} } = useCameras({});
  const createRoom = useCreateRoom();
  const updateRoom = useUpdateRoom();
  const deleteRoom = useDeleteRoom();

  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingRoom, setEditingRoom] = useState<Room | null>(null);
  const [deleteId, setDeleteId] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [selectedCameras, setSelectedCameras] = useState<string[]>([]);

  const handleOpenCreate = () => {
    setEditingRoom(null);
    setName("");
    setDescription("");
    setSelectedCameras([]);
    setDialogOpen(true);
  };

  const handleOpenEdit = (room: Room) => {
    setEditingRoom(room);
    setName(room.name);
    setDescription(room.description || "");
    setSelectedCameras([...room.camera_identifiers]);
    setDialogOpen(true);
  };

  const handleCloseDialog = () => {
    setDialogOpen(false);
    setEditingRoom(null);
  };

  const handleToggleCamera = (camId: string) => {
    if (selectedCameras.includes(camId)) {
      setSelectedCameras(selectedCameras.filter((id) => id !== camId));
    } else {
      if (selectedCameras.length >= 20) {
        return;
      }
      setSelectedCameras([...selectedCameras, camId]);
    }
  };

  const handleSave = () => {
    if (!name.trim()) return;

    if (editingRoom) {
      updateRoom.mutate(
        {
          roomId: editingRoom.id,
          name: name.trim(),
          description: description.trim(),
          camera_identifiers: selectedCameras,
        },
        { onSuccess: handleCloseDialog }
      );
    } else {
      createRoom.mutate(
        {
          name: name.trim(),
          description: description.trim(),
          camera_identifiers: selectedCameras,
        },
        { onSuccess: handleCloseDialog }
      );
    }
  };

  const handleDeleteConfirm = () => {
    if (deleteId) {
      deleteRoom.mutate(deleteId);
      setDeleteId(null);
    }
  };

  return (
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
      }}
    >
      <CardContent sx={{ p: { xs: 2.5, md: 3 } }}>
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
          <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
            <Box
              sx={{
                width: 44,
                height: 44,
                borderRadius: 2,
                bgcolor: "rgba(14, 165, 233, 0.12)",
                color: "#0ea5e9",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
              }}
            >
              <Camera size={22} />
            </Box>
            <Box>
              <Typography variant="h6" sx={{ fontWeight: 700 }}>
                Room Management
              </Typography>
              <Typography variant="body2" color="text.secondary">
                Organize cameras into customized live monitoring rooms (up to 20 cameras per room).
              </Typography>
            </Box>
          </Box>

          <Button
            variant="contained"
            startIcon={<Add size={18} />}
            onClick={handleOpenCreate}
            sx={{
              bgcolor: "#0284c7",
              "&:hover": { bgcolor: "#0369a1" },
              fontWeight: 600,
              textTransform: "none",
              borderRadius: 2,
            }}
          >
            Create Room
          </Button>
        </Box>

        {isLoading ? (
          <Box sx={{ display: "flex", justifyContent: "center", p: 3 }}>
            <CircularProgress size={28} />
          </Box>
        ) : rooms.length === 0 ? (
          <Box
            sx={{
              p: 3,
              textAlign: "center",
              bgcolor: isDark ? "rgba(0, 0, 0, 0.2)" : "rgba(0, 0, 0, 0.02)",
              borderRadius: 2,
            }}
          >
            <Typography variant="body2" color="text.secondary">
              No rooms created yet. Click &quot;Create Room&quot; to organize your surveillance grid.
            </Typography>
          </Box>
        ) : (
          <Grid container spacing={2}>
            {rooms.map((room) => {
              const count = room.camera_identifiers?.length || 0;
              const isFull = count >= 20;

              return (
                <Grid size={{ xs: 12, sm: 6, md: 4 }} key={room.id}>
                  <Box
                    sx={{
                      p: 2,
                      borderRadius: 2,
                      border: `1px solid ${
                        isDark ? "rgba(255, 255, 255, 0.06)" : "rgba(0, 0, 0, 0.06)"
                      }`,
                      bgcolor: isDark
                        ? "rgba(30, 41, 59, 0.5)"
                        : "rgba(248, 250, 252, 0.8)",
                      display: "flex",
                      flexDirection: "column",
                      justifyContent: "space-between",
                      height: "100%",
                    }}
                  >
                    <Box sx={{ mb: 1.5 }}>
                      <Box
                        sx={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          mb: 0.5,
                        }}
                      >
                        <Typography variant="subtitle1" sx={{ fontWeight: 700 }}>
                          {room.name}
                        </Typography>
                        <Chip
                          label={`${count}/20 Cameras`}
                          size="small"
                          color={isFull ? "warning" : "primary"}
                          variant="outlined"
                          sx={{ fontSize: "0.75rem", fontWeight: 600 }}
                        />
                      </Box>
                      <Typography
                        variant="body2"
                        color="text.secondary"
                        sx={{
                          fontSize: "0.85rem",
                          display: "-webkit-box",
                          WebkitLineClamp: 2,
                          WebkitBoxOrient: "vertical",
                          overflow: "hidden",
                          minHeight: 38,
                        }}
                      >
                        {room.description || "No description specified."}
                      </Typography>
                    </Box>

                    <Stack direction="row" spacing={1} justifyContent="flex-end" alignItems="center">
                      <IconButton
                        size="small"
                        color="primary"
                        component={RouterLink}
                        to={`/room/${room.id}`}
                        title="View Live Room"
                      >
                        <View size={18} />
                      </IconButton>
                      <IconButton
                        size="small"
                        color="info"
                        onClick={() => handleOpenEdit(room)}
                        title="Edit Room"
                      >
                        <Edit size={18} />
                      </IconButton>
                      <IconButton
                        size="small"
                        color="error"
                        onClick={() => setDeleteId(room.id)}
                        title="Delete Room"
                      >
                        <TrashCan size={18} />
                      </IconButton>
                    </Stack>
                  </Box>
                </Grid>
              );
            })}
          </Grid>
        )}

        {/* Create / Edit Room Dialog */}
        <Dialog
          open={dialogOpen}
          onClose={handleCloseDialog}
          maxWidth="sm"
          fullWidth
          PaperProps={{
            sx: {
              borderRadius: 3,
              bgcolor: isDark ? "#0f172a" : "#ffffff",
            },
          }}
        >
          <DialogTitle sx={{ fontWeight: 700 }}>
            {editingRoom ? `Edit Room: ${editingRoom.name}` : "Create New Room"}
          </DialogTitle>
          <DialogContent>
            <Stack spacing={2.5} sx={{ mt: 1 }}>
              <TextField
                label="Room Name"
                fullWidth
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Main Hallway, Warehouse A"
              />

              <TextField
                label="Description"
                fullWidth
                multiline
                rows={2}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Optional notes or location details"
              />

              <Box>
                <Box
                  sx={{
                    display: "flex",
                    justifyContent: "space-between",
                    alignItems: "center",
                    mb: 0.5,
                  }}
                >
                  <Typography variant="subtitle2" sx={{ fontWeight: 600 }}>
                    Select Cameras ({selectedCameras.length}/20 max)
                  </Typography>
                  {selectedCameras.length >= 20 && (
                    <Typography variant="caption" color="error">
                      Maximum 20 cameras reached
                    </Typography>
                  )}
                </Box>
                <Typography variant="caption" color="text.secondary" sx={{ display: "block", mb: 1 }}>
                  Cameras are optional. You can create an empty room now and add cameras later.
                </Typography>

                <FormGroup
                  sx={{
                    maxHeight: 200,
                    overflowY: "auto",
                    border: `1px solid ${
                      isDark ? "rgba(255, 255, 255, 0.1)" : "rgba(0, 0, 0, 0.1)"
                    }`,
                    borderRadius: 2,
                    p: 1.5,
                  }}
                >
                  {Object.keys(cameras).length === 0 ? (
                    <Typography variant="body2" color="text.secondary">
                      No cameras discovered in system.
                    </Typography>
                  ) : (
                    Object.entries(cameras).map(([camId, cam]) => {
                      const isSelected = selectedCameras.includes(camId);
                      const isAtMax = selectedCameras.length >= 20 && !isSelected;

                      return (
                        <FormControlLabel
                          key={camId}
                          control={
                            <Checkbox
                              checked={isSelected}
                              disabled={isAtMax}
                              onChange={() => handleToggleCamera(camId)}
                              size="small"
                            />
                          }
                          label={
                            <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
                              <Typography variant="body2" sx={{ fontWeight: 500 }}>
                                {cam.name || camId}
                              </Typography>
                              <Typography variant="caption" color="text.secondary">
                                ({camId})
                              </Typography>
                            </Box>
                          }
                        />
                      );
                    })
                  )}
                </FormGroup>
              </Box>
            </Stack>
          </DialogContent>
          <DialogActions sx={{ p: 2.5, pt: 0 }}>
            <Button onClick={handleCloseDialog} color="inherit">
              Cancel
            </Button>
            <Button
              variant="contained"
              onClick={handleSave}
              disabled={!name.trim() || createRoom.isPending || updateRoom.isPending}
              sx={{
                bgcolor: "#0284c7",
                "&:hover": { bgcolor: "#0369a1" },
                fontWeight: 600,
              }}
            >
              {editingRoom ? "Save Changes" : "Create Room"}
            </Button>
          </DialogActions>
        </Dialog>

        {/* Delete Confirmation Dialog */}
        <Dialog open={Boolean(deleteId)} onClose={() => setDeleteId(null)}>
          <DialogTitle sx={{ fontWeight: 700 }}>Delete Room</DialogTitle>
          <DialogContent>
            <Typography variant="body2">
              Are you sure you want to delete this room? Your cameras will not be deleted from the system.
            </Typography>
          </DialogContent>
          <DialogActions sx={{ p: 2, pt: 0 }}>
            <Button onClick={() => setDeleteId(null)} color="inherit">
              Cancel
            </Button>
            <Button variant="contained" color="error" onClick={handleDeleteConfirm}>
              Delete Room
            </Button>
          </DialogActions>
        </Dialog>
      </CardContent>
    </Card>
  );
}
