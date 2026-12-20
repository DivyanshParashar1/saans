import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import meAnm from "../../api/fixtures/me.json";
import { api, setAuthToken } from "../../api/client";
import { signInWithPin, SignInError } from "../../api/cognito";
import { AuthProvider } from "../../auth";
import SignIn from "../SignIn";

vi.mock("../../api/client", async (orig) => ({
  ...(await orig<typeof import("../../api/client")>()),
  api: { me: vi.fn() },
  setAuthToken: vi.fn(),
  setDevWorker: vi.fn(),
  getDevWorker: vi.fn(() => null),
}));
vi.mock("../../api/cognito", async (orig) => ({
  ...(await orig<typeof import("../../api/cognito")>()),
  AUTH_MODE: "cognito",
  signInWithPin: vi.fn(),
}));

function renderIt() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <AuthProvider>
        <Routes>
          <Route path="/" element={<SignIn />} />
          <Route path="/find" element={<div>FIND PAGE</div>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

async function typeDigits(digits: string) {
  for (const d of digits) await userEvent.click(screen.getByRole("button", { name: d }));
}

describe("SignIn with Cognito", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    sessionStorage.clear();
  });

  it("keeps shared demo details visible on both steps and requires manual sign-in", async () => {
    renderIt();
    expect(screen.getByText(/9811111111 · पिन [0-9]{4}/)).toBeVisible();
    expect(screen.getByText(/9822222222 · पिन [0-9]{4}/)).toBeVisible();
    expect(screen.queryByText(/9833333333/)).not.toBeInTheDocument();
    await typeDigits("9811111111");
    await userEvent.click(screen.getByRole("button", { name: "आगे" }));
    expect(screen.getByText(/9811111111 · पिन [0-9]{4}/)).toBeVisible();
    expect(screen.getByRole("button", { name: "साइन इन" })).toBeDisabled();
    expect(signInWithPin).not.toHaveBeenCalled();
  });

  it("hides the demo-worker picker", () => {
    renderIt();
    expect(screen.queryByRole("button", { name: /सुनीता/ })).not.toBeInTheDocument();
  });

  it("signs in with phone and PIN, sets the token and opens the find screen", async () => {
    vi.mocked(signInWithPin).mockResolvedValue({ idToken: "tok", expiresAt: Date.now() + 3_600_000 });
    vi.mocked(api.me).mockResolvedValue(meAnm as never);
    renderIt();
    await typeDigits("9811111111");
    await userEvent.click(screen.getByRole("button", { name: "आगे" }));
    await typeDigits("1234");
    await userEvent.click(screen.getByRole("button", { name: "साइन इन" }));
    expect(await screen.findByText("FIND PAGE")).toBeInTheDocument();
    expect(signInWithPin).toHaveBeenCalledWith("9811111111", "1234");
    expect(setAuthToken).toHaveBeenCalledWith("tok");
    expect(JSON.parse(sessionStorage.getItem("saans.session")!).idToken).toBe("tok");
  });

  it("shows a message and clears the PIN after a wrong PIN", async () => {
    vi.mocked(signInWithPin).mockRejectedValue(new SignInError("WRONG_PIN", "Wrong PIN."));
    renderIt();
    await typeDigits("9811111111");
    await userEvent.click(screen.getByRole("button", { name: "आगे" }));
    await typeDigits("0000");
    await userEvent.click(screen.getByRole("button", { name: "साइन इन" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("ग़लत");
    expect(screen.getByRole("button", { name: "साइन इन" })).toBeDisabled();
  });
});
