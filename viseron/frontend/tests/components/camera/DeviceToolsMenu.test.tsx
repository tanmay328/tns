import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { DeviceToolsMenu } from "components/camera/DeviceToolsMenu";
import queryClient from "lib/api/client";

import { API_BASE_URL } from "../../mocks/handlers";
import { server } from "../../mocks/server";
import { renderWithContext } from "../../utils/renderWithContext";

const JOB_ID = "a".repeat(32);

function standalone(id: string, name: string, host: string) {
  return {
    id,
    role: "standalone",
    host,
    name,
    status: "online",
    channels: [{ identifier: id, name, status: "online" }],
    counts: { total: 1, online: 1, idle: 0, offline: 0, failed: 0 },
    info: { model: "M1" },
  };
}

function scanned(host: string, extra = {}) {
  return {
    host,
    brand: "hikvision",
    model: `Model ${host}`,
    serial: "",
    mac: `mac-${host}`,
    onvif_uuid: "",
    firmware: "",
    netmask: "",
    gateway: "",
    dhcp: false,
    http_port: 80,
    state: "new",
    reachable: true,
    address_conflict: false,
    can_activate: true,
    ...extra,
  };
}

let posted: Record<string, unknown>;

function mockJob(kind: string, items: object[]) {
  server.use(
    http.post(`${API_BASE_URL}/provision/${kind}`, async ({ request }) => {
      posted[kind] = await request.json();
      return HttpResponse.json({ job_id: JOB_ID }, { status: 202 });
    }),
    http.get(`${API_BASE_URL}/provision/jobs/${JOB_ID}`, () =>
      HttpResponse.json({ id: JOB_ID, kind, done: true, items }),
    ),
  );
}

function openTool(label: string, onAddActivated = vi.fn()) {
  renderWithContext(<DeviceToolsMenu onAddActivated={onAddActivated} />);
  fireEvent.click(screen.getByRole("button", { name: "Device tools" }));
  fireEvent.click(screen.getByText(label));
}

