import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../../api/client";
import children from "../../api/fixtures/children.json";
import events from "../../api/fixtures/events_suggestions.json";
import intakeStart from "../../api/fixtures/intake_start.json";
import intakeTurn from "../../api/fixtures/intake_turn.json";
import visitStart from "../../api/fixtures/visit_start.json";
import { startRecording } from "../../audio/recorder";
import { AuthProvider } from "../../auth";
import Speak from "../Speak";

vi.mock("../../api/client", async (orig) => ({
  ...(await orig<typeof import("../../api/client")>()),
  api: { getVisit: vi.fn(), getChild: vi.fn(), intake: vi.fn(), intakeAudio: vi.fn(), events: vi.fn(), decideSuggestion: vi.fn() },
  setDevWorker: vi.fn(),
  getDevWorker: vi.fn(() => null),
}));
vi.mock("../../audio/recorder", () => ({ startRecording: vi.fn() }));

const V = visitStart.visitId;

function renderIt() {
  return render(
    <MemoryRouter initialEntries={[`/visits/${V}/speak`]}>
      <AuthProvider>
        <Routes>
          <Route path="/visits/:visitId/speak" element={<Speak />} />
          <Route path="/visits/:visitId/exam" element={<div>EXAM PAGE</div>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe("Speak", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.getVisit).mockResolvedValue(visitStart as never);
    vi.mocked(api.getChild).mockResolvedValue(children[0].children[1] as never);
    vi.mocked(api.intake).mockResolvedValue(intakeStart as never);
  });

  it("asks the first question when the visit has no turns", async () => {
    renderIt();
    expect(await screen.findByText(intakeStart.questionHi!)).toBeInTheDocument();
    expect(api.intake).toHaveBeenCalledWith(V);
  });

  it("shows chips from a typed answer; confirm calls decideSuggestion, nothing is auto-confirmed", async () => {
    vi.mocked(api.intake).mockResolvedValueOnce(intakeStart as never).mockResolvedValueOnce(intakeTurn as never);
    vi.mocked(api.decideSuggestion).mockResolvedValue(visitStart as never);
    renderIt();
    await screen.findByText(intakeStart.questionHi!);
    await userEvent.type(screen.getByLabelText("माँ ने जो कहा, यहाँ लिखिए"), "char din se khansi hai");
    await userEvent.click(screen.getByRole("button", { name: "भेजें" }));
    expect(api.intake).toHaveBeenLastCalledWith(V, "char din se khansi hai");
    expect(await screen.findByText(/खांसी कितने दिन से: 4 दिन/)).toBeInTheDocument();
    expect(screen.getByText(/झटके \/ दौरे: हाँ/)).toBeInTheDocument();
    expect(screen.getByText("ये सिर्फ़ सुझाव हैं। ये कोई निर्णय नहीं लेते।")).toBeInTheDocument();
    expect(api.decideSuggestion).not.toHaveBeenCalled();
    await userEvent.click(screen.getAllByRole("button", { name: /सही है/ })[0]);
    expect(api.decideSuggestion).toHaveBeenCalledWith(V, intakeTurn.suggestions[0].eventId, "CONFIRMED");
    expect(await screen.findByText("पुष्ट किया")).toBeInTheDocument();
  });

  it("shows the typed box prominently when speech is unavailable", async () => {
    vi.mocked(startRecording).mockResolvedValue({ stop: () => ({ wavBase64: "AAAA", seconds: 1 }), cancel: vi.fn() });
    vi.mocked(api.intakeAudio).mockResolvedValue({ transcript: null, heard: false, error: "speech_unavailable" });
    renderIt();
    await screen.findByText(intakeStart.questionHi!);
    const mic = screen.getByRole("button", { name: "माइक" });
    await userEvent.click(mic);
    await userEvent.click(await screen.findByRole("button", { name: "माइक", pressed: true }));
    expect(api.intakeAudio).toHaveBeenCalledWith(V, "AAAA");
    expect(await screen.findByText(/आवाज़ पहचान अभी उपलब्ध नहीं है/)).toBeInTheDocument();
    expect(screen.getByLabelText("माँ ने जो कहा, यहाँ लिखिए")).toHaveFocus();
  });

  it("falls back to typing when the microphone is denied", async () => {
    vi.mocked(startRecording).mockRejectedValue(new Error("denied"));
    renderIt();
    await screen.findByText(intakeStart.questionHi!);
    await userEvent.click(screen.getByRole("button", { name: "माइक" }));
    expect(await screen.findByText(/माइक की अनुमति नहीं मिली/)).toBeInTheDocument();
  });

  it("restores suggestions and the last question when the visit already has turns", async () => {
    const v = { ...visitStart, intake: { ...visitStart.intake, turns: 2 } };
    vi.mocked(api.getVisit).mockResolvedValue(v as never);
    vi.mocked(api.events).mockImplementation((async (_id: string, type: string) =>
      type === "SUGGESTION" ? events : [{ type: "TURN", speaker: "AGENT", textHi: "पिछला सवाल", eventId: "t1", at: "" }]) as never);
    renderIt();
    expect(await screen.findByText("पिछला सवाल")).toBeInTheDocument();
    expect(await screen.findByText(/खांसी कितने दिन से: 4 दिन/)).toBeInTheDocument();
    expect(api.intake).not.toHaveBeenCalled();
  });

  it("goes to the exam when intake is over (400)", async () => {
    vi.mocked(api.intake).mockRejectedValue(new ApiError(400, "BAD_REQUEST", "intake is over"));
    renderIt();
    await waitFor(() => expect(screen.getByText("EXAM PAGE")).toBeInTheDocument());
  });

  it("Next goes to the exam", async () => {
    renderIt();
    await screen.findByText(intakeStart.questionHi!);
    await userEvent.click(screen.getByRole("button", { name: /आगे/ }));
    expect(await screen.findByText("EXAM PAGE")).toBeInTheDocument();
  });
});
