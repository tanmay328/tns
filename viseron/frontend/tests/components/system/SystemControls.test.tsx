import { fireEvent, screen, waitFor } from "@testing-library/react";
import { renderWithContext } from "tests/utils/renderWithContext";
import { describe, expect, test, vi } from "vitest";

import { SetupErrors } from "components/system/SetupErrors";
import { SystemControls } from "components/system/SystemControls";

const connectionWith = (sendMessagePromise: ReturnType<typeof vi.fn>) =>
  ({ connected: true, sendMessagePromise }) as any;

describe("SystemControls", () => {
  test("restarts only after the question is answered", async () => {
    const send = vi.fn().mockResolvedValue(undefined);
    renderWithContext(<SystemControls />, { connection: connectionWith(send) });

    fireEvent.click(screen.getByRole("button", { name: "Restart TNS" }));
    expect(screen.getByText(/recording of all cameras stop/)).toBeVisible();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(send).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());

    fireEvent.click(screen.getByRole("button", { name: "Restart TNS" }));
    fireEvent.click(screen.getByRole("button", { name: "Restart" }));
    expect(await screen.findByText(/TNS restarts/)).toBeVisible();
    expect(send).toHaveBeenCalledExactlyOnceWith({ type: "restart_tns" });
  });

  test.each([
    [{ success: true, restart_required: false }, "The settings are loaded."],
    [{ success: true, restart_required: true }, /need a restart/],
    [{ success: false, restart_required: false }, /not valid/],
  ])("says what reloading did: %o", async (result, text) => {
    const send = vi.fn().mockResolvedValue(result);
    renderWithContext(<SystemControls />, { connection: connectionWith(send) });

    fireEvent.click(screen.getByRole("button", { name: "Reload Settings" }));
    expect(await screen.findByText(text)).toBeVisible();
    expect(send).toHaveBeenCalledExactlyOnceWith({ type: "reload_config" });
  });

  test("shows why reloading failed", async () => {
    const send = vi.fn().mockRejectedValue(new Error("no answer"));
    renderWithContext(<SystemControls />, { connection: connectionWith(send) });

    fireEvent.click(screen.getByRole("button", { name: "Reload Settings" }));
    expect(await screen.findByText(/no answer/)).toBeVisible();
  });

  test("explains safe mode and leads to the logs", () => {
    renderWithContext(<SystemControls />, {
      viseronOverrides: { safeMode: true },
    });
    expect(screen.getByText(/safe mode/)).toBeVisible();
    expect(screen.getByRole("link", { name: "logs" })).toHaveAttribute(
      "href",
      "/settings/logs",
    );
  });

  test("cannot be used while TNS is away", () => {
    renderWithContext(<SystemControls />, {
      viseronOverrides: { connected: false },
    });
    expect(screen.getByRole("button", { name: "Restart TNS" })).toBeDisabled();
    expect(
      screen.getByRole("button", { name: "Reload Settings" }),
    ).toBeDisabled();
  });
});

describe("SetupErrors", () => {
  test("shows nothing without errors", () => {
    renderWithContext(<SetupErrors />);
    expect(screen.queryByText(/Setup Errors/)).toBeNull();
  });

  test("lists every error with its part and camera", () => {
    renderWithContext(<SetupErrors />, {
      viseronOverrides: {
        setupStatus: {
          components: [
            {
              name: "ffmpeg",
              state: "failed",
              validation_error: "host is missing",
              domains: [],
              errors: [
                {
                  source: "domain",
                  message: "no connection",
                  component_name: "ffmpeg",
                  domain: "camera",
                  identifier: "gate",
                },
              ],
            },
          ],
        } as any,
      },
    });
    expect(screen.getByText("Setup Errors (2)")).toBeVisible();
    expect(screen.getByText("host is missing")).toBeVisible();
    expect(screen.getByText("no connection")).toBeVisible();
    expect(screen.getByText("camera / gate")).toBeVisible();
  });
});
