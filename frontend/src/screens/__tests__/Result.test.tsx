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

vi.mock("../../api/client", async (orig) => ({
  ...(await orig<typeof import("../../api/client")>()),
  api: { getVisit: vi.fn(), getChild: vi.fn(), setStatus: vi.fn(), retrySlip: vi.fn() },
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
  vi.mocked(api.getChild).mockResolvedValue(children[0].children[1] as never);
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

test("an unresolved referral shows a warning and still offers a printed handover", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, referral: undefined });
  renderResult();
  await screen.findByRole("heading", { name: "Refer now" });
  expect(screen.getByRole("link", { name: "Print slip" })).toBeInTheDocument();
  expect(screen.getByRole("alert")).toHaveTextContent("Referral not sent");
});

test("Finish closes the visit and goes to find", async () => {
  renderResult();
  await userEvent.click(await screen.findByRole("button", { name: "Finish" }));
  await waitFor(() => expect(api.setStatus).toHaveBeenCalledWith("v1", "CLOSED", visit.version));
  expect(await screen.findByTestId("where")).toHaveTextContent("/find");
});

test("a visit without rules goes back to review", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, status: "REVIEW", rules: undefined, assessment: undefined });
  renderResult();
  expect(await screen.findByTestId("where")).toHaveTextContent("/visits/v1/review");
});

const opinion = {
  probableCondition: "Severe pneumonia",
  reasoning: "Fast breathing with a danger sign.",
  precautions: ["Keep the child warm", "Keep feeding"],
  consistentWithRules: true,
  modelId: "medgemma-4b",
  latencyMs: 900,
};

test("shows MedGemma's opinion when connected, and says so when it is not", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({
    ...visit, assessment: { ...visit.assessment!, clinicalOpinion: opinion, clinicalStatus: "ok" },
  });
  const { unmount } = renderResult();
  await screen.findByRole("heading", { name: "Refer now" });
  expect(screen.getByRole("region", { name: "MedGemma opinion" })).toHaveTextContent(opinion.probableCondition);
  // The model's explanation is shown as written, under the fired rules.
  expect(screen.getByRole("heading", { name: "Explanation" })).toBeInTheDocument();
  expect(screen.getByText(visit.assessment!.nurseExplanation.split("\n")[0], { exact: false })).toBeInTheDocument();
  unmount();
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, assessment: { ...visit.assessment!, clinicalStatus: "not_connected" } });
  renderResult();
  expect(await screen.findByText("MedGemma is not connected yet.")).toBeInTheDocument();
});

test("a failed slip shows the reason, no instructions, and can be written again", async () => {
  const failed = {
    ...visit,
    assessment: {
      ...visit.assessment!, slipStatus: "failed" as const, slipError: "chat model not available: throttled",
      nurseExplanation: "", moNote: "", familyHi: [], careHi: [],
    },
  };
  vi.mocked(api.getVisit).mockResolvedValue(failed);
  vi.mocked(api.retrySlip).mockResolvedValue({ ...visit, version: visit.version + 1 });
  renderResult();
  expect(await screen.findByText("The slip could not be written")).toBeInTheDocument();
  expect(screen.getByText("chat model not available: throttled")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Show to mother" })).toBeNull();
  await userEvent.click(screen.getByRole("button", { name: "Write the slip again" }));
  await waitFor(() => expect(api.retrySlip).toHaveBeenCalledWith(failed.visitId, failed.version));
  expect(await screen.findByRole("link", { name: "Show to mother" })).toBeInTheDocument();
});

test.each(["hi", "en"])("preserves disagreement and caution warnings in %s", async (lang) => {
  localStorage.setItem("saans.lang", lang);
  vi.mocked(api.getVisit).mockResolvedValue({
    ...visit, rules: { ...visit.rules!, cautionReason: "Check readings" },
    assessment: { ...visit.assessment!, escalations: [], clinicalOpinion: { ...opinion, consistentWithRules: false } },
  });
  renderResult();
  const alert = await screen.findByRole("alert");
  expect(alert).toHaveTextContent(lang === "hi" ? "सहायक राय अलग है" : "The advisory opinion differs");
  expect(alert).toHaveTextContent("Check readings");
  expect(alert).not.toHaveTextContent("MedGemma");
});

test("closed visits never request a second closure", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, status: "CLOSED" });
  renderResult();
  expect(await screen.findByRole("link", { name: "Back to child search" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Finish" })).toBeNull();
});

test.each(["ASSESSED", "CLOSED"] as const)("a partial %s response offers reload without returning to review", async status => {
  vi.mocked(api.getVisit).mockResolvedValueOnce({ ...visit, status, assessment: undefined });
  renderResult();
  await userEvent.click(await screen.findByRole("button", { name: "Reload visit" }));
  expect(await screen.findByRole("heading", { name: "Refer now" })).toBeInTheDocument();
});

test.each([
  { slipStatus: undefined }, { fallbackUsed: true }, { writerModelId: " " }, { guardrail: undefined },
  { guardrail: { action: "GUARDRAIL_INTERVENED" } }, { nurseExplanation: "" }, { moNote: "" },
  { careHi: ["one"] }, { familyHi: ["one", "two", "three"] },
])("unverified slip stays hidden with %j", async (invalid) => {
  vi.mocked(api.getVisit).mockResolvedValue({
    ...visit, status: "CLOSED", assessment: { ...visit.assessment!, ...invalid },
  });
  renderResult();
  expect(await screen.findByRole("heading", { name: "Refer now" })).toBeInTheDocument();
  expect(screen.getByText("The slip could not be written")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Print slip" })).toBeNull();
  expect(screen.queryByRole("link", { name: "Show to mother" })).toBeNull();
  expect(screen.queryByRole("button", { name: "Write the slip again" })).toBeNull();
  expect(screen.queryByRole("heading", { name: "Explanation" })).toBeNull();
});

test("an open Hindi-only visit can request verified English instructions", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({
    ...visit, assessment: { ...visit.assessment!, familyEn: undefined, careEn: undefined },
  });
  vi.mocked(api.retrySlip).mockResolvedValue({ ...visit, version: visit.version + 1 });
  renderResult();
  const retry = await screen.findByRole("button", { name: "Generate English instructions" });
  expect(screen.queryByRole("link", { name: "Show to mother" })).toBeNull();
  await userEvent.click(retry);
  expect(api.retrySlip).toHaveBeenCalledWith(visit.visitId, visit.version);
  expect(await screen.findByRole("link", { name: "Show to mother" })).toBeInTheDocument();
});
