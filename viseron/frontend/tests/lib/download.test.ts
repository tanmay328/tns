import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { afterEach, expect, test, vi } from "vitest";

import { downloadFile } from "lib/api/download";

afterEach(() => vi.restoreAllMocks());

test.each(["C:\\TNS\\downloads\\gate.zip", "/tmp/tns/downloads/gate.zip"])(
  "saves %s without the folders of the server",
  async (filename) => {
    window.URL.createObjectURL = vi.fn(() => "blob:x");
    window.URL.revokeObjectURL = vi.fn();
    server.use(
      http.get(`${API_BASE_URL}/download`, () => HttpResponse.text("video")),
    );
    const names: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(
      function click(this: HTMLAnchorElement) {
        names.push(this.download);
      },
    );
    await downloadFile({ filename, token: "1" }, "toast", "Gate");
    expect(names).toEqual(["gate.zip"]);
  },
);
