export const SUBSTREAM_SUFFIX = "__sub";

export type LiveStreamQualityMode = "auto" | "main" | "sub";
export type LiveStreamTier = "main" | "sub";

export function makeSubstreamId(cameraIdentifier: string): string {
  return `${cameraIdentifier}${SUBSTREAM_SUFFIX}`;
}

const SUBTYPE_ZERO_RE = /([?&]subtype=)0(?=$|&)/i;
const HIKVISION_MAIN_RE =
  /^(\/Streaming\/Channels\/(?:\d*?[1-9]\d*|\{[a-z0-9_:]+\})0)1(?=$|[/?])/i;
const UNIVIEW_MAIN_RE =
  /^(\/unicast\/c(?:\d+|\{[a-z0-9_:]+\})\/s)0(\/live.*)$/i;
const UNIVIEW_MEDIA_RE = /^(\/media\/video)1(?=$|[/?])/i;
const TVT_STREAMTYPE_RE = /([?&]streamType=)main(?=$|&)/i;
const REOLINK_MAIN_RE =
  /^(\/h26[45]Preview_(?:\d+|\{[a-z0-9_:]+\})_)main(?=$|[/?])/i;
const PREVIEW_MAIN_RE = /^(\/Preview_(?:\d+|\{[a-z0-9_:]+\})_)main(?=$|[/?])/i;
const AV_STREAM_MAIN_RE =
  /^(\/(?:.*\/)?ch(?:\d+|\{[a-z0-9_:]+\})\/)main(\/av_stream.*)$/i;
const HANWHA_MAIN_RE =
  /^(\/Live\/Channel\/(?:\d+|\{[a-z0-9_:]+\})\/)main(?=$|[/?])/i;
const XIONGMAI_CH_RE = /^(\/ch(?:\d+|\{[a-z0-9_:]+\})\/)0(?=$|[/?])/i;
const XIONGMAI_SDP_RE = /([?&]stream=)0(\.sdp)(?=$|&)/i;
const VIGI_STREAM_RE = /^(\/stream)1(?=$|\?)/i;
const BOSCH_INST_RE = /([?&]inst=)1(?=$|&)/i;

/**
 * Infer a vendor-standard RTSP substream path (or `{ch}` template) from a main
 * stream path. Returns `""` when `mainPath` does not match a known dual-stream
 * convention or already points to a substream.
 */
export function inferSubstreamPath(mainPath: string): string {
  const raw = (mainPath || "").trim();
  if (!raw) {
    return "";
  }
  const norm = raw.startsWith("/") ? raw : `/${raw}`;

  if (SUBTYPE_ZERO_RE.test(norm)) {
    return norm.replace(SUBTYPE_ZERO_RE, "$11");
  }
  if (HIKVISION_MAIN_RE.test(norm)) {
    return norm.replace(HIKVISION_MAIN_RE, "$12");
  }
  if (UNIVIEW_MAIN_RE.test(norm)) {
    return norm.replace(UNIVIEW_MAIN_RE, "$11$2");
  }
  if (UNIVIEW_MEDIA_RE.test(norm)) {
    return norm.replace(UNIVIEW_MEDIA_RE, "$12");
  }
  if (TVT_STREAMTYPE_RE.test(norm)) {
    return norm.replace(TVT_STREAMTYPE_RE, "$1sub");
  }
  if (REOLINK_MAIN_RE.test(norm)) {
    return norm.replace(REOLINK_MAIN_RE, "$1sub");
  }
  if (PREVIEW_MAIN_RE.test(norm)) {
    return norm.replace(PREVIEW_MAIN_RE, "$1sub");
  }
  if (AV_STREAM_MAIN_RE.test(norm)) {
    return norm.replace(AV_STREAM_MAIN_RE, "$1sub$2");
  }
  if (HANWHA_MAIN_RE.test(norm)) {
    return norm.replace(HANWHA_MAIN_RE, "$1Sub");
  }
  if (XIONGMAI_CH_RE.test(norm)) {
    return norm.replace(XIONGMAI_CH_RE, "$11");
  }
  if (XIONGMAI_SDP_RE.test(norm)) {
    return norm.replace(XIONGMAI_SDP_RE, "$11$2");
  }
  if (VIGI_STREAM_RE.test(norm)) {
    return norm.replace(VIGI_STREAM_RE, "$12");
  }
  if (BOSCH_INST_RE.test(norm)) {
    return norm.replace(BOSCH_INST_RE, "$12");
  }
  return "";
}

export interface AutoStreamTierContext {
  slotCount: number | null;
  visibleCameraCount: number;
  isMainSlot?: boolean;
  isSideSlot?: boolean;
  isPlayerFullscreen?: boolean;
  isZoomed?: boolean;
}

