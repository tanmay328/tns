/**
 * How many tiles of a large grid may show HD.
 *
 * Browsers do not tell how many videos they can decode, and it differs by computer:
 * one graphics chip plays 25 HD tiles, another stops at 8. So TNS starts with a few,
 * adds more while everything plays cleanly, and takes HD back from the smallest tiles
 * when pictures are dropped. What it found out is remembered for this browser.
 */

/** HD tiles that every computer can handle. One unit is a 1920x1080 picture. */
export const SAFE_HD_UNITS = 4;
export const CHECK_EVERY_MS = 5000;
const UNITS_PER_STEP = 4;
const CHECKS_BEFORE_CHANGE = 2;
const MAX_DROPPED_SHARE = 0.1;
/** One tile without a picture is a camera problem, several at once are ours. */
const EMPTY_TILES = 2;
const EMPTY_SHARE = 0.25;
/** A stream may take this long to show its first picture. */
const START_TIME_MS = 20000;
const REMEMBER_MS = 7 * 24 * 60 * 60 * 1000;
const STORAGE_KEY = "tns-hd-budget";
const FULL_HD_PIXELS = 1920 * 1080;

export interface PlayedFrames {
  total: number;
  dropped: number;
}

export interface HdTile {
  /** Size on the screen; larger tiles get HD first. */
  area: number;
  /** How much work the main stream is, see hdUnits. */
  units: number;
  /** HD looks better on this tile, or the user wants it. */
  wanted: boolean;
  /** Pictures of the main stream so far, null while there are none. */
  frames: () => PlayedFrames | null;
}

interface Granted {
  since: number;
  last: PlayedFrames | null;
}

export function hdUnits(width: number, height: number): number {
  return Math.max(0.5, (width * height || FULL_HD_PIXELS) / FULL_HD_PIXELS);
}

function readLimit(now: number): number | null {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null");
    return typeof saved?.units === "number" && now - saved.at < REMEMBER_MS
      ? Math.max(SAFE_HD_UNITS, saved.units)
      : null;
  } catch {
    return null;
  }
}

export class HdBudget {
  private readonly tiles = new Map<string, HdTile>();

  private readonly granted = new Map<string, Granted>();

  private readonly listeners = new Set<() => void>();

  private allowed = SAFE_HD_UNITS;

  /** Known to be too much above this, null if never reached. */
  private limit: number | null;

  private good = 0;

  private bad = 0;

  private timer: ReturnType<typeof setInterval> | undefined;

  constructor(private readonly now: () => number = Date.now) {
    this.limit = readLimit(now());
  }

  readonly subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  isGranted(id: string): boolean {
    return this.granted.has(id);
  }

  /** Tiles that want HD have to do without it, and that will not change. */
  readonly isExhausted = (): boolean =>
    this.limit !== null &&
    this.allowed >= this.limit &&
    this.wanting().length > this.granted.size;

  set(id: string, tile: HdTile): void {
    this.tiles.set(id, tile);
    this.distribute();
  }

  remove(id: string): void {
    if (this.tiles.delete(id)) {
      this.distribute();
    }
  }

  /** Judge how the HD tiles played since the last check. */
  check(): void {
    if (document.hidden) {
      // Browsers decode less for a page nobody sees
      this.granted.forEach((grant) => {
        grant.last = null;
      });
      return;
    }
    let total = 0;
    let dropped = 0;
    let empty = 0;
    let starting = 0;
    this.granted.forEach((grant, id) => {
      const frames = this.tiles.get(id)?.frames() ?? null;
      const { last } = grant;
      grant.last = frames;
      if (frames && last && frames.total >= last.total) {
        // One that stands still waits for its camera, that is no reason for less HD
        total += frames.total - last.total;
        dropped += frames.dropped - last.dropped;
      } else if (frames || this.now() - grant.since < START_TIME_MS) {
        starting += 1;
      } else {
        empty += 1;
      }
    });
    // Too many decoders: some tiles play, others never get a picture
    const outOfDecoders =
      total > 0 &&
      empty >= Math.max(EMPTY_TILES, this.granted.size * EMPTY_SHARE);
    if (dropped > total * MAX_DROPPED_SHARE || outOfDecoders) {
      this.good = 0;
      this.bad += 1;
      if (this.bad >= CHECKS_BEFORE_CHANGE) {
        this.shrink();
      }
    } else if (starting === 0 && total > 0) {
      this.bad = 0;
      this.good += 1;
      if (this.good >= CHECKS_BEFORE_CHANGE) {
        this.grow();
      }
    }
  }

  private wanting(): Array<[string, HdTile]> {
    return Array.from(this.tiles).filter(([, tile]) => tile.wanted);
  }

  private shrink(): void {
    const used = Array.from(this.granted.keys()).reduce(
      (sum, id) => sum + (this.tiles.get(id)?.units ?? 0),
      0,
    );
    this.bad = 0;
    this.allowed = Math.max(SAFE_HD_UNITS, Math.floor(used * 0.75));
    this.limit = this.allowed;
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({ units: this.limit, at: this.now() }),
      );
    } catch {
      // Then it is found out again next time
    }
    this.distribute();
  }

  private grow(): void {
    this.good = 0;
    if (this.wanting().length > this.granted.size) {
      this.allowed = Math.min(
        this.allowed + UNITS_PER_STEP,
        this.limit ?? Number.POSITIVE_INFINITY,
      );
      this.distribute();
    }
  }

  private distribute(): void {
    const wanting = this.wanting().sort(([, a], [, b]) => b.area - a.area);
    let left = this.allowed;
    const chosen = new Set<string>();
    wanting.forEach(([id, { units }]) => {
      if (units <= left) {
        left -= units;
        chosen.add(id);
      }
    });
    const before = this.granted.size;
    let changed = false;
    this.granted.forEach((_grant, id) => {
      if (!chosen.has(id)) {
        this.granted.delete(id);
        changed = true;
      }
    });
    chosen.forEach((id) => {
      if (!this.granted.has(id)) {
        this.granted.set(id, { since: this.now(), last: null });
        changed = true;
      }
    });
    if (this.granted.size > 0 && before === 0) {
      this.timer = setInterval(() => this.check(), CHECK_EVERY_MS);
    } else if (this.granted.size === 0) {
      clearInterval(this.timer);
    }
    if (changed) {
      this.listeners.forEach((listener) => listener());
    }
  }
}

export const hdBudget = new HdBudget();
