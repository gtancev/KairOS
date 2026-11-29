export const PRODUCT_COLORS = [
  "#4e79a7", "#f28e2b", "#59a14f", "#e15759", "#76b7b2",
  "#edc948", "#b07aa1", "#ff9da7", "#9c755f", "#8cd17d",
];
export const FORMAT_COLORS: Record<string, string> = { VIAL: "#4e79a7", LYO: "#b07aa1", PFS: "#59a14f" };

export function productColor(productId: string, all: string[]): string {
  const i = all.indexOf(productId);
  return PRODUCT_COLORS[(i < 0 ? 0 : i) % PRODUCT_COLORS.length];
}

/** Heat colour for a utilisation value; `limit` is the planning limit of the resource. */
export function heat(u: number, limit = 0.9): { bg: string; fg: string } {
  if (u <= 0.005) return { bg: "transparent", fg: "inherit" };
  const lerp = (a: number[], b: number[], f: number) => a.map((x, i) => Math.round(x + (b[i] - x) * f));
  let c: number[];
  const warn = limit - 0.05;
  if (u < warn) {
    const f = Math.min(u / warn, 1);
    c = f < 0.7 ? lerp([232, 241, 250], [127, 176, 222], f / 0.7) : lerp([127, 176, 222], [39, 100, 170], (f - 0.7) / 0.3);
  } else {
    const f = Math.min((u - warn) / (1 - warn), 1);
    c = lerp([240, 160, 60], [205, 45, 45], f);
  }
  const lum = 0.299 * c[0] + 0.587 * c[1] + 0.114 * c[2];
  return { bg: `rgb(${c.join(",")})`, fg: lum > 150 ? "#111" : "#fff" };
}

export const pct = (x: number, d = 0) => `${(x * 100).toFixed(d)}%`;
export const monthLabel = (m: string) => `${m.slice(5)}/${m.slice(2, 4)}`;
export const fmtTime = (iso: string) => {
  const d = new Date(iso);
  // non-breaking space: date and time stay on one line in narrow table columns
  return `${String(d.getDate()).padStart(2, "0")}.${String(d.getMonth() + 1).padStart(2, "0")}.\u00a0${String(
    d.getHours(),
  ).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};
export const ago = (ts: number) => {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return new Date(ts * 1000).toLocaleDateString();
};

/** Local wall-clock time as "YYYY-MM-DDTHH:MM" (the plant's time; the backend stores naive local times). */
export const toLocalIso = (d: Date) => {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
};
export const addHours = (iso: string, h: number) => toLocalIso(new Date(new Date(iso).getTime() + h * 3600e3));
