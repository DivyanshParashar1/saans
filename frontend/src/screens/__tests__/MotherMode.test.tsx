import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, expect, test, vi } from "vitest";
import { api } from "../../api/client";
import assessed from "../../api/fixtures/visit_assessed.json";
import { LangProvider } from "../../i18n";
import type { Visit } from "../../api/types";
import MotherMode from "../MotherMode";

vi.mock("../../api/client", () => ({
  api: { getVisit: vi.fn(), getChild: vi.fn() },
  ApiError: class extends Error {},
  getDevWorker: () => null,
  setDevWorker: () => {},
}));

const say = vi.fn();
vi.mock("../../components/Didi", () => ({ useSpeech: () => ({ say, stop: vi.fn(), talking: false }) }));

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
      <MemoryRouter initialEntries={["/visits/v1/mother"]}>
        <Routes>
          <Route path="/visits/:visitId/mother" element={<MotherMode />} />
          <Route path="/visits/:visitId/result" element={<div>Result review</div>} />
          </Routes>
      </MemoryRouter>
    </LangProvider>,
  );
}

beforeEach(() => {
  localStorage.removeItem("saans.lang");
  say.mockClear();
  vi.mocked(api.getVisit).mockResolvedValue(visit);
  vi.mocked(api.getChild).mockResolvedValue({} as never);
});

test("shows the family lines and the care steps in Hindi", async () => {
  renderIt();
  for (const line of visit.assessment!.familyHi) expect(await screen.findByText(line)).toBeInTheDocument();
  expect(screen.getByText("देखभाल कैसे करें")).toBeInTheDocument();
  for (const line of visit.assessment!.careHi) expect(screen.getByText(line)).toBeInTheDocument();
});

test("play uses the Polly audio when there is a link, else reads the lines", async () => {
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: /सुनिए|Listen/ }));
  expect(say).toHaveBeenCalledWith(expect.stringContaining(visit.assessment!.familyHi[0]), undefined, "hi");

  say.mockClear();
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, outputs: { audioUrl: "https://x/a.mp3" } });
  document.body.innerHTML = "";
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: /सुनिए|Listen/ }));
  expect(say).toHaveBeenCalledWith(expect.any(String), "https://x/a.mp3", "hi");
});

test("the family sees an unresolved referral warning and no false delivery status", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, referral: undefined, referralRouting: "UNRESOLVED", outputs: { audioUrl: "https://example.org/stale.mp3" } });
  renderIt();
  expect(await screen.findByRole("alert")).toHaveTextContent("रेफ़रल भेजा नहीं गया");
  expect(screen.queryByText(/sending the report/i)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: /सुनिए|Listen/ }));
  expect(say).toHaveBeenCalledWith(expect.stringContaining("रेफ़रल भेजा नहीं गया"), undefined, "hi");
});

test("shows the receiving facility and a locally generated QR", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({
    ...visit, display: { toFacilityName: "Sadar PHC" }, outputs: { familyPageUrl: "https://example.org/f" }
  });
  renderIt();
  expect(await screen.findByText(/Sadar PHC/)).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "QR code" })).toBeInTheDocument();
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

test("English uses only this visit's English care and ignores the Hindi recording, even after switching", async () => {
  localStorage.setItem("saans.lang", "en");
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, outputs: { audioUrl: "https://x/hi.mp3" } });
  renderIt();
  expect(await screen.findByText("Take your child to hospital now.")).toBeInTheDocument();
  expect(screen.getByText(/Keep the child warm/)).toBeInTheDocument();
  expect(screen.queryByText(visit.assessment!.familyHi[0])).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Listen" }));
  expect(say).toHaveBeenCalledWith(expect.stringContaining("Leave now."), undefined, "en");
  expect(say.mock.calls[0][0]).not.toMatch(/[\u0900-\u097f]/);
  await userEvent.click(screen.getByRole("button", { name: "हिन्दी" }));
  await userEvent.click(screen.getByRole("button", { name: "सुनिए" }));
  expect(say).toHaveBeenLastCalledWith(expect.stringContaining(visit.assessment!.familyHi[0]), "https://x/hi.mp3", "hi");
});

test("English refuses to read a partial or untranslated care plan", async () => {
  localStorage.setItem("saans.lang", "en");
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, assessment: {
    ...visit.assessment!, careEn: ["Incomplete", "Missing a line"], careHi: [visit.assessment!.careHi[0], "नई सलाह", "अन्य सलाह"],
  }});
  renderIt();
  expect(await screen.findByText(/English instructions are unavailable/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Listen" })).toBeDisabled();
  expect(screen.queryByText("नई सलाह")).toBeNull();
});

test("English reads the unresolved referral warning first and never plays the old Hindi recording", async () => {
  localStorage.setItem("saans.lang", "en");
  vi.mocked(api.getVisit).mockResolvedValue({
    ...visit, referral: undefined, referralRouting: "UNRESOLVED",
    display: { toFacilityName: "Stale destination" }, outputs: { audioUrl: "https://x/hi.mp3" },
  });
  renderIt();
  expect(await screen.findByRole("alert")).toHaveTextContent("Referral not sent");
  expect(screen.queryByText(/Stale destination/)).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Listen" }));
  expect(say).toHaveBeenCalledWith(expect.stringMatching(/^Referral not sent\..*Take your child/), undefined, "en");
});
