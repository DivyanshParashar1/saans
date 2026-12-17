import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "../../api/client";
import children from "../../api/fixtures/children.json";
import visitStart from "../../api/fixtures/visit_start.json";
import { AuthProvider } from "../../auth";
import FindChild from "../FindChild";

vi.mock("../../api/client", async (orig) => ({
  ...(await orig<typeof import("../../api/client")>()),
  api: { findChildren: vi.fn(), startVisit: vi.fn() },
  setDevWorker: vi.fn(),
  getDevWorker: vi.fn(() => null),
}));

function NewChildProbe() {
  return <div>NEW CHILD {JSON.stringify((useLocation().state as { phone?: string } | null)?.phone)}</div>;
}

function renderIt() {
  return render(
    <MemoryRouter initialEntries={["/find"]}>
      <AuthProvider>
        <Routes>
          <Route path="/find" element={<FindChild />} />
          <Route path="/children/new" element={<NewChildProbe />} />
          <Route path="/visits/:visitId/speak" element={<div>SPEAK PAGE</div>} />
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
    expect(api.startVisit).toHaveBeenCalledWith(children[0].children[1].childId, children[0].caregiver.activeConsentId);
    expect(await screen.findByText("SPEAK PAGE")).toBeInTheDocument();
  });

  it("works with the big keypad", async () => {
    vi.mocked(api.findChildren).mockResolvedValue([]);
    renderIt();
    for (const d of "9833333333") await userEvent.click(screen.getByRole("button", { name: d }));
    await userEvent.click(screen.getByRole("button", { name: "खोजें" }));
    expect(api.findChildren).toHaveBeenCalledWith("9833333333");
  });

  it("offers to register when nothing is found", async () => {
    vi.mocked(api.findChildren).mockResolvedValue([]);
    renderIt();
    await typePhone("9000000000");
    await userEvent.click(screen.getByRole("button", { name: "खोजें" }));
    expect(await screen.findByText(/कोई प्रोफ़ाइल नहीं मिली/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "नया बच्चा दर्ज करें" }));
    expect(await screen.findByText('NEW CHILD "9000000000"')).toBeInTheDocument();
  });
});
