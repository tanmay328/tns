import { useQuery } from "@tanstack/react-query";
import { createSHA256 } from "hash-wasm";

import { viseronAPI } from "lib/api/client";
import * as types from "lib/types";
import { readZip } from "lib/zip";

const PROOF_NAME = "proof.json";
const MAX_PROOF = 1024 * 1024;
// TNS Video: "TNSVIDEO", version (2 bytes), header length (4 bytes), header, video
const TNS_VIDEO_MAGIC = "TNSVIDEO";
const TNS_VIDEO_PREFIX = 14;
const MAX_TNS_VIDEO_HEADER = 4 * 1024 * 1024;
// Small enough that the page keeps reacting between two of them
const PART = 4 * 1024 * 1024;

export interface ExportProof {
  video: { name: string; size: number; sha256: string };
  camera: string;
  from: string;
  to: string;
  exported_at: string;
  exported_by: string | null;
  converted: boolean;
  gaps: Array<{ from: string; to: string }>;
}

export interface TnsVideoManifest {
  camera: { identifier?: string; name: string };
  from: string;
  to: string;
  exported_at: string;
  exported_by: string | null;
  converted?: boolean;
  gaps: Array<{ from: string; to: string }>;
  video: { codec?: string; width?: number; height?: number };
  payload: { size: number; sha256: string; encryption: object | null };
}

/**
 * own: unchanged, and signed by this TNS. other: unchanged, but signed by somebody
 * else. no_video: there is a proof, but not the video it is about.
 */
export type CheckResult =
  | { verdict: "own" | "other"; key: string; proof: ExportProof }
  | { verdict: "own" | "other"; key: string; tnsVideo: TnsVideoManifest }
  | { verdict: "changed" | "no_proof" | "no_video" };

interface ProofInfo {
  key: string;
  /** If a TNS Player is installed that exports can include. */
  player_available?: boolean;
}

const useProofInfo = <T>(select: (info: ProofInfo) => T) =>
  useQuery<ProofInfo, types.APIErrorResponse, T>({
    queryKey: ["proof", "info"],
    queryFn: async () => (await viseronAPI.get<ProofInfo>("/proof")).data,
    select,
  });

export const useProofKey = () => useProofInfo((info) => info.key);

export const usePlayerAvailable = () =>
  useProofInfo((info) => Boolean(info.player_available));

type Content = Blob | ReadableStream<Uint8Array>;

const isBlob = (content: Content): content is Blob => "slice" in content;

/** Gives the content in parts, so a file of many gigabytes needs little memory. */
async function* partsOf(content: Content): AsyncGenerator<Blob> {
  if (isBlob(content)) {
    for (let start = 0; start < content.size; start += PART) {
      yield content.slice(start, start + PART);
    }
    return;
  }
  const reader = content.getReader();
  let waiting: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    // eslint-disable-next-line no-await-in-loop
    const { done, value } = await reader.read();
    if (value) {
      waiting.push(value);
      size += value.byteLength;
    }
    if (size >= PART || (done && size > 0)) {
      yield new Blob(waiting as BlobPart[]);
      waiting = [];
      size = 0;
    }
    if (done) {
      return;
    }
  }
}

async function findParts(files: File[]) {
  const all = files.map((file) => ({
    name: file.name,
    open: async (): Promise<Content> => file,
  }));
  if (files.length !== 1) {
    return all;
  }
  return (await readZip(files[0])) ?? all;
}

async function readText(content: Content): Promise<string | null> {
  const texts: string[] = [];
  let size = 0;
  for await (const part of partsOf(content)) {
    size += part.size;
    if (size > MAX_PROOF) {
      return null;
    }
    texts.push(await part.text());
  }
  return texts.join("");
}

function toBase64(bytes: Uint8Array): string {
  let text = "";
  for (let start = 0; start < bytes.length; start += 0x8000) {
    text += String.fromCharCode(...bytes.subarray(start, start + 0x8000));
  }
  return btoa(text);
}

/** Hashes a part of a file; null when the file is shorter. */
async function hashRange(
  file: Blob,
  start: number,
  size: number,
  onProgress: (percent: number) => void,
): Promise<string | null> {
  const hash = await createSHA256();
  let done = 0;
  for await (const part of partsOf(file.slice(start, start + size))) {
    hash.update(new Uint8Array(await part.arrayBuffer()));
    done += part.size;
    onProgress(size ? Math.floor((100 * done) / size) : 100);
  }
  return done === size ? hash.digest("hex") : null;
}

