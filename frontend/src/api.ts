export interface Scenario {
  id: string;
  name: string;
  created: number;
  parent: string | null;
  data_version: number;
  results: { tactical: boolean; operational: boolean; published?: boolean };
  now?: string; // planning time
  follow_real_time?: boolean; // planning time = real clock, rescheduled every hour
  first_month?: string;
  history?: { until: string; confirmed: number; converted: number; at: string }[];
}

export interface Incident {
  id: string;
  resource: string;
  start: string;
  end: string;
  reason: string;
}

export interface Job {
  id: string;
  scenario: string;
  kind: "tactical" | "operational";
  params: Record<string, unknown>;
  status: "queued" | "running" | "done" | "failed";
  created: number;
  started: number | null;
  finished: number | null;
  error: string | null;
}

export interface Table {
  columns: string[];
  rows: Record<string, string>[];
}

export interface TacticalResult {
  status: string;
  objective: number;
  solved_at: number;
  data_version: number;
  months: string[];
  resources: { id: string; label: string; kind: string; limit: number }[];
  plan: { month: string; material: string; product_id: string; format: string; line_id: string; batches: number }[];
  utilization: { resource: string; month: string; load_h: number; avail_h: number; utilization: number; events?: string }[];
  warnings?: string[];
  binding_materials?: { month: string; component: string; used: number; supply: number }[];
  per_month: {
    month: string;
    demand_batches: number;
    backlog_batches: number;
    ss_shortfall_batches: number;
    inventory_batches: number;
  }[];
}

export interface Step {
  step: string;
  resource: string;
  start: string;
  end: string;
  sap_unit?: boolean; // unit named in the SAP process order (master recipe)
  unit_name?: string; // readable name of the line or unit
  phases?: { mixing_end: string; filtration_start: string }; // compounding: mixing, then filtration into the storage vessel
}

export interface LotUse {
  lot: string;
  qty: number;
  release_date: string;
  released: boolean;
  status?: string;
}

export interface MaterialLink {
  component: string;
  description: string;
  kind: string;
  step: string;
  qty: number;
  uom: string;
  shortage: number;
  lots: LotUse[];
  ready: string | null;
  released: boolean;
  binding: boolean;
}

export interface Batch {
  waits?: { index: number; step: string; h: number; unit: string; by: string | null; what: string }[]; // waited for equipment
  order_no: string;
  batch_id: string;
  material: string;
  product_id: string;
  format: string;
  container: string;
  description: string;
  line_id: string;
  planned_line: string;
  steps: Step[];
  materials: MaterialLink[];
  material_bound: boolean;
  fill_start: string;
  fill_end: string;
  packed: string;
  qa_release: string;
  done: string;
  late: boolean;
  due?: string | null; // SAP basic finish date (packed by the end of the day)
  status?: string; // SAP system status
  qty?: number;
  prod_version?: string;
  planned_order?: string;
  tardiness_h?: number;
  actual?: Record<string, { start: string; end: string | null }>; // SAP confirmations per step
  pin_line: string | null;
  pin_fill_start: string | null;
  not_before: string | null;
  frozen?: boolean;
  affected?: boolean;
  executed?: number;
  hold_until?: string | null;
}

/** A process order from SAP plus the planner's decisions. */
export interface ProcessOrder {
  order_no: string;
  material: string;
  description: string;
  qty: number;
  due: string;
  status: string; // SAP: CRTD, REL, PCNF
  prod_version: string;
  planned_order: string;
  planned_line: string | null;
  pin_line?: string | null;
  pin_fill_start?: string | null;
  not_before?: string | null;
  hold_until?: string | null;
  hold_reason?: string | null;
  unfrozen?: boolean;
  rejected?: boolean;
  reject_reason?: string | null;
}

export interface OrdersDoc {
  created: number;
  orders: ProcessOrder[];
  changed: boolean;
}

export type OrderChange = Partial<
  Pick<ProcessOrder, "pin_line" | "pin_fill_start" | "not_before" | "hold_until" | "hold_reason" | "unfrozen" | "rejected">
>;

export interface LookaheadOrder {
  planned_order: string;
  material: string;
  description: string;
  product_id: string;
  format: string;
  qty: number;
  firmed: boolean;
  start: string;
  due: string;
}

export interface WeekLoad {
  busy_h: number;
  avail_h: number;
  load: number | null;
}

