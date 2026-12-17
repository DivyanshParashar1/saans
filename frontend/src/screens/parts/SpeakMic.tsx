// Big mic button + live level meter + status text (Speak.dc.html left card).
import { MicIcon } from "../../components/icons";

export type MicState = "idle" | "recording" | "sending";

export function SpeakMic({
  state,
  level,
  onTap,
  text,
  aria,
  disabled,
}: {
  state: MicState;
  level: number;
  onTap: () => void;
  text: string;
  aria: string;
  disabled?: boolean;
}) {
  const rec = state === "recording";
  const shape = [0.4, 0.7, 0.55, 1, 0.65, 0.9, 0.6, 0.95, 0.5, 0.75, 0.4];
  return (
    <section className="card" style={{ display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 16, textAlign: "center" }}>
      <button
        type="button"
        aria-label={aria}
        aria-pressed={rec}
        disabled={disabled || state === "sending"}
        onClick={onTap}
        style={{ width: 210, height: 210, borderRadius: "50%", border: `10px solid ${rec ? "#9AD3CC" : "#F6C98E"}`, background: rec ? "#0F6B6B" : state === "sending" ? "#8A7B66" : "#B45309", color: "#fff", display: "flex", alignItems: "center", justifyContent: "center", cursor: "pointer" }}
      >
        <MicIcon />
      </button>
      <div role="status" className="hd" style={{ fontSize: 28, color: "#0B5555", minHeight: 36 }}>
        {text}
      </div>
      <div style={{ minHeight: 64, display: "flex", alignItems: "center" }}>
        {rec && (
          <svg role="meter" aria-label={aria} aria-valuemin={0} aria-valuemax={1} aria-valuenow={Number(level.toFixed(2))} width="240" height="64" viewBox="0 0 250 60">
            {shape.map((h, i) => {
              const bar = Math.max(8, 56 * Math.min(1, h * (0.25 + level * 1.2)));
              return <rect key={i} x={6 + i * 22} y={30 - bar / 2} width="10" height={bar} rx="5" fill="#0F6B6B" />;
            })}
          </svg>
        )}
      </div>
    </section>
  );
}
