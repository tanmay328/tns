import { Add, DataBase, Renew, TrashCan, Video } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogContentText from "@mui/material/DialogContentText";
import DialogTitle from "@mui/material/DialogTitle";
import Grid from "@mui/material/Grid";
import Grow from "@mui/material/Grow";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";
import {
  countCamerasBySource,
  filterCamerasBySource,
  useSourceFilterStore,
} from "stores/SourceFilterStore";

import { ActivatedCameras } from "components/camera/ActivateCamerasDialog";
import { AddCameraDialog } from "components/camera/AddCameraDialog";
import {
  AddDevicesDialog,
  AddDevicesMode,
} from "components/camera/AddDevicesDialog";
import { AddDirectCamerasDialog } from "components/camera/AddDirectCamerasDialog";
import { AddNvrDialog } from "components/camera/AddNvrDialog";
import { CameraCard } from "components/camera/CameraCard";
import { DeviceToolsMenu } from "components/camera/DeviceToolsMenu";
import { FailedCameraCard } from "components/camera/FailedCameraCard";
import { MigrateToDirectDialog } from "components/camera/MigrateToDirectDialog";
import { NoCamerasConfigured } from "components/camera/NoCamerasConfigured";
import { AllCamerasNotificationsButton } from "components/camera/NotificationsPause";
import {
  NvrDeviceTree,
  groupChannelsByDevice,
} from "components/camera/NvrDeviceTree";
import { SourceFilterToggle } from "components/camera/SourceFilterToggle";
import { Loading } from "components/loading/Loading";
import { useAuthContext } from "context/AuthContext";
import { useHasCamerasConfigured } from "hooks/UseHasCamerasConfigured";
import { useTitle } from "hooks/UseTitle";
import {
  CameraDevice,
  useCameraDevices,
  useCameras,
  useCamerasFailed,
  useRemoveCameras,
  useRetryAllCameras,
} from "lib/api/cameras";
import { objHasValues } from "lib/helpers";