export interface OverdueOrder {
  order_no: string; material: string; description: string; product_id: string; status?: string; due: string;
  overdue_days: number; packed: string | null; late_days: number | null; progress: string | null;
  steps_done: number; steps: number; note: string | null;
}

export interface Dashboard {
  now: string;
  overdue?: { orders: OverdueOrder[]; count: number; not_started: number; in_process: number; unconfirmed: number;
    oldest_days: number | null; total_days: number };
  scheduled: boolean;
  stale: boolean;
  solved_at?: number | null;
  published_at?: number | null;
  at_risk: {
    order_no: string; material: string; description: string; product_id: string; status?: string; due?: string | null;
    packed: string | null; late_h: number | null; line_id: string | null; reasons: string[];
  }[];
  capacity: { weeks: string[]; rows: { id: string; label: string; kind: string; weeks: WeekLoad[] }[] };
  lookahead: { week: string; VIAL: number; LYO: number; PFS: number; total: number }[];
  materials: {
    order_no: string; material: string; component: string; description: string; step: string;
    lots: { lot: string; status: string; release_date: string }[]; shortage: number; needed: string | null;
    ready: string | null; slack_h: number | null; critical: boolean;
  }[];
  disruptions: {
    incidents: (Incident & { open_h: number })[];
    affected?: string[];
    holds: { order_no: string; material: string; until: string; reason?: string | null }[];
    rejected: { order_no: string; material: string; reason?: string | null; status?: string }[];
  };
  kpis: {
    open_orders?: number; scheduled?: number; unscheduled?: number; on_time_share?: number | null; late_orders?: number;
    late_days?: number; line_utilization?: Record<string, number>; changeovers?: number;
    moved_since_publish?: number | null; new_since_publish?: number | null; frozen?: number; lookahead_orders?: number;
    horizon_days?: number;
  };
  adherence?: {
    available: boolean; note?: string; tolerance_h: number; share: number | null; start_delay_h: number | null; confirmed: number;
    late: { order_no: string; step: string; planned: string; actual: string; delay_h: number }[];
    overdue: { order_no: string; step: string; planned: string; overdue_h: number }[];
  };
}

export interface OperationalResult {
  status: string;
  month: string;
  solved_at: number;
  data_version: number;
  solve_time_s: number;
  window_start: string;
  month_start: string;
  month_end: string;
  makespan: string;
  makespan_days: number;
  horizon_days: number;
  lookahead: LookaheadOrder[];
  resources: { id: string; label: string; pool: string; title?: string; line_type?: string }[];
  batches: Batch[];
  notes: string[];
  unscheduled: { order_no: string; material: string; reason: string }[];
  pins_missed: { order_no: string; wanted: string; got: string; wanted_line?: string; got_line?: string }[];
  material_policy: string;
  lines: Record<string, { name: string; line_type: string }>;
  line_events: {
    line_id: string;
    kind: "fill" | "clean" | "ext_clean" | "changeover";
    start: string;
    end: string;
    batch_id: string;
    detail?: string;
  }[];
  changeovers: number;
  now?: string | null;
  frozen_until?: string | null;
  cancelled?: string[];
  incidents?: Incident[];
  published_at?: number | null;
  signature?: { by: string; name?: string; at: number; meaning: string; comment: string };
  changeover_h: { filling: number; inspection: number };
  downtime: Record<string, [string, string][]>;
  downtime_events?: Record<string, { start: string; end: string; kind: string; reason: string }[]>;
  utilization: { resource: string; pool: string; busy_h: number; avail_h: number; utilization: number }[];
  pool_utilization: Record<string, number>;
  violations: string[];
  products: Record<string, string>;
}

export type KpiValues = Record<string, number | null>;

export interface KpiReport {
  current: KpiValues;
  history: { at: number; now?: string; trigger: "solve" | "publish" | "day" | "clock"; values: KpiValues; line_util: Record<string, number> }[];
  definitions: { id: string; label: string; unit: string; group: string; better: "higher" | "lower"; definition: string }[];
  not_yet: { label: string; definition: string; needs: string }[];
}

export interface StockRow {
  component: string; description: string; kind: string; uom: string;
  unrestricted: number; quality: number; planned: number; blocked: number;
  need_window: number; need_lookahead: number; end_balance: number;
  first_shortage: string | null; needs_qc_from: string | null; coverage_days: number | null;
  status: "short" | "qc" | "lookahead_short" | "ok"; series: number[]; next_release: string | null;
}

