import { Dayjs } from "dayjs";

import { clientId, viseronAPI } from "lib/api/client";
import { dispatchCustomEvent } from "lib/events";
import * as types from "lib/types";

import { getDayjs, getDayjsFromDateTimeString } from "./helpers/dates";

export const genTokens = (
  tokens: types.AuthTokenResponse,
): types.StoredTokens => ({
  ...tokens,
  expires_at: getDayjsFromDateTimeString(tokens.expires_at),
  session_expires_at: getDayjsFromDateTimeString(tokens.session_expires_at),
});

export const storeTokens = (tokens: types.AuthTokenResponse) => {
  localStorage.setItem("tokens", JSON.stringify(genTokens(tokens)));
};

export const loadTokens = (): types.StoredTokens | null => {
  const tokensStorage = localStorage.getItem("tokens");
  if (tokensStorage !== null) {
    const jsonTokens = JSON.parse(tokensStorage);
    const tokens = genTokens(jsonTokens);
    return tokens;
  }
  return null;
};

let isManualLogout = false;

export const setManualLogout = (value: boolean) => {
  isManualLogout = value;
};

export const isManualLogoutActive = () => isManualLogout;

let sessionExpiredTimeout: NodeJS.Timeout | undefined;
export const clearSessionExpiredTimeout = () => {
  if (sessionExpiredTimeout) {
    clearTimeout(sessionExpiredTimeout);
    sessionExpiredTimeout = undefined;
  }
};

export const setSessionExpiredTimeout = () => {
  const storedTokens = loadTokens();
  if (!storedTokens) {
    return;
  }

  if (sessionExpiredTimeout) {
    clearTimeout(sessionExpiredTimeout);
  }

  if (storedTokens.session_expires_at <= getDayjs()) {
    return;
  }

  sessionExpiredTimeout = setTimeout(
    () => {
      dispatchCustomEvent("session-expired");
    },
    (storedTokens.session_expires_at.unix() - getDayjs().unix()) * 1000,
  );
};

export const clearTokens = () => {
  localStorage.removeItem("tokens");
  clearSessionExpiredTimeout();
};

const expired = (expires_at: Dayjs): boolean =>
  getDayjs() > expires_at.subtract(10, "seconds");

export const tokenExpired = (): boolean => {
  const storedTokens = loadTokens();
  return storedTokens ? expired(storedTokens.expires_at) : true;
};

export const sessionExpired = (): boolean => {
  const storedTokens = loadTokens();
  return storedTokens ? expired(storedTokens.session_expires_at) : true;
};

export const getAuthHeader = (): string | null => {
  const storedTokens = loadTokens();
  if (storedTokens) {
    return `${storedTokens.header}.${storedTokens.payload}`;
  }
  return null;
};

interface AuthTokenVariables {
  grant_type: string;
  client_id: string;
}

export async function authToken({
  grant_type,
  client_id,
}: AuthTokenVariables): Promise<types.AuthTokenResponse> {
  const response = await viseronAPI.post("/auth/token", {
    grant_type,
    client_id,
  });
  storeTokens(response.data);
  return response.data;
}

export const TOKEN_REFRESH_LOCK = "tns-auth-token-refresh";

const authHeaderOf = (tokens: types.StoredTokens | null): string | null =>
  tokens ? `${tokens.header}.${tokens.payload}` : null;

const runExclusive = <T>(task: () => Promise<T>): Promise<T> => {
  const locks = typeof navigator !== "undefined" ? navigator.locks : undefined;
  return locks?.request
    ? (locks.request(TOKEN_REFRESH_LOCK, task) as Promise<T>)
    : task();
};

let refreshPromise: Promise<types.StoredTokens | null> | null = null;

// Every refresh rotates the refresh token and revokes the previous one. Two
// refreshes racing (requests, the websocket, other tabs) leave the stored
// header.payload and the signature cookie from different rotations, and every
// request then fails until the next expiry. So refreshes run one at a time
// (across tabs where Web Locks exist; LAN http has none) and re-check the
// stored token after waiting, because another tab may already have refreshed.
// Pass rejectedToken when the server refused it, to force a new one.
export const refreshTokens = (
  rejectedToken?: string,
): Promise<types.StoredTokens | null> => {
  if (!refreshPromise) {
    refreshPromise = runExclusive(async () => {
      const current = loadTokens();
      const currentHeader = authHeaderOf(current);
      if (current && !tokenExpired() && currentHeader !== rejectedToken) {
        return current;
      }
      try {
        await authToken({
          grant_type: "refresh_token",
          client_id: clientId(),
        });
      } catch (error) {
        const latest = loadTokens();
        if (latest && !tokenExpired() && authHeaderOf(latest) !== currentHeader) {
          return latest;
        }
        throw error;
      }
      return loadTokens();
    }).finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
};

export const getToken = async () => {
  if (tokenExpired()) {
    await refreshTokens();
  }
  return getAuthHeader();
};
