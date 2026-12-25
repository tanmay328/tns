import { DeferredPromise } from "@open-draft/deferred-promise";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import Cookies from "js-cookie";
import { HttpResponse, http } from "msw";
import { useLayoutEffect } from "react";
import { MemoryRouter, useLocation } from "react-router-dom";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { vi } from "vitest";

import { AuthProvider, useAuthContext } from "context/AuthContext";
import { getDayjs } from "lib/helpers/dates";
import { storeTokens } from "lib/tokens";

function TestComponent() {
  const { auth, user } = useAuthContext();
  return (
    <div>
      <p data-testid="auth-enabled">{auth.enabled?.toString()}</p>
      <p data-testid="user-name">{user?.name || "No user"}</p>
    </div>
  );
}

describe("AuthContext", () => {
  // Use custom renderer since renderWithContext does not render the actual provider
  const renderWithProviders = (ui: React.ReactNode) => {
    const queryClient = new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
        },
      },
    });

    return render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <AuthProvider>{ui}</AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );
  };

  beforeEach(() => {
    cleanup();

    vi.clearAllMocks();
    Cookies.get = vi.fn((name?: string) => {
      const cookies: Record<string, string> = { user: "123456789" };
      if (name) {
        return cookies[name];
      }
      return cookies; // Return the entire cookies object when no name is provided
    }) as unknown as typeof Cookies.get;
  });

  afterEach(() => {
    cleanup();
  });

  it("renders loading state while fetching auth data", async () => {
    const responsePromise = new DeferredPromise();
    server.use(
      http.get(
        `${API_BASE_URL}/auth/user/123456789`,
        async () => {
          await responsePromise;
          return new HttpResponse("Test", { status: 200 });
        },
        { once: true },
      ),
    );
    renderWithProviders(<TestComponent />);
    await waitFor(() => {
      expect(screen.getByText("Loading Auth")).toBeInTheDocument();
    });
    responsePromise.resolve(null);
  });

  it("renders error message when auth query fails", async () => {
    // Simulate server error response
    server.use(
      http.get(
        `${API_BASE_URL}/auth/enabled`,
        () => HttpResponse.json({ error: "Server error" }, { status: 500 }),
        { once: true },
      ),
    );

    renderWithProviders(<TestComponent />);
    await waitFor(() => {
      expect(
        screen.getByText("Error connecting to server"),
      ).toBeInTheDocument();
    });
  });

  it("renders loading state while fetching user data", async () => {
    // Simulate slow call to fetch user
    const responsePromise = new DeferredPromise();
    server.use(
      http.get(
        `${API_BASE_URL}/auth/user/123456789`,
        async () => {
          await responsePromise;
          return new HttpResponse("Test", { status: 200 });
        },
        { once: true },
      ),
    );

    renderWithProviders(<TestComponent />);
    await waitFor(() => {
      expect(screen.getByText("Loading User")).toBeInTheDocument();
    });
    responsePromise.resolve(null);
  });

  it("renders error message when user query fails", async () => {
    // Simulate server error response
    server.use(
      http.get(
        `${API_BASE_URL}/auth/user/123456789`,
        () => HttpResponse.json({ error: "Server error" }, { status: 500 }),
        { once: true },
      ),
    );

    renderWithProviders(<TestComponent />);
    await waitFor(() => {
      expect(screen.getByText("Error loading user")).toBeInTheDocument();
    });
  });

  it("navigates to onboarding when auth is enabled but onboarding is not complete", async () => {
    // Override the default mock for /auth/enabled to return onboarding_complete: false
    server.use(
      http.get(
        `${API_BASE_URL}/auth/enabled`,
        () =>
          HttpResponse.json(
            { enabled: true, onboarding_complete: false },
            { status: 200 },
          ),
        { once: true },
      ),
    );

    // Create a wrapper component that will detect navigation
    const navigationDetector = vi.fn();

    function NavigationTestWrapper() {
      const location = useLocation();

      // Use an effect to track location changes
      useLayoutEffect(() => {
        navigationDetector(location.pathname);
      }, [location]);

      return (
        <AuthProvider>
          <TestComponent />
        </AuthProvider>
      );
    }

    const queryClient = new QueryClient({
      defaultOptions: {
        queries: {
          retry: false,
        },
      },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={["/"]}>
          <NavigationTestWrapper />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    // Wait for the navigation to be detected
    await waitFor(() => {
      expect(navigationDetector).toHaveBeenCalledWith("/onboarding");
    });
  });

  it("provides auth and user data when queries succeed", async () => {
    renderWithProviders(<TestComponent />);
    await waitFor(() => {
      expect(screen.getByTestId("auth-enabled").textContent).toBe("true");
      expect(screen.getByTestId("user-name").textContent).toBe("Test User");
    });
  });

  it("renders error message when auth query succeeds but data is empty", async () => {
    // Simulate server empty response
    server.use(
      http.get(
        `${API_BASE_URL}/auth/enabled`,
        () => HttpResponse.json(undefined, { status: 200 }),
        { once: true },
      ),
    );

    renderWithProviders(<TestComponent />);
    await waitFor(() => {
      expect(screen.getByText("Error loading auth")).toBeInTheDocument();
      expect(
        screen.getByText("Auth context value is null"),
      ).toBeInTheDocument();
    });
  });

  describe("rejected token recovery", () => {
    const storeUnexpiredStaleToken = () => {
      const expiresAt = getDayjs().add(1, "hour");
      storeTokens({
        header: "staleheader",
        payload: "stalepayload",
        expiration: 3600,
        expires_at: expiresAt.toISOString(),
        expires_at_timestamp: expiresAt.unix(),
        session_expires_at: expiresAt.toISOString(),
        session_expires_at_timestamp: expiresAt.unix(),
      });
    };

    afterEach(() => {
      localStorage.clear();
    });

    it("refreshes once and retries when the server rejects an unexpired token", async () => {
      storeUnexpiredStaleToken();
      const userAuthHeaders: (string | null)[] = [];
      let tokenCalls = 0;
      let rejected = false;
      server.use(
        http.post(`${API_BASE_URL}/auth/token`, () => {
          tokenCalls += 1;
          const expiresAt = getDayjs().add(30, "minute");
          return HttpResponse.json({
            header: "freshheader",
            payload: "freshpayload",
            expiration: 1800,
            expires_at: expiresAt.toISOString(),
            expires_at_timestamp: expiresAt.unix(),
            session_expires_at: expiresAt.toISOString(),
            session_expires_at_timestamp: expiresAt.unix(),
          });
        }),
        http.get(`${API_BASE_URL}/auth/user/123456789`, ({ request }) => {
          userAuthHeaders.push(request.headers.get("Authorization"));
          if (!rejected) {
            rejected = true;
            return HttpResponse.json({ error: "Unauthorized" }, { status: 401 });
          }
          return HttpResponse.json({
            id: "123456789",
            name: "Test User",
            username: "testuser",
            role: "admin",
            assigned_cameras: null,
            preferences: null,
          });
        }),
      );

      renderWithProviders(<TestComponent />);

      await waitFor(() => {
        expect(screen.getByTestId("user-name").textContent).toBe("Test User");
      });
      expect(tokenCalls).toBe(1);
      expect(userAuthHeaders).toEqual([
        "Bearer staleheader.stalepayload",
        "Bearer freshheader.freshpayload",
      ]);
    });

    it("retries a rejected request only once", async () => {
      storeUnexpiredStaleToken();
      let userCalls = 0;
      let tokenCalls = 0;
      server.use(
        http.post(`${API_BASE_URL}/auth/token`, () => {
          tokenCalls += 1;
          const expiresAt = getDayjs().add(30, "minute");
          return HttpResponse.json({
            header: `h${tokenCalls}`,
            payload: "p",
            expiration: 1800,
            expires_at: expiresAt.toISOString(),
            expires_at_timestamp: expiresAt.unix(),
            session_expires_at: expiresAt.toISOString(),
            session_expires_at_timestamp: expiresAt.unix(),
          });
        }),
        http.get(`${API_BASE_URL}/auth/user/123456789`, () => {
          userCalls += 1;
          return HttpResponse.json({ error: "Unauthorized" }, { status: 401 });
        }),
      );

      renderWithProviders(<TestComponent />);

      await waitFor(() => {
        expect(screen.getByText("Error loading user")).toBeInTheDocument();
      });
      expect(userCalls).toBe(2);
      expect(tokenCalls).toBe(1);
    });
  });
});
