// QR code as an inline SVG (black on white, prints in black and white). Encodes the URL it is given, nothing else.
import { useEffect, useMemo, useState } from "react";
import { useT } from "../../i18n";
import type { Outputs } from "../../api/types";
import qrcode from "qrcode-generator";

const QUIET = 4; // quiet-zone modules around the code, as the QR spec asks

/** Dark-module path for the URL, plus the module count per side. */
export function qrPath(url: string): { d: string; size: number } {
  const qr = qrcode(0, "M");
  qr.addData(url, "Byte");
  qr.make();
  const n = qr.getModuleCount();
  let d = "";
  for (let r = 0; r < n; r++)
    for (let c = 0; c < n; c++) if (qr.isDark(r, c)) d += `M${c + QUIET} ${r + QUIET}h1v1h-1z`;
  return { d, size: n + QUIET * 2 };
}

const S = {
  hi: { missing: "क्यूआर उपलब्ध नहीं है। लिखे हुए निर्देश इस्तेमाल करें।", scan: "स्कैन करें: बच्चे की देखभाल की जानकारी और आवाज़", expires: "लिंक सीमित समय के लिए है। इसे केवल परिवार को दें।", refresh: "लिंक फिर से लें" },
  en: { missing: "QR unavailable. Use the written instructions.", scan: "Scan for care instructions and audio", expires: "This link expires. Share only with the family.", refresh: "Refresh family link" },
};

export function SlipQr({ outputs, refresh, language }: { language?: "hi" | "en"; outputs?: Outputs | null; refresh: () => Promise<unknown> }) {
  const t = useT(S);
  const [busy, setBusy] = useState(false);
  const [, update] = useState(0);
  const page = outputs?.familyPageUrl;
  // The fragment is local to the family page and leaves its signed query intact.
  const url = page && language === "en" ? page.split("#")[0] + "#en" : page;
  const deadline = outputs?.qrExpiresAt ? Date.parse(outputs.qrExpiresAt) : Infinity;
  const available = deadline > Date.now();
  useEffect(() => {
    if (!available || !Number.isFinite(deadline)) return;
    const id = setTimeout(() => update((n) => n + 1), Math.max(0, deadline - Date.now()) + 1);
    return () => clearTimeout(id);
  }, [available, deadline]);
  const code = useMemo(() => {
    if (!url || !available || url.length > 2900) return null;
    try {
      const target = new URL(url);
      if (target.protocol !== "https:" || target.username || target.password) return null;
      return qrPath(url);
    } catch {
      // Broken and oversized signed URLs must never prevent printing a written slip.
      return null;
    }
  }, [url, available]);
  return (
    <div style={{ display: "grid", justifyItems: "center", gap: 8, textAlign: "center", maxWidth: 300 }}>
      {code ? <>
        <svg role="img" aria-label="QR code" width={Math.max(200, code.size * 2)} style={{ maxWidth: "100%", height: "auto" }}
          viewBox={`0 0 ${code.size} ${code.size}`} shapeRendering="crispEdges">
          <rect width={code.size} height={code.size} fill="#fff" />
          <path d={code.d} fill="#000" />
        </svg>
        <span>{t.scan}</span>
        <span>{t.expires}</span>
      </> : <span>{t.missing}</span>}
      <button type="button" className="btn sec noprint" disabled={busy} onClick={async () => {
        setBusy(true);
        try { await refresh(); } finally { setBusy(false); }
      }}>{t.refresh}</button>
    </div>
  );
}
