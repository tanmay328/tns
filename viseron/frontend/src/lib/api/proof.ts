import { useQuery } from "@tanstack/react-query";
import { createSHA256 } from "hash-wasm";

import { viseronAPI } from "lib/api/client";
import * as types from "lib/types";
import { readZip } from "lib/zip";

const PROOF_NAME = "proof.json";
const MAX_PROOF = 1024 * 1024;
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

/**
 * own: unchanged, and signed by this TNS. other: unchanged, but signed by somebody
 * else. no_video: there is a proof, but not the video it is about.
 */
export type CheckResult =
  | { verdict: "own" | "other"; key: string; proof: ExportProof }
  | { verdict: "changed" | "no_proof" | "no_video" };

export const useProofKey = () =>
  useQuery<string, types.APIErrorResponse>({
    queryKey: ["proof", "key"],
    queryFn: async () => {
      const response = await viseronAPI.get<{ key: string }>("/proof");
      return response.data.key;
    },
  });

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

/** Checks a ZIP file with proof, or a video together with its proof.json. */
export async function checkFiles(
  files: File[],
  onProgress: (percent: number) => void,
): Promise<CheckResult> {
  const found = await findParts(files);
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
