// Shared test setup for the Exam and Review screens: a tiny in-memory backend behind the mocked api.
import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";
import { vi } from "vitest";
import { api } from "../../api/client";
import type { Child, FindingSource, Visit } from "../../api/types";
import { AuthProvider } from "../../auth";
import { LangProvider } from "../../i18n";
import children from "../../api/fixtures/children.json";
import visitStart from "../../api/fixtures/visit_start.json";

export const startVisit = visitStart as unknown as Visit;
export const diya = (children as unknown as { children: Child[] }[])[0].children[1];

const CAMEL: Record<string, string> = { weight_kg: "weightKg", temp_c: "tempC", spo2: "spo2", breath_rate: "breathRate", cough_days: "coughDays", chest_indrawing: "chestIndrawing" };

/** setFinding as the backend does it: store value + source, return the whole visit. */
export function wireApi(initial: Visit) {
  let visit: Visit = structuredClone(initial);
  vi.mocked(api.getVisit).mockImplementation(async () => structuredClone(visit));
  vi.mocked(api.getChild).mockResolvedValue(diya);
  vi.mocked(api.setFinding).mockImplementation(async (_id: string, field: string, value: number | boolean, source: FindingSource) => {
    const m = { value, source };
    const [head, sub] = field.split(".");
    if (sub) {
      const key = ({ danger_signs: "dangerSigns", red_flags: "redFlags", infant_signs: "infantSigns" } as Record<string, "dangerSigns" | "redFlags" | "infantSigns">)[head];
      visit.findings[key] = { ...visit.findings[key], [sub]: m as never };
    } else {
      (visit.findings as unknown as Record<string, unknown>)[CAMEL[head]] = m;
    }
    visit.version += 1;
    visit = structuredClone(visit);
    return structuredClone(visit);
  });
  return { current: () => visit };
}

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>;
}

export function renderAt(path: string, routePattern: string, element: React.ReactElement) {
  localStorage.setItem("saans.lang", "hi");
  return render(
    <LangProvider>
      <AuthProvider>
        <MemoryRouter initialEntries={[path]}>
          <Where />
          <Routes>
            <Route path={routePattern} element={element} />
            <Route path="*" element={<div>other page</div>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </LangProvider>,
  );
}
