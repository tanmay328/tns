import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

import { ViseronProvider } from "context/ViseronContext";
import { useHasCamerasConfigured } from "hooks/UseHasCamerasConfigured";

const subscriptions: Record<string, () => void> = {};
const listeners: Record<string, () => Promise<void>> = {};
const getSetupStatusMock = vi.fn();

vi.mock("context/AuthContext", () => ({
  useAuthContext: () => ({ auth: { enabled: false }, user: null }),
}));

vi.mock("lib/commands", () => ({
  getSetupStatus: (...args: unknown[]) => getSetupStatusMock(...args),
  subscribeEvent: vi.fn(
    async (_conn: unknown, eventName: string, callback: () => void) => {
      subscriptions[eventName] = callback;
      return () => {
        delete subscriptions[eventName];
      };
    },
  ),
}));

vi.mock("lib/websockets", () => ({
  Connection: function MockConnection() {
    return {
      system_information: {
        safe_mode: false,
        version: "1.0",
        git_commit: "abc",
      },
      addEventListener: (event: string, cb: () => Promise<void>) => {
        listeners[event] = cb;
      },
      removeEventListener: (event: string) => {
        delete listeners[event];
      },
      connect: vi.fn(async () => {
        if (listeners.connected) {
          await listeners.connected();
        }
      }),
      disconnect: vi.fn(),
    };
  },
}));

function StatusProbe() {
  const hasCamerasConfigured = useHasCamerasConfigured();
  return <div data-testid="has-cameras">{String(hasCamerasConfigured)}</div>;
}

describe("ViseronContext setupStatus updates", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    Object.keys(subscriptions).forEach((key) => delete subscriptions[key]);
    Object.keys(listeners).forEach((key) => delete listeners[key]);
  });

  it("refreshes setupStatus on domain/unregistered/* so UseHasCamerasConfigured flips false", async () => {
    getSetupStatusMock
      .mockResolvedValueOnce({
        components: [
          {
            name: "ffmpeg",
            state: "loaded",
            errors: [],
            validation_error: null,
            domains: [
              {
                domain: "camera",
                identifier: "cam_1",
                state: "loaded",
                error: null,
                require_domains: [],
                optional_domains: [],
              },
            ],
          },
          {
            name: "storage",
            state: "loaded",
            errors: [],
            validation_error: null,
            domains: [],
          },
        ],
      })
      .mockResolvedValueOnce({
        components: [
          {
            name: "storage",
            state: "loaded",
            errors: [],
            validation_error: null,
            domains: [],
          },
        ],
      });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <ViseronProvider>
            <StatusProbe />
          </ViseronProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("has-cameras")).toHaveTextContent("true");
    });

    expect(subscriptions["component/setup/*/*"]).toBeTypeOf("function");
    expect(subscriptions["domain/setup/*/*/*"]).toBeTypeOf("function");
    expect(subscriptions["domain/unregistered/*"]).toBeTypeOf("function");

    await act(async () => {
      subscriptions["domain/unregistered/*"]();
    });

    await waitFor(() => {
      expect(screen.getByTestId("has-cameras")).toHaveTextContent("false");
    });
  });
});
