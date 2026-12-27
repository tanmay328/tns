export type Limiter = <T>(task: () => Promise<T>) => Promise<T>;

/** Run at most `limit` tasks at once; the rest wait in order. */
export function createLimiter(limit: number): Limiter {
  let active = 0;
  const waiting: Array<() => void> = [];

  return async (task) => {
    if (active >= limit) {
      await new Promise<void>((resolve) => {
        waiting.push(resolve);
      });
    } else {
      active += 1;
    }
    try {
      return await task();
    } finally {
      const next = waiting.shift();
      if (next) {
        // The finished task hands its slot straight to the next one.
        next();
      } else {
        active -= 1;
      }
    }
  };
}
