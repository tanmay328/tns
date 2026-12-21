import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { RequireRole } from "layouts/PrivateLayout";
import { Route, Routes } from "react-router-dom";
import { resetMockComponents } from "tests/mocks/helpers/components";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, beforeEach, describe, expect, test } from "vitest";

import AppFooter from "components/footer/Footer";
import AppDrawer from "components/header/Drawer";
import * as types from "lib/types";
import Components from "pages/Components";

const adminUser: types.AuthUserResponse = {
  id: "1",
  name: "Admin User",
  username: "admin",
  role: "admin",
  assigned_cameras: null,
  preferences: null,
};

const readUser: types.AuthUserResponse = {
  id: "2",
  name: "Read User",
  username: "viewer",
  role: "read",
  assigned_cameras: null,
  preferences: null,
};

describe("Components Page", () => {
  beforeEach(() => {
    resetMockComponents();
  });

  afterEach(() => {
    resetMockComponents();
  });

  test("renders all 24 user-facing components and hides internal data_stream by default", async () => {
    renderWithContext(<Components />, { user: adminUser });

    expect(
      await screen.findByTestId("component-card-ffmpeg"),
    ).toBeInTheDocument();
    expect(screen.getAllByTestId(/^component-card-/)).toHaveLength(24);
    expect(screen.getByText("Total: 24")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "FFmpeg" })).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Ultralytics YOLO" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Discord" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "NVR" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "go2rtc" })).toBeInTheDocument();
    expect(screen.queryByTestId("component-card-data_stream")).toBeNull();
  });

  test("toggles internal data_stream (25 total) and shows read-only diagnostics", async () => {
    renderWithContext(<Components />, { user: adminUser });

    await screen.findByTestId("component-card-ffmpeg");

    fireEvent.click(screen.getByLabelText(/Show internal \(data_stream\)/i));

    const dataStreamCard = await screen.findByTestId(
      "component-card-data_stream",
    );
    expect(screen.getAllByTestId(/^component-card-/)).toHaveLength(25);
    expect(screen.getByText("Total: 25")).toBeInTheDocument();
    expect(within(dataStreamCard).getByText("Data Stream")).toBeInTheDocument();

    fireEvent.click(
      within(dataStreamCard).getByRole("button", { name: "Inspect" }),
    );

    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByText(
        /Internal system component — read-only diagnostics/i,
      ),
    ).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Save" })).toBeNull();
    expect(
      within(dialog).queryByRole("button", { name: "Save & Reload" }),
    ).toBeNull();
    expect(
      within(dialog).queryByRole("button", { name: "Disable" }),
    ).toBeNull();
  });

  test("supports search, state filter, and domain/tag filters", async () => {
    renderWithContext(<Components />, { user: adminUser });

    await screen.findByTestId("component-card-ffmpeg");

    const searchInput = screen.getByLabelText("Search components");
    fireEvent.change(searchInput, { target: { value: "discord" } });
    expect(screen.getByTestId("component-card-discord")).toBeInTheDocument();
    expect(screen.queryByTestId("component-card-ffmpeg")).toBeNull();

    fireEvent.change(searchInput, { target: { value: "" } });
    expect(screen.getByTestId("component-card-ffmpeg")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Missing Dependency" }));
    const hailoCard = screen.getByTestId("component-card-hailo");
    const dlibCard = screen.getByTestId("component-card-dlib");
    expect(within(hailoCard).getByText("Hailo-8")).toBeInTheDocument();
    expect(
      within(hailoCard).getByText(/Supported on linux/i),
    ).toBeInTheDocument();
    expect(
      within(dlibCard).getByRole("heading", { name: "dlib" }),
    ).toBeInTheDocument();
    expect(
      within(dlibCard).getByText(/Missing Python package\(s\): dlib/i),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("component-card-ffmpeg")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "All States" }));
    fireEvent.click(screen.getByRole("button", { name: "notification" }));
    expect(screen.getByTestId("component-card-discord")).toBeInTheDocument();
    expect(screen.getByTestId("component-card-gotify")).toBeInTheDocument();
    expect(screen.getByTestId("component-card-telegram")).toBeInTheDocument();
    expect(screen.getByTestId("component-card-webhook")).toBeInTheDocument();
    expect(screen.queryByTestId("component-card-ffmpeg")).toBeNull();
  });

  test("preserves !secret, displays Schema Reference, reports invalid YAML, and saves Discord config", async () => {
    renderWithContext(<Components />, { user: adminUser });

    const discordCard = await screen.findByTestId("component-card-discord");
    fireEvent.click(
      within(discordCard).getByRole("button", { name: "Enable / Configure" }),
    );

    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByDisplayValue("!secret discord_webhook_url"),
    ).toBeInTheDocument();

    const yamlEditor = within(dialog).getByLabelText(
      "Component YAML",
    ) as HTMLTextAreaElement;
    expect(yamlEditor.value).toContain("!secret discord_webhook_url");

    fireEvent.click(
      within(dialog).getByRole("tab", { name: "Schema Reference" }),
    );
    expect(within(dialog).getByText("webhook_url")).toBeInTheDocument();
    expect(within(dialog).getByText("detection_label")).toBeInTheDocument();
    expect(within(dialog).getByText("send_thumbnail")).toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("tab", { name: "Configuration" }));

    const currentYamlEditor = within(dialog).getByLabelText(
      "Component YAML",
    ) as HTMLTextAreaElement;
    fireEvent.change(currentYamlEditor, {
      target: { value: "discord: [unclosed" },
    });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Save & Reload" }),
    );
    expect(
      await within(dialog).findByText(/Invalid YAML/i),
    ).toBeInTheDocument();

    fireEvent.change(currentYamlEditor, {
      target: {
        value:
          "discord:\n  webhook_url: !secret discord_webhook_url\n  detection_label: car\n  cameras:\n    camera_1: {}\n",
      },
    });
    fireEvent.click(
      within(dialog).getByRole("button", { name: "Save & Reload" }),
    );

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await waitFor(() =>
      expect(
        within(screen.getByTestId("component-card-discord")).getByText(
          "Loaded",
        ),
      ).toBeInTheDocument(),
    );

    fireEvent.click(
      within(screen.getByTestId("component-card-discord")).getByRole("button", {
        name: "Configure",
      }),
    );
    const reopenedDialog = await screen.findByRole("dialog");
    const reopenedYaml = (await within(reopenedDialog).findByLabelText(
      "Component YAML",
    )) as HTMLTextAreaElement;
    expect(reopenedYaml.value).toContain("!secret discord_webhook_url");
  });

  test("enforces admin RBAC in Drawer, Footer, and /components route guard", () => {
    const { unmount: unmountAdminDrawer } = renderWithContext(
      <AppDrawer drawerOpen setDrawerOpen={() => {}} />,
      {
        auth: { enabled: true, onboarding_complete: true },
        user: adminUser,
      },
    );
    expect(screen.getByRole("link", { name: "Components" })).toHaveAttribute(
      "href",
      "/components",
    );
    expect(
      screen.getByRole("link", { name: "Recording & Storage" }),
    ).toHaveAttribute("href", "/settings/recording");
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    unmountAdminDrawer();

    const { unmount: unmountNoAuthDrawer } = renderWithContext(
      <AppDrawer drawerOpen setDrawerOpen={() => {}} />,
      {
        auth: { enabled: false, onboarding_complete: true },
        user: null,
      },
    );
    expect(screen.getByRole("link", { name: "Components" })).toHaveAttribute(
      "href",
      "/components",
    );
    expect(
      screen.getByRole("link", { name: "Recording & Storage" }),
    ).toHaveAttribute("href", "/settings/recording");
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    unmountNoAuthDrawer();

    const { unmount: unmountReadDrawer } = renderWithContext(
      <AppDrawer drawerOpen setDrawerOpen={() => {}} />,
      {
        auth: { enabled: true, onboarding_complete: true },
        user: readUser,
      },
    );
    expect(screen.queryByRole("link", { name: "Components" })).toBeNull();
    expect(
      screen.queryByRole("link", { name: "Recording & Storage" }),
    ).toBeNull();
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
    unmountReadDrawer();

    const { unmount: unmountAdminFooter } = renderWithContext(<AppFooter />, {
      auth: { enabled: true, onboarding_complete: true },
      user: adminUser,
      initialEntries: ["/"],
    });
    expect(screen.getByRole("link", { name: "Components" })).toHaveAttribute(
      "href",
      "/components",
    );
    unmountAdminFooter();

    const { unmount: unmountReadFooter } = renderWithContext(<AppFooter />, {
      auth: { enabled: true, onboarding_complete: true },
      user: readUser,
      initialEntries: ["/"],
    });
    expect(screen.queryByRole("link", { name: "Components" })).toBeNull();
    unmountReadFooter();

    renderWithContext(
      <Routes>
        <Route element={<RequireRole userRole={["admin"]} />}>
          <Route path="/components" element={<Components />} />
        </Route>
      </Routes>,
      {
        initialEntries: ["/components"],
        auth: { enabled: true, onboarding_complete: true },
        user: readUser,
      },
    );
    expect(screen.getByText("Access Denied")).toBeInTheDocument();
    expect(screen.queryByTestId("component-card-ffmpeg")).toBeNull();
  });
});
