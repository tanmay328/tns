import { afterEach, describe, expect, test, vi } from "vitest";

import { viseronAPI } from "lib/api/client";
import { getDayjs, getDayjsFromDateTimeString } from "lib/helpers/dates";
import * as tokens from "lib/tokens";
import * as types from "lib/types";

const TOKENS_KEY = "tokens";

const EXPIRES_AT = getDayjs().add(3600, "second");
const TOKEN_RESPONSE: types.AuthTokenResponse = {
  header: "header",
  payload: "payload",
  expiration: 3600,
  expires_at: EXPIRES_AT.toISOString(),
  expires_at_timestamp: EXPIRES_AT.unix(),
  session_expires_at: EXPIRES_AT.toISOString(),
  session_expires_at_timestamp: EXPIRES_AT.unix(),
};

// Convert the same way the code does. Reusing EXPIRES_AT gives a dayjs
// instance that holds the same instant but differs internally outside UTC.
const TOKEN_DATA: types.StoredTokens = {
  ...TOKEN_RESPONSE,
  expires_at: getDayjsFromDateTimeString(TOKEN_RESPONSE.expires_at),
  session_expires_at: getDayjsFromDateTimeString(
    TOKEN_RESPONSE.session_expires_at,
  ),
};

vi.useFakeTimers();

