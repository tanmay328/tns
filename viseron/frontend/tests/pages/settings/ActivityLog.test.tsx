import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { beforeEach, describe, expect, test } from "vitest";

import type { AuditEntry } from "lib/api/audit";
import queryClient from "lib/api/client";
import ActivityLog from "pages/settings/ActivityLog";

const entry = (id: number, values: Partial<AuditEntry> = {}): AuditEntry => ({
  id,
  created_at: "2026-12-26T01:00:00+00:00",
  user_name: "anna",
  user_role: "write",
  address: "192.0.2.7",
  forwarded_for: null,
  action: "download",
  description: `Downloaded ${id}`,
  target: "",
  cameras: [],
  result: "ok",
  ...values,
});

let asked: URLSearchParams[];
let saved: unknown[];

const answer = (pages: Record<string, AuditEntry[]>) =>
  server.use(
    http.get(`${API_BASE_URL}/audit`, ({ request }) => {
      const params = new URL(request.url).searchParams;
      asked.push(params);
      const before = params.get("before_id") ?? "";
      return HttpResponse.json({
        entries: pages[before] ?? [],
        has_more: before === "" && Object.keys(pages).length > 1,
      });
    }),
    http.get(`${API_BASE_URL}/audit/users`, () =>
      HttpResponse.json({ users: ["anna", "ben"] }),
    ),
    http.get(`${API_BASE_URL}/audit/settings`, () =>
      HttpResponse.json({ keep_days: 365 }),
    ),
    http.put(`${API_BASE_URL}/audit/settings`, async ({ request }) => {
      const body = await request.json();
      saved.push(body);
      return HttpResponse.json(body);
    }),
  );

const choose = async (label: string, option: string) => {
  fireEvent.mouseDown(screen.getByRole("combobox", { name: label }));
  fireEvent.click(await screen.findByRole("option", { name: option }));
};

describe("ActivityLog", () => {
  beforeEach(() => {
    asked = [];
    saved = [];
    queryClient.clear();
  });

  test("says who did what, with the names of the cameras", async () => {
    answer({
      "": [
        entry(9, { cameras: ["Gate", "Yard"], target: "2026-12-26" }),
        entry(8, {
          user_name: null,
          user_role: null,
          description: "Failed to sign in",
          result: "refused",
          forwarded_for: "203.0.113.5",
        }),
      ],
    });
    renderWithContext(<ActivityLog />, { queryClient });
    const first = within(await screen.findByTestId("audit-9"));
    expect(first.getByText("Gate and Yard")).toBeVisible();
    expect(first.getByText("Live View + Playback")).toBeVisible();
    expect(first.getByText("Done")).toBeVisible();
    const second = within(screen.getByTestId("audit-8"));
    expect(second.getByText("Nobody signed in")).toBeVisible();
    expect(second.getByText("Refused")).toBeVisible();
    expect(second.getByText(/a proxy says 203\.0\.113\.5/)).toBeVisible();
    expect(screen.queryByRole("button", { name: /delete/i })).toBeNull();
  });

  test("filters and shows older entries", async () => {
    answer({ "": [entry(9)], "9": [entry(3)] });
    renderWithContext(<ActivityLog />, { queryClient });
    fireEvent.click(
      await screen.findByRole("button", { name: "Show older entries" }),
    );
    expect(await screen.findByText("Downloaded 3")).toBeVisible();
    expect(screen.getByText("Downloaded 9")).toBeVisible();
    await choose("User", "ben");
    await choose("What", "Deletions");
    await waitFor(() => {
      const last = asked[asked.length - 1];
      expect(last.get("user")).toBe("ben");
      expect(last.get("action")).toBe("delete");
      expect(Number(last.get("from"))).toBeGreaterThan(0);
    });
    await choose("Time", "All");
    await waitFor(() => expect(asked[asked.length - 1].get("from")).toBeNull());
  });

  test("says so when there is nothing, and saves how long to keep", async () => {
    answer({ "": [] });
    renderWithContext(<ActivityLog />, { queryClient });
    expect(await screen.findByText(/Nothing was found/)).toBeVisible();
    expect(
      screen.getByRole("button", { name: "Download list" }),
    ).toBeDisabled();
    await screen.findByRole("combobox", { name: "Keep entries for" });
    await choose("Keep entries for", "Forever");
    await waitFor(() => expect(saved).toEqual([{ keep_days: 0 }]));
  });
});
