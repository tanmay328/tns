/**
 * Cap concurrent MSE MediaSource sessions in multi-camera Live grids.
 * Chrome shares a small D3D11 decoder budget with FFmpeg d3d11va readers.
 */

export const LIVE_MSE_POOL_MAX = 8;

/** @type {Set<object>} */
const holders = new Set();
/** @type {{ owner: object, resolve: (ok: boolean) => void }[]} */
const waiters = [];

export function liveMsePoolActiveCount() {
  return holders.size;
}

export function liveMsePoolWaitingCount() {
  return waiters.length;
}

/**
 * @param {object} owner
 * @return {Promise<boolean>}
 */
export function acquireLiveMseSlot(owner) {
  return new Promise((resolve) => {
    if (holders.has(owner)) {
      resolve(true);
      return;
    }
    if (holders.size < LIVE_MSE_POOL_MAX) {
      holders.add(owner);
      resolve(true);
      return;
    }
    waiters.push({ owner, resolve });
  });
}

/**
 * @param {object} owner
 */
export function releaseLiveMseSlot(owner) {
  const waiterIdx = waiters.findIndex((w) => w.owner === owner);
  if (waiterIdx >= 0) {
    waiters.splice(waiterIdx, 1);
  }
  if (!holders.delete(owner)) {
    return;
  }
  while (waiters.length > 0 && holders.size < LIVE_MSE_POOL_MAX) {
    const next = waiters.shift();
    if (!next) {
      break;
    }
    holders.add(next.owner);
    next.resolve(true);
  }
}

export function resetLiveMsePoolForTests() {
  holders.clear();
  waiters.splice(0, waiters.length);
}
