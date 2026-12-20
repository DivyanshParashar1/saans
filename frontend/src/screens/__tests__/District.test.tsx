import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { api } from "../../api/client";
import type { DistrictReport } from "../../api/types";
import Board from "../Board";
import { renderAt } from "./screenTestUtils";

const report: DistrictReport = {
  district: "Sitapur", state: "Uttar Pradesh", days: 7,
  startDate: "2026-12-13", endDate: "2026-12-19", visits: 10, children: 8,
  previousVisits: 5, previousReferrals: 1, facilityCount: 3, reportingFacilities: 2,
  classes: { REFER_NOW: 3, REFER_URGENT: 0, REFER_EVAL: 0, TREAT: 5, HOME_CARE: 2, OUT_OF_SCOPE: 0 },
  trend: [{ date: "2026-12-13", visits: 8, referrals: 2 }, { date: "2026-12-19", visits: 2, referrals: 1 }],
  referrals: 3, unresolved: 2, arrived: 1, pending: 0, reviewed: 0, followUpsDue: 3, followUpsDone: 2,
  overdue: 1, villages: [{ name: "Rampur", visits: 8, children: 6 }, { name: "Small", visits: 2, children: 2 }],
  unmappedVisits: 2,
};
const click = async (name: string) => userEvent.click(await screen.findByRole("button", { name }));

beforeEach(() => {
  vi.spyOn(api, "board").mockResolvedValue([]);
  vi.spyOn(api, "district").mockImplementation(async days => ({ ...report, days }));
  renderAt("/board", "/board", <Board />);
});
afterEach(() => vi.restoreAllMocks());

test("supports Hindi and English, privacy threshold, both windows and daily totals", async () => {
  await click("ज़िले के आँकड़े");
  expect(await screen.findByText("हर दिन की जाँचें")).toBeInTheDocument();
  await click("English");
  expect(api.district).toHaveBeenCalledWith(7);
  expect(screen.getByText("3 / 10 · 30.0%")).toBeInTheDocument();
  expect(screen.getByText("1 / 5 · 20.0%")).toBeInTheDocument();
  expect(screen.getByText("Share of visits needing referral")).toBeInTheDocument();
  expect(screen.getByText("Destination unresolved · not sent").nextElementSibling).toHaveTextContent("2");
  expect(screen.getByText("Arrival unconfirmed").nextElementSibling).toHaveTextContent("0");
  expect(screen.getByText("Rampur")).toBeInTheDocument();
  expect(screen.queryByText("Small")).not.toBeInTheDocument();
  await userEvent.click(screen.getByText("Daily counts"));
  expect(screen.getByRole("rowheader", { name: "2026-12-19" })).toBeInTheDocument();
  await click("30 days");
  expect(api.district).toHaveBeenCalledWith(30);
  expect(await screen.findByText("Prior 30 days")).toBeInTheDocument();
  await click("Back to board");
  expect(await screen.findByText("No referrals for this date.")).toBeInTheDocument();
});

test("older reports display recorded counts without claiming zero unresolved routes", async () => {
  vi.mocked(api.district).mockResolvedValue({ ...report, unresolved: undefined, pending: 2 });
  await click("English");
  await click("District analytics");
  expect(await screen.findByText("Share of visits with recorded referrals")).toBeInTheDocument();
  expect(screen.getByText("Destination unresolved · not sent").nextElementSibling).toHaveTextContent("Unavailable");
});

test("zero visits and absent prior counts do not become zero percentages", async () => {
  vi.mocked(api.district).mockResolvedValue({ ...report, visits: 0, referrals: 0, previousReferrals: undefined });
  await click("English");
  await click("District analytics");
  expect(await screen.findByText("No visits")).toBeInTheDocument();
  expect(screen.getByText("Unavailable")).toBeInTheDocument();
  expect(screen.queryByText(/0\.0%/)).not.toBeInTheDocument();
});

test("fetch failure offers refresh without displaying stale analytics", async () => {
  vi.mocked(api.district).mockRejectedValueOnce(new Error("503"));
  await click("English");
  await click("District analytics");
  expect(await screen.findByRole("alert")).toHaveTextContent("Report unavailable");
  await click("Refresh");
  expect(await screen.findByText("Sitapur, Uttar Pradesh")).toBeInTheDocument();
});