function Cameras() {
  useTitle("Cameras");
  const cameras = useCameras({});
  const failedCameras = useCamerasFailed({});
  const hasCamerasConfigured = useHasCamerasConfigured();
  const { auth, user } = useAuthContext();
  const [addDialog, setAddDialog] = useState<"choose" | AddDevicesMode | null>(
    null,
  );
  const [activated, setActivated] = useState<ActivatedCameras | null>(null);
  const [migrateDevice, setMigrateDevice] = useState<CameraDevice | null>(null);
  const [removeAllDialogOpen, setRemoveAllDialogOpen] = useState(false);
  const retryAllCameras = useRetryAllCameras();
  const removeCameras = useRemoveCameras();
  const sourceFilter = useSourceFilterStore((state) => state.sourceFilter);
  const setSourceFilter = useSourceFilterStore(
    (state) => state.setSourceFilter,
  );

  const canManageCameras = !auth.enabled || user?.role === "admin";
  const existingCameraIds = useMemo(
    () => [
      ...Object.keys(cameras.data ?? {}),
      ...Object.keys(failedCameras.data ?? {}),
    ],
    [cameras.data, failedCameras.data],
  );
  const sourceCounts = useMemo(
    () => countCamerasBySource(cameras.data, failedCameras.data),
    [cameras.data, failedCameras.data],
  );
  const filteredCameras = useMemo(
    () => filterCamerasBySource(cameras.data, sourceFilter),
    [cameras.data, sourceFilter],
  );
  const filteredFailedCameras = useMemo(
    () => filterCamerasBySource(failedCameras.data, sourceFilter),
    [failedCameras.data, sourceFilter],
  );
  const [removeDeviceTarget, setRemoveDeviceTarget] = useState<{
    device: CameraDevice;
    channelIds: string[];
  } | null>(null);
  const devices = useCameraDevices(sourceFilter === "nvr");
  const deviceGroups = useMemo(
    () =>
      groupChannelsByDevice(devices.data, [
        ...Object.keys(filteredFailedCameras).sort(),
        ...Object.keys(filteredCameras).sort(),
      ]),
    [devices.data, filteredCameras, filteredFailedCameras],
  );

  if (cameras.isPending || failedCameras.isPending) {
    return <Loading text="Loading Cameras" />;
  }

  const hasAnyCameras =
    objHasValues<typeof cameras.data>(cameras.data) ||
    objHasValues<typeof failedCameras.data>(failedCameras.data);

  const showNotificationsButton =
    objHasValues<typeof cameras.data>(cameras.data) &&
    Object.values(cameras.data!).some(
      (camera) => camera.notifications_configured,
    ) &&
    canManageCameras;

  const filteredCameraIds = Object.keys(filteredCameras).sort();
  const filteredFailedCameraIds = Object.keys(filteredFailedCameras).sort();
  const sectionCameraIds = [...filteredFailedCameraIds, ...filteredCameraIds];
  const hasVisibleCameras = sectionCameraIds.length > 0;
  const isNvrSection = sourceFilter === "nvr";

  const addActivated = (ready: ActivatedCameras) => {
    setActivated(ready);
    setAddDialog("direct");
  };

  const handleConfirmRemoveAllSection = () => {
    if (sectionCameraIds.length === 0) {
      setRemoveAllDialogOpen(false);
      return;
    }
    removeCameras.mutate(sectionCameraIds, {
      onSuccess: () => setRemoveAllDialogOpen(false),
    });
  };

  const mainContent = !hasAnyCameras ? (
    hasCamerasConfigured ? (
      <Loading text="Waiting for cameras to register" />
    ) : (
      <Container sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 0.5 }}>
        {canManageCameras ? (
          <Box
            sx={{
              position: "relative",
              zIndex: 1,
              display: "flex",
              justifyContent: "flex-end",
              gap: 1,
              marginBottom: 1,
            }}
          >
            <DeviceToolsMenu onAddActivated={addActivated} />
            <Button
              variant="contained"
              size="small"
              startIcon={<Add size={16} />}
              onClick={() => setAddDialog("choose")}
            >
              Add Devices
            </Button>
          </Box>
        ) : null}
        <NoCamerasConfigured />
      </Container>
    )
  ) : (
    <Container sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 0.5 }}>
      <Box
        sx={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 1,
          marginBottom: 1.5,
        }}
      >
        <SourceFilterToggle
          cameraCount={sourceCounts.camera}
          nvrCount={sourceCounts.nvr}
        />
        {(showNotificationsButton || canManageCameras) && (
          <Stack
            direction="row"
            spacing={1}
            alignItems="center"
            flexWrap="wrap"
            useFlexGap
          >
            {showNotificationsButton ? <AllCamerasNotificationsButton /> : null}
            {canManageCameras ? (
              <>
                <Button
                  variant="outlined"
                  size="small"
                  data-testid="retry-all-cameras-button"
                  startIcon={<Renew size={16} />}
                  disabled={retryAllCameras.isPending}
                  onClick={() => retryAllCameras.mutate()}
                >
                  {retryAllCameras.isPending ? "Retrying..." : "Retry All"}
                </Button>
                <DeviceToolsMenu onAddActivated={addActivated} />
                <Button
                  variant="contained"
                  size="small"
                  startIcon={<Add size={16} />}
                  onClick={() => setAddDialog("choose")}
                >
                  Add Devices
                </Button>
              </>
            ) : null}
          </Stack>
        )}
      </Box>
      {hasVisibleCameras ? (
        <>
          {isNvrSection ? (
            <NvrDeviceTree
              groups={deviceGroups}
              canManage={canManageCameras}
              renderChannel={(identifier) =>
                filteredFailedCameras[identifier] ? (
                  <FailedCameraCard
                    failedCamera={filteredFailedCameras[identifier]}
                  />
                ) : (
                  <CameraCard
                    camera_identifier={identifier}
                    sourceType={filteredCameras[identifier]?.source_type}
                  />
                )
              }
              onRemoveDevice={(device, channelIds) =>
                setRemoveDeviceTarget({ device, channelIds })
              }
              onMoveToDirect={setMigrateDevice}
            />
          ) : (
            <Grid container direction="row" spacing={1}>
              {filteredFailedCameraIds.map((camera_identifier) => (
                <Grow in appear key={camera_identifier}>
                  <Grid
                    key={camera_identifier}
                    size={{
                      xs: 12,
                      sm: 12,
                      md: 6,
                      lg: 6,
                      xl: 4,
                    }}
                  >
                    <FailedCameraCard
                      failedCamera={filteredFailedCameras[camera_identifier]}
                    />
                  </Grid>
                </Grow>
              ))}
              {filteredCameraIds.map((camera_identifier) => (
                <Grow in appear key={camera_identifier}>
                  <Grid
                    key={camera_identifier}
                    size={{
                      xs: 12,
                      sm: 12,
                      md: 6,
                      lg: 6,
                      xl: 4,
                    }}
                  >
                    <CameraCard
                      camera_identifier={camera_identifier}
                      sourceType={
                        filteredCameras[camera_identifier]?.source_type
                      }
                    />
                  </Grid>
                </Grow>
              ))}
            </Grid>
          )}
          {canManageCameras ? (
            <Box
              sx={{
                display: "flex",
                justifyContent: "flex-end",
                mt: 2,
                mb: 1,
              }}
            >
              <Button
                variant="outlined"
                color="error"
                size="small"
                startIcon={<TrashCan size={16} />}
                data-testid="remove-all-section-cameras-button"
                disabled={removeCameras.isPending}
                onClick={() => setRemoveAllDialogOpen(true)}
              >
                {isNvrSection
                  ? `Remove All NVR / DVR Cameras (${sectionCameraIds.length})`
                  : `Remove All Cameras (${sectionCameraIds.length})`}
              </Button>
            </Box>
          ) : null}
          <Dialog
            open={removeAllDialogOpen}
            onClose={() => setRemoveAllDialogOpen(false)}
            maxWidth="xs"
            fullWidth
          >
            <DialogTitle>
              {isNvrSection
                ? "Remove all NVR / DVR cameras"
                : "Remove all cameras"}
            </DialogTitle>
            <DialogContent>
              <DialogContentText>
                Remove all <strong>{sectionCameraIds.length}</strong>{" "}
                {isNvrSection ? "NVR / DVR channels" : "standalone cameras"}{" "}
                from TNS? Their stream configurations will be deleted. Existing
                recordings stay on disk.
              </DialogContentText>
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setRemoveAllDialogOpen(false)}>
                Cancel
              </Button>
              <Button
                color="error"
                variant="contained"
                disabled={removeCameras.isPending}
                data-testid="confirm-remove-all-section-cameras"
                onClick={handleConfirmRemoveAllSection}
              >
                {removeCameras.isPending
                  ? "Removing..."
                  : `Remove All (${sectionCameraIds.length})`}
              </Button>
            </DialogActions>
          </Dialog>
          <Dialog
            open={removeDeviceTarget !== null}
            onClose={() => setRemoveDeviceTarget(null)}
            maxWidth="xs"
            fullWidth
          >
            <DialogTitle>Remove {removeDeviceTarget?.device.name}</DialogTitle>
            <DialogContent>
              <DialogContentText>
                Remove all{" "}
                <strong>{removeDeviceTarget?.channelIds.length ?? 0}</strong>{" "}
                channels of this NVR / DVR from TNS? Their stream configurations
                will be deleted. Existing recordings stay on disk.
              </DialogContentText>
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setRemoveDeviceTarget(null)}>
                Cancel
              </Button>
              <Button
                color="error"
                variant="contained"
                disabled={removeCameras.isPending}
                data-testid="confirm-remove-device"
                onClick={() =>
                  removeDeviceTarget &&
                  removeCameras.mutate(removeDeviceTarget.channelIds, {
                    onSuccess: () => setRemoveDeviceTarget(null),
                  })
                }
              >
                {removeCameras.isPending ? "Removing..." : "Remove"}
              </Button>
            </DialogActions>
          </Dialog>
        </>
      ) : (
        <Paper
          variant="outlined"
          data-testid="source-filter-empty-state"
          sx={{
            p: 4,
            mt: 1,
            textAlign: "center",
            borderRadius: 2,
          }}
        >
          <Stack spacing={1.5} alignItems="center">
            {sourceFilter === "nvr" ? (
              <DataBase size={32} />
            ) : (
              <Video size={32} />
            )}
            <Typography variant="h6" sx={{ fontWeight: 600 }}>
              {sourceFilter === "nvr"
                ? "No NVR / DVR channels configured"
                : "No standalone cameras configured"}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {sourceFilter === "nvr"
                ? "Switch back to Show Cameras to view standalone cameras, or add an NVR / DVR recorder."
                : "Switch to Show NVR / DVR to view NVR channels, or add a standalone camera."}
            </Typography>
            <Stack direction="row" spacing={1} sx={{ pt: 0.5 }}>
              <Button
                variant="outlined"
                size="small"
                onClick={() =>
                  setSourceFilter(sourceFilter === "nvr" ? "camera" : "nvr")
                }
              >
                {sourceFilter === "nvr" ? "Show Cameras" : "Show NVR / DVR"}
              </Button>
              {canManageCameras ? (
                <Button
                  variant="contained"
                  size="small"
                  startIcon={<Add size={16} />}
                  onClick={() => setAddDialog("choose")}
                >
                  Add Devices
                </Button>
              ) : null}
            </Stack>
          </Stack>
        </Paper>
      )}
    </Container>
  );

  return (
    <>
      {mainContent}
      {addDialog === "choose" ? (
        <AddDevicesDialog
          onClose={() => setAddDialog(null)}
          onContinue={setAddDialog}
        />
      ) : null}
      <AddCameraDialog
        open={addDialog === "single"}
        onClose={() => setAddDialog(null)}
        existingCameraIds={existingCameraIds}
      />
      <AddNvrDialog
        open={addDialog === "nvr"}
        onClose={() => setAddDialog(null)}
        existingCameraIds={existingCameraIds}
      />
      {addDialog === "direct" ? (
        <AddDirectCamerasDialog
          activated={activated}
          onClose={() => {
            setAddDialog(null);
            setActivated(null);
          }}
          onUseNvr={() => {
            setAddDialog("nvr");
            setActivated(null);
          }}
          existingCameraIds={existingCameraIds}
        />
      ) : null}
      {migrateDevice ? (
        <MigrateToDirectDialog
          device={migrateDevice}
          onClose={() => setMigrateDevice(null)}
        />
      ) : null}
    </>
  );
}

export default Cameras;
