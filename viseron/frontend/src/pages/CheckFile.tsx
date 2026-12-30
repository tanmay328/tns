import { DocumentAdd } from "@carbon/icons-react";
import Alert, { type AlertColor } from "@mui/material/Alert";
import AlertTitle from "@mui/material/AlertTitle";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import LinearProgress from "@mui/material/LinearProgress";
import Paper from "@mui/material/Paper";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableRow from "@mui/material/TableRow";
import Typography from "@mui/material/Typography";
import { useMutation } from "@tanstack/react-query";
import { type DragEvent, useRef, useState } from "react";

import { useTitle } from "hooks/UseTitle";
import {
  type CheckResult,
  type ExportProof,
  type TnsVideoManifest,
  checkFiles,
  useProofKey,
} from "lib/api/proof";
import {
  getDayjsFromDateTimeString,
  getDisplayDateStringFromDayjs,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";
import * as types from "lib/types";

const VERDICTS: Record<
  CheckResult["verdict"],
  { severity: AlertColor; title: string; text: string }
> = {
  own: {
    severity: "success",
    title: "Unchanged, and exported by this TNS",
    text: "Neither the video nor its proof was changed since the export.",
  },
  other: {
    severity: "warning",
    title: "Unchanged, but not exported by this TNS",
    text: "The video fits its proof, but anybody with a TNS can sign a video. Ask where it was exported for the key code on this page there, and compare it with the one below.",
  },
  changed: {
    severity: "error",
    title: "Changed",
    text: "The video or its proof is not the one that was exported. The file may also be damaged or incomplete.",
  },
  no_proof: {
    severity: "info",
    title: "No proof found",
    text: "This says nothing about the video. Only TNS Video files and downloads with “Include proof” can be checked. Select the TNS Video file (.tnsv), the whole ZIP file, or the video together with proof.json. A ZIP file that is cut off has no readable proof either.",
  },
  no_video: {
    severity: "info",
    title: "The video is missing",
    text: "Select all videos together with proof.json.",
  },
};

const timeOf = (time: string) => {
  const at = getDayjsFromDateTimeString(time);
  return `${getDisplayDateStringFromDayjs(at)}, ${getTimeStringFromDayjs(at)}`;
};

const gapsText = (gaps: Array<{ from: string; to: string }>) =>
  gaps.length === 0
    ? "None"
    : gaps.map(({ from, to }) => `${timeOf(from)} to ${timeOf(to)}`).join("; ");

function tnsVideoRows(video: TnsVideoManifest, code: string) {
  const size =
    video.video.width && video.video.height
      ? `, ${video.video.width}x${video.video.height}`
      : "";
  return [
    ["File", "TNS Video, plays in TNS Player"],
    ["Camera", video.camera.name],
    ["From", timeOf(video.from)],
    ["To", timeOf(video.to)],
    [
      "Exported",
      timeOf(video.exported_at) +
        (video.exported_by ? ` by ${video.exported_by}` : ""),
    ],
    ["Video", `${(video.video.codec ?? "not known").toUpperCase()}${size}`],
    ["Locked", video.payload.encryption ? "With a password" : "No"],
    ["Missing parts", gapsText(video.gaps ?? [])],
    ["Key code", code],
  ];
}

function proofRows(proof: ExportProof, code: string) {
  return [
    ...(proof.videos
      ? [
          [
            "Videos",
            `${proof.videos.length} files, because the format changed: ${proof.videos
              .map(({ from, to }) => `${timeOf(from)} to ${timeOf(to)}`)
              .join("; ")}`,
          ],
        ]
      : []),
    ["Camera", proof.camera],
    ["From", timeOf(proof.from)],
    ["To", timeOf(proof.to)],
    [
      "Exported",
      timeOf(proof.exported_at) +
        (proof.exported_by ? ` by ${proof.exported_by}` : ""),
    ],
    [
      "Picture",
      proof.converted ? "Converted to H.264" : "As recorded, not converted",
    ],
    ["Missing parts", gapsText(proof.gaps)],
    ["Key code", code],
  ];
}

function DetailsTable({ rows }: { rows: string[][] }) {
  return (
    <Paper variant="outlined" sx={{ mt: 2, overflowX: "auto" }}>
      <Table size="small" aria-label="Proof">
        <TableBody>
          {rows.map(([label, value]) => (
            <TableRow key={label}>
              <TableCell component="th" sx={{ whiteSpace: "nowrap" }}>
                {label}
              </TableCell>
              <TableCell sx={{ overflowWrap: "anywhere", width: "100%" }}>
                {value}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </Paper>
  );
}

function ProofTable({ proof, code }: { proof: ExportProof; code: string }) {
  return <DetailsTable rows={proofRows(proof, code)} />;
}

/** Says if a download was changed since it was exported. */
function CheckFile() {
  useTitle("Check a File");
  const input = useRef<HTMLInputElement>(null);
  const [percent, setPercent] = useState(0);
  const [names, setNames] = useState("");
  const key = useProofKey();
  const check = useMutation<CheckResult, types.APIErrorResponse, File[]>({
    mutationFn: (files) => checkFiles(files, setPercent),
  });
  const start = (list: FileList | null) => {
    const files = Array.from(list ?? []);
    if (files.length === 0 || check.isPending) return;
    setPercent(0);
    setNames(files.map(({ name }) => name).join(", "));
    check.mutate(files);
  };
  const result = check.data;

  return (
    <Container maxWidth="md" sx={{ paddingY: 0.5 }}>
      <Typography variant="body2" sx={{ mb: 2 }}>
        Check if a TNS Video file, or a video that was downloaded with{" "}
        <b>Include proof</b>, was changed afterwards. This covers the time since
        the export, not what happened to the recording before. The video is not
        uploaded.
      </Typography>
      <Paper
        variant="outlined"
        onDragOver={(event: DragEvent) => event.preventDefault()}
        onDrop={(event: DragEvent) => {
          event.preventDefault();
          start(event.dataTransfer.files);
        }}
        sx={{ p: 4, textAlign: "center", borderStyle: "dashed" }}
      >
        <input
          ref={input}
          type="file"
          multiple
          hidden
          data-testid="check-file-input"
          onChange={(event) => {
            start(event.target.files);
            // The same file can be selected again
            event.target.value = "";
          }}
        />
        <Button
          variant="contained"
          startIcon={<DocumentAdd size={16} />}
          disabled={check.isPending}
          onClick={() => input.current?.click()}
        >
          Select the file
        </Button>
        <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
          The TNS Video file (.tnsv), the ZIP file, or the video and proof.json
          together. You can also drop them here.
        </Typography>
      </Paper>
      <Box sx={{ mt: 2 }} aria-live="polite">
        {names ? (
          <Typography variant="body2" sx={{ mb: 1, overflowWrap: "anywhere" }}>
            {names}
          </Typography>
        ) : null}
        {check.isPending ? (
          <LinearProgress
            variant="determinate"
            value={percent}
            aria-label="Checking the file"
          />
        ) : check.isError ? (
          <Alert severity="error">
            {`The file could not be checked: ${
              check.error.response?.data.error ?? check.error.message
            }`}
          </Alert>
        ) : result ? (
          <>
            <Alert severity={VERDICTS[result.verdict].severity}>
              <AlertTitle>{VERDICTS[result.verdict].title}</AlertTitle>
              {VERDICTS[result.verdict].text}
              {"files" in result && result.files ? (
                <Box sx={{ mt: 1, overflowWrap: "anywhere" }}>
                  {`This is about: ${result.files.join(", ")}`}
                </Box>
              ) : null}
            </Alert>
            {"proof" in result ? (
              <ProofTable proof={result.proof} code={result.key} />
            ) : null}
            {"tnsVideos" in result
              ? result.tnsVideos.map(({ name, key: code, manifest }) => (
                  <DetailsTable
                    key={name}
                    rows={tnsVideoRows(manifest, code)}
                  />
                ))
              : null}
          </>
        ) : null}
      </Box>
      {key.data ? (
        <Typography variant="body2" color="text.secondary" sx={{ mt: 3 }}>
          Key code of this TNS: <b>{key.data}</b>
        </Typography>
      ) : null}
    </Container>
  );
}

export default CheckFile;
