import { Download } from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Container from "@mui/material/Container";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableContainer from "@mui/material/TableContainer";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";

import { ErrorMessage } from "components/error/ErrorMessage";
import { Loading } from "components/loading/Loading";
import { useTitle } from "hooks/UseTitle";
import {
  AUDIT_ACTIONS,
  AUDIT_RESULTS,
  type AuditEntry,
  type AuditFilters,
  useAuditLog,
  useAuditSettings,
  useAuditUsers,
  useExportAuditLog,
  useUpdateAuditSettings,
} from "lib/api/audit";
import { useCamerasAll } from "lib/api/cameras";
import { joinNames } from "lib/helpers/cameraNames";
import {
  getDayjs,
  getDayjsFromDateTimeString,
  getDisplayDateStringFromDayjs,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";

const PERIODS = [
  { value: "1", label: "Last 24 hours" },
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
  { value: "", label: "All" },
];
const KEEP_CHOICES = [
  { value: 90, label: "90 days" },
  { value: 365, label: "1 year" },
  { value: 0, label: "Forever" },
];
const ROLES: Record<string, string> = {
  admin: "Super Admin",
  write: "Live View + Playback",
  read: "Live View Only",
};
const RESULT_COLORS = {
  ok: "default",
  refused: "warning",
  failed: "error",
} as const;

function FilterField({
  label,
  value,
  onChange,
  options,
  any,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: Array<{ value: string; label: string }>;
  /** What the empty choice is called. */
  any?: string;
}) {
  return (
    <TextField
      select
      size="small"
      label={label}
      value={value}
      onChange={(event) => onChange(event.target.value)}
      sx={{ minWidth: 170 }}
      slotProps={{
        select: { displayEmpty: true },
        inputLabel: { shrink: true },
      }}
    >
      {any ? <MenuItem value="">{any}</MenuItem> : null}
      {options.map((option) => (
        <MenuItem key={option.value} value={option.value}>
          {option.label}
        </MenuItem>
      ))}
    </TextField>
  );
}

function EntryRow({ entry }: { entry: AuditEntry }) {
  const at = getDayjsFromDateTimeString(entry.created_at);
  return (
    <TableRow hover data-testid={`audit-${entry.id}`}>
      <TableCell sx={{ whiteSpace: "nowrap" }}>
        {getDisplayDateStringFromDayjs(at)}, {getTimeStringFromDayjs(at)}
      </TableCell>
      <TableCell>
        {entry.user_name ?? "Nobody signed in"}
        {entry.user_role ? (
          <Typography variant="body2" color="text.secondary">
            {ROLES[entry.user_role] ?? entry.user_role}
          </Typography>
        ) : null}
      </TableCell>
      <TableCell>
        {entry.description}
        {entry.target ? (
          <Typography
            variant="body2"
            color="text.secondary"
            sx={{ overflowWrap: "anywhere" }}
          >
            {entry.target}
          </Typography>
        ) : null}
      </TableCell>
      <TableCell>{joinNames(entry.cameras)}</TableCell>
      <TableCell sx={{ overflowWrap: "anywhere" }}>
        {entry.address}
        {entry.forwarded_for ? (
          <Typography variant="body2" color="text.secondary">
            {`a proxy says ${entry.forwarded_for}`}
          </Typography>
        ) : null}
      </TableCell>
      <TableCell>
        <Chip
          size="small"
          variant="outlined"
          label={AUDIT_RESULTS[entry.result] ?? entry.result}
          color={RESULT_COLORS[entry.result] ?? "default"}
        />
      </TableCell>
    </TableRow>
  );
}

/** Who did what. Nothing on this page can change or delete an entry. */
function ActivityLog() {
  useTitle("Activity Log");
  const [user, setUser] = useState("");
  const [action, setAction] = useState("");
  const [camera, setCamera] = useState("");
  const [result, setResult] = useState("");
  const [days, setDays] = useState("7");
  const filters = useMemo<AuditFilters>(
    () => ({
      user: user || undefined,
      action: action || undefined,
      camera: camera || undefined,
      result: result || undefined,
      // Whole minutes, so the page does not ask again all the time
      from: days
        ? getDayjs().subtract(Number(days), "day").startOf("minute").unix()
        : undefined,
    }),
    [user, action, camera, result, days],
  );
  const log = useAuditLog(filters);
  const users = useAuditUsers();
  const { combinedData } = useCamerasAll();
  const settings = useAuditSettings();
  const updateSettings = useUpdateAuditSettings();
  const exportLog = useExportAuditLog();
  const entries = log.data?.pages.flatMap((page) => page.entries) ?? [];

  if (log.isError) {
    return (
      <ErrorMessage
        text="Error loading the activity log"
        subtext={log.error.response?.data.error ?? log.error.message}
      />
    );
  }

  return (
    <Container
      maxWidth={false}
      sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 0.5 }}
    >
      <Typography variant="body2" sx={{ mb: 2 }}>
        Who signed in, watched or downloaded recordings, deleted something or
        changed a setting. Entries can not be changed or deleted here. Live view
        is not listed.
      </Typography>
      <Stack
        direction="row"
        spacing={1.5}
        useFlexGap
        sx={{ flexWrap: "wrap", alignItems: "center", mb: 2 }}
      >
        <FilterField
          label="Time"
          value={days}
          onChange={setDays}
          options={PERIODS}
        />
        <FilterField
          label="User"
          any="Everybody"
          value={user}
          onChange={setUser}
          options={(users.data ?? []).map((name) => ({
            value: name,
            label: name,
          }))}
        />
        <FilterField
          label="What"
          any="Everything"
          value={action}
          onChange={setAction}
          options={Object.entries(AUDIT_ACTIONS).map(([value, label]) => ({
            value,
            label,
          }))}
        />
        <FilterField
          label="Camera"
          any="All cameras"
          value={camera}
          onChange={setCamera}
          options={Object.values(combinedData).map(({ identifier, name }) => ({
            value: identifier,
            label: name,
          }))}
        />
        <FilterField
          label="Result"
          any="All results"
          value={result}
          onChange={setResult}
          options={Object.entries(AUDIT_RESULTS).map(([value, label]) => ({
            value,
            label,
          }))}
        />
        <Button
          variant="outlined"
          startIcon={<Download size={16} />}
          disabled={exportLog.isPending || entries.length === 0}
          onClick={() => exportLog.mutate(filters)}
        >
          Download list
        </Button>
        {settings.data ? (
          <TextField
            select
            size="small"
            label="Keep entries for"
            value={settings.data.keep_days}
            disabled={updateSettings.isPending}
            onChange={(event) =>
              updateSettings.mutate(Number(event.target.value))
            }
            sx={{ minWidth: 150, ml: { md: "auto" } }}
          >
            {KEEP_CHOICES.map((choice) => (
              <MenuItem key={choice.value} value={choice.value}>
                {choice.label}
              </MenuItem>
            ))}
          </TextField>
        ) : null}
      </Stack>
      {log.isLoading ? (
        <Loading text="Loading the activity log" fullScreen={false} />
      ) : entries.length === 0 ? (
        <Alert severity="info">Nothing was found for these filters.</Alert>
      ) : (
        <TableContainer component={Paper} variant="outlined">
          <Table size="small" aria-label="Activity log">
            <TableHead>
              <TableRow>
                <TableCell>Time</TableCell>
                <TableCell>User</TableCell>
                <TableCell>What</TableCell>
                <TableCell>Cameras</TableCell>
                <TableCell>Address</TableCell>
                <TableCell>Result</TableCell>
              </TableRow>
            </TableHead>
            <TableBody>
              {entries.map((entry) => (
                <EntryRow key={entry.id} entry={entry} />
              ))}
            </TableBody>
          </Table>
        </TableContainer>
      )}
      {log.hasNextPage ? (
        <Button
          sx={{ mt: 1.5 }}
          disabled={log.isFetchingNextPage}
          onClick={() => log.fetchNextPage()}
        >
          Show older entries
        </Button>
      ) : null}
    </Container>
  );
}

export default ActivityLog;