export interface StockReport {
  now: string; window_end: string; horizon_end: string; scheduled: boolean;
  summary: { short: number; qc_dependent: number; lookahead_short: number; late_releases: number; expiring_before_use: number; blocked_lots: number };
  components: StockRow[];
  pipeline: { component: string; description: string; lot: string; status: string; qty: number; release_date: string; overdue: boolean;
    first_need: string | null; first_order: string | null; orders: number; slack_h: number | null }[];
  expiry: { component: string; lot: string; status: string; qty: number; expiry: string; expired: boolean; days_left: number; used_after_expiry: string[] }[];
  drug_substance: { component: string; product: string; description: string; uom: string; unrestricted: number; quality: number; planned: number;
    need_window: number; coverage_days: number | null; next_release: string | null; status: string; thaws_booked: number }[];
  blocked: { component: string; lot: string; qty: number; uom: string; release_date: string }[];
}

export interface Board {
  now: string; scheduled: boolean; live?: boolean; follow_real_time?: boolean; products?: Record<string, string>;
  lines: {
    line_id: string; name: string; line_type: string; state: string; detail: string; until: string | null; batch: string | null;
    product_id: string | null; next: { order_no: string; description: string; start: string } | null;
    campaign: { count: number; size: number; next_ext_clean: string | null };
    media_fill: { last: string | null; next: string | null; days_since: number | null; limit_days: number };
    next_maintenance: { start: string; end: string } | null; fills_next_24h: number;
  }[];
  equipment: { pool: string; label: string; units: { unit: string; name?: string; state: string; order_no: string | null; step: string | null; product_id: string | null;
    until: string | null; reason: string | null; next: { order_no: string; step: string; start: string } | null }[] }[];
  holds: { order_no: string; description: string; product_id: string; hold: string; start: string; end: string; limit_h: number; planned_h: number;
    elapsed_h: number; remaining_h: number; active: boolean; level: "ok" | "tight" | "over" }[];
  wip: { order_no: string; description: string; product_id: string; status?: string; due?: string | null; late?: boolean;
    current: { step: string; resource: string; end: string }[]; next: { step: string; resource: string; start: string } | null; packed: string }[];
}

export interface DispatchTask {
  kind: "step" | "event"; area: string; start: string; end: string; order_no: string | null; material?: string;
  description?: string; product_id?: string; step: string; resource: string; work_center?: string;
  materials: { component: string; description: string; qty: number; uom: string; lots: string[]; released: boolean }[];
  deadline: { label: string; at: string; limit?: string | null } | null; status: "done" | "running" | "planned" | "overdue"; flags: string[];
  carried_over: boolean;
}

export interface DispatchReport {
  date: string; now: string; scheduled: boolean; products?: Record<string, string>;
  shifts: { name: string; start: string; end: string; current?: boolean; areas: { area: string; tasks: DispatchTask[] }[] }[];
}

export interface Alert {
  id: string; severity: "critical" | "warning" | "info"; category: string; title: string; detail: string;
  order_no: string | null; ack: { by: string; name?: string; at: number } | null;
}

export interface AlertsReport {
  now: string; alerts: Alert[]; counts: { critical: number; warning: number; info: number };
}

export interface HistoryOrder {
  order_no: string; material: string; description: string; product_id: string; format: string; status: string;
  done: boolean; qty: number; line_id: string | null; start: string; packed: string | null; due: string;
  late_days: number; on_time: boolean; throughput_days: number | null; delay_vs_plan_h: number | null;
  steps: { step: string; operation: string; resource: string; work_center: string; start: string; end: string | null }[];
}

export interface HistoryReport {
  now: string; since: string; days: number;
  summary: { produced: number; on_time_share: number | null; on_time_30d: number | null; produced_30d: number;
    throughput_days: number | null; late_days: number };
  months: { month: string; produced: number; on_time_share: number; throughput_days: number; late_days: number }[];
  orders: HistoryOrder[];
}

export interface IoTable {
  table: string;
  title: string;
  source: "local" | "sap" | "override";
  rows: number;
  sap_object: string;
  api: string;
  key: string[];
  last_import: ImportLogEntry | null;
}

export interface ImportLogEntry {
  at: number;
  table: string;
  file: string;
  mode: string;
  read: number;
  added: number;
  changed: number;
  removed: number;
  source: string;
}

