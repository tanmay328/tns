// Reads single files out of a ZIP file of any size, without loading all of it

const END = 0x06054b50;
const END_64 = 0x06064b50;
const END_64_LOCATOR = 0x07064b50;
const ENTRY = 0x02014b50;
const LOCAL = 0x04034b50;
const END_SIZE = 22;
const LOCATOR_SIZE = 20;
const MAX_COMMENT = 0xffff;
const MAX_DIRECTORY = 16 * 1024 * 1024;
const FULL_32 = 0xffffffff;

export interface ZipEntry {
  name: string;
  /** Reads the content in parts. */
  open: () => Promise<Blob | ReadableStream<Uint8Array>>;
}

const view = async (file: Blob, start: number, end: number) =>
  new DataView(await file.slice(start, end).arrayBuffer());

const big = (data: DataView, place: number) =>
  Number(data.getBigUint64(place, true));

async function findDirectory(file: Blob) {
  const from = Math.max(0, file.size - END_SIZE - MAX_COMMENT - LOCATOR_SIZE);
  const tail = await view(file, from, file.size);
  let place = tail.byteLength - END_SIZE;
  while (place >= 0 && tail.getUint32(place, true) !== END) {
    place -= 1;
  }
  if (place < 0) {
    return null;
  }
  const locator = place - LOCATOR_SIZE;
  if (locator >= 0 && tail.getUint32(locator, true) === END_64_LOCATOR) {
    const start = big(tail, locator + 8);
    const end = await view(file, start, start + 56);
    if (end.byteLength === 56 && end.getUint32(0, true) === END_64) {
      return { size: big(end, 40), offset: big(end, 48) };
    }
    return null;
  }
  return {
    size: tail.getUint32(place + 12, true),
    offset: tail.getUint32(place + 16, true),
  };
}

/** The files in a ZIP file, or null if it is not one, or is cut off. */
export async function readZip(file: Blob): Promise<ZipEntry[] | null> {
  try {
    const directory = await findDirectory(file);
    if (
      !directory ||
      directory.size > MAX_DIRECTORY ||
      directory.offset + directory.size > file.size
    ) {
      return null;
    }
    const data = await view(
      file,
      directory.offset,
      directory.offset + directory.size,
    );
    const entries: ZipEntry[] = [];
    let place = 0;
    while (place < data.byteLength) {
      if (data.getUint32(place, true) !== ENTRY) {
        return null;
      }
      const method = data.getUint16(place + 10, true);
      let packed = data.getUint32(place + 20, true);
      const size = data.getUint32(place + 24, true);
      const nameLength = data.getUint16(place + 28, true);
      const extraLength = data.getUint16(place + 30, true);
      let offset = data.getUint32(place + 42, true);
      const name = new TextDecoder().decode(
        new Uint8Array(data.buffer, place + 46, nameLength),
      );
      // Sizes of large files are in a list behind the name
      let extra = place + 46 + nameLength;
      const extraEnd = extra + extraLength;
      while (extra + 4 <= extraEnd) {
        const kind = data.getUint16(extra, true);
        let value = extra + 4;
        if (kind === 1) {
          if (size === FULL_32) {
            value += 8;
          }
          if (packed === FULL_32) {
            packed = big(data, value);
            value += 8;
          }
          if (offset === FULL_32) {
            offset = big(data, value);
          }
        }
        extra += 4 + data.getUint16(extra + 2, true);
      }
      const [start, length] = [offset, packed];
      entries.push({
        name,
        open: async () => {
          const local = await view(file, start, start + 30);
          if (local.byteLength < 30 || local.getUint32(0, true) !== LOCAL) {
            throw new Error("The ZIP file is damaged");
          }
          const content =
            start + 30 + local.getUint16(26, true) + local.getUint16(28, true);
          const blob = file.slice(content, content + length);
          if (method === 0) {
            return blob;
          }
          // Packed again by another program
          return blob
            .stream()
            .pipeThrough(
              new DecompressionStream("deflate-raw"),
            ) as ReadableStream<Uint8Array>;
        },
      });
      place = extraEnd + data.getUint16(place + 32, true);
    }
    return entries;
  } catch (error) {
    if (error instanceof RangeError) {
      return null;
    }
    throw error;
  }
}
