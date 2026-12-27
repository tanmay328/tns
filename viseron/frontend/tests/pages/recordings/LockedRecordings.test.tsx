import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { beforeEach, describe, expect, test } from "vitest";

import { LockButton } from "components/recording/LockButton";
import { LockDialog } from "components/recording/LockDialog";
import queryClient from "lib/api/client";
import { type RecordingLock, findLock } from "lib/api/locks";
import type * as types from "lib/types";
import LockedRecordings from "pages/recordings/LockedRecordings";

const lock = (id: number, values: Partial<RecordingLock> = {}) => ({
  id,
  camera_identifier: "gate",
  camera_name: "Gate",
  start_timestamp: 1000,
  end_timestamp: 2000,
  reason: "Break-in",
  locked_by: "anna",
  created_at: "2026-12-26T01:00:00+00:00",
  expires_at: null,
  files: 1,
  size_bytes: 1024 ** 3,
  ...values,
});

const user = (role: string): types.AuthUserResponse =>
  ({
    id: "1",
    name: "",
    username: "anna",
    role,
    assigned_cameras: null,
    preferences: null,
  }) as types.AuthUserResponse;

const GATE = { identifier: "gate", name: "Gate" };
const YARD = { identifier: "yard", name: "Yard" };

let locks: RecordingLock[];
let added: Array<Record<string, unknown>>;
let removed: unknown[];

beforeEach(() => {
  locks = [lock(1)];
  added = [];
  removed = [];
  queryClient.clear();
  server.use(
    http.get(`${API_BASE_URL}/locks`, () =>
      HttpResponse.json({ locks, size_bytes: 5 * 1024 ** 3 }),
    ),
    http.post(`${API_BASE_URL}/locks`, async ({ request }) => {
      const body = (await request.json()) as Record<string, unknown>;
      added.push(body);
      return body.camera_identifier === "yard"
        ? HttpResponse.json(
            { status: 404, error: "Yard has no recording in this period" },
            { status: 404 },
          )
        : HttpResponse.json(lock(2));
    }),
    http.delete(`${API_BASE_URL}/locks/:id`, ({ params }) => {
      removed.push(params.id);
      locks = [];
      return HttpResponse.json({ success: true });
    }),
  );
});

describe("LockedRecordings", () => {
  test("lists the locks, and the Super Admin can unlock", async () => {
    renderWithContext(<LockedRecordings />, { user: user("admin") });
    const row = (await screen.findByText("Break-in")).closest("tr")!;
    expect(within(row).getByText("Gate")).toBeInTheDocument();
    expect(within(row).getByText(/by anna/)).toBeInTheDocument();
    expect(screen.getByText(/They use 5/)).toBeInTheDocument();
    expect(screen.getByText(/can still delete the files/)).toBeInTheDocument();
    fireEvent.click(within(row).getByRole("button", { name: "Unlock" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Unlock Gate,/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Unlock" }));
    expect(await screen.findByText(/Nothing is locked/)).toBeInTheDocument();
    expect(removed).toEqual(["1"]);
  });

  test("others can not unlock", async () => {
    renderWithContext(<LockedRecordings />, { user: user("write") });
    expect(await screen.findByText("Break-in")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Unlock" })).toBeNull();
    expect(
      await screen.findByRole("button", { name: "Lock recordings" }),
    ).toBeInTheDocument();
  });
});

describe("LockButton", () => {
  test("needs a reason", async () => {
    renderWithContext(
      <LockButton camera={GATE} start={3000} end={4000} lock={undefined} />,
      { user: user("write") },
    );
    fireEvent.click(screen.getByRole("button", { name: /^Lock/ }));
    const dialog = await screen.findByRole("dialog");
    const button = within(dialog).getByRole("button", { name: "Lock" });
    expect(button).toBeDisabled();
    fireEvent.change(within(dialog).getByLabelText(/Reason/), {
      target: { value: "  Police " },
    });
    fireEvent.click(button);
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(added).toEqual([
      {
        camera_identifier: "gate",
        start_timestamp: 3000,
        end_timestamp: 4000,
        reason: "Police",
        expires_at: null,
      },
    ]);
  });

  test("shows who locked it, and why", () => {
    renderWithContext(
      <LockButton camera={GATE} start={1500} end={1600} lock={lock(1)} />,
    );
    expect(
      screen.getByRole("link", { name: "Locked by anna: Break-in" }),
    ).toHaveAttribute("href", "/locked-recordings");
  });

  test("is not there for users who may not lock", () => {
    renderWithContext(
      <LockButton camera={GATE} start={3000} end={4000} lock={undefined} />,
      { user: user("read") },
    );
    expect(screen.queryByRole("button")).toBeNull();
  });
});

test("one camera without a recording does not stop the others", async () => {
  let closed = 0;
  renderWithContext(
    <LockDialog
      cameras={[GATE, YARD]}
      period={{ start: 3000, end: 4000 }}
      onClose={() => {
        closed += 1;
      }}
    />,
  );
  expect(screen.getByText(/of Gate and Yard until/)).toBeInTheDocument();
  fireEvent.change(screen.getByLabelText(/Reason/), {
    target: { value: "Police" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Lock" }));
  expect(await screen.findByText("Locked: Gate")).toBeInTheDocument();
  expect(
    await screen.findByText("Yard has no recording in this period"),
  ).toBeInTheDocument();
  expect(closed).toBe(1);
});

test("findLock looks at the camera and the time", () => {
  const all = [lock(1)];
  expect(findLock(all, "gate", 2000, 2500)?.id).toBe(1);
  expect(findLock(all, "gate", 2001, 2500)).toBeUndefined();
  expect(findLock(all, "yard", 1000, 2000)).toBeUndefined();
  expect(findLock(undefined, "gate", 1000, 2000)).toBeUndefined();
});
