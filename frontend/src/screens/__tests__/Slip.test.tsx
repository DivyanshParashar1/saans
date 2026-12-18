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
  api: { getVisit: vi.fn(), getChild: vi.fn(), facility: vi.fn(), caregiver: vi.fn() },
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
  vi.mocked(api.caregiver).mockResolvedValue({ caregiverId: "c1", name: "Kavita", nameHi: "कविता", phone: "+919833333333", relation: "MOTHER" });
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
  expect(slip.querySelector("svg")).toBeNull();
});

test("shows the mother's name and phone, the worker's name and facility names", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({
    ...visit,
    display: { workerName: "Sunita", workerNameHi: "सुनीता", workerTitle: "SISTER", fromFacilityName: "Rampur Sub-Centre", toFacilityName: "Sadar PHC" },
  });
  renderIt();
  const slip = await screen.findByRole("article", { name: "Referral slip" });
  expect(await screen.findByText(/Kavita \/ कविता/)).toBeInTheDocument();
  expect(slip).toHaveTextContent("+919833333333");
  expect(slip).toHaveTextContent("Sister Sunita / सुनीता");
  expect(slip).toHaveTextContent("Rampur Sub-Centre");
  expect(slip).toHaveTextContent("Sadar PHC");
  expect(api.caregiver).toHaveBeenCalledWith(visit.caregiverId);
});

test("renders a scannable QR svg for the family page link and prints", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, outputs: { familyPageUrl: "https://x/p/abc" } });
  const print = vi.spyOn(window, "print").mockImplementation(() => {});
  renderIt();
  const qr = await screen.findByRole("img", { name: "QR code" });
  expect(qr.tagName.toLowerCase()).toBe("svg");
  expect(qr).toHaveAttribute("data-qr-url", "https://x/p/abc");
  expect(qr.querySelector("path")?.getAttribute("d")).toMatch(/^M\d+ \d+h1v1h-1z/);
  expect(screen.getByText("स्कैन करें: बच्चे की देखभाल की जानकारी और आवाज़")).toBeInTheDocument();
  expect(screen.getByText("Scan for care instructions and audio")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /पर्ची छापें|Print slip/ }));
  expect(print).toHaveBeenCalled();
});
