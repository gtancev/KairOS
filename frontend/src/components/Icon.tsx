const PATHS: Record<string, string> = {
  dashboard: "M4 4h7v7H4z M13 4h7v4h-7z M13 10h7v10h-7z M4 13h7v7H4z",
  alerts: "M12 3l9.5 17H2.5z M12 10v4.5 M12 17.5v.5",
  history: "M3 12a9 9 0 1 0 3-6.7 M3 4v4.5h4.5 M12 7.5V12l3 2",
  dispatch: "M8 4h8v3H8z M6 5.5H4.5V21h15V5.5H18 M8 11h8 M8 15h8 M8 19h5",
  schedule: "M4 6h9 M7 12h11 M10 18h10 M4 3v18",
  board: "M3 5h18v14H3z M3 10h18 M9 10v9",
  equipment: "M7 4h5v3H7z M6 7h7v13H6z M15 9h4v11h-4z M6 13h7 M4 20h17",
  stock: "M4 8l8-4 8 4v8l-8 4-8-4z M4 8l8 4 8-4 M12 12v8",
  kpis: "M5 19v-7 M11 19V6 M17 19v-10 M3 19.5h18",
  plan: "M4 18a8 8 0 1 1 16 0 M12 18l4-6",
  data: "M5 6c0-1.7 3.1-3 7-3s7 1.3 7 3-3.1 3-7 3-7-1.3-7-3z M5 6v12c0 1.7 3.1 3 7 3s7-1.3 7-3V6 M5 12c0 1.7 3.1 3 7 3s7-1.3 7-3",
  io: "M4 8h14l-3-3 M20 16H6l3 3",
  admin: "M12 3l8 3v6c0 4.5-3.4 8-8 9-4.6-1-8-4.5-8-9V6z M9 12l2 2 4-4",
};

/** Simple 24 px line icons (stroke = current colour). */
export function Icon({ name, size = 18 }: { name: string; size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.7}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[name] ?? ""} />
    </svg>
  );
}

/** Product mark: a vial in a rounded square. */
export function Logo({ size = 30 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="#1f5fbf" />
      <path d="M12.5 7h7 M13.5 7v4.5l-3.2 9.2a3 3 0 0 0 2.8 4h5.8a3 3 0 0 0 2.8-4l-3.2-9.2V7" fill="none" stroke="#fff" strokeWidth="1.8"
        strokeLinecap="round" strokeLinejoin="round" />
      <path d="M11.6 18h8.8l1 3a2 2 0 0 1-1.9 2.6h-7a2 2 0 0 1-1.9-2.6z" fill="#8fbaf5" />
    </svg>
  );
}
