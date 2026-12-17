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
    <MemoryRouter initialEntries={[{ pathname: "/children/new", state: { phone: "9811111111" } }]}>
      <AuthProvider>
        <Routes>
          <Route path="/children/new" element={<NewChild />} />
          <Route path="/visits/:visitId/speak" element={<div>SPEAK PAGE</div>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

async function fillDetails() {
  await userEvent.type(screen.getByLabelText("माँ का नाम"), "Sita Devi");
  await userEvent.type(screen.getByLabelText("बच्चे का नाम"), "Ravi");
  await userEvent.click(screen.getByRole("button", { name: "लड़का" }));
  await userEvent.click(screen.getByRole("button", { name: /आगे: सहमति/ }));
}

describe("NewChild", () => {
  beforeEach(() => vi.clearAllMocks());

  it("asks for consent with only the care record on by default", async () => {
    renderIt();
    await fillDetails();
    expect(screen.getByLabelText(/इलाज का रिकॉर्ड रखना/)).toBeChecked();
    expect(screen.getByLabelText(/इलाज का रिकॉर्ड रखना/)).toBeDisabled();
    for (const name of [/सिस्टम सुधारने/, /आवाज़ की रिकॉर्डिंग/, /फ़ॉलो-अप के लिए फ़ोन/]) {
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
    expect(await screen.findByText("SPEAK PAGE")).toBeInTheDocument();
    expect(api.createCaregiver).toHaveBeenCalledWith(expect.objectContaining({ phone: "9811111111", name: "Sita Devi", relation: "MOTHER" }));
    expect(api.createChild).toHaveBeenCalledWith(expect.objectContaining({ name: "Ravi", sex: "M", dobEstimated: true }));
    expect(api.createConsent).toHaveBeenCalledWith(
      expect.objectContaining({
        scopes: { careRecord: true, trainingUse: false, audioRecording: false, followUpContact: true },
        version: "consent-v1",
        method: "VOICE_PICTURE",
      }),
    );
    expect(api.startVisit).toHaveBeenCalledWith(children[0].children[0].childId, "C1");
  });

  it("will not continue without the required details", async () => {
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /आगे: सहमति/ }));
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });
});