async function isTnsVideo(file: Blob): Promise<boolean> {
  const start = new Uint8Array(
    await file.slice(0, TNS_VIDEO_MAGIC.length).arrayBuffer(),
  );
  return String.fromCharCode(...start) === TNS_VIDEO_MAGIC;
}

/**
 * Checks a TNS Video file: TNS checks the signature of its header, and the page
 * compares the stored video with its fingerprint. Needs no password.
 */
async function checkTnsVideo(
  file: Blob,
  onProgress: (percent: number) => void,
): Promise<CheckResult> {
  const prefix = new DataView(
    await file.slice(0, TNS_VIDEO_PREFIX).arrayBuffer(),
  );
  if (prefix.byteLength < TNS_VIDEO_PREFIX) {
    return { verdict: "no_proof" };
  }
  const length = prefix.getUint32(10);
  if (length > MAX_TNS_VIDEO_HEADER) {
    return { verdict: "no_proof" };
  }
  const end = TNS_VIDEO_PREFIX + length;
  const header = new Uint8Array(await file.slice(0, end).arrayBuffer());
  const { data: checked } = await viseronAPI.post<
    | { verdict: "own" | "other"; key: string; proof: TnsVideoManifest }
    | { verdict: "changed" | "no_proof" }
  >("/proof/check", { tns_video_header: toBase64(header) });
  if (!("proof" in checked)) {
    return checked;
  }
  const { size, sha256 } = checked.proof.payload;
  if (file.size !== end + size) {
    return { verdict: "changed" };
  }
  const found = await hashRange(file, end, size, onProgress);
  return found === sha256
    ? { verdict: checked.verdict, key: checked.key, tnsVideo: checked.proof }
    : { verdict: "changed" };
}

/**
 * Checks a TNS Video file, a ZIP file with proof, or a video together with its
 * proof.json.
 */
export async function checkFiles(
  files: File[],
  onProgress: (percent: number) => void,
): Promise<CheckResult> {
  const tnsVideo = await (async () => {
    for (const candidate of files) {
      // eslint-disable-next-line no-await-in-loop
      if (await isTnsVideo(candidate)) return candidate;
    }
    return null;
  })();
  if (tnsVideo) {
    return checkTnsVideo(tnsVideo, onProgress);
  }
  const found = await findParts(files);
  // An export with TNS Player is a ZIP file around the TNS Video file
  const inside = found.find(({ name }) => name.toLowerCase().endsWith(".tnsv"));
  if (inside) {
    const content = await inside.open();
    if (isBlob(content) && (await isTnsVideo(content))) {
      return checkTnsVideo(content, onProgress);
    }
  }
  const isProof = (name: string) =>
    name.toLowerCase().endsWith(".json") ||
    name.toLowerCase().endsWith(PROOF_NAME);
  const proofFile = found.find(({ name }) => isProof(name));
  if (!proofFile) {
    return { verdict: "no_proof" };
  }
  const proof = await readText(await proofFile.open());
  if (proof === null) {
    return { verdict: "no_proof" };
  }
  const { data: checked } = await viseronAPI.post<CheckResult>("/proof/check", {
    proof,
  });
  if (!("proof" in checked)) {
    return checked;
  }
  const { name, size, sha256 } = checked.proof.video;
  const others = found.filter(({ name: other }) => !isProof(other));
  const video =
    others.find((other) => other.name === name) ??
    others.find((other) => !other.name.toLowerCase().endsWith(".txt"));
  if (!video) {
    return { verdict: "no_video" };
  }
  // The browser itself only does this on secure pages, and for a whole file at once
  const hash = await createSHA256();
  let done = 0;
  for await (const part of partsOf(await video.open())) {
    hash.update(new Uint8Array(await part.arrayBuffer()));
    done += part.size;
    if (done > size) {
      break;
    }
    onProgress(Math.floor((100 * done) / size));
  }
  return done === size && hash.digest("hex") === sha256
    ? checked
    : { verdict: "changed" };
}
