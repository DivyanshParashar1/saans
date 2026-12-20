// Pieces of the Talk to Didi screen: the state circle, live captions, and "What Didi understood".
import { useEffect, useRef } from "react";
import type { Understood } from "../../api/types";
import { factLabel } from "../../labels";

export type TalkPhase = "idle" | "listening" | "thinking" | "speaking" | "paused";

export interface Caption {
  id: number;
  who: "mother" | "didi";
  text: string;
}

export function DidiCircle({ phase, label, hint }: { phase: TalkPhase; label: string; hint: string }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 10 }}>
      <div className={`talk-circle ${phase}`} role="status" aria-label={label} data-phase={phase}>
        <span className="talk-ring" aria-hidden="true" />
        <span style={{ position: "relative", fontSize: 26, fontWeight: 800 }}>{label}</span>
      </div>
      <div className="muted" style={{ fontSize: 18, textAlign: "center" }}>
        {hint}
      </div>
    </div>
  );
}

export function Captions({ items, title, empty, mother, didi }: { items: Caption[]; title: string; empty: string; mother: string; didi: string }) {
  const log = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Scroll only the transcript. Moving the entire page can hide pending confirmations.
    if (log.current) log.current.scrollTop = log.current.scrollHeight;
  }, [items]);
  return (
    <section className="card" aria-label={title} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <h2 style={{ fontSize: 26, color: "#0B5555" }}>{title}</h2>
      <div ref={log} role="log" aria-live="polite" style={{ maxHeight: 340, overflowY: "auto", display: "flex", flexDirection: "column", gap: 10 }}>
        {items.length === 0 && <span className="muted">{empty}</span>}
        {items.map((c) => (
          <div
            key={c.id}
            data-who={c.who}
            style={{
              alignSelf: c.who === "mother" ? "flex-end" : "flex-start",
              maxWidth: "88%",
              padding: "10px 14px",
              borderRadius: 16,
              fontSize: 22,
              fontWeight: 600,
              background: c.who === "mother" ? "#FFE7C2" : "#D6EFEC",
              color: "#2B2118",
            }}
          >
            <div style={{ fontSize: 14, fontWeight: 700, opacity: 0.75 }}>{c.who === "mother" ? mother : didi}</div>
            {c.text}
          </div>
        ))}
      </div>
    </section>
  );
}

export function UnderstoodPanel({
  items,
  lang,
  t,
  disabled,
  decide,
}: {
  items: Understood[];
  lang: "hi" | "en";
  t: { title: string; empty: string; checking: string; yes: string; no: string; days: string;
    confirm: string; dismiss: string; dismissed: string };
  disabled: boolean;
  decide: (item: Understood, confirmed: boolean) => void;
}) {
  const pendingFirst = [...items].sort((a,b) => Number(b.status === "PENDING") - Number(a.status === "PENDING"));
  const show = (u: Understood) => (typeof u.value === "number" ? `${u.value} ${t.days}` : u.value ? t.yes : t.no);
  return (
    <section className="card" aria-label={t.title} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <h2 style={{ fontSize: 26, color: "#0B5555" }}>{t.title}</h2>
      {items.length === 0 && <span className="muted">{t.empty}</span>}
      <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "flex", flexDirection: "column", gap: 8 }}>
        {pendingFirst.map((u) => (
          <li key={u.eventId} data-status={u.status} data-testid={`understood-${u.fact}`} style={{ fontSize: 20, fontWeight: 600 }}>
            <span>{factLabel(u.fact, lang)}</span> <span>({show(u)}) </span>
            {u.status === "PENDING" && (
              <>
                <span className="tag">{t.checking}</span>
                <div>“{u.quote}”</div>
                <div role="group" aria-label={factLabel(u.fact, lang)} style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
                  <button type="button" className="btn pri" disabled={disabled} onClick={() => decide(u, true)}>{t.confirm}</button>
                  <button type="button" className="btn sec" disabled={disabled} onClick={() => decide(u, false)}>{t.dismiss}</button>
                </div>
              </>
            )}
            {u.status === "CONFIRMED" && (
              <span className="tag tg">
                <span aria-hidden="true">✓</span> “{u.quote}”
              </span>
            )}
            {u.status === "DENIED" && <span className="tag" style={{ background: "#E7DCC8", color: "#2B2118" }}>{t.dismissed}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}
