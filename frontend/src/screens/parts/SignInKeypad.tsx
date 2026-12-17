// The big 3x4 number pad from the prototype (1-9, clear, 0, delete). Shared by sign-in and find-child.
export function SignInKeypad({
  onDigit,
  onBack,
  onClear,
  clearLabel,
  delLabel,
  disabled,
}: {
  onDigit: (d: string) => void;
  onBack: () => void;
  onClear: () => void;
  clearLabel: string;
  delLabel: string;
  disabled?: boolean;
}) {
  const keys: { label: string; aria: string; press: () => void }[] = [];
  for (let i = 1; i <= 9; i++) keys.push({ label: String(i), aria: String(i), press: () => onDigit(String(i)) });
  keys.push({ label: "C", aria: clearLabel, press: onClear });
  keys.push({ label: "0", aria: "0", press: () => onDigit("0") });
  keys.push({ label: "←", aria: delLabel, press: onBack });
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(3,minmax(0,1fr))", gap: 12 }}>
      {keys.map((k) => (
        <button key={k.aria} type="button" className="key" aria-label={k.aria} disabled={disabled} onClick={k.press}>
          {k.label}
        </button>
      ))}
    </div>
  );
}

export const ArrowRight = ({ size = 26 }: { size?: number }) => (
  <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ flex: "none" }}>
    <path d="M5 12h14M13 6l6 6-6 6" />
  </svg>
);
export const ArrowLeft = ({ size = 26 }: { size?: number }) => (
  <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ flex: "none" }}>
    <path d="M19 12H5M11 6l-6 6 6 6" />
  </svg>
);
export const CheckIcon = ({ size = 26 }: { size?: number }) => (
  <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ flex: "none" }}>
    <path d="M5 13l4 4L19 7" />
  </svg>
);
export const CrossIcon = ({ size = 22 }: { size?: number }) => (
  <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ flex: "none" }}>
    <path d="M6 6l12 12M18 6L6 18" />
  </svg>
);
export const PlusIcon = ({ size = 26 }: { size?: number }) => (
  <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{ flex: "none" }}>
    <path d="M12 5v14M5 12h14" />
  </svg>
);
