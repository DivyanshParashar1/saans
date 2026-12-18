import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, test, vi } from "vitest";
import { api } from "../../api/client";
import board from "../../api/fixtures/board.json";
import children from "../../api/fixtures/children.json";
import { AuthProvider } from "../../auth";
import { LangProvider } from "../../i18n";
import type { Visit } from "../../api/types";
import Board from "../Board";

vi.mock("../../api/client", () => ({
  api: { board: vi.fn(), getChild: vi.fn(), received: vi.fn(), moReview: vi.fn() },
  ApiError: class extends Error {},
  getDevWorker: () => null,
  setDevWorker: () => {},
}));

const visits = board as unknown as Visit[];

function renderIt() {
  return render(
    <LangProvider>
      <AuthProvider>
        <MemoryRouter>
          <Board />
        </MemoryRouter>
      </AuthProvider>
    </LangProvider>,
  );
}

beforeEach(() => {
  localStorage.setItem("saans.lang", "en");
  vi.mocked(api.board).mockResolvedValue(visits);
  vi.mocked(api.getChild).mockResolvedValue(children[0].children[0] as never);
});

test("lists referrals with class, reasons and status", async () => {
  renderIt();
  const card = await screen.findByTestId("board-card");
  expect(card).toHaveTextContent("Refer now");
  expect(card).toHaveTextContent("General danger sign: convulsions");
  expect(card).toHaveTextContent("Sent");
  expect(api.board).toHaveBeenCalledWith({ date: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/) });
});

test("shows child, worker and facility names, not ids", async () => {
  renderIt();
  const card = await screen.findByTestId("board-card");
  expect(card).toHaveTextContent("Aarav");
  expect(card).toHaveTextContent("From: Sister Sunita (Rampur Sub-Centre)");
  expect(card).not.toHaveTextContent(visits[0].workerId);
});

test("keeps names after the visit is updated without display", async () => {
  vi.mocked(api.received).mockResolvedValue({ ...visits[0], display: undefined, referral: { ...visits[0].referral!, status: "RECEIVED" } });
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: "Received — ready" }));
  expect(await screen.findByText("Received", { selector: ".tag" })).toBeInTheDocument();
  expect(screen.getByTestId("board-card")).toHaveTextContent("Sister Sunita");
});

test("marks a referral received", async () => {
  vi.mocked(api.received).mockResolvedValue({ ...visits[0], referral: { ...visits[0].referral!, status: "RECEIVED" } });
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: "Received — ready" }));
  expect(api.received).toHaveBeenCalledWith(visits[0].visitId);
  expect(await screen.findByText("Received", { selector: ".tag" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Received — ready" })).not.toBeInTheDocument();
});

test("submits a review with the chosen diagnosis and disposition", async () => {
  const reviewed = { ...visits[0], moReview: { moWorkerId: "m", reviewedAt: "2026-12-18T10:00:00Z", diagnosis: "SEVERE_PNEUMONIA", disposition: "ADMITTED", note: "oxygen" } };
  vi.mocked(api.moReview).mockResolvedValue(reviewed as Visit);
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: "Write review" }));
  const save = screen.getByRole("button", { name: "Save review" });
  expect(save).toBeDisabled();
  await userEvent.selectOptions(screen.getByLabelText("Diagnosis"), "SEVERE_PNEUMONIA");
  await userEvent.selectOptions(screen.getByLabelText("Disposition"), "ADMITTED");
  await userEvent.type(screen.getByLabelText("Note (optional)"), "oxygen");
  await userEvent.click(save);
  expect(api.moReview).toHaveBeenCalledWith(visits[0].visitId, { diagnosis: "SEVERE_PNEUMONIA", disposition: "ADMITTED", note: "oxygen" });
  expect(await within(screen.getByTestId("board-card")).findByText(/Severe pneumonia · Admitted — oxygen/)).toBeInTheDocument();
});
