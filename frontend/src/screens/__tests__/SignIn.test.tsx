import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import meAnm from "../../api/fixtures/me.json";
import meMo from "../../api/fixtures/me_mo.json";
import { api } from "../../api/client";
import { AuthProvider } from "../../auth";
import SignIn from "../SignIn";

// These tests cover the local worker picker. SignInCognito covers the deployed flow.
vi.mock("../../api/cognito", async (orig) => ({
  ...(await orig<typeof import("../../api/cognito")>()),
  AUTH_MODE: "dev",
}));

vi.mock("../../api/client", async (orig) => ({
  ...(await orig<typeof import("../../api/client")>()),
  api: { me: vi.fn() },
  setDevWorker: vi.fn(),
  getDevWorker: vi.fn(() => null),
}));

function renderIt() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <AuthProvider>
        <Routes>
          <Route path="/" element={<SignIn />} />
          <Route path="/find" element={<div>FIND PAGE</div>} />
          <Route path="/board" element={<div>BOARD PAGE</div>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

describe("SignIn", () => {
  beforeEach(() => vi.clearAllMocks());

  it("sends an ANM to the find screen", async () => {
    vi.mocked(api.me).mockResolvedValue(meAnm as never);
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /सुनीता/ }));
    expect(await screen.findByText("FIND PAGE")).toBeInTheDocument();
  });

  it("sends the MO to the board", async () => {
    vi.mocked(api.me).mockResolvedValue(meMo as never);
    renderIt();
    await userEvent.click(screen.getByRole("button", { name: /मेहता/ }));
    expect(await screen.findByText("BOARD PAGE")).toBeInTheDocument();
  });

  it("keeps phone + PIN sign-in disabled in local demo mode", () => {
    renderIt();
    expect(screen.getByText("फ़ोन + पिन से साइन-इन तैनात ऐप पर")).toBeInTheDocument();
  });
});
