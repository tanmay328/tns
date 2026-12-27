import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { beforeEach, describe, expect, it } from "vitest";

import { AlertSettingsCard } from "components/recording/AlertSettingsCard";
import type { AlertSettingsResponse } from "lib/api/alerts";
import queryClient from "lib/api/client";

const defaults: AlertSettingsResponse = {
  offline_after_seconds: 60,
  channels: [],
  disk_action: "warn",
  disk_reserve_gb: null,
  available_channels: ["mqtt", "telegram"],
};

let saved: unknown[];

const show = (values: Partial<AlertSettingsResponse> = {}) => {
  let settings = { ...defaults, ...values };
  server.use(
    http.get(`${API_BASE_URL}/alerts/settings`, () =>
      HttpResponse.json(settings),
    ),
    http.put(`${API_BASE_URL}/alerts/settings`, async ({ request }) => {
      const body = (await request.json()) as Partial<AlertSettingsResponse>;
      saved.push(body);
      settings = { ...settings, ...body };
      return HttpResponse.json(settings);
    }),
    http.post(`${API_BASE_URL}/alerts/test`, () => {
      saved.push("test");
      return HttpResponse.json({ channels: settings.channels });
    }),
  );
  renderWithContext(<AlertSettingsCard />, { queryClient });
};

describe("AlertSettingsCard", () => {
  beforeEach(() => {
    saved = [];
    queryClient.clear();
  });

  it("saves the channels and sends a test", async () => {
    show();
    const telegram = await screen.findByRole("checkbox", { name: "Telegram" });
    const test = screen.getByRole("button", { name: "Send a test alert" });
    expect(screen.getByRole("checkbox", { name: "MQTT" })).not.toBeChecked();
    expect(test).toBeDisabled();
    fireEvent.click(telegram);
    await waitFor(() => expect(test).toBeEnabled());
    expect(telegram).toBeChecked();
    fireEvent.click(test);
    await waitFor(() =>
      expect(saved).toEqual([{ channels: ["telegram"] }, "test"]),
    );
  });

  it("only deletes recordings when the user wants it", async () => {
    show();
    expect(
      await screen.findByRole("radio", { name: /Only warn me/ }),
    ).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: /Delete the oldest/ }));
    await waitFor(() =>
      expect(saved).toEqual([{ disk_action: "delete_oldest" }]),
    );
  });

  it("saves the space to keep free when the field is left", async () => {
    show();
    const field = await screen.findByLabelText("Keep free (GB)");
    fireEvent.change(field, { target: { value: "0" } });
    fireEvent.blur(field);
    expect(screen.getByText(/Enter at least 1 GB/)).toBeInTheDocument();
    expect(saved).toEqual([]);
    fireEvent.change(field, { target: { value: "80" } });
    fireEvent.blur(field);
    await waitFor(() => expect(saved).toEqual([{ disk_reserve_gb: 80 }]));
    await waitFor(() => expect(field).toBeEnabled());
    fireEvent.change(field, { target: { value: "" } });
    fireEvent.blur(field);
    await waitFor(() => expect(saved).toHaveLength(2));
    expect(saved[1]).toEqual({ disk_reserve_gb: null });
  });

  it("explains how to get alerts elsewhere when nothing is set up", async () => {
    show({ available_channels: [] });
    expect(await screen.findByText(/Set up Telegram/)).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.queryByText("1 minute")).toBeNull();
  });

  it("can send messages right away", async () => {
    show({ offline_after_seconds: 45 });
    fireEvent.mouseDown(await screen.findByText("45 seconds"));
    fireEvent.click(await screen.findByRole("option", { name: "Right away" }));
    await waitFor(() => expect(saved).toEqual([{ offline_after_seconds: 0 }]));
  });
});
