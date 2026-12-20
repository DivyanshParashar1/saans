// Icons from the ui/ prototype.
export function LogoIcon({ size = 44 }: { size?: number }) {
  return <img src="/saans.svg" alt="" width={size} height={size} />;
}

export function PersonIcon() {
  return (
    <svg aria-hidden="true" width="28" height="28" viewBox="0 0 24 24" fill="none" stroke="#0F6B6B" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ flex: "none" }}>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21c0-4 4-6 8-6s8 2 8 6" />
    </svg>
  );
}

export function SpeakerIcon() {
  return (
    <svg aria-hidden="true" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M11 5 6 9H3v6h3l5 4z" />
      <path d="M15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14" />
    </svg>
  );
}

export function MicIcon({ size = 96 }: { size?: number }) {
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3M8 21h8" />
    </svg>
  );
}

export function DidiFigure({ talking }: { talking: boolean }) {
  return (
    <svg role="img" aria-label="Saans Didi, AI helper illustration" width="120" height="150" viewBox="0 0 120 150" style={{ flex: "none" }}>
      <circle cx="60" cy="16" r="13" fill="#2B1A12" />
      <path d="M14 150C14 110 34 92 60 92s46 18 46 58z" fill="#fff" stroke="#1E4FA3" strokeWidth="3" />
      <path d="M60 92l38 58H84L52 100z" fill="#1E4FA3" />
      <path d="M16 138h30" stroke="#1E4FA3" strokeWidth="4" />
      <rect x="52" y="82" width="16" height="16" rx="6" fill="#E2A67C" />
      <circle cx="60" cy="54" r="31" fill="#F0BD94" />
      <path d="M27 54C25 18 95 18 93 54 86 36 34 36 27 54z" fill="#2B1A12" />
      <circle cx="48" cy="54" r="3.6" fill="#2B1A12" />
      <circle cx="72" cy="54" r="3.6" fill="#2B1A12" />
      <circle cx="40" cy="64" r="5" fill="#E98E7A" opacity=".55" />
      <circle cx="80" cy="64" r="5" fill="#E98E7A" opacity=".55" />
      <circle cx="60" cy="40" r="2.2" fill="#B42318" />
      <ellipse className={`mouth ${talking ? "talk" : ""}`} cx="60" cy="69" rx="7.5" ry="4" fill="#8A2D2D" />
      <circle cx="34" cy="120" r="9" fill="#fff" stroke="#1E4FA3" strokeWidth="2.5" />
      <path d="M34 115v10M29 120h10" stroke="#B42318" strokeWidth="2.5" />
    </svg>
  );
}
