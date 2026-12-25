export function isLocalOrPrivateHost(hostname: string): boolean;

export const MAX_COVER_CROP: number;
export type VideoObjectFit = "contain" | "cover";
export function chooseObjectFit(
  boxWidth: number,
  boxHeight: number,
  mediaWidth: number,
  mediaHeight: number,
  maxCrop?: number,
): VideoObjectFit;

export const MSE_MAX_BUFFER_SEC: number;
export const MSE_KEEP_BUFFER_SEC: number;
export const MSE_TRIM_INTERVAL_MS: number;
export const MSE_LIVE_JUMP_GAP_SEC: number;
export const MSE_LIVE_EDGE_TARGET_SEC: number;
export const MSE_LIVE_FORCE_JUMP_GAP_SEC: number;
export const MSE_MAX_QUEUE_BYTES: number;

export const LIVE_WATCHDOG_INTERVAL_MS: number;
export const LIVE_STALL_RECOVERY_MS: number;
export const LIVE_FEED_TIMEOUT_MS: number;
export const LIVE_FIRST_FRAME_TIMEOUT_MS: number;
export const RECONNECT_MIN_DELAY_MS: number;
export const RECONNECT_MAX_DELAY_MS: number;
export const LIVE_DETACH_GRACE_MS: number;
export const WEBRTC_FIRST_TIMEOUT_MS: number;
export const WEBRTC_FIRST_FRAME_TIMEOUT_MS: number;
export const WEBRTC_FALLBACK_STICKY_MS: number;
export const WEBRTC_DISCONNECT_GRACE_MS: number;

export function shouldStartWebrtcFirst(opts: {
  mode: string;
  hasRtc: boolean;
  hasMse: boolean;
  fallbackUntil: number;
  now: number;
}): boolean;

export function computeReconnectDelayMs(
  attempt?: number,
  elapsedMs?: number,
): number;

export interface LiveMsePlaybackAction {
  jumpToTime: number | null;
  lagSec: number;
}

export interface MseTrimRange {
  removeStart: number;
  removeEnd: number;
  seekRangeStart: number;
}

export function computeLiveMsePlaybackAction(
  currentTime: number,
  start: number,
  end: number,
  paused?: boolean,
  maxLagSec?: number,
): LiveMsePlaybackAction;

export function computeMseTrimRange(
  start0: number,
  end: number,
  currentTime: number,
  lastTrimTs: number,
  nowTs: number,
  force?: boolean,
): MseTrimRange | null;

export class VideoRTC extends HTMLElement {
  state: string;

  pcState: number;

  video: HTMLVideoElement | null;

  mode: string;

  media: string;

  src: string;

  /** When true (default), tear down the stream after the tab is hidden. */
  visibilityCheck: boolean;

  /** When true, never disconnect for visibility or DOM detach (avoid for Live). */
  background: boolean;

  private _controls: boolean;

  public get controls(): boolean {
    return this._controls;
  }

  public set controls(value: boolean) {
    this._controls = value;
  }

  onmessage: { stream?: (msg: { type: string; value: string }) => void };

  oninit(): void;

  onconnect(): any;

  ondisconnect(): void;

  onopen(): any;

  onclose(): any;

  onpcvideo(ev: Event): void;

  reconnect(): void;

  _recoverStream(reason: string): void;
}
