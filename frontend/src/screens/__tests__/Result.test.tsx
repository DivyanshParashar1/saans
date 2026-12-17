import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, expect, test, vi } from "vitest";
import { api } from "../../api/client";
import assessed from "../../api/fixtures/visit_assessed.json";
import children from "../../api/fixtures/children.json";
import { AuthProvider } from "../../auth";
import { LangProvider } from "../../i18n";
import type { Visit } from "../../api/types";
import Result from "../Result";

vi.mock("../../api/client", () => ({
  api: { getVisit: vi.fn(), getChild: vi.fn(), setStatus: vi.fn() },
  ApiError: class extends Error {},
  getDevWorker: () => null,
  setDevWorker: () => {},
}));

const visit = assessed as unknown as Visit;

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

function renderResult() {
  return render(
    <LangProvider>
      <AuthProvider>
        <MemoryRouter initialEntries={["/visits/v1/result"]}>
          <Routes>
            <Route path="/visits/:visitId/result" element={<Result />} />
            <Route path="*" element={<Where />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </LangProvider>,
  );
}

beforeEach(() => {
  localStorage.setItem("saans.lang", "en");
  vi.mocked(api.getVisit).mockResolvedValue(visit);
  vi.mocked(api.getChild).mockResolvedValue(children[0].children[0] as never);
  vi.mocked(api.setStatus).mockResolvedValue({ ...visit, status: "CLOSED" });
});

test("shows the class, fired rules and the SpO2 recheck flag", async () => {
  renderResult();
  expect(await screen.findByRole("heading", { name: "Refer now" })).toBeInTheDocument();
  const items = screen.getAllByRole("listitem").map((li) => li.textContent);
  expect(items).toContain("General danger sign: convulsions");
  expect(items.some((x) => x?.startsWith("Breathing 56/min is fast"))).toBe(true);
  expect(screen.getByRole("alert")).toHaveTextContent("SpO2 93% is close to the 92% cut-off: measure again");
  expect(screen.getByRole("link", { name: "Print slip" })).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Show to mother" })).toBeInTheDocument();
});

test("no slip button without a referral", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, referral: undefined });
  renderResult();
  await screen.findByRole("heading", { name: "Refer now" });
  expect(screen.queryByRole("link", { name: "Print slip" })).not.toBeInTheDocument();
});

test("Finish closes the visit and goes to find", async () => {
  renderResult();
  await userEvent.click(await screen.findByRole("button", { name: "Finish" }));
  await waitFor(() => expect(api.setStatus).toHaveBeenCalledWith("v1", "CLOSED"));
  expect(await screen.findByTestId("where")).toHaveTextContent("/find");
});

test("a visit without rules goes back to review", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, rules: undefined, assessment: undefined });
  renderResult();
  expect(await screen.findByTestId("where")).toHaveTextContent("/visits/v1/review");
});
