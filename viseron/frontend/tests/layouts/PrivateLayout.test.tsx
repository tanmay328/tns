import { act, screen, waitFor } from "@testing-library/react";
import PrivateLayout from "layouts/PrivateLayout";
import { useEffect } from "react";
import {
  type NavigateFunction,
  Route,
  Routes,
  useNavigate,
} from "react-router-dom";
import { renderWithContext } from "tests/utils/renderWithContext";
import { beforeEach, expect, test, vi } from "vitest";

vi.mock("components/header/Header", () => ({ default: () => null }));
vi.mock("components/footer/Footer", () => ({ default: () => null }));
vi.mock("components/ScrollToTop", () => ({ ScrollToTopFab: () => null }));
vi.mock("context/ViseronContext", async (original) => ({
  ...(await original<typeof import("context/ViseronContext")>()),
  ViseronProvider: ({ children }: { children: React.ReactNode }) => children,
}));

const built: string[] = [];
let navigate: NavigateFunction;

function Page({ name }: { name: string }) {
  navigate = useNavigate();
  useEffect(() => {
    built.push(name);
  }, [name]);
  return <p>{name}</p>;
}

beforeEach(() => {
  built.length = 0;
});

test("a page is built once, and the old one stays until it has faded out", async () => {
  renderWithContext(
    <Routes>
      <Route element={<PrivateLayout />}>
        <Route path="/one" element={<Page name="one" />} />
        <Route path="/two" element={<Page name="two" />} />
      </Route>
    </Routes>,
    {
      auth: { enabled: false, onboarding_complete: true },
      initialEntries: ["/one"],
    },
  );
  expect(await screen.findByText("one")).toBeInTheDocument();

  act(() => {
    navigate("/two");
  });
  expect(screen.getByText("one")).toBeInTheDocument();
  expect(await screen.findByText("two")).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByText("one")).toBeNull());
  expect(built).toEqual(["one", "two"]);
});
