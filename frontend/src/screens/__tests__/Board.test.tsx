import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api } from "../../api/client";
import board from "../../api/fixtures/board.json";
import { AuthProvider } from "../../auth";
import { LangProvider } from "../../i18n";
import type { BoardSummary, Visit } from "../../api/types";
import Board, { sortBoard } from "../Board";
import { elapsed } from "../parts/BoardParts";

const visit = board[0] as unknown as Visit;
const summary: BoardSummary = {
  visitId: visit.visitId, ageMonths: visit.ageMonths, version: visit.version,
  display: { childName: "Aarav", childNameHi: "आरव", fromFacilityName: "Rampur Sub-Centre" },
  referral: { status: "SENT", referredAt: visit.referral!.referredAt }, rules: { riskClass: "REFER_NOW" },
};
const received = { ...visit, version: visit.version + 1, referral: { ...visit.referral!, status: "RECEIVED" } };

function renderIt() {
  return render(<LangProvider><AuthProvider><MemoryRouter><Board /></MemoryRouter></AuthProvider></LangProvider>);
}

const click = async (name: string) => userEvent.click(await screen.findByRole("button", { name }));

beforeEach(() => {
  localStorage.setItem("saans.lang", "en");
  vi.spyOn(api, "board").mockResolvedValue([summary]);
  vi.spyOn(api, "getVisit").mockResolvedValue(visit);
  vi.spyOn(api, "received").mockResolvedValue(received);
  vi.spyOn(api, "moReview").mockResolvedValue({
    ...received, moReview: { moWorkerId: "m", reviewedAt: "2026-12-18T10:00:00Z", diagnosis: "SEVERE_PNEUMONIA", disposition: "ADMITTED", note: "oxygen" },
  });
});
afterEach(() => vi.restoreAllMocks());

test("lists minimal referral summaries and fetches details only on selection", async () => {
  renderIt();
  const card = await screen.findByTestId("board-card");
  expect(card).toHaveTextContent("Refer now");
  expect(card).toHaveTextContent("Aarav");
  expect(card).toHaveTextContent("Rampur Sub-Centre");
  expect(card).not.toHaveTextContent("convulsions");
  expect(card).not.toHaveTextContent(visit.workerId);
  expect(screen.getByText("Arrival unconfirmed · 1 / 1")).toBeInTheDocument();
  expect(api.board).toHaveBeenCalledWith({ date: expect.stringMatching(/^\d{4}-\d{2}-\d{2}$/) });
  expect(api.getVisit).not.toHaveBeenCalled();
  await click("Open referral");
  expect(api.getVisit).toHaveBeenCalledWith(visit.visitId);
  expect(await screen.findByText("General danger sign: convulsions")).toBeInTheDocument();
  expect(screen.queryByLabelText("Diagnosis")).not.toBeInTheDocument();
  await click("Back to board");
  expect(await screen.findByTestId("board-card")).not.toHaveTextContent("convulsions");
});

test("requires confirmation before marking received and retains the name on update", async () => {
  vi.mocked(api.received).mockResolvedValue({ ...received, display: undefined });
  renderIt();
  await click("Open referral");
  await click("Mark received");
  await click("Cancel");
  expect(api.received).not.toHaveBeenCalled();
  await click("Mark received");
  await click("Save");
  expect(api.received).toHaveBeenCalledWith(visit.visitId, visit.version);
  expect(await screen.findByText("Arrived · awaiting review")).toBeInTheDocument();
  expect(screen.getByText(/Aarav ·/)).toBeInTheDocument();
});

test("versioned review supports discard cancellation and an explicit final confirmation", async () => {
  vi.mocked(api.getVisit).mockResolvedValue(received);
  renderIt();
  await click("Open referral");
  expect(await screen.findByRole("button", { name: "Submit review" })).toBeDisabled();
  await userEvent.selectOptions(screen.getByLabelText("Diagnosis"), "SEVERE_PNEUMONIA");
  await userEvent.selectOptions(screen.getByLabelText("Disposition"), "ADMITTED");
  await userEvent.type(screen.getByLabelText("Note (optional)"), "oxygen");
  await click("Back to board");
  expect(screen.getByText("Discard unsaved review?")).toBeInTheDocument();
  await click("Cancel");
  await click("Submit review");
  expect(api.moReview).not.toHaveBeenCalled();
  await click("Save");
  expect(api.moReview).toHaveBeenCalledWith(visit.visitId, { diagnosis: "SEVERE_PNEUMONIA", disposition: "ADMITTED", note: "oxygen" }, received.version);
  expect(await screen.findByText("Saved review")).toBeInTheDocument();
  expect(screen.getByText("Severe pneumonia · Admitted")).toBeInTheDocument();
  expect(screen.getByText("oxygen")).toBeInTheDocument();
});

test("unknown write outcome requires reload before another save", async () => {
  vi.mocked(api.received).mockRejectedValue(new Error("network"));
  renderIt();
  await click("Open referral");
  await click("Mark received");
  await click("Save");
  expect(await screen.findByRole("alert")).toHaveTextContent("Save not confirmed");
  expect(screen.queryByText("Mark received")).not.toBeInTheDocument();
  vi.mocked(api.getVisit).mockResolvedValue(received);
  await click("Reload referral");
  expect(await screen.findByLabelText("Diagnosis")).toBeInTheDocument();
  expect(api.received).toHaveBeenCalledTimes(1);
});

test("date controls retain the selected day and prevent future dates", async () => {
  renderIt();
  const input = screen.getByLabelText("Date · IST") as HTMLInputElement;
  const today = input.value;
  expect(input.max).toBe(today);
  expect(screen.getByText("Next day")).toBeDisabled();
  await click("Previous day");
  expect(input.value < today).toBe(true);
  expect(api.board).toHaveBeenLastCalledWith({ date: input.value });
  await click("Open referral");
  await click("Back to board");
  await click("Return to today");
  expect(api.board).toHaveBeenLastCalledWith({ date: today });
});

test("waiting time suppresses future and malformed timestamps", () => {
  const now = Date.parse("2026-12-19T10:05:00Z");
  expect(elapsed("2026-12-19T14:30:00+05:30", now, "en")).toBe("1 h 5 min");
  expect(elapsed("2026-12-19T10:00:00Z", now, "hi")).toBe("5 मिनट");
  expect(elapsed("invalid", now, "en")).toBe("");
  expect(elapsed("2026-12-19T10:06:00Z", now, "en")).toBe("");
});

test("prioritizes unreviewed, urgent referrals", () => {
  const reviewed = { ...summary, moReview: { reviewedAt: "2026-12-18T10:00:00Z" } };
  const urgent: BoardSummary = { ...summary, rules: { riskClass: "REFER_URGENT" } };
  expect(sortBoard([reviewed, summary, urgent])).toEqual([urgent, summary, reviewed]);
});

test("detail rejects mismatched visit ids and offers retry", async () => {
  vi.mocked(api.getVisit).mockResolvedValueOnce({ ...visit, visitId: "another" });
  renderIt();
  await click("Open referral");
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not load referral");
  await click("Reload referral");
  expect(await screen.findByText("Mark received")).toBeInTheDocument();
});

test("a referral without a verified slip retains the rules and hides legacy notes", async () => {
  vi.mocked(api.getVisit).mockResolvedValue({
    ...visit, assessment: { ...visit.assessment!, moNote: "Stale note", fallbackUsed: true },
  });
  renderIt();
  await click("Open referral");
  expect(await screen.findByText("General danger sign: convulsions")).toBeInTheDocument();
  expect(screen.queryByText("Stale note")).toBeNull();
});