describe("Tokens", () => {
  const getItemSpy = vi.spyOn(Storage.prototype, "getItem");
  const setItemSpy = vi.spyOn(Storage.prototype, "setItem");
  const removeItemSpy = vi.spyOn(Storage.prototype, "removeItem");

  beforeEach(() => {
    vi.useFakeTimers();
    localStorage.setItem(TOKENS_KEY, JSON.stringify(TOKEN_DATA));
  });

  afterEach(() => {
    vi.useRealTimers();
    localStorage.clear();
    getItemSpy.mockClear();
    setItemSpy.mockClear();
    removeItemSpy.mockClear();
  });

  describe("loadTokens", () => {
    test("load tokens from LocalStorage", () => {
      localStorage.setItem(TOKENS_KEY, JSON.stringify(TOKEN_DATA));

      expect(tokens.loadTokens()).toStrictEqual(TOKEN_DATA);
      expect(getItemSpy).toHaveBeenCalledWith(TOKENS_KEY);
    });
  });

  describe("storeTokens", () => {
    test("store tokens in LocalStorage", () => {
      tokens.storeTokens(TOKEN_RESPONSE);

      expect(setItemSpy).toHaveBeenCalledWith(
        TOKENS_KEY,
        JSON.stringify(TOKEN_DATA),
      );
      expect(tokens.loadTokens()).toStrictEqual(TOKEN_DATA);
    });
  });

  describe("clearTokens", () => {
    test("clear tokens from LocalStorage", () => {
      localStorage.setItem(TOKENS_KEY, JSON.stringify(TOKEN_DATA));

      tokens.clearTokens();

      expect(removeItemSpy).toHaveBeenCalledWith(TOKENS_KEY);
      expect(tokens.loadTokens()).toBeNull();
    });
  });

  describe("tokenExpired", () => {
    test("token is flagged as expired", () => {
      tokens.storeTokens(TOKEN_RESPONSE);
      vi.advanceTimersByTime(3601 * 1000);
      const expired = tokens.tokenExpired();
      expect(expired).toBe(true);
    });

    test("token is flagged as expired when it has less than 10 seconds left to live", () => {
      const _tokens = {
        ...TOKEN_DATA,
        expires_at: getDayjs().add(9, "seconds").toISOString(),
        expires_at_timestamp: getDayjs().add(9, "seconds").unix(),
        session_expires_at: getDayjs().add(9, "seconds").toISOString(),
        session_expires_at_timestamp: getDayjs().add(9, "seconds").unix(),
      };
      tokens.storeTokens(_tokens);
      const expired = tokens.tokenExpired();
      expect(expired).toBe(true);
    });

    test("token is NOT flagged as expired", () => {
      const _tokens = {
        ...TOKEN_DATA,
        expires_at: getDayjs().add(1, "hour").toISOString(),
        expires_at_timestamp: getDayjs().add(1, "hour").unix(),
        session_expires_at: getDayjs().add(1, "hour").toISOString(),
        session_expires_at_timestamp: getDayjs().add(1, "hour").unix(),
      };
      tokens.storeTokens(_tokens);
      const expired = tokens.tokenExpired();
      expect(expired).toBe(false);
    });
  });

  describe("sessionExpired", () => {
    test("session is flagged as expired", () => {
      tokens.storeTokens(TOKEN_RESPONSE);
      vi.advanceTimersByTime(3601 * 1000);
      const expired = tokens.sessionExpired();
      expect(expired).toBe(true);
    });
  });

  describe("refreshTokens", () => {
    const freshResponse = (header: string): types.AuthTokenResponse => {
      const expiresAt = getDayjs().add(30, "minute");
      return {
        header,
        payload: "fresh",
        expiration: 1800,
        expires_at: expiresAt.toISOString(),
        expires_at_timestamp: expiresAt.unix(),
        session_expires_at: expiresAt.toISOString(),
        session_expires_at_timestamp: expiresAt.unix(),
      };
    };
    const expireStoredToken = () => vi.advanceTimersByTime(3601 * 1000);
    let postSpy: ReturnType<typeof vi.spyOn>;

    beforeEach(() => {
      postSpy = vi.spyOn(viseronAPI, "post");
    });

    afterEach(() => {
      postSpy.mockRestore();
      vi.unstubAllGlobals();
    });

    test("concurrent callers share one refresh", async () => {
      expireStoredToken();
      postSpy.mockResolvedValue({ data: freshResponse("one") });

      const results = await Promise.all([
        tokens.refreshTokens(),
        tokens.refreshTokens(),
        tokens.getToken(),
      ]);

      expect(postSpy).toHaveBeenCalledTimes(1);
      expect(results[0]?.header).toBe("one");
      expect(results[2]).toBe("one.fresh");
    });

    test("a failed refresh does not block the next one", async () => {
      expireStoredToken();
      postSpy
        .mockRejectedValueOnce(new Error("offline"))
        .mockResolvedValueOnce({ data: freshResponse("two") });

      await expect(tokens.refreshTokens()).rejects.toThrow("offline");
      const result = await tokens.refreshTokens();

      expect(postSpy).toHaveBeenCalledTimes(2);
      expect(result?.header).toBe("two");
    });

    test("forces a refresh when the server rejected the stored token", async () => {
      postSpy.mockResolvedValue({ data: freshResponse("forced") });

      const result = await tokens.refreshTokens("header.payload");

      expect(postSpy).toHaveBeenCalledTimes(1);
      expect(result?.header).toBe("forced");
    });

    test("skips the refresh when the rejected token was already replaced", async () => {
      const result = await tokens.refreshTokens("older.token");

      expect(postSpy).not.toHaveBeenCalled();
      expect(result?.header).toBe("header");
    });

    test("getToken does not refresh an unexpired token", async () => {
      await expect(tokens.getToken()).resolves.toBe("header.payload");
      expect(postSpy).not.toHaveBeenCalled();
    });

    test("uses the token another tab stored when its own refresh is refused", async () => {
      expireStoredToken();
      postSpy.mockImplementation(async () => {
        tokens.storeTokens(freshResponse("other-tab"));
        throw new Error("Invalid grant");
      });

      const result = await tokens.refreshTokens();

      expect(result?.header).toBe("other-tab");
    });

    test("serialises through Web Locks when the browser has them", async () => {
      const request = vi.fn((_name: string, task: () => Promise<unknown>) =>
        task(),
      );
      vi.stubGlobal("navigator", { ...navigator, locks: { request } });
      expireStoredToken();
      postSpy.mockResolvedValue({ data: freshResponse("locked") });

      await tokens.refreshTokens();

      expect(request).toHaveBeenCalledWith(
        tokens.TOKEN_REFRESH_LOCK,
        expect.any(Function),
      );
    });
  });

  describe("genTokens", () => {
    test("generates stored tokens with converted date values", () => {
      const result = tokens.genTokens(TOKEN_RESPONSE);

      expect(result).toEqual(TOKEN_DATA);
      expect(result.expires_at.toISOString()).toBe(TOKEN_RESPONSE.expires_at);
      expect(result.session_expires_at.toISOString()).toBe(
        TOKEN_RESPONSE.session_expires_at,
      );
    });
  });

  describe("setSessionExpiredTimeout", async () => {
    const clearTimeoutSpy = vi.spyOn(window, "clearTimeout");
    const events = await import("lib/events");
    const dispatchCustomEventSpy = vi.spyOn(events, "dispatchCustomEvent");
    beforeEach(() => {
      clearTimeoutSpy.mockClear();
      dispatchCustomEventSpy.mockClear();
    });
    afterEach(() => {
      clearTimeoutSpy.mockClear();
      dispatchCustomEventSpy.mockClear();
    });

    test("should set session expired timeout", () => {
      const sessionExpiresAt = getDayjs().add(1, "hour");

      tokens.setSessionExpiredTimeout();

      expect(dispatchCustomEventSpy).not.toHaveBeenCalled();

      vi.advanceTimersByTime(
        (sessionExpiresAt.unix() - getDayjs().unix()) * 2000,
      );

      expect(dispatchCustomEventSpy).toHaveBeenCalledTimes(1);
      expect(dispatchCustomEventSpy).toHaveBeenCalledWith("session-expired");
    });

    test("should clear existing session expired timeout", () => {
      // First clear any existing timeout from previous tests
      tokens.clearSessionExpiredTimeout();

      // Create a new spy
      const clearTimeoutSpyLocal = vi.spyOn(window, "clearTimeout");
      tokens.setSessionExpiredTimeout();

      expect(clearTimeoutSpyLocal).not.toHaveBeenCalled();
      expect(dispatchCustomEventSpy).not.toHaveBeenCalled();

      tokens.setSessionExpiredTimeout();

      expect(clearTimeoutSpyLocal).toHaveBeenCalledTimes(1);
      expect(dispatchCustomEventSpy).not.toHaveBeenCalled();

      clearTimeoutSpyLocal.mockClear();
    });
  });
});
