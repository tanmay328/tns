import { fireEvent, screen, within } from "@testing-library/react";

/** Go from the Cameras page through the Add Devices chooser. */
export async function openAddDialog(
  mode: "nvr" | "direct" | "single",
): Promise<HTMLElement> {
  fireEvent.click(await screen.findByRole("button", { name: "Add Devices" }));
  const chooser = within(await screen.findByRole("dialog"));
  if (mode === "single") {
    fireEvent.click(
      chooser.getByRole("button", { name: /one camera by its rtsp address/i }),
    );
  } else {
    if (mode === "direct") {
      fireEvent.click(chooser.getByRole("radio", { name: /direct to ip/i }));
    }
    fireEvent.click(chooser.getByRole("button", { name: "Continue" }));
  }
  return screen.findByRole("dialog");
}
