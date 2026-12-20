import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, expect, it, vi } from "vitest";
import { api, ApiError } from "../../api/client";
import start from "../../api/fixtures/visit_start.json";
import { AuthProvider } from "../../auth";
import FollowUps from "../FollowUps";

vi.mock("../../api/client", async (orig) => ({
  ...(await orig<typeof import("../../api/client")>()),
  api: { followUps:vi.fn(), recordFollowUp:vi.fn() },
  setDevWorker:vi.fn(),
  getDevWorker:vi.fn(() => null),
}));

const due = {...start, visitId:"first", display:{childName:"Diya"}, version:6, followUp:{dueDate:"2026-01-01"}};
beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.followUps).mockResolvedValue([
    {...due,visitId:"second",display:{childName:"Ravi"},followUp:{dueDate:"2026-06-01"}},
    due,
  ] as never);
  render(<MemoryRouter><AuthProvider><FollowUps /></AuthProvider></MemoryRouter>);
});

it("confirms a versioned outcome and keeps the next child unselected", async () => {
  vi.mocked(api.recordFollowUp).mockResolvedValue({...due,followUp:{...due.followUp,outcome:"BETTER"}} as never);
  const [first] = await screen.findAllByRole("article");
  expect(first).toHaveTextContent("Diya");
  await userEvent.selectOptions(within(first).getByRole("combobox"),"BETTER");
  await userEvent.click(within(first).getByRole("button", {name:"स्थिति दर्ज करें"}));
  expect(api.recordFollowUp).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", {name:"वापस"}));
  expect(api.recordFollowUp).not.toHaveBeenCalled();
  await userEvent.click(within(first).getByRole("button", {name:"स्थिति दर्ज करें"}));
  await userEvent.click(screen.getByRole("button", {name:"सेव करें"}));
  expect(api.recordFollowUp).toHaveBeenCalledWith("first","BETTER",6);
  expect(await screen.findByRole("status")).toHaveTextContent("स्थिति सेव हो गई");
  expect(screen.getByRole("article")).toHaveTextContent("Ravi");
  expect(screen.getByRole("combobox")).toHaveValue("");
});

it("prevents a second save after a conflict until refreshed", async () => {
  vi.mocked(api.recordFollowUp).mockRejectedValueOnce(new ApiError(409,"CONFLICT","stale"));
  const [first] = await screen.findAllByRole("article");
  await userEvent.selectOptions(within(first).getByRole("combobox"),"SAME");
  await userEvent.click(within(first).getByRole("button", {name:"स्थिति दर्ज करें"}));
  await userEvent.click(screen.getByRole("button", {name:"सेव करें"}));
  expect(await screen.findByRole("alert")).toHaveTextContent("रिकॉर्ड बदल गया");
  expect(within(first).getByRole("combobox")).toBeDisabled();
  vi.mocked(api.followUps).mockResolvedValueOnce([]);
  await userEvent.click(screen.getByRole("button", {name:"ताज़ा करें"}));
  expect(await screen.findByText(/सभी फ़ॉलो-अप पूरे/)).toBeInTheDocument();
});
