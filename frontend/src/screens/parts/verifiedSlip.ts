import type { Assessment } from "../../api/types";

function present(value: unknown): value is string {
  return typeof value === "string" && value.trim().length > 0;
}

function complete(lines: unknown, min: number, max: number): lines is string[] {
  return Array.isArray(lines) && lines.length >= min && lines.length <= max && lines.every(present);
}

// Mirrors Android's Family.kt. Older drafts can contain text without a verified writer or guardrail.
export function hasVerifiedSlip(a?: Assessment | null): boolean {
  return a?.slipStatus === "ok" && a.fallbackUsed === false && present(a.writerModelId)
    && a.guardrail?.action === "NONE" && present(a.nurseExplanation) && present(a.moNote)
    && complete(a.familyHi, 4, 6) && complete(a.careHi, 2, 4);
}

/** Earlier records have no English lines. Never translate clinical instructions on the device. */
export function familyInstructions(a: Assessment, lang: "hi" | "en") {
  if (!hasVerifiedSlip(a)) return null;
  if (lang === "hi") return { family: a.familyHi, care: a.careHi };
  if (!complete(a.familyEn, a.familyHi.length, a.familyHi.length)
      || !complete(a.careEn, a.careHi.length, a.careHi.length)) return null;
  return { family: a.familyEn, care: a.careEn };
}
