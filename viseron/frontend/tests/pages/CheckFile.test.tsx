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

const PAYLOAD = Buffer.from("locked video".repeat(3000));
const MANIFEST = {
  camera: { identifier: "gate", name: "Gate" },
  from: "2026-12-26T01:00:00+00:00",
  to: "2026-12-26T01:10:00+00:00",
  exported_at: "2026-12-26T02:00:00+00:00",
  exported_by: "anna",
  gaps: [],
  video: { codec: "hevc", width: 1920, height: 1080 },
  payload: {
    size: PAYLOAD.length,
    sha256: createHash("sha256").update(PAYLOAD).digest("hex"),
    encryption: { cipher: "AES-256-GCM" },
  },
};

function tnsVideo(payload: Buffer) {
  const header = Buffer.from(JSON.stringify({ manifest: MANIFEST }));
  const prefix = Buffer.alloc(14);
  prefix.write("TNSVIDEO");
  prefix.writeUInt16BE(1, 8);
  prefix.writeUInt32BE(header.length, 10);
  return Buffer.concat([prefix, header, payload]);
}

const TNS_VIDEO = tnsVideo(PAYLOAD);

let answer: Record<string, unknown>;
let headersSent: Buffer[];

beforeEach(() => {
  answer = { verdict: "own", key: "AB CD", proof: PROOF };
  headersSent = [];
  server.use(
    http.get(`${API_BASE_URL}/proof`, () =>
      HttpResponse.json({ key: "AB CD" }),
    ),
    http.post(`${API_BASE_URL}/proof/check`, async ({ request }) => {
      const body = (await request.json()) as {
        proof?: string;
        tns_video_header?: string;
      };
      if (body.tns_video_header !== undefined) {
        const header = Buffer.from(body.tns_video_header, "base64");
        headersSent.push(header);
        return HttpResponse.json(
          header.subarray(0, 8).toString() === "TNSVIDEO"
            ? { verdict: answer.verdict, key: "AB CD", proof: MANIFEST }
            : { verdict: "no_proof" },
        );
      }
      const { proof } = body as { proof: string };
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

  test("checks every video if the format changed", async () => {
    const second = Buffer.from("sub stream".repeat(3000));
    const entry = (name: string, content: Buffer) => ({
      name,
      size: content.length,
      sha256: createHash("sha256").update(content).digest("hex"),
      from: PROOF.from,
      to: PROOF.to,
    });
    const { video: _one, ...rest } = PROOF;
    answer = {
      ...answer,
      proof: {
        ...rest,
        videos: [entry("1_HD.mp4", VIDEO), entry("2_SD.mp4", second)],
      },
    };
    const text: [string, Buffer] = ["proof.json", Buffer.from(PROOF_TEXT)];
    const readme: [string, Buffer] = ["How.txt", Buffer.from("text")];
    const pack = (...videos: Array<[string, Buffer]>) =>
      file("a.zip", zip([...videos, text, readme]));
    const both: Array<[string, Buffer]> = [
      ["1_HD.mp4", VIDEO],
      ["2_SD.mp4", second],
    ];
    const percents: number[] = [];
    const good = await checkFiles([pack(...both)], (x) => percents.push(x));
    expect(good.verdict).toBe("own");
    expect(percents.at(-1)).toBe(100);
    expect(percents).toEqual([...percents].sort((a, b) => a - b));

    expect(await check(pack(both[0]))).toEqual({
      verdict: "no_video",
      files: ["2_SD.mp4"],
    });
    const changed = Buffer.from(second);
    changed[5] ^= 1;
    expect(await check(pack(both[0], ["2_SD.mp4", changed]))).toEqual({
      verdict: "changed",
      files: ["2_SD.mp4"],
    });
    // Swapped names are a change as well
    expect(
      await check(pack(["1_HD.mp4", second], ["2_SD.mp4", VIDEO])),
    ).toEqual({ verdict: "changed", files: ["1_HD.mp4", "2_SD.mp4"] });
  });

  test("does not find a proof in other files", async () => {
    expect((await check(file("a.mp4", VIDEO))).verdict).toBe("no_proof");
    const other = zip([["proof.json", Buffer.from("{}")]]);
    expect((await check(file("a.zip", other))).verdict).toBe("no_proof");
  });
});

describe("checkFiles with TNS Video", () => {
  const check = (...files: File[]) => checkFiles(files, () => {});

  test("sends only the header and checks the rest itself", async () => {
    const result = await check(file("clip.tnsv", TNS_VIDEO));
    expect(result.verdict).toBe("own");
    expect(
      "tnsVideos" in result && result.tnsVideos[0].manifest.camera.name,
    ).toBe("Gate");
    expect(headersSent).toHaveLength(1);
    expect(headersSent[0].length).toBe(TNS_VIDEO.length - PAYLOAD.length);
  });

  test("finds a changed, shorter or longer video without the password", async () => {
    const changed = Buffer.from(TNS_VIDEO);
    changed[changed.length - 10] ^= 1;
    expect((await check(file("clip.tnsv", changed))).verdict).toBe("changed");
    const shorter = TNS_VIDEO.subarray(0, TNS_VIDEO.length - 1);
    expect((await check(file("clip.tnsv", shorter))).verdict).toBe("changed");
    const longer = Buffer.concat([TNS_VIDEO, Buffer.from("x")]);
    expect((await check(file("clip.tnsv", longer))).verdict).toBe("changed");
  });

  test("finds it in the ZIP file with TNS Player, also when renamed", async () => {
    const download = zip([
      ["clip.tnsv", TNS_VIDEO],
      ["TNS Player/TNS Player.exe", Buffer.from("program")],
      ["How to play this video.txt", Buffer.from("text")],
    ]);
    expect((await check(file("export.zip", download))).verdict).toBe("own");
    expect((await check(file("renamed.bin", TNS_VIDEO))).verdict).toBe("own");
  });

  test("keeps the verdict about another TNS", async () => {
    answer = { ...answer, verdict: "other" };
    expect((await check(file("clip.tnsv", TNS_VIDEO))).verdict).toBe("other");
  });
});

describe("checkFiles with several TNS Videos", () => {
  const check = (...files: File[]) => checkFiles(files, () => {});

  test("checks all of them, in a ZIP file or on their own", async () => {
    const changed = Buffer.from(TNS_VIDEO);
    changed[changed.length - 10] ^= 1;
    const download = (second: Buffer) =>
      file(
        "export.zip",
        zip([
          ["1_HD.tnsv", TNS_VIDEO],
          ["2_SD.tnsv", second],
        ]),
      );
    const good = await check(download(TNS_VIDEO));
    expect(good.verdict).toBe("own");
    expect(
      "tnsVideos" in good && good.tnsVideos.map(({ name }) => name),
    ).toEqual(["1_HD.tnsv", "2_SD.tnsv"]);
    const bad = { verdict: "changed", files: ["2_SD.tnsv"] };
    expect(await check(download(changed))).toEqual(bad);
    expect(
      await check(file("1_HD.tnsv", TNS_VIDEO), file("2_SD.tnsv", changed)),
    ).toEqual(bad);
  });
});

describe("CheckFile", () => {
  test("names the file that was changed", async () => {
    const changed = Buffer.from(TNS_VIDEO);
    changed[changed.length - 10] ^= 1;
    renderWithContext(<CheckFile />);
    fireEvent.change(screen.getByTestId("check-file-input"), {
      target: {
        files: [file("1_HD.tnsv", TNS_VIDEO), file("2_SD.tnsv", changed)],
      },
    });
    expect(
      await screen.findByText("This is about: 2_SD.tnsv"),
    ).toBeInTheDocument();
  });

  test("shows what a TNS Video file says", async () => {
    renderWithContext(<CheckFile />);
    fireEvent.change(screen.getByTestId("check-file-input"), {
      target: { files: [file("clip.tnsv", TNS_VIDEO)] },
    });
    expect(
      await screen.findByText("Unchanged, and exported by this TNS"),
    ).toBeInTheDocument();
    expect(
      screen.getByText("TNS Video, plays in TNS Player"),
    ).toBeInTheDocument();
    expect(screen.getByText("HEVC, 1920x1080")).toBeInTheDocument();
    expect(screen.getByText("With a password")).toBeInTheDocument();
  });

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
