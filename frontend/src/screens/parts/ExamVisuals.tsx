import { useLang } from "../../i18n";
import visuals from "./examVisuals.json";

const art = import.meta.glob<string>("../../exam-art/*.svg", { eager: true, query: "?url&inline", import: "default" });
const source = (id: string) => art[`../../exam-art/${id}.svg`];

/** Matches the illustrated steps in Android's ExamVisuals.kt. Pure guidance, no recorded values. */
export function ExamVisuals({ field }: { field: string }) {
  const { lang } = useLang();
  const steps = visuals[field as keyof typeof visuals];
  if (!steps?.length) return null;
  const [first] = steps;
  const label = steps.length > 1
    ? lang === "hi" ? `चित्र देखें · ${steps.length} चरण` : `View guide · ${steps.length} steps`
    : lang === "hi" ? "चित्र बड़ा करें" : "Enlarge picture";
  return (
    <details key={field} className="exam-guide" lang={lang}>
      <summary>
        <img alt="" src={source(first.image)} width="110" height="53" />
        <span>{first[lang]}<strong>{label}</strong></span>
      </summary>
      <ol>
        {steps.map((step, i) => (
          <li key={step.image}>
            <img alt="" src={source(step.image)} loading="lazy" width="300" height="144" />
            {steps.length > 1 && <b>{i + 1}. </b>}{step[lang]}
          </li>
        ))}
      </ol>
    </details>
  );
}
