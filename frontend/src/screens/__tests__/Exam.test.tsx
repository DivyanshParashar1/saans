import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import Exam from "../Exam";
import { diya, renderAt, startVisit, wireApi } from "./screenTestUtils";

vi.mock("../../api/client", async (orig) => {
  const actual = await orig<typeof import("../../api/client")>();
  return { ...actual, api: { events: vi.fn(), getVisit: vi.fn(), getChild: vi.fn(), setFinding: vi.fn(), assess: vi.fn(), me: vi.fn() } };
});

const V = startVisit.visitId;
const at = (step?: string) => renderAt(`/visits/${V}/exam${step ? `/${step}` : ""}`, "/visits/:visitId/exam/:step?", <Exam />);

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.events).mockResolvedValue([]);
});

describe("Exam: count", () => {
  it("starts on the count step with step progress and saves the tapped breaths as COUNTED", async () => {
    wireApi(startVisit);
    at();
    expect(await screen.findByText("चरण 1 / 4")).toBeInTheDocument();
    expect(screen.getByText("चित्र देखें · 3 चरण")).toBeInTheDocument();
    vi.useFakeTimers();
    try {
      fireEvent.click(screen.getByRole("button", { name: "60 सेकंड शुरू करें" }));
      expect(screen.queryByText("चित्र देखें · 3 चरण")).toBeNull();
      const tap = screen.getByRole("button", { name: "दबाइए" });
      for (let i = 0; i < 3; i++) fireEvent.click(tap);
      expect(screen.getByTestId("tap-count")).toHaveTextContent("3");
      act(() => vi.advanceTimersByTime(59_999));
      expect(api.setFinding).not.toHaveBeenCalled();
      act(() => vi.advanceTimersByTime(1));
      expect(api.setFinding).not.toHaveBeenCalled();
    } finally { vi.useRealTimers(); }
    fireEvent.click(screen.getByRole("button", { name: /गिनती सेव करें/ }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "breath_rate", 3, "COUNTED", expect.any(Number)));
    expect(await screen.findByText("गिनती (टाइमर)")).toBeInTheDocument();
  });

  it("discards a count when focus is interrupted", async () => {
    wireApi(startVisit);
    at();
    fireEvent.click(await screen.findByRole("button", { name: "60 सेकंड शुरू करें" }));
    fireEvent.click(screen.getByRole("button", { name: "दबाइए" }));
    fireEvent.blur(window);
    expect(screen.getByRole("alert")).toHaveTextContent("गिनती बीच में रुक गई");
    expect(screen.getByTestId("tap-count")).toHaveTextContent("0");
    expect(api.setFinding).not.toHaveBeenCalled();
  });

  it("saves a typed breath rate as MANUAL", async () => {
    wireApi(startVisit);
    at("count");
    await userEvent.click(await screen.findByRole("button", { name: "हाथ से डालें" }));
    const dlg = screen.getByRole("dialog");
    for (const d of ["5", "4"]) await userEvent.click(within(dlg).getByRole("button", { name: d }));
    await userEvent.click(within(dlg).getByRole("button", { name: "यह मान इस्तेमाल करें" }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "breath_rate", 54, "MANUAL", expect.any(Number)));
  });
});

