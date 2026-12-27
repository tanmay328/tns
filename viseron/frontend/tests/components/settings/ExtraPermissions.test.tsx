import { fireEvent, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import {
  ExtraPermissions,
  choicesFromUser,
} from "components/settings/user/ExtraPermissions";
import { PERMISSIONS } from "lib/permissions";
import { renderWithContext } from "tests/utils/renderWithContext";

describe("ExtraPermissions", () => {
  it("shows a note instead of switches for Super Admin", () => {
    renderWithContext(
      <ExtraPermissions userRole="admin" choices={{}} onChange={vi.fn()} />,
    );
    expect(
      screen.getByText("Super Admin always has every permission."),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("extra-permissions")).toBeNull();
  });

  it("disables Export for Live View Only and toggles the others", () => {
    const onChange = vi.fn();
    renderWithContext(
      <ExtraPermissions
        userRole="read"
        choices={choicesFromUser("read")}
        onChange={onChange}
      />,
    );
    expect(screen.getByLabelText("Export / download")).toBeDisabled();
    expect(screen.getByLabelText("Lock recordings")).toBeDisabled();
    expect(screen.getAllByText("needs Playback")).toHaveLength(2);
    expect(screen.getByLabelText("PTZ control")).toBeChecked();
    expect(screen.getByLabelText("Live snapshot")).not.toBeChecked();

    fireEvent.click(screen.getByLabelText("Live snapshot"));
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ [PERMISSIONS.liveSnapshot]: true }),
    );
  });

  it("marks a switch that differs from the role default", () => {
    renderWithContext(
      <ExtraPermissions
        userRole="write"
        choices={choicesFromUser("write", {
          grant: [],
          revoke: [PERMISSIONS.playbackExport],
        })}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByLabelText("Export / download")).not.toBeChecked();
    expect(screen.getByText("changed from role default")).toBeInTheDocument();
  });
});
