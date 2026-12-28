import * as types from "lib/types";

/** Most cameras one request may carry (enforced by the server too). */
export const MAX_CAMERAS_PER_REQUEST = 64;

export function describeError(error: types.APIErrorResponse): string {
  return error.response?.data?.error ?? error.message;
}
