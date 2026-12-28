import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { viseronAPI } from "lib/api/client";
import {
  BulkNvrPayload,
  useAddNvrBulk,
  useProbeNvrChannels,
} from "lib/api/nvr";

vi.mock("hooks/UseToast", () => ({
  useToast: () => ({ success: vi.fn(), error: vi.fn() }),
}));

const wrapper = ({ children }: { children: ReactNode }) => (
  <QueryClientProvider client={new QueryClient()}>
    {children}
  </QueryClientProvider>
);

const numbers = (count: number) =>
  Array.from({ length: count }, (_, index) => index + 1);

const payload = (count: number) =>
  ({
    nvr_name: "Site",
    channels: numbers(count).map((channel) => ({
      channel,
      identifier: `site_ch${channel}`,
    })),
  }) as BulkNvrPayload;

const answerBulk = async (_url: string, body: unknown) => ({
  data: {
    nvr_name: "Site",
    added: (body as BulkNvrPayload).channels,
    skipped: [],
    message: "Added",
  },
});

afterEach(() => vi.restoreAllMocks());

describe("recorders with many channels", () => {
  it("adds 150 channels in portions", async () => {
    const post = vi
      .spyOn(viseronAPI, "post")
      .mockImplementation(answerBulk as never);
    const { result } = renderHook(() => useAddNvrBulk(), { wrapper });
    const response = await act(() => result.current.mutateAsync(payload(150)));
    expect(post).toHaveBeenCalledTimes(3);
    expect(response.added).toHaveLength(150);
    expect(response.message).toBe("Added 150 channels from 'Site'");
  });

  it("reports the rest as skipped when a later portion fails", async () => {
    vi.spyOn(viseronAPI, "post")
      .mockImplementationOnce(answerBulk as never)
      .mockRejectedValueOnce(new Error("Disk full"));
    const { result } = renderHook(() => useAddNvrBulk(), { wrapper });
    const response = await act(() => result.current.mutateAsync(payload(150)));
    expect(response.added).toHaveLength(64);
    expect(response.skipped).toHaveLength(86);
    expect(response.message).toMatch(/86 could not be added: Disk full/);
  });

  it("stops asking once the login is refused", async () => {
    const post = vi.spyOn(viseronAPI, "post").mockResolvedValue({
      data: {
        channels: [],
        online_count: 0,
        total_probed: 64,
        auth_failed: true,
      },
    });
    const { result } = renderHook(() => useProbeNvrChannels(), { wrapper });
    await act(() =>
      result.current.mutateAsync({ channels: numbers(128) } as never),
    );
    expect(post).toHaveBeenCalledTimes(1);
  });
});
