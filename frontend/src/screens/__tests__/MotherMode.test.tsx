import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, expect, test, vi } from "vitest";
import { api } from "../../api/client";
import assessed from "../../api/fixtures/visit_assessed.json";
import { LangProvider } from "../../i18n";
import type { Visit } from "../../api/types";
import MotherMode from "../MotherMode";

vi.mock("../../api/client", () => ({
  api: { getVisit: vi.fn(), getChild: vi.fn() },
  ApiError: class extends Error {},
  getDevWorker: () => null,
  setDevWorker: () => {},
}));

const say = vi.fn();
vi.mock("../../components/Didi", () => ({ useSpeech: () => ({ say, stop: vi.fn(), talking: false }) }));

const visit = assessed as unknown as Visit;

function renderIt() {
  return render(
    <LangProvider>
      <MemoryRouter initialEntries={["/visits/v1/mother"]}>
        <Routes>
          <Route path="/visits/:visitId/mother" element={<MotherMode />} />
        </Routes>
      </MemoryRouter>
    </LangProvider>,
  );
}

beforeEach(() => {
  say.mockClear();
  vi.mocked(api.getVisit).mockResolvedValue(visit);
  vi.mocked(api.getChild).mockResolvedValue({} as never);
});

test("shows the family lines and the care steps in Hindi", async () => {
  renderIt();
  for (const line of visit.assessment!.familyHi) expect(await screen.findByText(line)).toBeInTheDocument();
  expect(screen.getByText("देखभाल कैसे करें")).toBeInTheDocument();
  for (const line of visit.assessment!.careHi) expect(screen.getByText(line)).toBeInTheDocument();
});

test("play uses the Polly audio when there is a link, else reads the lines", async () => {
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: /सुनिए|Listen/ }));
  expect(say).toHaveBeenCalledWith(expect.stringContaining(visit.assessment!.familyHi[0]), undefined);

  say.mockClear();
  vi.mocked(api.getVisit).mockResolvedValue({ ...visit, outputs: { audioUrl: "https://x/a.mp3" } });
  document.body.innerHTML = "";
  renderIt();
  await userEvent.click(await screen.findByRole("button", { name: /सुनिए|Listen/ }));
  expect(say).toHaveBeenCalledWith(expect.any(String), "https://x/a.mp3");
});