/**
 * Browser hardware video decoders run out long before the grid does: on-site,
 * HD main streams in a 16-grid left 8 tiles playing and 8 stuck on Loading, and
 * the playing ones froze under load (a tab switch released and re-acquired the
 * decoders, which is why it briefly "fixed" playback). Like iVMS / SmartPSS
 * ("decoding resources insufficient, switched to sub stream"), explicit HD is
 * honoured only up to this many tiles; larger grids show SD and HD applies to a
 * fullscreen or digitally zoomed tile, which always has decoder headroom.
 */
export const HD_GRID_MAX_TILES = 4;

export function exceedsHdDecoderBudget(totalTiles: number): boolean {
  return totalTiles > HD_GRID_MAX_TILES;
}

/**
 * CP Plus / SmartPSS / iVMS adaptive dual-stream tier selection:
 * - Fullscreen, zoomed (>1.25x), or asymmetric hero main slot -> `"main"` (HD)
 * - Asymmetric small side slots -> `"sub"` (SD)
 * - 1-4 matrix/visible cameras -> `"main"` (HD)
 * - >4 matrix slots or >4 visible cameras -> `"sub"` (SD)
 */
export function resolveAutoLiveStreamTier({
  slotCount,
  visibleCameraCount,
  isMainSlot = false,
  isSideSlot = false,
  isPlayerFullscreen = false,
  isZoomed = false,
}: AutoStreamTierContext): LiveStreamTier {
  if (isPlayerFullscreen || isZoomed || isMainSlot) {
    return "main";
  }
  if (isSideSlot) {
    return "sub";
  }
  if (slotCount !== null) {
    return slotCount <= 4 ? "main" : "sub";
  }
  return visibleCameraCount <= 4 ? "main" : "sub";
}

export const GRID_CONNECT_BATCH_SIZE = 4;
/** Wider stagger under 16-grid MSE to avoid browser HW-decoder / WS stampedes. */
export const GRID_CONNECT_BATCH_STEP_MS = 400;
export const GRID_CONNECT_MAX_DELAY_MS = 4000;

/**
 * Compute staggered startup delay (ms) for a tile in a multi-camera grid so
 * opening 8-64 cameras does not slam the NVR with all RTSP handshakes at t=0.
 */
export function computeGridConnectDelayMs(
  slotIndex: number,
  totalTiles: number,
  batchSize = GRID_CONNECT_BATCH_SIZE,
  batchStepMs = GRID_CONNECT_BATCH_STEP_MS,
  maxDelayMs = GRID_CONNECT_MAX_DELAY_MS,
): number {
  if (totalTiles <= batchSize || slotIndex < batchSize) {
    return 0;
  }
  const batchIndex = Math.floor(slotIndex / batchSize);
  return Math.min(batchIndex * batchStepMs, maxDelayMs);
}

/**
 * Choose go2rtc transport mode. Every grid size is WebRTC-first: the player
 * negotiates WebRTC alone (real-time, no buffer to manage, media bypasses the
 * backend relay) and falls back to MSE on the same socket when WebRTC is
 * blocked or the codec is unsupported (see WEBRTC_FIRST_TIMEOUT_MS), so there
 * is no parallel MSE+WebRTC double consumer. Plain `mjpeg` is omitted — go2rtc
 * cannot match H264/H265 producers to JPEG without an ffmpeg transcoder.
 */
export function resolveLiveStreamMode(_opts: {
  totalTiles: number;
  isFullscreen?: boolean;
  /** Kept for call-site compatibility; unused (MJPEG overflow removed). */
  slotIndex?: number;
}): string {
  return "webrtc,mse,hls";
}

/**
 * Grid tiles are muted, so they request video only: no audio track to
 * negotiate or decode per tile. A single view or fullscreen keeps audio.
 */
export function resolveLiveStreamMedia({
  totalTiles,
  isFullscreen = false,
}: {
  totalTiles: number;
  isFullscreen?: boolean;
}): string {
  return totalTiles > 4 && !isFullscreen ? "video" : "video,audio";
}

/**
 * go2rtc answers "codecs not matched" when none of a stream's tracks can be
 * sent in a codec the browser advertised (typically an H.265 main stream to a
 * browser without HEVC decode). Retrying the same source can never succeed.
 */
export function isCodecMismatchError(value?: string | null): boolean {
  return /codecs not matched/i.test(value || "");
}

export const CODEC_MISMATCH_MESSAGE =
  "This browser can't decode this stream's video codec (e.g. H.265). " +
  "Use the SD stream, or set the camera's encoder to H.264.";

// Browser codec support does not change during a page session, so a source
// that failed with a codec mismatch is skipped by every tile until reload.
const incompatibleLiveSrcs = new Set<string>();

export function markLiveSrcIncompatible(src: string): void {
  if (src) {
    incompatibleLiveSrcs.add(src);
  }
}

export function isLiveSrcIncompatible(src: string): boolean {
  return incompatibleLiveSrcs.has(src);
}

export function resetIncompatibleLiveSrcs(): void {
  incompatibleLiveSrcs.clear();
}
