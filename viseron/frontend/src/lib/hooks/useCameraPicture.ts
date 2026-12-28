import { useEffect, useRef, useState } from "react";

import { BASE_PATH } from "lib/api/client";

/** When a picture that is not live was taken, in seconds since 1970. */
const TIME_HEADER = "X-Picture-Time";

export interface CameraPicture {
  url: string;
  /** null for a picture that is live. */
  takenAt: number | null;
}

interface CameraPictureOptions {
  cameraIdentifier: string;
  /** The picture can be seen, and there is one. */
  active: boolean;
  /** null: load it once. */
  refreshSeconds: number | null;
  getWidth: () => number | null;
}

/** Load the picture of a camera, again and again while it can be seen. */
export function useCameraPicture({
  cameraIdentifier,
  active,
  refreshSeconds,
  getWidth,
}: CameraPictureOptions): CameraPicture | null {
  const [picture, setPicture] = useState<CameraPicture | null>(null);
  const objectUrlRef = useRef<string | null>(null);
  const loadedOnceRef = useRef<string | null>(null);

  useEffect(
    () => () => {
      if (objectUrlRef.current) {
        URL.revokeObjectURL(objectUrlRef.current);
      }
    },
    [],
  );

  useEffect(() => {
    const once = refreshSeconds === null;
    if (!active || (once && loadedOnceRef.current === cameraIdentifier)) {
      return undefined;
    }
    const controller = new AbortController();
    let loading = false;

    const load = async () => {
      if (loading) {
        return;
      }
      loading = true;
      try {
        const width = getWidth();
        const response = await fetch(
          `${BASE_PATH}/api/v1/camera/${cameraIdentifier}/snapshot?rand=${Date.now()}${
            width ? `&width=${Math.trunc(width)}` : ""
          }`,
          { credentials: "include", signal: controller.signal },
        );
        const blob = response.ok ? await response.blob() : null;
        if (controller.signal.aborted) {
          return;
        }
        loadedOnceRef.current = cameraIdentifier;
        if (!blob?.size) {
          // A camera that is watched live keeps its last picture for a moment
          if (once) {
            setPicture(null);
          }
          return;
        }
        const previous = objectUrlRef.current;
        objectUrlRef.current = URL.createObjectURL(blob);
        const takenAt = response.headers.get(TIME_HEADER);
        setPicture({
          url: objectUrlRef.current,
          takenAt: takenAt ? Number(takenAt) : null,
        });
        if (previous) {
          URL.revokeObjectURL(previous);
        }
      } catch {
        // Not reachable right now; the next round tries again
      } finally {
        loading = false;
      }
    };

    load();
    const timer = once ? undefined : setInterval(load, refreshSeconds * 1000);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, [active, cameraIdentifier, getWidth, refreshSeconds]);

  return picture;
}
