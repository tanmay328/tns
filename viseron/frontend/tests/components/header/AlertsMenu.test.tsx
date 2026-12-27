import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { describe, expect, it } from "vitest";

import { AlertsMenu } from "components/header/AlertsMenu";
import type { SystemAlert } from "lib/api/alerts";
import queryClient from "lib/api/client";

const alert = (id: number, values: Partial<SystemAlert> = {}): SystemAlert => ({
  id,
  kind: "camera_offline",
  critical: true,
  title: `Gate ${id} offline`,
  message: `No video arrives from Gate ${id}.`,
  cameras: [`gate_${id}`],
  opened_at: "2026-12-25T01:00:00+00:00",
  closed_at: null,
  ...values,
});

const answer = (alerts: SystemAlert[]) =>
  server.use(
    http.get(`${API_BASE_URL}/alerts`, () => HttpResponse.json({ alerts })),
  );

describe("AlertsMenu", () => {
  it("counts and shows what is wrong now, and what was before", async () => {
    answer([
      alert(1),
      alert(2, { critical: false }),
      alert(3, { closed_at: "2026-12-25T02:00:00+00:00" }),
    ]);
    renderWithContext(<AlertsMenu isAdmin />);
    fireEvent.click(
      await screen.findByRole("button", { name: "Alerts: 2 open" }),
    );
    const open = within(screen.getByRole("list", { name: "Open alerts" }));
    expect(open.getByText("Gate 1 offline")).toBeInTheDocument();
    expect(open.getByText(/No video arrives from Gate 2/)).toBeInTheDocument();
    expect(open.queryByText("Gate 3 offline")).toBeNull();
    const earlier = within(
      screen.getByRole("list", { name: "Earlier alerts" }),
    );
    expect(earlier.getByText("Gate 3 offline")).toBeInTheDocument();
    expect(earlier.queryByText(/No video arrives/)).toBeNull();
    expect(screen.getByRole("link", { name: "Settings" })).toHaveAttribute(
      "href",
      "/settings/recording",
    );
  });

  it("keeps the report of a sleep until somebody has read it", async () => {
    const asleep = (id: number, closed_at: string | null) =>
      alert(id, {
        kind: "pc_asleep",
        title: `Asleep ${id}`,
        message: `Nothing was recorded in night ${id}.`,
        cameras: [],
        closed_at,
      });
    let closedAt: string | null = null;
    server.use(
      http.get(`${API_BASE_URL}/alerts`, () =>
        HttpResponse.json({
          alerts: [asleep(1, closedAt), asleep(2, "2026-12-24T09:00:00+00:00")],
        }),
      ),
      http.post(`${API_BASE_URL}/alerts/1/dismiss`, () => {
        closedAt = "2026-12-25T09:00:00+00:00";
        return HttpResponse.json({ success: true });
      }),
    );
    queryClient.clear();
    renderWithContext(<AlertsMenu isAdmin />, { queryClient });
    fireEvent.click(
      await screen.findByRole("button", { name: "Alerts: 1 open" }),
    );
    // The time it was read says nothing about the sleep
    expect(screen.getByText("Nothing was recorded in night 2.")).toBeVisible();
    expect(screen.queryByText(/Since/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Got it" }));
    expect(
      await screen.findByText("Everything is working."),
    ).toBeInTheDocument();
    expect(screen.getByText("Nothing was recorded in night 1.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Got it" })).toBeNull();
  });

  it("says that all is well, without settings for other users", async () => {
    answer([]);
    renderWithContext(<AlertsMenu isAdmin={false} />);
    fireEvent.click(await screen.findByRole("button", { name: "Alerts" }));
    expect(screen.getByText("Everything is working.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
  });

  it("does not claim that all is well when it can not know", async () => {
    server.use(
      http.get(`${API_BASE_URL}/alerts`, () =>
        HttpResponse.json({ error: "x" }, { status: 500 }),
      ),
    );
    renderWithContext(<AlertsMenu isAdmin />);
    fireEvent.click(await screen.findByRole("button", { name: "Alerts" }));
    expect(
      await screen.findByText("The alerts could not be loaded."),
    ).toBeInTheDocument();
  });
});