function type(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

beforeEach(() => {
  posted = {};
  queryClient.clear();
  server.use(
    http.get(`${API_BASE_URL}/cameras/devices`, () =>
      HttpResponse.json({
        devices: [
          standalone("gate", "Gate", "192.0.2.20"),
          standalone("gate_wide", "Gate wide", "192.0.2.20"),
          standalone("yard", "Yard", "192.0.2.21"),
          { ...standalone("nvr", "Recorder", "192.0.2.10"), role: "nvr" },
        ],
      }),
    ),
  );
});

describe("DeviceToolsMenu", () => {
  it("changes a password once per physical camera and shows each result", async () => {
    mockJob("password", [
      {
        key: "gate",
        name: "Gate",
        host: "192.0.2.20",
        status: "ok",
        message: "Password changed",
      },
      {
        key: "yard",
        name: "Yard",
        host: "192.0.2.21",
        status: "failed",
        message: "The camera is not answering",
      },
    ]);
    openTool("Change password");

    expect(await screen.findByText("Gate, Gate wide")).toBeInTheDocument();
    expect(screen.queryByText("Recorder")).not.toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("Select Gate, Gate wide"));
    fireEvent.click(screen.getByLabelText("Select Yard"));
    const submit = screen.getByRole("button", { name: "Change 2 cameras" });
    expect(submit).toBeDisabled();
    type("New password", "newpass456");
    type("Repeat password", "newpass457");
    expect(submit).toBeDisabled();
    type("Repeat password", "newpass456");
    fireEvent.click(submit);

    expect(
      await screen.findByText("The camera is not answering"),
    ).toBeInTheDocument();
    expect(screen.getByText(/Finished 1 of 2/)).toBeInTheDocument();
    expect(posted.password).toEqual({
      identifiers: ["gate", "yard"],
      new_password: "newpass456",
    });
  });

  it("suggests free addresses and sends one per camera", async () => {
    mockJob("network", []);
    openTool("Change IP address");

    fireEvent.click(await screen.findByLabelText("Select Gate, Gate wide"));
    fireEvent.click(screen.getByLabelText("Select Yard"));
    type("First new address", "192.0.2.21");
    type("Gateway", "192.0.2.1");
    // .21 is Yard's current address, so the suggestions start after it.
    expect(
      screen.getByLabelText("New address for Gate, Gate wide"),
    ).toHaveValue("192.0.2.22");
    type("New address for Yard", "192.0.2.22");
    const submit = screen.getByRole("button", { name: "Change 2 cameras" });
    expect(submit).toBeDisabled();
    type("New address for Yard", "192.0.2.40");
    fireEvent.click(submit);

    await waitFor(() =>
      expect(posted.network).toEqual({
        cameras: [
          { identifier: "gate", ip: "192.0.2.22" },
          { identifier: "yard", ip: "192.0.2.40" },
        ],
        prefix: 24,
        gateway: "192.0.2.1",
        dns: "",
        allow_other_network: false,
      }),
    );
  });

  it("sets clocks from a time server", async () => {
    mockJob("time", []);
    openTool("Set clocks");
    fireEvent.click(await screen.findByLabelText("Select Yard"));
    fireEvent.click(screen.getByLabelText(/Follow a time server/));
    const submit = screen.getByRole("button", { name: "Change 1 camera" });
    expect(submit).toBeDisabled();
    type("Time server", "192.0.2.1");
    fireEvent.click(submit);
    await waitFor(() =>
      expect(posted.time).toEqual({
        identifiers: ["yard"],
        ntp_server: "192.0.2.1",
        set_timezone: true,
      }),
    );
  });

  it("activates new cameras and hands them to the add wizard", async () => {
    server.use(
      http.post(`${API_BASE_URL}/provision/scan`, () =>
        HttpResponse.json({
          cameras: [
            scanned("192.0.2.64"),
            scanned("192.0.2.65", { reachable: false }),
            scanned("192.0.2.66", { can_activate: false, brand: "dahua" }),
            scanned("192.0.2.67", { state: "ready" }),
          ],
        }),
      ),
    );
    mockJob("activate", [
      {
        key: "192.0.2.64",
        name: "Model 192.0.2.64",
        host: "192.0.2.64",
        status: "ok",
        message: "Password set",
      },
    ]);
    const onAdd = vi.fn();
    openTool("Set up new cameras", onAdd);
    fireEvent.click(screen.getByRole("button", { name: "Search network" }));

    expect(await screen.findByText("Model 192.0.2.64")).toBeInTheDocument();
    expect(screen.queryByText("Model 192.0.2.67")).not.toBeInTheDocument();
    expect(screen.getByText(/Not reachable/)).toBeInTheDocument();
    expect(
      within(
        screen.getByTestId("checklist-row-192.0.2.66-mac-192.0.2.66"),
      ).getByRole("button", { name: "Open setup page" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Select Model 192.0.2.66")).toBeDisabled();

    fireEvent.click(screen.getByLabelText("Select Model 192.0.2.64"));
    type("New password", "newpass456");
    type("Repeat password", "newpass456");
    fireEvent.click(screen.getByRole("button", { name: "Set password on 1" }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Add 1 to TNS" }),
    );

    expect(posted.activate).toEqual({
      cameras: [
        {
          host: "192.0.2.64",
          brand: "hikvision",
          http_port: 80,
          name: "Model 192.0.2.64",
        },
      ],
      password: "newpass456",
    });
    expect(onAdd).toHaveBeenCalledWith({
      hosts: ["192.0.2.64"],
      password: "newpass456",
    });
  });

  it("finds a moved camera and updates TNS", async () => {
    server.use(
      http.post(`${API_BASE_URL}/provision/find-moved`, () =>
        HttpResponse.json({
          moved: [
            {
              identifier: "gate",
              name: "Gate",
              old_host: "192.0.2.20",
              new_host: "192.0.2.99",
              model: "M1",
            },
          ],
          unidentified: ["Yard"],
        }),
      ),
    );
    mockJob("adopt", []);
    openTool("Find moved cameras");
    fireEvent.click(screen.getByRole("button", { name: "Search network" }));
    fireEvent.click(await screen.findByLabelText("Select Gate"));
    expect(
      screen.getByText(/1 camera \(Yard\) has no saved serial/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Update 1 in TNS" }));
    await waitFor(() =>
      expect(posted.adopt).toEqual({
        cameras: [{ identifier: "gate", host: "192.0.2.99" }],
      }),
    );
  });
});
