import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import children from "../../api/fixtures/children.json";
import visitStart from "../../api/fixtures/visit_start.json";
import { AuthProvider } from "../../auth";
import NewChild from "../NewChild";

vi.mock("../../api/client", async (orig) => ({
  ...(await orig<typeof import("../../api/client")>()),
  api: { createCaregiver: vi.fn(), createChild: vi.fn(), createConsent: vi.fn(), startVisit: vi.fn() },
  setDevWorker: vi.fn(),
  getDevWorker: vi.fn(() => null),
}));

function renderIt() {
  return render(
    <MemoryRouter initialEntries={["/children/new"]}>
      <AuthProvider>
        <Routes>
          <Route path="/children/new" element={<NewChild initialPhone="9811111111" />} />
          <Route path="/visits/:visitId/talk" element={<div>TALK PAGE</div>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

async function fillDetails(consent = true) {
  await userEvent.type(screen.getByLabelText("ज़िला"), "Sitapur");
  await userEvent.type(screen.getByLabelText("राज्य"), "UP");
  await userEvent.click(screen.getByLabelText("समय से पहले जन्म"));
  await userEvent.type(screen.getByLabelText("माँ का नाम"), "Sita Devi");
  await userEvent.type(screen.getByLabelText("बच्चे का नाम"), "Ravi");
  await userEvent.click(screen.getByRole("button", { name: "लड़का" }));
  await userEvent.click(screen.getByRole("button", { name: /आगे: सहमति/ }));
  if (consent) {
    await userEvent.click(screen.getByLabelText(/इलाज का रिकॉर्ड रखना/));
    await userEvent.click(screen.getByRole("button", {name:"बोलकर / चित्र दिखाकर"}));
  }
}

describe("NewChild", () => {
  beforeEach(() => vi.clearAllMocks());

  it("requires explicit care consent and a method, with optional scopes off", async () => {
    renderIt();
    await fillDetails(false);
    const save = screen.getByRole("button", {name:/सेव करें और आगे बढ़ें/});
    expect(save).toBeDisabled();
    expect(screen.getByLabelText(/इलाज का रिकॉर्ड रखना/)).not.toBeChecked();
    await userEvent.click(screen.getByLabelText(/इलाज का रिकॉर्ड रखना/));
    expect(save).toBeDisabled();
    await userEvent.click(screen.getByRole("button", {name:"हस्ताक्षर"}));
    expect(save).toBeEnabled();
    for (const name of [/सिस्टम सुधारने/, /फ़ॉलो-अप के लिए फ़ोन/]) {
      expect(screen.getByLabelText(name)).not.toBeChecked();
    }
  });

  it("creates caregiver, child and consent, then starts the visit", async () => {
    vi.mocked(api.createCaregiver).mockResolvedValue(children[0].caregiver as never);
    vi.mocked(api.createChild).mockResolvedValue(children[0].children[0] as never);
    vi.mocked(api.createConsent).mockResolvedValue({ consentId: "C1" });
    vi.mocked(api.startVisit).mockResolvedValue(visitStart as never);
    renderIt();
    await fillDetails();
    await userEvent.click(screen.getByLabelText(/फ़ॉलो-अप के लिए फ़ोन/));
    await userEvent.click(screen.getByRole("button", { name: /सेव करें और आगे बढ़ें/ }));
    expect(await screen.findByText("TALK PAGE")).toBeInTheDocument();
    expect(api.createCaregiver).toHaveBeenCalledWith(expect.objectContaining({ phone: "9811111111", name: "Sita Devi", relation: "MOTHER" }));
    expect(api.createChild).toHaveBeenCalledWith(expect.objectContaining({ name: "Ravi", sex: "M", dobEstimated: true, conditions:[{code:"premature", source:"CAREGIVER_REPORTED"}] }));
    expect(api.createConsent).toHaveBeenCalledWith(
      expect.objectContaining({
        scopes: { careRecord: true, trainingUse: false, audioRecording: false, followUpContact: true },
        version: "web-consent-v2",
        method: "VOICE_PICTURE",
      }),
    );
    expect(api.startVisit).toHaveBeenCalledWith(children[0].children[0].childId, "C1", expect.any(String));
  });

  it("retries lost responses with stable, independent request IDs for all four steps", async () => {
    const lost = new Error("Offline");
    vi.mocked(api.createCaregiver).mockRejectedValueOnce(lost).mockResolvedValue(children[0].caregiver as never);
    vi.mocked(api.createChild).mockRejectedValueOnce(lost).mockResolvedValue(children[0].children[0] as never);
    vi.mocked(api.createConsent).mockRejectedValueOnce(lost).mockResolvedValue({ consentId: "C1" });
    vi.mocked(api.startVisit).mockRejectedValueOnce(lost).mockResolvedValue(visitStart as never);
    renderIt();
    await fillDetails();
    for (let i = 0; i < 5; i++) {
      await userEvent.click(screen.getByRole("button", { name: /सेव करें और आगे बढ़ें/ }));
    }
    expect(await screen.findByText("TALK PAGE")).toBeInTheDocument();
    const ids = [api.createCaregiver, api.createChild, api.createConsent].map((fn) => {
      const calls = vi.mocked(fn).mock.calls;
      expect(calls).toHaveLength(2);
      expect(calls[0]).toEqual(calls[1]);
      return calls[0][0].requestId;
    });
    const starts = vi.mocked(api.startVisit).mock.calls;
    expect(starts[0]).toEqual(starts[1]);
    ids.push(starts[0][2]);
    expect(new Set(ids).size).toBe(4);
    for (const id of ids) expect(id).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  });

  it("will not continue without the required details", async () => {
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /आगे: सहमति/ }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
