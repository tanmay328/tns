const IPV4_RE = /^(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?!$)|$)){4}$/;

export function isIpv4(value: string): boolean {
  return IPV4_RE.test(value);
}

function toNumber(address: string): number {
  return address
    .split(".")
    .reduce((total, part) => total * 256 + Number(part), 0);
}

function toAddress(value: number): string {
  return [24, 16, 8, 0]
    .map((shift) => Math.floor(value / 2 ** shift) % 256)
    .join(".");
}

/** Consecutive addresses from `start`, leaving out the `taken` ones. */
export function nextAddresses(
  start: string,
  count: number,
  taken: ReadonlySet<string>,
): string[] {
  if (!isIpv4(start)) {
    return [];
  }
  const found: string[] = [];
  const last = 2 ** 32 - 1;
  for (
    let value = toNumber(start);
    found.length < count && value <= last;
    value += 1
  ) {
    const address = toAddress(value);
    // .0 and .255 are network and broadcast addresses in the usual /24.
    if (!taken.has(address) && value % 256 !== 0 && value % 256 !== 255) {
      found.push(address);
    }
  }
  return found;
}
