import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { beforeEach, describe, expect, test } from "vitest";

import { SlowNetworkCard } from "components/recording/SlowNetworkCard";
import queryClient from "lib/api/client";
import type {
  SlowNetworkResponse,
  SlowNetworkSettings,
} from "lib/api/recording";

const CAMERAS = {
  gate: { name: "Front Gate" },
  yard: { name: "Backyard" },
  old: { name: "Old Camera" },
};
const WARN = "Only warn me";
const SWITCH = "Record the sub stream until the network recovers";

function serve(settings: Partial<SlowNetworkResponse>, fails = false) {
  let current: SlowNetworkResponse = {
    action: "warn",
    full_quality: [],
    without_sub_stream: [],
    ...settings,
  };
  const saved: Partial<SlowNetworkSettings>[] = [];
  const url = `${API_BASE_URL}/recording/slow_network`;
  server.use(
    http.get(url, () => HttpResponse.json(current)),
    http.put(url, async ({ request }) => {
      const body = (await request.json()) as Partial<SlowNetworkSettings>;
      saved.push(body);
      if (fails) {
        return HttpResponse.json({ error: "disk full" }, { status: 500 });
      }
      current = { ...current, ...body };
      return HttpResponse.json(current);
    }),
  );
  return saved;
}

const show = (cameras: Record<string, { name: string }> = CAMERAS) =>
  renderWithContext(<SlowNetworkCard cameras={cameras} />, { queryClient });

const choice = (name: string) =>
  screen.findByRole("radio", { name: new RegExp(`^${name}`) });

describe("SlowNetworkCard", () => {
  beforeEach(() => queryClient.clear());

  test("only warns unless somebody chooses more, and saves at once", async () => {
    const saved = serve({ without_sub_stream: ["old"] });
    show();
    expect(await choice(WARN)).toBeChecked();
    expect(screen.queryByLabelText("Always full quality")).toBeNull();

    fireEvent.click(await choice(SWITCH));
    expect(await screen.findByLabelText("Always full quality")).toBeVisible();
    expect(await choice(SWITCH)).toBeChecked();
    expect(
      screen.getByText("No sub stream, so always full quality: Old Camera"),
    ).toBeVisible();
    expect(saved).toEqual([{ action: "sub_stream" }]);
  });

  test("keeps full quality for chosen cameras", async () => {
    const saved = serve({
      action: "sub_stream",
      // The second one was removed from TNS meanwhile
      full_quality: ["yard", "gone"],
      without_sub_stream: ["old"],
    });
    show();
    const field = await screen.findByRole("combobox");
    expect(screen.getByText("Backyard")).toBeVisible();
    expect(screen.queryByText("gone")).toBeNull();

    fireEvent.mouseDown(field);
    const options = within(await screen.findByRole("listbox"));
    // A camera without a sub stream can not be switched anyway
    expect(options.getAllByRole("option").map((o) => o.textContent)).toEqual([
      "Front Gate",
      "Backyard",
    ]);
    fireEvent.click(options.getByText("Front Gate"));
    await waitFor(() =>
      expect(saved).toEqual([{ full_quality: ["yard", "gate"] }]),
    );
  });

  test("goes back to what is stored when saving fails", async () => {
    const saved = serve({}, true);
    show();
    fireEvent.click(await choice(SWITCH));
    await waitFor(() => expect(saved).toHaveLength(1));
    await waitFor(async () => expect(await choice(WARN)).toBeChecked());
    expect(await choice(WARN)).toBeEnabled();
  });

  test("works before any camera is added", async () => {
    serve({ action: "sub_stream" });
    show({});
    expect(await screen.findByLabelText("Always full quality")).toBeVisible();
    expect(screen.queryByText(/No sub stream/)).toBeNull();
  });
});
