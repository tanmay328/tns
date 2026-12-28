import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CHECK_EVERY_MS, HdBudget, SAFE_HD_UNITS, hdUnits } from "lib/hdBudget";

let budget: HdBudget;
let played: number;
/** Drops pictures once more tiles than this show HD. */
let capacity: number;

const plays = () => ({ total: played, dropped: 0 });

const shown = (count: number) =>
  Array.from({ length: count }, (_, i) => `t${i}`).filter((id) =>
    budget.isGranted(id),
  );

const drops = (count: number) => () => ({
  total: played,
  dropped: shown(count).length > capacity ? played * 0.5 : 0,
});

function addTiles(count: number, overrides: { units?: number } = {}) {
  for (let i = 0; i < count; i += 1) {
    budget.set(`t${i}`, {
      area: 1000 - i,
      units: 1,
      wanted: true,
      frames: drops(count),
      ...overrides,
    });
  }
}

function watch(seconds: number) {
  for (let passed = 0; passed < seconds * 1000; passed += CHECK_EVERY_MS) {
    played += 100;
    vi.advanceTimersByTime(CHECK_EVERY_MS);
  }
}

beforeEach(() => {
  vi.useFakeTimers();
  localStorage.clear();
  budget = new HdBudget();
  played = 100;
  capacity = Number.POSITIVE_INFINITY;
});

afterEach(() => vi.useRealTimers());

describe("HD tiles of a large grid", () => {
  it("starts with a few and adds more while everything plays", () => {
    addTiles(16);
    expect(shown(16)).toEqual(["t0", "t1", "t2", "t3"]);
    watch(60);
    expect(shown(16)).toHaveLength(16);
    expect(budget.isExhausted()).toBe(false);
  });

  it("takes HD from the smallest tiles and remembers the limit", () => {
    capacity = 9;
    addTiles(16);
    watch(120);
    const found = shown(16);
    expect(found.length).toBeGreaterThanOrEqual(SAFE_HD_UNITS);
    expect(found.length).toBeLessThanOrEqual(capacity);
    expect(found[0]).toBe("t0");
    expect(budget.isExhausted()).toBe(true);

    budget = new HdBudget();
    addTiles(16);
    watch(120);
    expect(shown(16)).toEqual(found);

    vi.advanceTimersByTime(8 * 24 * 60 * 60 * 1000);
    capacity = 16;
    budget = new HdBudget();
    addTiles(16);
    watch(60);
    expect(shown(16)).toHaveLength(16);
  });

  it("notices tiles that never get a picture", () => {
    for (let i = 0; i < 16; i += 1) {
      budget.set(`t${i}`, {
        area: 1000 - i,
        units: 1,
        wanted: true,
        frames: i < 8 ? plays : () => null,
      });
    }
    watch(120);
    expect(shown(16).length).toBeLessThanOrEqual(9);
  });

  it("does not blame the computer when all cameras stop", () => {
    addTiles(8);
    watch(60);
    expect(shown(8)).toHaveLength(8);
    vi.advanceTimersByTime(60_000);
    expect(shown(8)).toHaveLength(8);
    expect(localStorage).toHaveLength(0);
  });

  it("counts large pictures as more work", () => {
    expect(hdUnits(3840, 2160)).toBe(4);
    expect(hdUnits(0, 0)).toBe(1);
    addTiles(8, { units: hdUnits(3840, 2160) });
    expect(shown(8)).toEqual(["t0"]);
  });

  it("gives back what a removed tile used", () => {
    addTiles(5);
    expect(budget.isGranted("t4")).toBe(false);
    const changed = vi.fn();
    budget.subscribe(changed);
    budget.remove("t0");
    expect(budget.isGranted("t4")).toBe(true);
    expect(changed).toHaveBeenCalled();
    ["t1", "t2", "t3", "t4"].forEach((id) => budget.remove(id));
    expect(vi.getTimerCount()).toBe(0);
  });

  it("waits while the page is hidden", () => {
    addTiles(8);
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    watch(60);
    expect(shown(8)).toHaveLength(4);
    hidden.mockRestore();
  });
});
