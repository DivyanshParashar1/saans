import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import { DEVICE_DELAYS } from "../parts/ExamParts";
import Exam from "../Exam";
import { aarav, renderAt, startVisit, wireApi } from "./screenTestUtils";

vi.mock("../../api/client", async (orig) => {
  const actual = await orig<typeof import("../../api/client")>();
  return { ...actual, api: { getVisit: vi.fn(), getChild: vi.fn(), setFinding: vi.fn(), assess: vi.fn(), me: vi.fn() } };
});

const V = startVisit.visitId;
const at = (step?: string) => renderAt(`/visits/${V}/exam${step ? `/${step}` : ""}`, "/visits/:visitId/exam/:step?", <Exam />);

beforeEach(() => {
  vi.clearAllMocks();
  DEVICE_DELAYS.connect = 5;
  DEVICE_DELAYS.read = 5;
});

describe("Exam: count", () => {
  it("starts on the count step with step progress and saves the tapped breaths as COUNTED", async () => {
    wireApi(startVisit);
    at();
    expect(await screen.findByText("चरण 1 / 4")).toBeInTheDocument();
    // threshold is information only, never a verdict
    expect(screen.getByText(/50 या ज़्यादा साँस प्रति मिनट = तेज़/)).toBeInTheDocument();
    const tap = screen.getByRole("button", { name: "दबाइए" });
    fireEvent.click(tap);
    fireEvent.click(tap);
    fireEvent.click(tap);
    expect(screen.getByTestId("tap-count")).toHaveTextContent("3");
    fireEvent.click(screen.getByRole("button", { name: "डेमो: 60 सेकंड पूरे करें" }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "breath_rate", 3, "COUNTED"));
    expect(await screen.findByText("गिनती (टाइमर)")).toBeInTheDocument();
  });

  it("saves a typed breath rate as MANUAL", async () => {
    wireApi(startVisit);
    at("count");
    await userEvent.click(await screen.findByRole("button", { name: "हाथ से डालें" }));
    const dlg = screen.getByRole("dialog");
    for (const d of ["5", "4"]) await userEvent.click(within(dlg).getByRole("button", { name: d }));
    await userEvent.click(within(dlg).getByRole("button", { name: "यह मान इस्तेमाल करें" }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "breath_rate", 54, "MANUAL"));
  });
});

describe("Exam: number", () => {
  it("fills SpO2 from the mock device and saves DEVICE", async () => {
    wireApi(startVisit);
    at("number");
    await userEvent.click(await screen.findByRole("button", { name: "SpO2" }));
    await userEvent.click(screen.getByRole("button", { name: "रीडिंग लें" }));
    const dlg = screen.getByRole("dialog");
    await userEvent.click(within(dlg).getAllByRole("button", { name: "डिवाइस से पढ़ें" })[0]);
    expect(await within(dlg).findByText("नकली डिवाइस (डेमो)")).toBeInTheDocument();
    await userEvent.click(within(dlg).getAllByRole("button", { name: "यह मान इस्तेमाल करें" })[0]);
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "spo2", expect.any(Number), "DEVICE"));
    const value = vi.mocked(api.setFinding).mock.calls[0][2] as number;
    expect(value).toBeGreaterThanOrEqual(50);
    expect(value).toBeLessThanOrEqual(100);
    expect(await screen.findByText("डिवाइस")).toBeInTheDocument();
  });

  it("refuses an out-of-range weight and keeps the dialog open", async () => {
    wireApi(startVisit);
    at("number");
    await userEvent.click(await screen.findByRole("button", { name: "रीडिंग लें" }));
    const dlg = screen.getByRole("dialog");
    for (const d of ["5", "0", "0"]) await userEvent.click(within(dlg).getByRole("button", { name: d }));
    await userEvent.click(within(dlg).getByRole("button", { name: "यह मान इस्तेमाल करें" }));
    expect(await within(dlg).findByRole("alert")).toHaveTextContent("1 से 40");
    expect(api.setFinding).not.toHaveBeenCalled();
  });

  it("saves a keypad temperature as MANUAL", async () => {
    wireApi(startVisit);
    at("number");
    await userEvent.click(await screen.findByRole("button", { name: "तापमान" }));
    await userEvent.click(screen.getByRole("button", { name: "रीडिंग लें" }));
    const dlg = screen.getByRole("dialog");
    for (const d of ["3", "8", "4"]) await userEvent.click(within(dlg).getByRole("button", { name: d }));
    await userEvent.click(within(dlg).getByRole("button", { name: "यह मान इस्तेमाल करें" }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "temp_c", 38.4, "MANUAL"));
  });
});

