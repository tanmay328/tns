import { Suspense, lazy } from "react";

import type { PlayableRecording } from "components/player/hlsplayer/HlsVodPlayer";
import VideoPlayerPlaceholder from "components/player/videoplayer/VideoPlayerPlaceholder";
import { objHasValues } from "lib/helpers";
import * as types from "lib/types";

const HlsVodPlayer = lazy(
  () => import("components/player/hlsplayer/HlsVodPlayer"),
);

export function getVideoElement(
  camera: types.Camera | types.FailedCamera,
  recording: PlayableRecording | null | undefined,
) {
  if (!objHasValues(recording) || !recording) {
    return (
      <VideoPlayerPlaceholder
        aspectRatio={camera.mainstream.width / camera.mainstream.height}
      />
    );
  }

  return (
    <Suspense
      fallback={
        <VideoPlayerPlaceholder
          aspectRatio={camera.mainstream.width / camera.mainstream.height}
        />
      }
    >
      <HlsVodPlayer
        key={recording.id}
        camera={camera}
        recording={recording}
        loop
        poster={
          "thumbnail_ready" in recording && recording.thumbnail_ready === false
            ? undefined
            : `${recording.thumbnail_path}`
        }
      />
    </Suspense>
  );
}
