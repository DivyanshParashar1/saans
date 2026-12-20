import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../../api/client";
import children from "../../api/fixtures/children.json";
import visitStart from "../../api/fixtures/visit_start.json";
import { AuthProvider } from "../../auth";
import FindChild from "../FindChild";

vi.mock("../../api/client", async (orig) => ({
  ...(await orig<typeof import("../../api/client")>()),
  api: { getVisit: vi.fn(), childVisits: vi.fn(), findChildren: vi.fn(), startVisit: vi.fn(), createConsent: vi.fn(), createChild: vi.fn(), createCaregiver: vi.fn() },
  setDevWorker: vi.fn(),
  getDevWorker: vi.fn(() => null),
}));

function renderIt() {
  return render(
    <MemoryRouter initialEntries={["/find"]}>
      <AuthProvider>
        <Routes>
          <Route path="/find" element={<FindChild />} />
          <Route path="/visits/:visitId/result" element={<div>RESULT PAGE</div>} />
          <Route path="/visits/:visitId/review" element={<div>REVIEW PAGE</div>} />
          <Route path="/visits/:visitId/talk" element={<div>TALK PAGE</div>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

async function typePhone(n: string) {
  await userEvent.type(screen.getByLabelText("माँ का मोबाइल नंबर"), n);
}

describe("FindChild", () => {
  beforeEach(() => vi.clearAllMocks());

  it("shows only the demo family lookup number on the search page", () => {
    renderIt();
    expect(screen.getByText(/कविता.*9833333333/)).toBeVisible();
    expect(screen.queryByText(/9811111111|9822222222/)).not.toBeInTheDocument();
  });

  it("searches by phone and lists the children, then starts a visit", async () => {
    vi.mocked(api.findChildren).mockResolvedValue(children as never);
    vi.mocked(api.startVisit).mockResolvedValue(visitStart as never);
    renderIt();
    expect(screen.getByRole("button", { name: "खोजें" })).toBeDisabled();
    await typePhone("9833333333");
    await userEvent.click(screen.getByRole("button", { name: "खोजें" }));
    expect(api.findChildren).toHaveBeenCalledWith("9833333333");
    expect(await screen.findByText("आरव")).toBeInTheDocument();
    expect(screen.getByText("दिया")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /जाँच शुरू करें: दिया/ }));
    expect(api.startVisit).toHaveBeenCalledWith(children[0].children[1].childId, undefined, expect.any(String));
    expect(await screen.findByText("TALK PAGE")).toBeInTheDocument();
  });

  it("reuses the same visit request ID on retry, separately per child", async () => {
    vi.mocked(api.findChildren).mockResolvedValue(children as never);
    vi.mocked(api.startVisit).mockRejectedValue(new Error("Offline"));
    renderIt();
    await typePhone("9833333333");
    await userEvent.click(screen.getByRole("button", { name: "खोजें" }));
    for (const name of [/जाँच शुरू करें: दिया/, /जाँच शुरू करें: आरव/, /जाँच शुरू करें: दिया/]) {
      await userEvent.click(await screen.findByRole("button", { name }));
    }
    const ids = vi.mocked(api.startVisit).mock.calls.map((args) => args[2]);
    expect(ids[0]).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    expect(ids[0]).toBe(ids[2]);
    expect(ids[0]).not.toBe(ids[1]);
  });

  it("collects consent for an existing child without registering a duplicate", async () => {
    vi.mocked(api.findChildren).mockResolvedValue(children as never);
    vi.mocked(api.startVisit).mockRejectedValueOnce(new ApiError(400, "BAD_REQUEST", "Consent required", [], true))
      .mockResolvedValue(visitStart as never);
    vi.mocked(api.createConsent).mockResolvedValue({ consentId: "renewed" });
    renderIt();
    await typePhone("9833333333");
    await userEvent.click(screen.getByRole("button", { name: "खोजें" }));
    await userEvent.click(await screen.findByRole("button", { name: /जाँच शुरू करें: दिया/ }));
    await userEvent.click(await screen.findByLabelText(/इलाज का रिकॉर्ड रखना/));
    await userEvent.click(screen.getByRole("button", { name: "बोलकर / चित्र दिखाकर" }));
    await userEvent.click(await screen.findByRole("button", { name: /सेव करें और आगे बढ़ें/ }));
    expect(await screen.findByText("TALK PAGE")).toBeInTheDocument();
    expect(api.createChild).not.toHaveBeenCalled();
    expect(api.createCaregiver).not.toHaveBeenCalled();
    expect(api.startVisit).toHaveBeenLastCalledWith(children[0].children[1].childId, "renewed", expect.any(String));
  });

  it("replaces consent for a single child without starting a visit", async () => {
    vi.mocked(api.findChildren).mockResolvedValue(children as never);
    vi.mocked(api.createConsent).mockResolvedValue({consentId:"renew"});
    renderIt();
    await typePhone("9833333333");
    await userEvent.click(screen.getByRole("button", { name: "खोजें" }));
    await userEvent.click(await screen.findByRole("button", { name: /सहमति बदलें: दिया/ }));
    await userEvent.click(await screen.findByLabelText(/इलाज का रिकॉर्ड रखना/));
    await userEvent.click(screen.getByRole("button", {name:"हस्ताक्षर"}));
    await userEvent.click(screen.getByRole("button", {name:"सहमति सेव करें"}));
    expect(await screen.findByText("सहमति सेव हो गई।")).toBeInTheDocument();
    expect(api.createConsent).toHaveBeenCalledWith(expect.objectContaining({
      childIds: [children[0].children[1].childId], method:"SIGNATURE",
    }));
    expect(api.startVisit).not.toHaveBeenCalled();
  });

  it("adds a child to the selected household for a shared phone", async () => {
    const family = {...children[0].caregiver, nameHi:"रेखा", caregiverId:"second"};
    vi.mocked(api.findChildren).mockResolvedValue([...children,{caregiver:family,children:[]}] as never);
    renderIt();
    await typePhone("9833333333");
    await userEvent.click(screen.getByRole("button", {name:"खोजें"}));
    await userEvent.click(await screen.findByRole("button", {name:/इसी परिवार में बच्चा जोड़ें.*रेखा/}));
    expect(await screen.findByText(/प्रोफ़ाइल पहले से है.*रेखा/)).toBeInTheDocument();
    expect(screen.queryByLabelText("माँ का नाम")).not.toBeInTheDocument();
  });

  it.each([["INTAKE","TALK PAGE"],["EXAM","REVIEW PAGE"],["CLOSED","RESULT PAGE"]])(
    "checks current status before reopening a %s visit", async (status, page) => {
      vi.mocked(api.findChildren).mockResolvedValue(children as never);
      vi.mocked(api.childVisits).mockResolvedValue([visitStart] as never);
      vi.mocked(api.getVisit).mockResolvedValue({...visitStart,status} as never);
      renderIt();
      await typePhone("9833333333");
      await userEvent.click(screen.getByRole("button", { name:"खोजें" }));
      await userEvent.click(await screen.findByRole("button", {name:/इतिहास और अधूरी जाँच: दिया/}));
      expect(api.childVisits).toHaveBeenCalledWith(visitStart.childId, 5);
      await userEvent.click(await screen.findByRole("button", {name:"अधूरी जाँच जारी रखें"}));
      expect(await screen.findByText(page)).toBeInTheDocument();
      expect(api.startVisit).not.toHaveBeenCalled();
    }
  );

  it("works with the big keypad", async () => {
    vi.mocked(api.findChildren).mockResolvedValue([]);
    renderIt();
    for (const d of "9833333333") await userEvent.click(screen.getByRole("button", { name: d }));
    await userEvent.click(screen.getByRole("button", { name: "खोजें" }));
    expect(api.findChildren).toHaveBeenCalledWith("9833333333");
  });

  it("starts a new family directly after sign-in without searching first", async () => {
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: "नया परिवार" }));
    expect(api.findChildren).not.toHaveBeenCalled();
    expect(screen.getByLabelText("माँ का नाम")).toBeVisible();
    await typePhone("9000000012");
    expect(screen.getByLabelText("माँ का मोबाइल नंबर")).toHaveValue("9000000012");
  });

  it("offers to register when nothing is found", async () => {
    vi.mocked(api.findChildren).mockResolvedValue([]);
    renderIt();
    await typePhone("9000000000");
    await userEvent.click(screen.getByRole("button", { name: "खोजें" }));
    expect(await screen.findByText(/कोई प्रोफ़ाइल नहीं मिली/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "नया परिवार" }));
    expect(await screen.findByLabelText("माँ का मोबाइल नंबर")).toHaveValue("9000000000");
    expect(screen.getByLabelText("माँ का नाम")).toBeInTheDocument();
  });
});
