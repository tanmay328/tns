import { fireEvent, screen } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { Blob as NodeBlob } from "node:buffer";
import { createHash } from "node:crypto";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { beforeEach, describe, expect, test } from "vitest";

import { checkFiles } from "lib/api/proof";
import { readZip } from "lib/zip";
import CheckFile from "pages/CheckFile";

const VIDEO = Buffer.from("video".repeat(2000));
const PROOF = {
  video: {
    name: "a.mp4",
    size: VIDEO.length,
    sha256: createHash("sha256").update(VIDEO).digest("hex"),
  },
  camera: "Gate",
  from: "2026-12-26T01:00:00+00:00",
  to: "2026-12-26T01:10:00+00:00",
  exported_at: "2026-12-26T02:00:00+00:00",
  exported_by: "anna",
  converted: false,
  gaps: [
    { from: "2026-12-26T01:05:00+00:00", to: "2026-12-26T01:06:00+00:00" },
  ],
};
const PROOF_TEXT = JSON.stringify({ proof: PROOF });

// The one of jsdom can not read its own content
const file = (name: string, content: Buffer) =>
  Object.assign(new NodeBlob([new Uint8Array(content)]), {
    name,
  }) as unknown as File;

function u16(value: number) {
  const data = Buffer.alloc(2);
  data.writeUInt16LE(value);
  return data;
}
function u32(value: number) {
  const data = Buffer.alloc(4);
  data.writeUInt32LE(value);
  return data;
}

/** Like the server writes them: not packed, and with sizes of 64 bits. */
function zip(entries: Array<[string, Buffer]>) {
  const files: Buffer[] = [];
  const directory: Buffer[] = [];
  let offset = 0;
  entries.forEach(([name, content]) => {
    const long = Buffer.alloc(8);
    long.writeBigUInt64LE(BigInt(content.length));
    const extra = Buffer.concat([u16(1), u16(16), long, long]);
    const full = u32(0xffffffff);
    const common = [u16(0), u16(0), u32(0), u32(0), full, full];
    const sizes = [u16(name.length), u16(extra.length)];
    const local = Buffer.concat([
      u32(0x04034b50),
      u16(45),
      ...common,
      ...sizes,
      Buffer.from(name),
      extra,
      content,
    ]);
    directory.push(
      Buffer.concat([
        u32(0x02014b50),
        u16(45),
        u16(45),
        ...common,
        ...sizes,
        u16(0),
        u16(0),
        u16(0),
        u32(0),
        u32(offset),
        Buffer.from(name),
        extra,
      ]),
    );
    files.push(local);
    offset += local.length;
  });
  const all = Buffer.concat(directory);
  const count = u16(entries.length);
  return Buffer.concat([
    ...files,
    all,
    u32(0x06054b50),
    u32(0),
    count,
    count,
    u32(all.length),
    u32(offset),
    u16(0),
  ]);
}

const DOWNLOAD = zip([
  ["a.mp4", VIDEO],
  ["proof.json", Buffer.from(PROOF_TEXT)],
  ["How to check this video.txt", Buffer.from("text")],
]);

let answer: Record<string, unknown>;

beforeEach(() => {
  answer = { verdict: "own", key: "AB CD", proof: PROOF };
  server.use(
    http.get(`${API_BASE_URL}/proof`, () =>
      HttpResponse.json({ key: "AB CD" }),
    ),
    http.post(`${API_BASE_URL}/proof/check`, async ({ request }) => {
      const { proof } = (await request.json()) as { proof: string };
      return HttpResponse.json(
        proof === PROOF_TEXT ? answer : { verdict: "no_proof" },
      );
    }),
  );
});

describe("readZip", () => {
  const names = async (content: Buffer) =>
    (await readZip(file("a.zip", content)))?.map(({ name }) => name) ?? null;

  test("reads the names and the content", async () => {
    expect(await names(DOWNLOAD)).toEqual([
      "a.mp4",
      "proof.json",
      "How to check this video.txt",
    ]);
    const entries = await readZip(file("a.zip", DOWNLOAD));
    const video = (await entries![0].open()) as Blob;
    expect(Buffer.from(await video.arrayBuffer()).equals(VIDEO)).toBe(true);
  });

  test("says no to everything else", async () => {
    expect(await names(Buffer.alloc(0))).toBeNull();
    expect(await names(VIDEO)).toBeNull();
    expect(await names(DOWNLOAD.subarray(0, 5000))).toBeNull();
    const broken = Buffer.from(DOWNLOAD);
    broken.writeUInt32LE(broken.length * 2, broken.length - 6);
    expect(await names(broken)).toBeNull();
  });
});

describe("checkFiles", () => {
  const check = (...files: File[]) => checkFiles(files, () => {});

  test("compares the video in the ZIP file", async () => {
    expect((await check(file("a.zip", DOWNLOAD))).verdict).toBe("own");
    const changed = Buffer.from(DOWNLOAD);
    changed[1000] = changed[1000] === 65 ? 66 : 65;
    expect((await check(file("a.zip", changed))).verdict).toBe("changed");
  });

  test("notices when something was cut off or added", async () => {
    const proof = file("proof.json", Buffer.from(PROOF_TEXT));
    const shorter = file("a.mp4", VIDEO.subarray(1));
    const longer = file("a.mp4", Buffer.concat([VIDEO, Buffer.from("x")]));
    expect((await check(proof, shorter)).verdict).toBe("changed");
    expect((await check(proof, longer)).verdict).toBe("changed");
  });

  test("keeps the verdict about another TNS", async () => {
    answer = { ...answer, verdict: "other" };
    expect((await check(file("a.zip", DOWNLOAD))).verdict).toBe("other");
  });

  test("takes the video and the proof on their own, in any order", async () => {
    const proof = file("proof.json", Buffer.from(PROOF_TEXT));
    const video = file("renamed.mp4", VIDEO);
    expect((await check(proof, video)).verdict).toBe("own");
    expect((await check(video, proof)).verdict).toBe("own");
    expect((await check(proof)).verdict).toBe("no_video");
  });

  test("does not find a proof in other files", async () => {
    expect((await check(file("a.mp4", VIDEO))).verdict).toBe("no_proof");
    const other = zip([["proof.json", Buffer.from("{}")]]);
    expect((await check(file("a.zip", other))).verdict).toBe("no_proof");
  });
});

describe("CheckFile", () => {
  test("shows what the proof says", async () => {
    renderWithContext(<CheckFile />);
    expect(await screen.findByText("AB CD")).toBeInTheDocument();
    fireEvent.change(screen.getByTestId("check-file-input"), {
      target: { files: [file("a.zip", DOWNLOAD)] },
    });
    expect(
      await screen.findByText("Unchanged, and exported by this TNS"),
    ).toBeInTheDocument();
    expect(screen.getByText("Gate")).toBeInTheDocument();
    expect(screen.getByText(/by anna/)).toBeInTheDocument();
    expect(screen.queryByText("None")).toBeNull();
  });

  test("shows no details of a changed video", async () => {
    answer = { verdict: "changed" };
    renderWithContext(<CheckFile />);
    fireEvent.change(screen.getByTestId("check-file-input"), {
      target: { files: [file("a.zip", DOWNLOAD)] },
    });
    expect(await screen.findByText("Changed")).toBeInTheDocument();
    expect(screen.queryByText("Gate")).toBeNull();
  });
});
