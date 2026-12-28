import { describe, expect, it } from "vitest";

import { RecordingSpace } from "lib/api/recording";
import {
  describeSpace,
  estimateSpace,
  kbpsToBytesPerDay,
} from "lib/recordingSpace";

const DAY_AT_2000 = kbpsToBytesPerDay(2000);

const space: RecordingSpace = {
  path: "D:\\recordings\\",
  usable_bytes: 100 * DAY_AT_2000,
  bytes_per_day: {},
  typical_bytes_per_day: null,
  keep_days: 7,
  size_limit_bytes: null,
  deletes_oldest: false,
};

const text = (data: RecordingSpace, bitrates: Array<number | null>) =>
  describeSpace(data, estimateSpace(data, bitrates), bitrates.length);

describe("space for 24/7 recordings", () => {
  it("adds up new and existing cameras", () => {
    const estimate = estimateSpace(
      { ...space, bytes_per_day: { gate: 3 * DAY_AT_2000 } },
      [2000, 4000],
    );
    expect(estimate.newPerDay).toBe(3 * DAY_AT_2000);
    expect(estimate.days).toBeCloseTo(100 / 6);
    expect(estimate.enough).toBe(true);
  });

  it("takes what other cameras need where nothing is known", () => {
    const estimate = estimateSpace(
      {
        ...space,
        bytes_per_day: { gate: null },
        typical_bytes_per_day: DAY_AT_2000,
      },
      [null],
    );
    expect(estimate.newPerDay).toBe(DAY_AT_2000);
    expect(estimate.days).toBeCloseTo(50);
  });

  it("says what happens when the space is not enough", () => {
    const small = { ...space, usable_bytes: 3 * DAY_AT_2000 };
    expect(text(small, [2000])).toMatch(/^This camera needs about .* a day/);
    expect(text(small, [2000])).toMatch(/for about 3 days in D:/);
    expect(text(small, [2000])).toMatch(/drive is full/);
    expect(text({ ...small, deletes_oldest: true }, [2000])).toMatch(
      /deletes the oldest/,
    );
    expect(text(small, Array(16).fill(2000))).toMatch(
      /^These 16 cameras need .* about 4 hours/,
    );
    expect(text({ ...small, usable_bytes: 0 }, [2000])).toMatch(
      /less than an hour in D:/,
    );
  });

  it("respects a size limit for recordings", () => {
    const limited = { ...space, size_limit_bytes: 2 * DAY_AT_2000 };
    expect(estimateSpace(limited, [2000]).days).toBeCloseTo(2);
  });
});
