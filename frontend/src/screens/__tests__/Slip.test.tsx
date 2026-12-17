import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, expect, test, vi } from "vitest";
import { api } from "../../api/client";
import assessed from "../../api/fixtures/visit_assessed.json";
import children from "../../api/fixtures/children.json";
import { AuthProvider } from "../../auth";
import { LangProvider } from "../../i18n";
import type { Visit } from "../../api/types";
import Slip from "../Slip";

vi.mock("../../api/client", () => ({
  api: { getVisit: vi.fn(), getChild: vi.fn(), facility: vi.fn() },
  ApiError: class extends Error {},
  getDevWorker: () => null,
  setDevWorker: () => {},
}));

const visit = assessed as unknown as Visit;

function renderIt() {
  return render(
    <LangProvider>
      <AuthProvider>
        <MemoryRouter initialEntries={["/visits/v1/slip"]}>
          <Routes>
            <Route path="/visits/:visitId/slip" element={<Slip />} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </LangProvider>,
  );
}

beforeEach(() => {
  vi.mocked(api.getVisit).mockResolvedValue(visit);
  vi.mocked(api.getChild).mockResolvedValue(children[0].children[0] as never);
  vi.mocked(api.facility).mockImplementation(async (id: string) =>
    ({ facilityId: id, name: id === visit.referral!.toFacilityId ? "PHC Rampur" : "SC Kheri" }) as never,
  );
});

test("renders findings, rules, MO note and the referral facility", async () => {
  renderIt();
  const slip = await screen.findByRole("article", { name: "Referral slip" });
  expect(slip).toHaveTextContent("56 /min");
  expect(slip).toHaveTextContent("93 %");
  expect(slip).toHaveTextContent("Convulsions (fits)");
  expect(slip).toHaveTextContent("Breathing 56/min is fast for age 8 months");
  expect(slip).toHaveTextContent("Protocol condition: Severe pneumonia or very severe disease");
  expect(await screen.findByText(/PHC Rampur/)).toBeInTheDocument();
  expect(slip).toHaveTextContent(/QR code \(not available\)/);
});

test("shows the family page link when present and prints", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, outputs: { familyPageUrl: "https://x/p/abc" } });
  const print = vi.spyOn(window, "print").mockImplementation(() => {});
  renderIt();
  expect(await screen.findByText("https://x/p/abc")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /पर्ची छापें|Print slip/ }));
  expect(print).toHaveBeenCalled();
});