describe("Exam: number", () => {
  it("takes a manual SpO2 reading, never a simulated device value", async () => {
    wireApi(startVisit);
    at("number");
    await userEvent.click(await screen.findByRole("button", { name: "SpO2" }));
    const label = screen.getByText("चित्र देखें · 4 चरण");
    await userEvent.click(label);
    const guide = label.closest("details")!;
    expect(guide).toHaveAttribute("open");
    expect(guide.querySelectorAll("li img[src]")).toHaveLength(4);
    expect(api.setFinding).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "रीडिंग लें" }));
    const dlg = screen.getByRole("dialog");
    expect(within(dlg).queryByRole("button", { name: "डिवाइस से पढ़ें" })).toBeNull();
    for (const d of ["9", "3"]) await userEvent.click(within(dlg).getByRole("button", { name: d }));
    await userEvent.click(within(dlg).getByRole("button", { name: "यह मान इस्तेमाल करें" }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "spo2", 93, "MANUAL", startVisit.version));
  });

  it("refuses zero weight and keeps the dialog open", async () => {
    wireApi(startVisit);
    at("number");
    await userEvent.click(await screen.findByRole("button", { name: "रीडिंग लें" }));
    const dlg = screen.getByRole("dialog");
    await userEvent.click(within(dlg).getByRole("button", { name: "0" }));
    await userEvent.click(within(dlg).getByRole("button", { name: "यह मान इस्तेमाल करें" }));
    expect(await within(dlg).findByRole("alert")).toHaveTextContent("0.1");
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
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "temp_c", 38.4, "MANUAL", expect.any(Number)));
  });
});

describe("Exam: picture", () => {
  it("saves chest indrawing as WORKER_OBSERVED", async () => {
    wireApi(startVisit);
    at("picture");
    await userEvent.click(await screen.findByRole("button", { name: "छाती का धँसना: हाँ" }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "chest_indrawing", true, "WORKER_OBSERVED", expect.any(Number)));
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
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "danger_signs.vomits_everything", false, "CAREGIVER_ANSWER", expect.any(Number)));
    await waitFor(() => expect(within(vomits).getByRole("button", { name: /नहीं$/ })).toHaveAttribute("aria-pressed", "true"));
    expect(within(vomits).getByText("माँ ने बताया")).toBeInTheDocument();

    const cold = await row("red_flags.cold_hands_and_feet");
    await userEvent.click(within(cold).getByRole("button", { name: /हाँ$/ }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "red_flags.cold_hands_and_feet", true, "WORKER_OBSERVED", expect.any(Number)));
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
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "danger_signs.convulsions", false, "CAREGIVER_ANSWER", expect.any(Number)));
  });

  it("only skips saved confirmations that match the most recent suggestion", async () => {
    const v = structuredClone(startVisit);
    v.findings.dangerSigns = {
      convulsions: { value: true, source: "AGENT_SUGGESTED_CONFIRMED" },
      vomits_everything: { value: false, source: "AGENT_SUGGESTED_CONFIRMED" }
    };
    wireApi(v);
    const confirmed = { type: "SUGGESTION", visitId: V, eventId: "a", status: "CONFIRMED", label: "danger_signs.convulsions", value: true };
    vi.mocked(api.events).mockResolvedValue([
      confirmed,
      { ...confirmed, eventId: "c", label: "danger_signs.vomits_everything", status: "SUGGESTED" },
      { ...confirmed, eventId: "b", label: "danger_signs.vomits_everything", value: false },
    ] as never);
    at("ask");
    expect(await screen.findByTestId("fact-danger_signs.vomits_everything")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByTestId("fact-danger_signs.convulsions")).toBeNull());
    expect(screen.getByTestId("review-cough_days")).toBeInTheDocument();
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
    expect((await screen.findAllByText(new RegExp(diya.nameHi ?? diya.name))).length).toBeGreaterThan(0);
  });
});

it("bundles a picture and bilingual guidance for every exam field", async () => {
  const { FACTS } = await import("../../labels");
  const { default: visuals } = await import("../parts/examVisuals.json");
  const assets = import.meta.glob("../../exam-art/*.svg");
  expect(Object.keys(visuals).sort()).toEqual(Object.keys(FACTS).sort());
  for (const steps of Object.values(visuals)) {
    expect(steps.length).toBeGreaterThan(0);
    for (const { image, hi, en } of steps) {
      expect(assets).toHaveProperty([`../../exam-art/${image}.svg`]);
      expect(hi.trim()).toMatch(/[\u0900-\u097f]/);
      expect(en.trim()).toMatch(/[a-z]/i);
    }
  }
});
