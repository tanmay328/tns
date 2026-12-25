import { type RefObject, useEffect, useState } from "react";

import {
  type VideoObjectFit,
  chooseObjectFit,
} from "components/player/liveplayer/video-rtc.js";

// Same fill-or-fit rule the live <video-stream> applies, for still/MJPEG
// <img> tiles, so a fallback picture is never cropped where the video isn't.
export function useAdaptiveObjectFit(
  ref: RefObject<HTMLImageElement | null>,
): VideoObjectFit {
  const [fit, setFit] = useState<VideoObjectFit>("contain");

  useEffect(() => {
    const img = ref.current;
    if (!img) return undefined;
    const update = () =>
      setFit(
        chooseObjectFit(
          img.clientWidth,
          img.clientHeight,
          img.naturalWidth,
          img.naturalHeight,
        ),
      );
    update();
    img.addEventListener("load", update);
    const observer =
      typeof ResizeObserver === "undefined" ? null : new ResizeObserver(update);
    observer?.observe(img);
    return () => {
      img.removeEventListener("load", update);
      observer?.disconnect();
    };
  }, [ref]);

  return fit;
}
