import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { describe, expect, it, vi } from "vitest";

import {
  AiModelInUse,
  AiModelSelect,
} from "components/recording/AiModelSelect";
import type { AiModel, AiModels } from "lib/api/recording";

function model(id: string, changes: Partial<AiModel> = {}): AiModel {
  return {
    id,
    title: id,
    summary: `${id} summary.`,
    accuracy: "Good",
    speed: "Fast",
    installed: true,
    locked: false,
    suggested: false,
    ms: 25,
    cameras_counting: 5,
    cameras_smooth: 2,
    ...changes,
  };
}

function serve(changes: Partial<AiModels> = {}) {
  const page: AiModels = {
    models: [
      model("dfine_nano", { suggested: true }),
      model("rfdetr_small", { cameras_counting: 0 }),
      model("rfdetr_nano", { installed: false }),
      model("yolov8n.pt", { title: "YOLO", locked: true }),
    ],
    chip: "Test chip",
    chip_untested: false,
    measured: false,
    measuring: false,
    in_use: "dfine_nano",
    ...changes,
  };
  const measured = vi.fn();
  server.use(
    http.get(`${API_BASE_URL}/recording/ai/models`, () =>
      HttpResponse.json(page),
    ),
    http.post(`${API_BASE_URL}/recording/ai/measure`, () => {
      measured();
      return HttpResponse.json({ ...page, measuring: true }, { status: 202 });
    }),
  );
  return measured;
}

async function openList() {
  const box = await screen.findByRole("combobox", { name: "AI Model" });
  await waitFor(() => expect(box).not.toHaveAttribute("aria-disabled", "true"));
  fireEvent.mouseDown(box);
  return screen.findByRole("listbox");
}

describe("AiModelSelect", () => {
  it("offers the free models and locks YOLO", async () => {
    serve();
    const onChange = vi.fn();
    renderWithContext(<AiModelSelect value="dfine_nano" onChange={onChange} />);
    const list = await openList();
    const yolo = within(list).getByRole("option", { name: /YOLO/ });
    expect(yolo).toHaveAttribute("aria-disabled", "true");
    expect(yolo).toHaveTextContent("Licence needed");
    expect(within(yolo).getByLabelText("Locked")).toBeInTheDocument();
    expect(
      within(list).getByRole("option", { name: /dfine_nano/ }),
    ).toHaveTextContent(/Suggested for this PC.*Handles about 5 cameras here/);
    expect(
      within(list).getByRole("option", { name: /rfdetr_nano/ }),
    ).toHaveAttribute("aria-disabled", "true");

    const small = within(list).getByRole("option", { name: /rfdetr_small/ });
    expect(small).toHaveTextContent("Too slow for this PC");
    fireEvent.click(small);
    expect(onChange).toHaveBeenCalledWith("rfdetr_small");
  });

  it("explains a YOLO model from before, and changes nothing by itself", async () => {
    serve();
    const onChange = vi.fn();
    renderWithContext(<AiModelSelect value="yolov8s.pt" onChange={onChange} />);
    expect(await screen.findByText(/YOLO goes on for now/)).toBeInTheDocument();
    expect(
      screen.getByRole("combobox", { name: "AI Model" }),
    ).toHaveTextContent("YOLO");
    expect(onChange).not.toHaveBeenCalled();
  });

  it("measures, and warns about graphics cards nobody has tried", async () => {
    const measured = serve({ chip_untested: true });
    renderWithContext(<AiModelSelect value="dfine_nano" onChange={vi.fn()} />);
    expect(
      await screen.findByText(/not been tested on Test chip/),
    ).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Measure on this PC" }));
    expect(
      await screen.findByRole("button", { name: "Measuring..." }),
    ).toBeDisabled();
    expect(measured).toHaveBeenCalledOnce();
  });
});

describe("AiModelInUse", () => {
  it.each([
    ["the model that runs", "dfine_nano", "rfdetr_small", "dfine_nano"],
    ["YOLO from before by its name", "yolov8s.pt", "dfine_nano", "YOLO"],
    [
      "the saved model while no camera uses AI",
      null,
      "rfdetr_small",
      "rfdetr_small",
    ],
  ])("shows %s", async (_what, inUse, saved, shown) => {
    serve({ in_use: inUse });
    const onChange = vi.fn();
    renderWithContext(<AiModelInUse saved={saved} onChange={onChange} />);
    const name = await screen.findByText(shown);
    expect(name.parentElement).toHaveTextContent(
      `AI model: ${shown} (same for all cameras)`,
    );
    fireEvent.click(screen.getByRole("button", { name: "Change AI model" }));
    expect(onChange).toHaveBeenCalledOnce();
  });
});
