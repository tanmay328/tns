import { LockedFilled, Unlocked } from "@carbon/icons-react";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import { useState } from "react";
import { Link } from "react-router-dom";

import { LockDialog } from "components/recording/LockDialog";
import { usePermissions } from "hooks/usePermissions";
import { type RecordingLock, findLock, useLocks } from "lib/api/locks";
import {
  getDayjsFromDateTimeString,
  getDisplayDateStringFromDayjs,
} from "lib/helpers/dates";
import { PERMISSIONS } from "lib/permissions";

export function describeLock(lock: RecordingLock): string {
  const who = lock.locked_by ? ` by ${lock.locked_by}` : "";
  const until = lock.expires_at
    ? ` (until ${getDisplayDateStringFromDayjs(
        getDayjsFromDateTimeString(lock.expires_at),
      )})`
    : "";
  return `Locked${who}: ${lock.reason}${until}`;
}

/** The lock that touches a recording, so it can not be deleted. */
export function useRecordingLock(
  camera_identifier: string,
  start: number,
  end: number,
): RecordingLock | undefined {
  const { can } = usePermissions();
  const locks = useLocks(can(PERMISSIONS.playbackView));
  return findLock(locks.data?.locks, camera_identifier, start, end);
}

interface LockButtonProps {
  camera: { identifier: string; name: string };
  /** Seconds since 1970. */
  start: number;
  end: number;
  lock: RecordingLock | undefined;
}

/** Shows that a recording is locked, or locks it. */
export function LockButton({ camera, start, end, lock }: LockButtonProps) {
  const { can } = usePermissions();
  const [open, setOpen] = useState(false);

  if (lock) {
    return (
      <Tooltip title={describeLock(lock)}>
        <IconButton
          component={Link}
          to="/locked-recordings"
          color="warning"
          aria-label={describeLock(lock)}
        >
          <LockedFilled size={20} />
        </IconButton>
      </Tooltip>
    );
  }
  if (!can(PERMISSIONS.playbackLock)) {
    return null;
  }
  return (
    <>
      <Tooltip title="Lock, so it is not deleted">
        <IconButton
          onClick={() => setOpen(true)}
          aria-label="Lock, so it is not deleted"
        >
          <Unlocked size={20} />
        </IconButton>
      </Tooltip>
      {open ? (
        <LockDialog
          cameras={[camera]}
          period={{ start, end }}
          onClose={() => setOpen(false)}
        />
      ) : null}
    </>
  );
}
