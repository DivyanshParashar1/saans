import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "../../api/client";
import assessMissing from "../../api/fixtures/assess_missing.json";
import visitAssessed from "../../api/fixtures/visit_assessed.json";
import visitFilled from "../../api/fixtures/visit_filled.json";
import type { Visit } from "../../api/types";
import Review from "../Review";
import { renderAt, startVisit, wireApi } from "./screenTestUtils";

vi.mock("../../api/client", async (orig) => {
  const actual = await orig<typeof import("../../api/client")>();
  return { ...actual, api: { getVisit: vi.fn(), getChild: vi.fn(), setFinding: vi.fn(), assess: vi.fn(), me: vi.fn(), events: vi.fn() } };
});

const filled = visitFilled as unknown as Visit;
const V = filled.visitId;
const at = () => renderAt(`/visits/${V}/review`, "/visits/:visitId/review", <Review />);

beforeEach(() => vi.clearAllMocks());

describe("Review", () => {
  it("lists every fact with its value and source, no infant signs at 8 months", async () => {
    wireApi(filled);
    at();
    const spo2 = await screen.findByTestId("review-spo2");
    expect(within(spo2).getByTestId("val-spo2")).toHaveTextContent("93 %");
    expect(within(spo2).getByText("डिवाइस")).toBeInTheDocument();
    expect(within(screen.getByTestId("review-breath_rate")).getByText("गिनती (टाइमर)")).toBeInTheDocument();
    expect(within(screen.getByTestId("review-cough_days")).getByText("बातचीत से, पुष्ट")).toBeInTheDocument();
    expect(within(screen.getByTestId("review-danger_signs.convulsions")).getByTestId("val-danger_signs.convulsions")).toHaveTextContent("हाँ");
    expect(screen.queryByTestId("review-infant_signs.reduced_movement")).toBeNull();
    expect(screen.queryByTestId("unanswered-count")).toBeNull();
  });

  it("shows infant signs under 2 months, highlighted as unanswered", async () => {
    wireApi({ ...filled, ageMonths: 1 });
    at();
    const row = await screen.findByTestId("review-infant_signs.reduced_movement");
    expect(row).toHaveAttribute("data-answered", "no");
    expect(within(row).getByText("जवाब बाकी")).toBeInTheDocument();
    expect(within(row).queryAllByRole("button", { pressed: true })).toHaveLength(0);
  });

  it("changes an answer in place with the right source", async () => {
    wireApi(filled);
    at();
    const row = await screen.findByTestId("review-red_flags.cyanosis");
    await userEvent.click(within(row).getByRole("button", { name: /हाँ$/ }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "red_flags.cyanosis", true, "WORKER_OBSERVED", expect.any(Number)));
  });

  it("keeps a previously saved invalid reading in the correction list", async () => {
    wireApi({ ...filled, findings: { ...filled.findings, spo2: { ...filled.findings.spo2!, value: 101 } } });
    vi.mocked(api.assess).mockRejectedValueOnce(new ApiError(400, "BAD_REQUEST", "Invalid reading", ["spo2"]));
    at();
    await userEvent.click(await screen.findByRole("button", { name: "जाँचें" }));
    const region = await screen.findByRole("region", { name: "ये जवाब अभी बाकी हैं" });
    expect(within(region).getByTestId("review-spo2")).toHaveTextContent("101");
  });

  it("goes to the result when the check succeeds", async () => {
    wireApi(filled);
    vi.mocked(api.assess).mockResolvedValue(visitAssessed as unknown as Visit);
    at();
    await userEvent.click(await screen.findByRole("button", { name: "जाँचें" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(`/visits/${V}/result`));
    expect(api.assess).toHaveBeenCalledWith(V, filled.version);
  });

  it("shows the missing facts from a 400 and lets the worker answer them there, then retries", async () => {
    wireApi({ ...startVisit, visitId: V });
    const e = (assessMissing as { error: { code: string; message: string; missing: string[] } }).error;
    vi.mocked(api.assess).mockRejectedValueOnce(new ApiError(400, e.code, e.message, e.missing));
    at();
    expect(await screen.findByTestId("unanswered-count")).toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "जाँचें" }));
    const region = await screen.findByRole("region", { name: "ये जवाब अभी बाकी हैं" });
    expect(screen.getByRole("alert")).toHaveTextContent("missing findings");
    for (const k of e.missing) expect(within(region).getByTestId(`review-${k}`)).toBeInTheDocument();

    // answer one yes/no right there
    const cyan = within(region).getByTestId("review-red_flags.cyanosis");
    await userEvent.click(within(cyan).getByRole("button", { name: /नहीं$/ }));
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "red_flags.cyanosis", false, "WORKER_OBSERVED", expect.any(Number)));
    await waitFor(() => expect(within(region).queryByTestId("review-red_flags.cyanosis")).toBeNull());

    // and a number, by keypad
    const wt = within(region).getByTestId("review-weight_kg");
    await userEvent.click(within(wt).getByRole("button", { name: /जवाब दें/ }));
    const dlg = screen.getByRole("dialog");
    for (const d of ["7", "4"]) await userEvent.click(within(dlg).getByRole("button", { name: d }));
    await userEvent.click(within(dlg).getAllByRole("button", { name: "यह मान इस्तेमाल करें" }).at(-1)!);
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledWith(V, "weight_kg", 7.4, "MANUAL", expect.any(Number)));

    // retry succeeds -> result page
    vi.mocked(api.assess).mockResolvedValueOnce(visitAssessed as unknown as Visit);
    await userEvent.click(screen.getByRole("button", { name: "जाँचें" }));
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent(`/visits/${V}/result`));
  });

  it("keeps the worker's answers and shows the error when the check fails for another reason", async () => {
    wireApi(filled);
    vi.mocked(api.assess).mockRejectedValueOnce(new ApiError(500, "ERROR", "Server broke"));
    at();
    await userEvent.click(await screen.findByRole("button", { name: "जाँचें" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Server broke");
    expect(screen.queryByRole("region", { name: "ये जवाब अभी बाकी हैं" })).toBeNull();
    expect(screen.getByTestId("where")).toHaveTextContent("/review");
  });
});

describe("Review: what Didi understood", () => {
  const sug = (over: Record<string, unknown>) => ({ visitId: V, at: "", type: "SUGGESTION", ...over });

  it("lists findings the mother confirmed in the read-back, with her words", async () => {
    wireApi(filled);
    vi.mocked(api.events).mockResolvedValue([
      sug({ eventId: "a", label: "cough_days", value: 4, quote: "four days", status: "CONFIRMED", decidedBy: "caregiver:readback" }),
      sug({ eventId: "b", label: "danger_signs.convulsions", value: true, quote: "he had fits", status: "CONFIRMED", decidedBy: "worker" }),
      sug({ eventId: "c", label: "danger_signs.lethargic", value: true, quote: "sleepy", status: "SUGGESTED" }),
    ] as never);
    at();
    const box = await screen.findByTestId("didi-understood");
    expect(box).toHaveTextContent("“four days”");
    expect(box).not.toHaveTextContent("he had fits");
    expect(box).not.toHaveTextContent("sleepy");
    expect(api.events).toHaveBeenCalledWith(V, "SUGGESTION");
  });

  it("shows no summary when nothing was confirmed that way", async () => {
    wireApi(filled);
    vi.mocked(api.events).mockResolvedValue([]);
    at();
    await screen.findByTestId("review-spo2");
    expect(screen.queryByTestId("didi-understood")).toBeNull();
  });
});