export interface ImportPreview {
  id: string;
  table: string;
  filename: string;
  mode: "replace" | "merge";
  summary: { read: number; added: number; changed: number; removed: number; result_rows: number };
  warnings: string[];
  errors: string[];
  key: string[];
  added: Record<string, string>[];
  changed: { key: string[]; fields: Record<string, [string, string]> }[];
  removed: Record<string, string>[];
  headers?: { header: string; column: string | null }[];
  columns?: string[];
}

export interface OutboxEntry {
  id: string;
  created: string;
  kind: "CHANGE";
  order_no: string;
  material?: string;
  status: "open" | "exported";
  exported_at?: number;
  exported_via?: string;
  last_error?: string;
  payload: Record<string, unknown>;
}

export interface User {
  username: string;
  name: string;
  role: "viewer" | "planner" | "data_steward" | "admin";
  active: number;
  must_change: number;
  created: number;
}

export interface Session {
  auth_enabled: boolean;
  user: User | null;
  permissions: string[];
}

export interface AuditEntry {
  id: number;
  ts: number;
  username: string;
  role: string;
  method: string;
  path: string;
  action: string;
  scenario: string | null;
  status: number;
  detail: Record<string, unknown>;
}

export type SapMapping = Record<string, { title: string; sap_object: string; api: string; key: string[]; columns: Record<string, [string, string]> }>;

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method,
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401 && !url.startsWith("/api/auth/")) window.dispatchEvent(new Event("auth-required"));
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try {
      const j = await res.json();
      if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail);
    } catch {
      /* keep status text */
    }
    throw new ApiError(res.status, msg);
  }
  return res.json() as Promise<T>;
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

const s = (id: string) => `/api/scenarios/${id}`;

