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
import { qrPath } from "../parts/SlipQr";

vi.mock("../../api/client", async (orig) => ({
  ...(await orig<typeof import("../../api/client")>()),
  api: { getVisit: vi.fn(), getChild: vi.fn(), facility: vi.fn(), caregiver: vi.fn() },
  ApiError: class extends Error {},
  getDevWorker: () => null,
  setDevWorker: () => {},
}));

const visit = {
  ...assessed, visitId: "v1",
  assessment: { ...assessed.assessment,
    familyEn: ["Take your child to hospital now.", "Leave now.", "Bring the slip.", "Show it to the doctor."],
    careEn: ["Keep the child warm.", "Bring the child’s records.", "Stay with your child.", "Ask the nurse for help."],
    slipStatus: "ok", writerModelId: "test-writer", guardrail: { action: "NONE" } },
} as unknown as Visit;

function renderIt() {
  return render(
    <LangProvider>
      <AuthProvider>
        <MemoryRouter initialEntries={["/visits/v1/slip"]}>
          <Routes>
            <Route path="/visits/:visitId/slip" element={<Slip />} />
            <Route path="/visits/:visitId/result" element={<div>Result review</div>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </LangProvider>,
  );
}

beforeEach(() => {
  localStorage.setItem("saans.lang", "en");
  vi.mocked(api.caregiver).mockResolvedValue({ caregiverId: "c1", name: "Kavita", nameHi: "कविता", phone: "+919833333333", relation: "MOTHER" });
  vi.mocked(api.getVisit).mockResolvedValue(visit);
  vi.mocked(api.getChild).mockResolvedValue(children[0].children[1] as never);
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
  expect(slip).toHaveTextContent("QR unavailable");
  expect(slip).not.toHaveTextContent("Rules fired:");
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
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, outputs: { familyPageUrl: "https://x/p/abc?token=abc%2B123" } });
  const print = vi.spyOn(window, "print").mockImplementation(() => {});
  renderIt();
  const qr = await screen.findByRole("img", { name: "QR code" });
  expect(qr.tagName.toLowerCase()).toBe("svg");
  expect(qr).not.toHaveAttribute("data-qr-url");
  expect(qr.querySelector("path")?.getAttribute("d")).toBe(qrPath("https://x/p/abc?token=abc%2B123#en").d);
  expect(screen.getByText("Scan for care instructions and audio")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: /पर्ची छापें|Print slip/ }));
  expect(print).toHaveBeenCalled();
});

test.each([
  { familyPageUrl: "http://example.org/f" },
  { familyPageUrl: "https://example.org/f", qrExpiresAt: "2000-01-01T00:00:00Z" },
  { familyPageUrl: "https://example.org/f", qrExpiresAt: "malformed" },
  { familyPageUrl: "https://example.org/" + "x".repeat(3000) },
])("unusable signed link never blocks a written handover", async (outputs) => {
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, outputs, referral: undefined, referralRouting: "UNRESOLVED" });
  renderIt();
  expect(await screen.findByRole("alert")).toHaveTextContent("Referral not sent");
  expect(screen.queryByRole("img", { name: "QR code" })).toBeNull();
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, outputs: { familyPageUrl: "https://example.org/new" } });
  await userEvent.click(screen.getByRole("button", { name: "Refresh family link" }));
  expect(await screen.findByRole("img", { name: "QR code" })).toBeInTheDocument();
});

test("direct navigation rejects legacy text even when a signed family link is present", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({
    ...visit, assessment: { ...visit.assessment!, fallbackUsed: true },
    outputs: { familyPageUrl: "https://example.org/stale" },
  });
  renderIt();
  expect(await screen.findByText("Result review")).toBeInTheDocument();
  expect(screen.queryByText(visit.assessment!.familyHi[0])).toBeNull();
  expect(screen.queryByRole("img", { name: "QR code" })).toBeNull();
});