describe("Exam: picture", () => {
  it("saves chest indrawing as WORKER_OBSERVED", async () => {
    wireApi(startVisit);
    at("picture");
    await userEvent.click(await screen.findByRole("button", { name: "छाती का धँसना: हाँ" }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "chest_indrawing", true, "WORKER_OBSERVED"));
  });
});

describe("Exam: ask", () => {
  it("shows every sign as unanswered, then saves mother answers and worker checks with the right source", async () => {
    wireApi(startVisit);
    at("ask");
    const row = async (k: string) => screen.findByTestId(`fact-${k}`);
    const vomits = await row("danger_signs.vomits_everything");
    expect(vomits).toHaveAttribute("data-answered", "no");
    // nothing pre-ticked
    expect(within(vomits).queryAllByRole("button", { pressed: true })).toHaveLength(0);
    expect(within(vomits).getByText("जवाब बाकी")).toBeInTheDocument();
    expect(within(vomits).getByText("क्या बच्चा जो भी खाता-पीता है, सब उल्टी कर देता है?")).toBeInTheDocument();

    await userEvent.click(within(vomits).getByRole("button", { name: /नहीं$/ }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "danger_signs.vomits_everything", false, "CAREGIVER_ANSWER"));
    await waitFor(() => expect(within(vomits).getByRole("button", { name: /नहीं$/ })).toHaveAttribute("aria-pressed", "true"));
    expect(within(vomits).getByText("माँ ने बताया")).toBeInTheDocument();

    const cold = await row("red_flags.cold_hands_and_feet");
    await userEvent.click(within(cold).getByRole("button", { name: /हाँ$/ }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "red_flags.cold_hands_and_feet", true, "WORKER_OBSERVED"));
    // untouched signs stay unanswered
    expect(await row("danger_signs.convulsions")).toHaveAttribute("data-answered", "no");
  });

  it("shows an already-confirmed answer as answered and lets the worker change it", async () => {
    const v = structuredClone(startVisit);
    v.findings.dangerSigns = { convulsions: { value: true, source: "AGENT_SUGGESTED_CONFIRMED" } };
    wireApi(v);
    at("ask");
    const conv = await screen.findByTestId("fact-danger_signs.convulsions");
    expect(conv).toHaveAttribute("data-answered", "yes");
    expect(within(conv).getByText("बातचीत से, पुष्ट")).toBeInTheDocument();
    expect(within(conv).getByRole("button", { name: /हाँ$/ })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(within(conv).getByRole("button", { name: /नहीं$/ }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "danger_signs.convulsions", false, "CAREGIVER_ANSWER"));
  });

  it("asks infant signs only under 2 months", async () => {
    wireApi(startVisit);
    const { unmount } = at("ask");
    await screen.findByTestId("fact-danger_signs.convulsions");
    expect(screen.queryByTestId("fact-infant_signs.reduced_movement")).toBeNull();
    unmount();

    wireApi({ ...startVisit, ageMonths: 1 });
    at("ask");
    expect(await screen.findByTestId("fact-infant_signs.reduced_movement")).toBeInTheDocument();
    expect(screen.getByTestId("fact-infant_signs.abnormal_temperature")).toBeInTheDocument();
  });

  it("goes on to the review screen from the last step", async () => {
    wireApi(startVisit);
    at("ask");
    await userEvent.click(await screen.findByRole("link", { name: /समीक्षा/ }));
    expect(screen.getByTestId("where")).toHaveTextContent(`/visits/${V}/review`);
  });
});

describe("Exam: routing", () => {
  it("names the child from the visit", async () => {
    wireApi(startVisit);
    at("picture");
    expect((await screen.findAllByText(new RegExp(aarav.nameHi ?? aarav.name))).length).toBeGreaterThan(0);
  });
});
