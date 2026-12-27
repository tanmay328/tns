import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";

import ConfirmDeleteDialog from "components/dialog/ConfirmDeleteDialog";
import { ErrorMessage } from "components/error/ErrorMessage";
import { Loading } from "components/loading/Loading";
import { LockDialog, formatPeriod } from "components/recording/LockDialog";
import { useTitle } from "hooks/UseTitle";
import { usePermissions } from "hooks/usePermissions";
import { useCamerasAll } from "lib/api/cameras";
import { type RecordingLock, useDeleteLock, useLocks } from "lib/api/locks";
import { formatBytes } from "lib/helpers";
import {
  getDayjsFromDateTimeString,
  getDisplayDateStringFromDayjs,
} from "lib/helpers/dates";
import { PERMISSIONS } from "lib/permissions";

const day = (time: string) =>
  getDisplayDateStringFromDayjs(getDayjsFromDateTimeString(time));

/** What TNS must not delete, by whom it was locked, and why. */
function LockedRecordings() {
  useTitle("Locked Recordings");
  const { isAdmin, can } = usePermissions();
  const locks = useLocks();
  const deleteLock = useDeleteLock();
  const { combinedData } = useCamerasAll();
  const [toUnlock, setToUnlock] = useState<RecordingLock | null>(null);
  const [isLocking, setIsLocking] = useState(false);
  const cameras = useMemo(
    () =>
      Object.values(combinedData).map(({ identifier, name }) => ({
        identifier,
        name,
      })),
    [combinedData],
  );

  if (locks.isLoading) {
    return <Loading text="Loading the locked recordings" />;
  }
  if (locks.isError || !locks.data) {
    return (
      <ErrorMessage
        text="Error loading the locked recordings"
        subtext={locks.error?.response?.data.error ?? locks.error?.message}
      />
    );
  }
  const { locks: rows, size_bytes: size } = locks.data;

  return (
    <Container
      maxWidth={false}
      sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 0.5 }}
    >
      <Stack
        direction="row"
        spacing={2}
        useFlexGap
        sx={{ flexWrap: "wrap", alignItems: "center", mb: 2 }}
      >
        <Typography variant="body2" sx={{ flex: "1 1 320px" }}>
          TNS does not delete these recordings: not by age, not when the drive
          is full, and not with a delete button. Somebody who can use Windows or
          Linux on this computer can still delete the files there.
          {size ? ` They use ${formatBytes(size)}.` : ""}
        </Typography>
        {can(PERMISSIONS.playbackLock) && cameras.length > 0 ? (
          <Button variant="outlined" onClick={() => setIsLocking(true)}>
            Lock recordings
          </Button>
        ) : null}
      </Stack>
      {rows.length === 0 ? (
        <Alert severity="info">
          Nothing is locked. Use the lock on a recording, or in the timeline.
        </Alert>
      ) : (
        <TableContainer component={Paper} variant="outlined">
          <Table size="small" aria-label="Locked recordings">
            <TableHead>
              <TableRow>
                <TableCell>Camera</TableCell>
                <TableCell>Time</TableCell>
                <TableCell>Reason</TableCell>
                <TableCell>Locked</TableCell>
                <TableCell>Until</TableCell>
                <TableCell align="right">Space used</TableCell>
                {isAdmin ? <TableCell /> : null}
              </TableRow>
            </TableHead>
            <TableBody>
              {rows.map((lock) => (
                <TableRow key={lock.id} hover>
                  <TableCell>{lock.camera_name}</TableCell>
                  <TableCell>
                    {formatPeriod(lock.start_timestamp, lock.end_timestamp)}
                  </TableCell>
                  <TableCell sx={{ overflowWrap: "anywhere" }}>
                    {lock.reason}
                  </TableCell>
                  <TableCell>
                    {day(lock.created_at)}
                    {lock.locked_by ? ` by ${lock.locked_by}` : ""}
                  </TableCell>
                  <TableCell>
                    {lock.expires_at
                      ? day(lock.expires_at)
                      : "No end date"}
                  </TableCell>
                  <TableCell align="right">
                    {formatBytes(lock.size_bytes)}
                  </TableCell>
                  {isAdmin ? (
                    <TableCell align="right">
                      <Button size="small" onClick={() => setToUnlock(lock)}>
                        Unlock
                      </Button>
                    </TableCell>
                  ) : null}
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}
      {isLocking ? (
        <LockDialog
          cameras={cameras}
          canChooseCameras
          onClose={() => setIsLocking(false)}
        />
      ) : null}
      <ConfirmDeleteDialog
        open={toUnlock !== null}
        onClose={() => setToUnlock(null)}
        onConfirm={() => {
          if (!toUnlock) return;
          deleteLock.mutate(toUnlock, { onSettled: () => setToUnlock(null) });
        }}
        isPending={deleteLock.isPending}
        title="Unlock recordings"
        description={
          toUnlock
            ? `Unlock ${toUnlock.camera_name}, ${formatPeriod(
                toUnlock.start_timestamp,
                toUnlock.end_timestamp,
              )}? TNS may then delete it, at once if it is older than the limit.`
            : ""
        }
        confirmLabel="Unlock"
        confirmColor="warning"
      />
    </Container>
  );
}

export default LockedRecordings;
