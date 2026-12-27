import { useCallback, useEffect, useRef, useState } from "react";

import { createLimiter } from "lib/concurrency";
import {
  ConnectOptions,
  ConnectOutcome,
  ConnectTarget,
  connectCamera,
} from "lib/directCameras";

export const CONNECTIONS_IN_FLIGHT = 3;

/** Connect to many cameras, a few at a time, with a live status per camera. */
export function useConnectQueue() {
  const [outcomes, setOutcomes] = useState<Record<string, ConnectOutcome>>({});
  const [limiter] = useState(() => createLimiter(CONNECTIONS_IN_FLIGHT));
  // Bumped on unmount, so waiting cameras are not contacted after closing.
  const runRef = useRef(0);

  useEffect(
    () => () => {
      runRef.current += 1;
    },
    [],
  );

  const connect = useCallback(
    async (targets: ConnectTarget[], options?: ConnectOptions) => {
      const run = runRef.current;
      const update = (key: string, outcome: ConnectOutcome) => {
        if (runRef.current === run) {
          setOutcomes((previous) => ({ ...previous, [key]: outcome }));
        }
      };
      targets.forEach((target) => update(target.key, { status: "queued" }));
      await Promise.all(
        targets.map((target) =>
          limiter(async () => {
            if (runRef.current !== run) {
              return;
            }
            update(target.key, { status: "connecting" });
            update(target.key, await connectCamera(target, options));
          }),
        ),
      );
    },
    [limiter],
  );

  /** Treat a multi-channel device as one camera (e.g. a dual-lens model). */
  const accept = useCallback((key: string) => {
    setOutcomes((previous) =>
      previous[key]?.stream
        ? { ...previous, [key]: { ...previous[key], status: "ready" } }
        : previous,
    );
  }, []);

  const forget = useCallback((key: string) => {
    setOutcomes(({ [key]: _removed, ...rest }) => rest);
  }, []);

  return { outcomes, connect, accept, forget };
}
