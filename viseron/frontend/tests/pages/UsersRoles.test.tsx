import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import App from "App";
import { HttpResponse, http } from "msw";
import { MemoryRouter } from "react-router-dom";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, beforeEach, describe, expect, test } from "vitest";

import AppDrawer from "components/header/Drawer";
import ToastContainer from "components/toast/ToastContainer";
import { AuthProvider } from "context/AuthContext";
import { ROLE_LABELS } from "lib/api/auth";
import { getDayjs } from "lib/helpers/dates";
import { clearTokens, storeTokens } from "lib/tokens";
import * as types from "lib/types";
import Login from "pages/Login";
import Users from "pages/settings/Users";

const adminUser: types.AuthUserResponse = {
  id: "123456789",
  name: "Test User",
  username: "testuser",
  role: "admin",
  assigned_cameras: null,
  preferences: null,
};

const writeUser: types.AuthUserResponse = {
  id: "323456789",
  name: "Writer",
  username: "writer",
  role: "write",
  assigned_cameras: ["camera2", "camera3"],
  preferences: null,
};

const readUser: types.AuthUserResponse = {
  id: "223456789",
  name: "Read Only",
  username: "readonly",
  role: "read",
  assigned_cameras: ["camera1"],
  preferences: null,
};

function makePendingRequests(): types.AccessRequest[] {
  return [
    {
      id: "req-1",
      name: "Guard One",
      username: "guard1",
      role: "read",
      email: "guard1@tns.local",
      phone: "+15550101",
      status: "pending",
      created_at: 1717430400,
    },
    {
      id: "req-2",
      name: "Operator Two",
      username: "op2",
      role: "write",
      email: "op2@tns.local",
      phone: "+15550102",
      status: "pending",
      created_at: 1717434000,
    },
  ];
}

