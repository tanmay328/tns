import { render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { HttpResponse, http } from "msw";
import { describe, expect, it } from "vitest";

import { RecordingTypeFilter } from "components/recording/RecordingTypeFilter";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";

const BUILTIN_LABELS = [
  "All",
  "24/7 Continuous",
  "Motion Events",
  "Trespassing",
];

function renderFilter() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <RecordingTypeFilter value="all" onChange={() => {}} />
    </QueryClientProvider>,
  );
}

describe("RecordingTypeFilter", () => {
  it("renders built-in chips when only built-in types are returned", async () => {
    server.use(
      http.get(`${API_BASE_URL}/events/types`, () =>
        HttpResponse.json({
          event_types: [
            { event_type: "motion", display_name: "Motion", category: "core" },
            {
              event_type: "trespass",
              display_name: "Trespass",
              category: "analytics",
              supports_snapshots: true,
            },
            {
              event_type: "people_counter",
              display_name: "People Counter",
              category: "analytics",
            },
          ],
        }),
      ),
    );

    renderFilter();

    for (const label of BUILTIN_LABELS) {
      expect(await screen.findByText(label)).toBeInTheDocument();
    }
    // No custom chip, and no duplicate Trespassing chip.
    expect(screen.queryByText("Door Open")).not.toBeInTheDocument();
    expect(screen.getAllByText("Trespassing")).toHaveLength(1);
  });

  it("falls back to built-in chips when the endpoint errors", async () => {
    server.use(
      http.get(`${API_BASE_URL}/events/types`, () =>
        HttpResponse.json({ error: "boom" }, { status: 500 }),
      ),
    );

    renderFilter();

    for (const label of BUILTIN_LABELS) {
      expect(await screen.findByText(label)).toBeInTheDocument();
    }
  });

  it("appends a registered custom event type dynamically", async () => {
    server.use(
      http.get(`${API_BASE_URL}/events/types`, () =>
        HttpResponse.json({
          event_types: [
            {
              event_type: "custom_door_open",
              display_name: "Door Open",
              category: "custom",
              storage_subdir: "door_open",
            },
          ],
        }),
      ),
    );

    renderFilter();

    await waitFor(() =>
      expect(screen.getByText("Door Open")).toBeInTheDocument(),
    );
    // Built-ins remain intact alongside the custom chip.
    expect(screen.getByText("All")).toBeInTheDocument();
  });
});