export const api = {
  me: () => call<Session>("GET", "/api/auth/me"),
  login: (username: string, password: string) => call<Session>("POST", "/api/auth/login", { username, password }),
  logout: () => call<{ ok: boolean }>("POST", "/api/auth/logout"),
  changePassword: (old_password: string, new_password: string) =>
    call<User>("POST", "/api/auth/password", { old_password, new_password }),
  users: () => call<User[]>("GET", "/api/users"),
  createUser: (u: { username: string; name: string; role: string; password: string }) => call<User>("POST", "/api/users", u),
  changeUser: (username: string, c: Partial<{ name: string; role: string; active: boolean; password: string }>) =>
    call<User>("PATCH", `/api/users/${username}`, c),
  audit: (q: { limit?: number; before?: number; user?: string; scenario?: string; text?: string }) =>
    call<AuditEntry[]>(
      "GET",
      "/api/audit?" + new URLSearchParams(Object.entries(q).filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => [k, String(v)])),
    ),
  scenarios: () => call<Scenario[]>("GET", "/api/scenarios"),
  createScenario: (name: string, copy_from?: string) =>
    call<Scenario>("POST", "/api/scenarios", { name, copy_from }),
  renameScenario: (id: string, name: string) => call<Scenario>("PATCH", s(id), { name }),
  deleteScenario: (id: string) => call<{ ok: boolean }>("DELETE", s(id)),
  table: (id: string, table: string) => call<Table>("GET", `${s(id)}/data/${table}`),
  params: (id: string) => call<Record<string, unknown>>("GET", `${s(id)}/data/params`),
  saveTable: (id: string, table: string, payload: unknown) =>
    call<Scenario>("PUT", `${s(id)}/data/${table}`, payload),
  solveTactical: (id: string, time_limit: number) =>
    call<Job>("POST", `${s(id)}/solve/tactical`, { time_limit }),
  solveOperational: (id: string, time_limit: number, fix_lines: boolean, warm = true) =>
    call<Job>("POST", `${s(id)}/solve/operational`, { time_limit, fix_lines, warm }),
  orders: (id: string) => call<OrdersDoc>("GET", `${s(id)}/orders`),
  changeOrder: (id: string, order: string, change: OrderChange) =>
    call<OrdersDoc>("PATCH", `${s(id)}/orders/${order}`, change),
  rejectOrder: (id: string, order: string, reason: string) =>
    call<OrdersDoc>("POST", `${s(id)}/orders/${order}/reject`, { reason }),
  setNow: (id: string, now: string) => call<Scenario>("PATCH", `${s(id)}/settings`, { now }),
  setFollowRealTime: (id: string, on: boolean) => call<Scenario>("PATCH", `${s(id)}/settings`, { follow_real_time: on }),
  incidents: (id: string) => call<Incident[]>("GET", `${s(id)}/incidents`),
  addIncident: (id: string, inc: Omit<Incident, "id">) => call<Incident[]>("POST", `${s(id)}/incidents`, inc),
  changeIncident: (id: string, iid: string, change: Partial<Omit<Incident, "id">>) =>
    call<Incident[]>("PATCH", `${s(id)}/incidents/${iid}`, change),
  deleteIncident: (id: string, iid: string) => call<Incident[]>("DELETE", `${s(id)}/incidents/${iid}`),
  publish: (id: string, password?: string, comment = "") =>
    call<{ published_at: number; outbox: { added: number; updated: number } }>("POST", `${s(id)}/publish`, { password, comment }),
  published: (id: string) => call<OperationalResult>("GET", `${s(id)}/published`),
  simulate: (id: string, days: number) =>
    call<{ now: string; confirmed: number; partly_confirmed: number; released: number; converted: number; job: Job }>(
      "POST", `${s(id)}/simulate`, { days }),
  dashboard: (id: string) => call<Dashboard>("GET", `${s(id)}/dashboard`),
  kpis: (id: string) => call<KpiReport>("GET", `${s(id)}/kpis`),
  stock: (id: string) => call<StockReport>("GET", `${s(id)}/stock`),
  board: (id: string) => call<Board>("GET", `${s(id)}/board`),
  history: (id: string, days?: number) => call<HistoryReport>("GET", `${s(id)}/history${days ? `?days=${days}` : ""}`),
  dispatch: (id: string, date?: string) => call<DispatchReport>("GET", `${s(id)}/dispatch${date ? `?date=${date}` : ""}`),
  alerts: (id: string) => call<AlertsReport>("GET", `${s(id)}/alerts`),
  ackAlerts: (id: string, ids: string[], undo = false) => call<AlertsReport>("POST", `${s(id)}/alerts/ack`, { ids, undo }),
  ioTables: (id: string) => call<IoTable[]>("GET", `${s(id)}/io/tables`),
  setSources: (id: string, changes: Record<string, string>) => call<Record<string, string>>("PUT", `${s(id)}/io/sources`, changes),
  preview: (id: string, table: string, filename: string, content_base64: string, mode: string, column_map?: Record<string, string>) =>
    call<ImportPreview>("POST", `${s(id)}/io/${table}/preview`, { filename, content_base64, mode, column_map }),
  saveProfile: (name: string, table: string, column_map: Record<string, string>) =>
    call<unknown>("POST", "/api/import-profiles", { name, table, column_map }),
  applyPreview: (id: string, pid: string) => call<Scenario>("POST", `${s(id)}/io/previews/${pid}/apply`),
  ioLog: (id: string) => call<ImportLogEntry[]>("GET", `${s(id)}/io/log`),
  outbox: (id: string) => call<OutboxEntry[]>("GET", `${s(id)}/outbox`),
  markExported: (id: string, ids: string[]) => call<OutboxEntry[]>("POST", `${s(id)}/outbox/mark-exported`, { ids }),
  sapMapping: () => call<SapMapping>("GET", "/api/sap-mapping"),
  s4Status: () => call<{ mode: "mock" | "live" | "off"; base_url: string; client: string; tables: string[]; note: string }>("GET", "/api/s4/status"),
  s4Test: () => call<{ ok: boolean; service: string; entity: string }>("POST", "/api/s4/test"),
  s4Fetch: (id: string, table: string) => call<ImportPreview>("POST", `${s(id)}/s4/fetch/${table}`),
  s4Send: (id: string) => call<{ sent: number; failed: number; entries: OutboxEntry[] }>("POST", `${s(id)}/s4/send`),
  fileUrl: (id: string, table: string, fmt: string) => `${s(id)}/io/file/${table}?fmt=${fmt}`,
  workbookUrl: (id: string) => `${s(id)}/io/workbook`,
  outboxUrl: (id: string, fmt: string, status = "open") => `${s(id)}/outbox/export?fmt=${fmt}&status=${status}`,
  jobs: (scenario?: string) => call<Job[]>("GET", `/api/jobs${scenario ? `?scenario=${scenario}` : ""}`),
  tactical: (id: string) => call<TacticalResult>("GET", `${s(id)}/results/tactical`),
  operational: (id: string) => call<OperationalResult>("GET", `${s(id)}/results/operational`),
};
