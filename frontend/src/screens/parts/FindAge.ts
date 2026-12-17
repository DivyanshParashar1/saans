// Age text from a date of birth ("9 months", "3 years").
export function ageInMonths(dob: string, now = new Date()): number {
  const d = new Date(dob);
  let m = (now.getFullYear() - d.getFullYear()) * 12 + (now.getMonth() - d.getMonth());
  if (now.getDate() < d.getDate()) m -= 1;
  return Math.max(0, m);
}

export function ageText(dob: string, lang: "hi" | "en", now = new Date()): string {
  const m = ageInMonths(dob, now);
  if (m >= 24) {
    const y = Math.floor(m / 12);
    return `${y} ${lang === "hi" ? "साल" : "years"}`;
  }
  if (m < 1) {
    const days = Math.max(0, Math.floor((now.getTime() - new Date(dob).getTime()) / 86400000));
    return `${days} ${lang === "hi" ? "दिन" : "days"}`;
  }
  return `${m} ${lang === "hi" ? "महीने" : "months"}`;
}