describe("3-Tier Roles, Access Requests, and Playback RBAC Guards", () => {
  beforeEach(() => {
    const future = getDayjs().add(2, "hours");
    storeTokens({
      header: "header",
      payload: "payload",
      expiration: 7200,
      expires_at: future.toISOString(),
      expires_at_timestamp: future.unix(),
      session_expires_at: future.toISOString(),
      session_expires_at_timestamp: future.unix(),
    });
  });

  afterEach(() => {
    clearTokens();
    cleanup();
  });

  test("exports friendly 3-tier ROLE_LABELS and renders them in Users page and user dialogs", async () => {
    expect(ROLE_LABELS.admin).toBe("Super Admin");
    expect(ROLE_LABELS.write).toBe("Live View + Playback");
    expect(ROLE_LABELS.read).toBe("Live View Only");

    server.use(
      http.get(`${API_BASE_URL}/auth/access_requests`, () =>
        HttpResponse.json({ requests: [] }, { status: 200 }),
      ),
    );

    renderWithContext(<Users />, { user: adminUser });

    expect(await screen.findByText("Test User")).toBeInTheDocument();
    expect(screen.getByText("Super Admin")).toBeInTheDocument();
    expect(screen.getByText("Live View + Playback")).toBeInTheDocument();
    expect(screen.getByText("Live View Only")).toBeInTheDocument();
    expect(screen.getByText("All Cameras (Unrestricted)")).toBeInTheDocument();
    expect(screen.getByText("1 camera(s) assigned")).toBeInTheDocument();
    expect(screen.getByText("2 camera(s) assigned")).toBeInTheDocument();

    // Open Add User dialog and verify 3-tier role labels
    fireEvent.click(screen.getByRole("button", { name: /add/i }));
    const addDialog = await screen.findByRole("dialog");
    expect(within(addDialog).getByText("Add User")).toBeInTheDocument();

    fireEvent.mouseDown(within(addDialog).getByLabelText("Role"));
    const addListbox = screen.getByRole("listbox");
    expect(within(addListbox).getByText("Super Admin")).toBeInTheDocument();
    expect(
      within(addListbox).getByText("Live View + Playback"),
    ).toBeInTheDocument();
    expect(within(addListbox).getByText("Live View Only")).toBeInTheDocument();
    fireEvent.click(within(addListbox).getByText("Live View + Playback"));
    fireEvent.click(within(addDialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    // Open existing user row and verify UserDialog role options and camera assignment controls
    fireEvent.click(screen.getByText("@readonly"));
    const editDialog = await screen.findByRole("dialog");
    fireEvent.mouseDown(within(editDialog).getByLabelText("Role"));
    const editListbox = screen.getByRole("listbox");
    expect(within(editListbox).getByText("Super Admin")).toBeInTheDocument();
    expect(
      within(editListbox).getByText("Live View + Playback"),
    ).toBeInTheDocument();
    expect(within(editListbox).getByText("Live View Only")).toBeInTheDocument();
    fireEvent.click(within(editListbox).getByText("Live View Only"));

    expect(
      within(editDialog).getByLabelText(
        "Cameras - Empty gives access to all cameras",
      ),
    ).toBeInTheDocument();
  });

  test("Users Access Requests tab approves with assigned_cameras and rejects pending requests", async () => {
    let pendingRequests = makePendingRequests();
    let approvedPayload: Record<string, unknown> | null = null;
    let rejectedId: string | null = null;

    server.use(
      http.get(`${API_BASE_URL}/auth/access_requests`, () =>
        HttpResponse.json({ requests: pendingRequests }, { status: 200 }),
      ),
      http.post(
        `${API_BASE_URL}/auth/access_requests/:requestId/approve`,
        async ({ params, request }) => {
          approvedPayload = (await request.json()) as Record<string, unknown>;
          pendingRequests = pendingRequests.filter(
            (r) => r.id !== params.requestId,
          );
          return HttpResponse.json(
            {
              user: {
                id: "new-user-1",
                name: "Guard One",
                username: "guard1",
                role: approvedPayload.role,
                assigned_cameras: approvedPayload.assigned_cameras,
                preferences: null,
              },
              message: "User guard1 approved successfully",
            },
            { status: 200 },
          );
        },
      ),
      http.post(
        `${API_BASE_URL}/auth/access_requests/:requestId/reject`,
        ({ params }) => {
          rejectedId = String(params.requestId);
          pendingRequests = pendingRequests.filter(
            (r) => r.id !== params.requestId,
          );
          return HttpResponse.json(
            { message: "Access request rejected successfully" },
            { status: 200 },
          );
        },
      ),
    );

    renderWithContext(<Users />, { user: adminUser });

    expect(
      await screen.findByRole("tab", { name: /Access Requests \(2\)/i }),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("tab", { name: /Access Requests \(2\)/i }),
    );

    expect(await screen.findByText("Guard One")).toBeInTheDocument();
    expect(screen.getByText("@guard1")).toBeInTheDocument();
    expect(screen.getByText("Operator Two")).toBeInTheDocument();

    // Open Review & Approve for Guard One
    const reviewButtons = screen.getAllByRole("button", {
      name: /Review & Approve/i,
    });
    fireEvent.click(reviewButtons[0]);

    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText(/Review Access Request: Guard One/i),
    ).toBeInTheDocument();

    // Change Granted Role to Live View + Playback and assign Camera 1
    fireEvent.mouseDown(within(dialog).getByLabelText("Granted Role"));
    fireEvent.click(
      within(screen.getByRole("listbox")).getByText("Live View + Playback"),
    );

    fireEvent.mouseDown(
      within(dialog).getByLabelText(
        "Cameras - Empty gives access to all cameras",
      ),
    );
    fireEvent.click(within(screen.getByRole("listbox")).getByText("Camera 1"));
    // Close MUI multi-select backdrop/menu
    fireEvent.keyDown(screen.getByRole("listbox"), { key: "Escape" });

    fireEvent.click(
      within(dialog).getByRole("button", { name: /Approve & Grant Access/i }),
    );

    await waitFor(() => {
      expect(approvedPayload).toEqual({
        role: "write",
        assigned_cameras: ["camera1"],
        permission_overrides: null,
      });
    });

    await waitFor(() => {
      expect(screen.queryByText("@guard1")).toBeNull();
    });

    // Reject remaining Operator Two request
    fireEvent.click(screen.getByRole("button", { name: /^Reject$/i }));
    await waitFor(() => expect(rejectedId).toBe("req-2"));
    expect(
      await screen.findByText("No Pending Access Requests"),
    ).toBeInTheDocument();
  });

  test("Login page opens RequestAccessDialog without exposing admin and submits to /auth/access_request while unauthenticated", async () => {
    clearTokens();
    let submittedBody: Record<string, unknown> | null = null;

    server.use(
      http.post(`${API_BASE_URL}/auth/access_request`, async ({ request }) => {
        submittedBody = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          {
            request: {
              id: "req-99",
              name: submittedBody.name,
              username: submittedBody.username,
              role: submittedBody.role,
              email: submittedBody.email,
              phone: submittedBody.phone,
              status: "pending",
              created_at: 1717430400,
            },
            message: "Access request submitted successfully",
          },
          { status: 200 },
        );
      }),
    );

    // Mount real AuthProvider (with no user cookie) to verify unauthenticated public POST bypasses session check
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={["/login"]}>
          <AuthProvider>
            <Login />
          </AuthProvider>
        </MemoryRouter>
        <ToastContainer />
      </QueryClientProvider>,
    );

    const requestAccessBtn = await screen.findByRole("button", {
      name: /Request Access/i,
    });
    expect(screen.getByText("TNS Surveillance Login")).toBeInTheDocument();
    fireEvent.click(requestAccessBtn);

    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText("Live View + Playback"),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Live View Only")).toBeInTheDocument();
    expect(within(dialog).queryByText("Super Admin")).toBeNull();
    expect(within(dialog).queryByDisplayValue("admin")).toBeNull();

    // Choose Live View Only
    fireEvent.click(within(dialog).getByText("Live View Only"));
    fireEvent.change(
      within(dialog).getByLabelText("Full Name / Display Name"),
      { target: { value: "Jane Guard" } },
    );
    fireEvent.change(within(dialog).getByLabelText("Desired Username"), {
      target: { value: "jguard" },
    });
    fireEvent.change(within(dialog).getByLabelText("Password"), {
      target: { value: "secret123" },
    });
    fireEvent.change(within(dialog).getByLabelText("Confirm Password"), {
      target: { value: "secret123" },
    });
    fireEvent.change(within(dialog).getByLabelText("Email Address"), {
      target: { value: "jane@tns.local" },
    });
    fireEvent.change(within(dialog).getByLabelText("Phone Number"), {
      target: { value: "+15551234" },
    });

    fireEvent.click(
      within(dialog).getByRole("button", { name: /Request Access/i }),
    );

    await waitFor(() => {
      expect(submittedBody).toEqual({
        name: "Jane Guard",
        username: "jguard",
        password: "secret123",
        role: "read",
        email: "jane@tns.local",
        phone: "+15551234",
      });
    });

    expect(
      await within(dialog).findByText("Access Request Sent to Super Admin!"),
    ).toBeInTheDocument();
  });

  test("Drawer hides playback and admin links for read users, shows playback for write users, and stays unrestricted when auth is disabled", async () => {
    // 1. Live View Only (read) user
    const { unmount: unmountRead } = renderWithContext(
      <AppDrawer drawerOpen setDrawerOpen={() => {}} />,
      {
        auth: { enabled: true, onboarding_complete: true },
        user: readUser,
      },
    );

    expect(
      await screen.findByRole("link", { name: "Live View" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Cameras" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Entities" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Recordings" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Events" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Timeline" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Timelapse" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Components" })).toBeNull();
    expect(
      screen.queryByRole("link", { name: "Recording & Storage" }),
    ).toBeNull();
    expect(screen.queryByRole("link", { name: "Configuration" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    unmountRead();

    // 2. Live View + Playback (write) user
    const { unmount: unmountWrite } = renderWithContext(
      <AppDrawer drawerOpen setDrawerOpen={() => {}} />,
      {
        auth: { enabled: true, onboarding_complete: true },
        user: writeUser,
      },
    );

    expect(
      await screen.findByRole("link", { name: "Timelapse" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Recordings" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Events" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Live View" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Cameras" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Entities" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Timeline" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Components" })).toBeNull();
    expect(
      screen.queryByRole("link", { name: "Recording & Storage" }),
    ).toBeNull();
    expect(screen.queryByRole("link", { name: "Configuration" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    unmountWrite();

    // 3. auth.enabled === false preserves unrestricted navigation (including admin drawer sections)
    renderWithContext(<AppDrawer drawerOpen setDrawerOpen={() => {}} />, {
      auth: { enabled: false, onboarding_complete: false },
      user: null,
    });

    expect(
      await screen.findByRole("link", { name: "Timelapse" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Recordings" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Events" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Timeline" })).toBeNull();
    expect(screen.getByRole("link", { name: "Cameras" })).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Components" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Recording & Storage" }),
    ).toHaveAttribute("href", "/settings/recording");
    expect(screen.queryByRole("link", { name: "Configuration" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Template Editor" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
  });

  test("App.tsx wraps /recordings, /events, and /timelapse in RequireRole(['admin', 'write']) while preserving auth.enabled === false", async () => {
    const blockedPaths = ["/recordings", "/events", "/timelapse"];

    for (const path of blockedPaths) {
      const { unmount } = renderWithContext(<App />, {
        initialEntries: [path],
        auth: { enabled: true, onboarding_complete: true },
        user: readUser,
      });

      // eslint-disable-next-line no-await-in-loop
      expect(await screen.findByText("Access Denied")).toBeInTheDocument();
      expect(
        screen.getByText("You do not have permission to view this page."),
      ).toBeInTheDocument();
      unmount();
    }

    // Write user can access /recordings
    const { unmount: unmountWrite } = renderWithContext(<App />, {
      initialEntries: ["/recordings"],
      auth: { enabled: true, onboarding_complete: true },
      user: writeUser,
    });
    await waitFor(() => {
      expect(screen.queryByText("Access Denied")).toBeNull();
    });
    unmountWrite();

    // auth.enabled === false allows unrestricted /recordings access
    renderWithContext(<App />, {
      initialEntries: ["/recordings"],
      auth: { enabled: false, onboarding_complete: false },
      user: null,
    });
    await waitFor(() => {
      expect(screen.queryByText("Access Denied")).toBeNull();
    });
  });
});
