// QR code as an inline SVG (black on white, prints in black and white). Encodes the URL it is given, nothing else.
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

export function SlipQr({ url, px = 130 }: { url: string; px?: number }) {
  const { d, size } = qrPath(url);
  return (
    <svg
      role="img"
      aria-label="QR code"
      data-qr-url={url}
      width={px}
      height={px}
      viewBox={`0 0 ${size} ${size}`}
      shapeRendering="crispEdges"
      style={{ background: "#fff", display: "block" }}
    >
      <rect width={size} height={size} fill="#fff" />
      <path d={d} fill="#000" />
    </svg>
  );
}
