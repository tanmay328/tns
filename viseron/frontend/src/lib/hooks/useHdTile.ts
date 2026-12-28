import {
  RefObject,
  useCallback,
  useEffect,
  useId,
  useState,
  useSyncExternalStore,
} from "react";

import { PlayedFrames, hdBudget, hdUnits } from "lib/hdBudget";

/** Usual size of a sub stream, until the real one is known. */
const USUAL_SUB_STREAM = { width: 704, height: 576 };
/** Not worth a switch for a few pixels, and not back again right after it. */
const TO_HD = 1.1;
const TO_SD = 0.9;

export interface StreamSize {
  width: number;
  height: number;
}

const subStreamSizes = new Map<string, StreamSize>();

interface HdTileOptions {
  cameraIdentifier: string;
  containerRef: RefObject<HTMLElement | null>;
  /** One of many tiles that can not all show HD. */
  competing: boolean;
  /** The user wants HD, whatever the size of the tile. */
  always: boolean;
  mainStream: StreamSize;
  frames: () => PlayedFrames | null;
}

/** Tell if a tile of a large grid shows HD: if it is large enough, and if there is
 * enough left of what this computer can decode. */
export function useHdTile({
  cameraIdentifier,
  containerRef,
  competing,
  always,
  mainStream,
  frames,
}: HdTileOptions) {
  const tileId = useId();
  const [subStream, setSubStream] = useState(
    () => subStreamSizes.get(cameraIdentifier) ?? USUAL_SUB_STREAM,
  );
  const units = hdUnits(mainStream.width, mainStream.height);

  const rememberSubStream = useCallback(
    (size: StreamSize) => {
      if (size.width > 0 && size.height > 0) {
        subStreamSizes.set(cameraIdentifier, size);
        setSubStream((previous) =>
          previous.width === size.width && previous.height === size.height
            ? previous
            : size,
        );
      }
    },
    [cameraIdentifier],
  );

  useEffect(() => {
    const element = containerRef.current;
    if (!competing || !element) {
      return undefined;
    }
    let larger = false;
    const update = () => {
      const { width, height } = element.getBoundingClientRect();
      const factor = (larger ? TO_SD : TO_HD) / (window.devicePixelRatio || 1);
      larger =
        width > subStream.width * factor || height > subStream.height * factor;
      hdBudget.set(tileId, {
        area: width * height,
        units,
        wanted: always || larger,
        frames,
      });
    };
    update();
    const observer =
      typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    observer?.observe(element);
    return () => {
      observer?.disconnect();
      hdBudget.remove(tileId);
    };
  }, [always, competing, containerRef, frames, subStream, tileId, units]);

  const granted = useSyncExternalStore(hdBudget.subscribe, () =>
    hdBudget.isGranted(tileId),
  );
  const exhausted = useSyncExternalStore(
    hdBudget.subscribe,
    hdBudget.isExhausted,
  );
  return { granted: competing && granted, exhausted, rememberSubStream };
}
