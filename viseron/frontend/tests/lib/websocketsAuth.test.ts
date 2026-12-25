import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { viseronAPI } from "lib/api/client";
import { getDayjs } from "lib/helpers/dates";
import { storeTokens } from "lib/tokens";
import { createSocket } from "lib/websockets";
import * as types from "lib/types";

type Listener = (event: { data?: string }) => void;

class FakeWebSocket {
  static instances: FakeWebSocket[] = [];

  sent: { type: string; access_token?: string }[] = [];

  private listeners = new Map<string, Set<Listener>>();

  constructor(public url: string) {
    FakeWebSocket.instances.push(this);
  }

  addEventListener(type: string, listener: Listener) {
    if (!this.listeners.has(type)) {
      this.listeners.set(type, new Set());
    }
    this.listeners.get(type)!.add(listener);
  }

  removeEventListener(type: string, listener: Listener) {
    this.listeners.get(type)?.delete(listener);
  }

  send(data: string) {
    this.sent.push(JSON.parse(data));
  }

  close() {
    this.dispatch("close", {});
  }

  emit(message: Record<string, unknown>) {
    this.dispatch("message", { data: JSON.stringify(message) });
  }

  private dispatch(type: string, event: { data?: string }) {
    [...(this.listeners.get(type) ?? [])].forEach((listener) =>
      listener(event),
    );
  }
}

const tokenResponse = (
  header: string,
  minutes: number,
): types.AuthTokenResponse => {
  const expiresAt = getDayjs().add(minutes, "minute");
  return {
    header,
    payload: "p",
    expiration: minutes * 60,
    expires_at: expiresAt.toISOString(),
    expires_at_timestamp: expiresAt.unix(),
    session_expires_at: expiresAt.toISOString(),
    session_expires_at_timestamp: expiresAt.unix(),
  };
};

const socketAt = async (index: number) => {
  await vi.waitFor(() => {
    expect(FakeWebSocket.instances[index]).toBeDefined();
  });
  return FakeWebSocket.instances[index];
};

const authSent = async (socket: FakeWebSocket) => {
  await vi.waitFor(() => {
    expect(socket.sent.some((m) => m.type === "auth")).toBe(true);
  });
  return socket.sent.find((m) => m.type === "auth")!.access_token;
};

describe("websocket auth recovery", () => {
  let postSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    FakeWebSocket.instances = [];
    vi.stubGlobal("WebSocket", FakeWebSocket);
    postSpy = vi.spyOn(viseronAPI, "post");
  });

  afterEach(() => {
    postSpy.mockRestore();
    vi.unstubAllGlobals();
    localStorage.clear();
  });

  test("refreshes once and reconnects when the server rejects the token", async () => {
    storeTokens(tokenResponse("stale", 60));
    postSpy.mockResolvedValue({ data: tokenResponse("fresh", 30) });

    const connected = createSocket("ws://tns/websocket");
    const first = await socketAt(0);
    first.emit({ type: "auth_required" });
    expect(await authSent(first)).toBe("stale.p");
    first.emit({ type: "auth_failed" });

    const second = await socketAt(1);
    second.emit({ type: "auth_required" });
    expect(await authSent(second)).toBe("fresh.p");
    second.emit({ type: "auth_ok", system_information: {} });

    const result = await connected;
    expect(result.socket).toBe(second);
    expect(postSpy).toHaveBeenCalledTimes(1);
  });

  test("gives up when the retried socket is rejected too", async () => {
    storeTokens(tokenResponse("stale", 60));
    postSpy.mockResolvedValue({ data: tokenResponse("fresh", 30) });

    const connected = createSocket("ws://tns/websocket");
    const first = await socketAt(0);
    first.emit({ type: "auth_required" });
    await authSent(first);
    first.emit({ type: "auth_failed" });

    const second = await socketAt(1);
    second.emit({ type: "auth_required" });
    await authSent(second);
    second.emit({ type: "auth_failed" });

    await expect(connected).rejects.toBe(2);
    expect(postSpy).toHaveBeenCalledTimes(1);
    expect(FakeWebSocket.instances).toHaveLength(2);
  });

  test("keeps retrying when the server is unreachable during refresh", async () => {
    storeTokens(tokenResponse("old", -5));
    postSpy.mockRejectedValue(new Error("Network Error"));

    const connected = createSocket("ws://tns/websocket");
    const first = await socketAt(0);
    first.emit({ type: "auth_required" });

    await expect(connected).rejects.toBe(1);
  });
});
