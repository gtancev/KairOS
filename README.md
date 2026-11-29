# Pharma manufacturing scheduling

**Shop-floor scheduling** for **aseptic fill-finish manufacturing**. What to make and by when comes from the
supply plan: the supply planning system (e.g. Kinaxis) creates firmed planned orders in SAP, and the planner
converts them into **process orders** when they enter the opening period. This tool decides only **when and on
which equipment** each process order runs, and shows where the shop floor cannot deliver what was planned.

```
Kinaxis ──planned orders──▶ SAP ──process orders──▶ this tool ──new dates / lines (CHANGE)──▶ SAP
                                (planner converts)     │
                                                       └──▶ dashboard: late orders, capacity, materials, disruptions
```

| | Shop-floor schedule (the tool's job) | Capacity check (optional) |
|---|---|---|
| Horizon | rolling window from "now", 6 weeks by default (= SAP opening period), plus a look-ahead of firmed planned orders | 24 months |
| Input | open SAP process orders with due date (basic finish date), status and production version | supply plan per material and month |
| Grain | batch x operation x hour, every equipment unit | material x line x month |
| Decides | exact start/end of every step, line, sequence | nothing is created: does the supply plan fit lines, thawing, freeze dryers? |
| Method | constraint programming (OR-Tools CP-SAT) | capacitated lot-sizing, MILP (SCIP) |
| Objective | meet due dates, then utilisation, few changeovers, high-speed lines | no backlog > safety stock > low inventory |

**Using the tool** (planners, shift leads, data stewards, administrators): [docs/user-guide.md](docs/user-guide.md).

**How it optimises** (both models written out, with figures): [docs/optimization-model.md](docs/optimization-model.md).

![Architecture](docs/architecture.svg)

Live operation (state machines) and architecture, one A4 page each: [docs/diagrams-a4.pdf](docs/diagrams-a4.pdf)
([state machine](docs/live-state-machine.svg), [architecture](docs/architecture.svg); drawn by `python docs/make_diagrams.py`).

## Web app (Docker)

```bash
docker compose up -d --build
```

Then open **http://localhost:8000** and sign in as `admin` (initial password: `docker compose logs | grep "Initial login"`, see [Users, roles, audit trail](#users-roles-audit-trail)). On first start the app creates a *Baseline* scenario from the
synthetic dataset and schedules its process orders automatically (about a minute).

- **Dashboard** (read-only, also for the supply planning team): orders packed after their SAP due date with the
  reason (material release, capacity, hold, incident, due date shorter than the throughput time), orders that
  cannot be scheduled, booked capacity per week for every line and equipment group, the look-ahead of firmed
  planned orders, components not released in time, open incidents, holds and rejected batches, and key figures
  (on-time share, line utilisation, changeovers, orders moved since publishing). Click an order to open it in the
  schedule. Plan vs. actual appears once SAP confirmations are read. At the end, **overdue orders**: open orders past
  their due date, with progress and the planned packing date ("packed per plan" = SAP confirmation missing).
- **Alerts** (bell in the top bar, count in the navigation): situations to act on, ranked critical (act now),
  warning (act this shift), info. Hold time about to run out or already exceeded, a frozen order hit by an incident
  or hold, orders that cannot be scheduled or became late since publishing, a lot whose QC release is overdue or
  comes less than 12 h before an order needs it in the next 72 h, a lot expiring before its planned use, operations
  not started although planned (SAP confirmations missing), late starts, open incidents, schedule older than the
  data. Each alert can be acknowledged (who and when are kept) and reopened; it disappears when the situation does.
- **Dispatch list:** per day, shift (default 06–14, 14–22, 22–06, `shifts`) and area (thawing, dispensing,
  compounding, each filling line, freeze drying, inspection, assembly, packaging): time, order, task and work
  centre, the components to stage with their lots and QC status, the hold-time deadline that follows ("dispense
  by …", "fill must end by …", "load freeze dryer by …"), cleanings and changeovers on the lines, the status
  (done / running from SAP confirmations, planned, not started) and a sign-off box. **Print** gives a clean A4 list.
  Past days show what actually ran, with the times SAP confirmed (completed orders included).
- **Schedule:** the open process orders in the window. Bars are labelled with the **process order number** and
  coloured by **product**; a red edge marks an order packed after its due date; dashed rows at the bottom show the
  firmed planned orders after the window per week. Zoom to a week (View buttons or Ctrl + scroll).
  Confirmed operations are drawn with their actual times (hatched); **show produced batches** adds the completed orders of
  the last year (grey, read-only) so you can scroll back over what was produced.
  - **Drag** a filling bar to another time or compatible line: the order is pinned there (📌).
  - **Right-click** any bar (or table row): show order and linked materials, pin here / unpin, move to the other
    line, push later, "fill not before", hold, reject, unfreeze, re-optimise.
  - **Re-optimise** rebuilds the rest of the plan around the pins, starting from the current schedule;
    **From scratch** ignores it. "Keep SAP lines" keeps the line of each order's production version.
  - The order panel shows the SAP data (status, due date, quantity, planned order) and the **linked materials**:
    components, reserved lots with release status, and which component a step waited for.
- **Line board:** what each line and equipment unit does at the planning time (batch, cleaning, changeover,
  maintenance) and until when, the next fill, the campaign count since the last extended cleaning, last and next
  media fill and maintenance, **hold-time clocks** for batches in a hold window (thawed drug substance, dispensed
  material, bulk until fill end, filled vials to the freeze dryer: elapsed, planned, limit) and the work in progress.
  Until SAP confirmations are read, it shows the schedule at the planning time.
- **Stock (components):** projected balance per component over the window (firm: scheduled orders at the start of the
  step that consumes them) and the look-ahead (estimate: firmed planned orders), with released stock, lots in QC and
  planned receipts at their expected release; status *short*, *needs QC release* or *short in the look-ahead*;
  the **QC pipeline** (each lot still in inspection or to be received, its first use and the slack); **expiry**
  (lots expiring before their planned use or within 90 days; lot column `expiry_date`, SAP shelf-life expiration
  date); frozen **drug substance** coverage and thaws booked; blocked lots. Finished-goods coverage stays in the
  supply planning system.
- **KPIs:** current values with the change against the last published version, and a trend per KPI from the
  **KPI history** (a snapshot after every scheduling run, publish and demo day): on-time share, late orders and
  days, not schedulable, frozen-zone changes, plan nervousness, line / thawing / freeze-dryer utilisation,
  changeovers, cleaning + changeover share of line time, throughput time, tightest hold-time margin, orders waiting
  for material, incident downtime, holds, rejected batches. Schedule adherence, OEE, actual throughput and the
  actual release lead time are listed as needing SAP confirmations or MES; they are not estimated from the plan.
- **Production history:** every batch packed in the last year (`history_days`, default 365), built from the
  completed process orders (CNF, TECO) and their SAP confirmations: per month the batches produced, on-time share
  (packed by the end of the SAP due date) and throughput time; per order the line, start, packed, due date, days
  late and each operation with its actual start, end and work centre. Filter by product, late only, or search an order or material.
  The KPI *actual on-time delivery* (last 30 days) comes from the same data.
- **Capacity check** (optional): does the supply plan (monthly demand) fit over 24 months? Heatmap per resource and
  month with maintenance and media-fill marks. It creates no orders.
- **Master data:** process orders and planned orders (from SAP, read-only), stock, materials, bill of materials,
  components, lots, products, lines, equipment, downtime and rules. Edits are validated before they are saved.
- **Scenarios:** duplicate a scenario, change its data, reschedule and compare.

Solves run in a background process, so the UI stays responsive. Data lives in the Docker volume
`scheduling-data` and survives restarts and rebuilds. What is stored where, and how to back it up and restore it:
[user guide, section 9](docs/user-guide.md#where-the-data-is-stored). The port is bound to `127.0.0.1`; serve it behind HTTPS (reverse proxy) before opening it to other machines.

| Command | Effect |
|---|---|
| `docker compose up -d --build` | build and start (rebuild after pulling new code) |
| `docker compose logs -f` | follow the server log |
| `docker compose down` | stop (data is kept) |
| `docker compose down -v` | stop and **delete all scenarios** |

Upgrading from an earlier version: existing scenarios keep their data, which has no components, lots, assembly or
packaging. Create a scenario with **New** to get the extended synthetic dataset, or add the new CSV tables yourself.

Settings in `docker-compose.yml`: `SOLVER_WORKERS` (solves in parallel, default 1),
`SOLVER_THREADS` (CPU threads per solve, default all cores) and `PLANT_TZ` (plant time zone for "follow real time",
default Europe/Zurich; SAP reports times in plant time).

### Developing without Docker

```bash
pip install -r requirements-dev.txt
uvicorn server.main:app --reload --port 8000     # API on :8000
cd frontend && npm install && npm run dev       # UI on :5173, proxies /api to :8000
```

## Users, roles, audit trail

Sign-in is on by default (`AUTH_ENABLED=1`). On the first start an `admin` account is created. Its password is
`ADMIN_PASSWORD` if set, otherwise a random one printed in `docker compose logs` (and in
`/data/initial-admin-password.txt`). It must be changed at the first sign-in.

| Role | May |
|---|---|
| Viewer | read everything |
| Planner | schedules, pins/holds/rejects/incidents, publish (signed), demo day, outbox / send to SAP |
| Data steward | master data, imports, data ownership, fetch from SAP, audit trail |
| Administrator | everything, plus users |

- **Passwords:** PBKDF2-SHA256 with a salt per user; minimum 10 characters with upper/lower case and a digit. New
  users and resets must set their own password at the next sign-in; deactivated users are signed out at once.
- **Sessions:** a random token in an HttpOnly, SameSite=Strict cookie (set `COOKIE_SECURE=1` behind HTTPS), 12 h.
- **Audit trail (Admin tab):** every change, refused attempt and sign-in with user, role, time, action, scenario and
  outcome. Master-data edits record old → new values; imports their summary; passwords are never logged. The table
  is append-only (database triggers refuse updates and deletes).
- **Electronic signature:** publishing a schedule requires password re-entry and a comment. Name, time, meaning
  ("Approved: schedule released to the shop floor and to SAP") and comment are stored with the published version
  and in the audit trail.
- `AUTH_ENABLED=0` turns sign-in off for a single-user installation (everything runs as a local administrator).

These are the technical controls for EU GMP Annex 11 / 21 CFR Part 11. A regulated deployment still needs
computerised system validation, procedures (account management, backups, periodic audit-trail review) and
qualified infrastructure.

## SAP S/4HANA readiness

The tool runs standalone today; everything is structured so that S/4HANA can be connected later by adding a
connector, not by rebuilding. See [docs/sap-mapping.md](docs/sap-mapping.md).

- **SAP keys in the data model:** plant, order type and order number range (Rules), production versions (which line
  may make which material; 2 mL syringes only on the high-speed syringe line), work centre IDs on lines and equipment,
  and an SAP-like stock status per component lot (UNRESTRICTED, QUALITY, PLANNED, BLOCKED; blocked lots are never used).
- **File connector (SAP interface tab):** per table, download the current data as Excel or CSV and upload a file. Headers
  may be the tool's, SAP field names (`MATNR`, `CHARG`, `CLABS`/`CINSM`/`CSPEM`, `VERID`, …), or the **column headings of
  transaction list exports** (MB52, C223, CS12/CS13, MD63, IW38, material lists) in English or German, e.g.
  "Material / Batch / Unrestricted / In Quality Insp. / Blocked" or "Material / Charge / Frei verwendbar /
  Qualitätsprüfung / Gesperrt". Title lines, total lines and value columns are skipped, several lines per key are
  added up, Windows-1252 files and the number format (1.234,5 or 1,234.5) are detected per file, and work centres are
  mapped to lines and units. Unrecognised headings can be assigned in the preview and saved as a **profile** that is
  used automatically next time. The heading variants are the usual SAP dictionary labels; confirm them with an
  export from your system. Every upload shows a **preview** (new / changed / removed, validation errors) before it is
  applied as *replace* or *merge*; applied imports go to the **import log**. "All master data" downloads one workbook
  with a sheet per table and the SAP mapping.
- **Data ownership per table:** *maintained here*, *from SAP* (read-only in the screens, changes only by import) or
  *local override* (SAP data changed locally for a what-if, never written back).
- **Confirmations from SAP:** order, operation (0010 thaw … 0080 packaging), work centre, actual start and end, final
  confirmation; from `API_PROC_ORDER_CONFIRMATION_2_SRV` or a COOIS confirmation list (English or German headings,
  date and time in one column).
- **Equipment from the SAP order:** the work centre of each process-order operation (COOIS operation list or
  `A_ProcessOrderOperation_2`), copied from the master recipe. Where it is a specific unit's work centre (e.g. the
  compounding vessel COMP02), the scheduler uses only that unit; an area work centre or no operation data leaves the
  choice to the scheduler. Units that already ran keep what really happened. Filling lines stay governed by the
  production versions. The order panel marks such units "per SAP order"; the demo data fix the vessel per product.
- **Orders from SAP:** process orders (COOIS list or `API_PROCESS_ORDER_2_SRV`: order, material, quantity, production
  version, basic finish date, system status, planned order) and firmed planned orders (MD16 list or
  `API_PLANNED_ORDERS`). A status line such as "REL PCNF PRC" is reduced to the most advanced status; CNF and TECO
  orders are done and leave the schedule.
- **Outbox:** publishing a schedule queues one **CHANGE** per process order whose line (production version) or dates
  changed, in the structure of the S/4HANA process order API (header + operations with work centres). The tool
  creates and cancels no orders; a rejected batch is flagged for the planner, who decides in SAP. Download as JSON
  or CSV, enter/upload in SAP, mark as exported, or send them with the connector.
- **S/4HANA connector (OData V2):** "Fetch from SAP" reads process orders, firmed planned orders, component lots
  (batch stock incl. stock type), finished-goods stock, production versions, BOMs and planned independent
  requirements into the same preview as a file upload; "Send to SAP" sends the outbox (CHANGE = PATCH). Paging,
  CSRF token handshake, basic auth and `sap-client` are handled; failed entries stay open with the error.
  - Configure a live system with `S4_BASE_URL`, `S4_USER`, `S4_PASSWORD`, `S4_CLIENT`.
  - Services, entity sets, field names and code values come from `server/s4_config.json`. The defaults follow common
    S/4HANA conventions but **must be verified against the target system**; point `S4_CONFIG` to an adjusted copy.
  - `S4_MOCK=1` (default in docker-compose) runs a built-in mock S/4HANA service seeded from the synthetic data with
    a few differences (consumed and new batches, a usage decision, changed stock, a BOM quantity, a demand figure,
    a released process order),
    so the whole round trip can be tried without SAP.

## Rolling planning and disruptions

![Time zones of the schedule](docs/images/guide-timeline.svg)

- **Window:** from the planning time ("now") over `horizon_days` (42, the SAP opening period). Orders may finish
  up to four weeks later; the dashboard shows them as late. Firmed planned orders up to `lookahead_days` (56)
  after the window are shown, not scheduled.
- **Planning time ("now"):** steps that started before it count as executed and never move; everything else
  starts at or after it. Set it in the bar above the schedule.
- **Follow real time** (switch in the same bar, per scenario): the planning time is the real clock, at the full
  hour in plant time (`PLANT_TZ`, default Europe/Zurich), and the schedule is rebuilt every hour, as soon as the hour differs from
  the last schedule's. The rebuilt schedule is not published automatically: the shop floor keeps the
  published version until the planner publishes. If an hourly solve fails, the next try waits an hour. Use it in
  live operation with SAP; switch it off for demo days ("▶ 1 day" is only offered then) and what-if analyses.
  Setting a planning time by hand switches it off.
- **Publish:** makes the current schedule the version the shop floor works with and queues the changed dates for
  SAP. Later solves report how many orders moved against it.
- **Frozen zone (default 14 days, `frozen_h` = 336):** published orders that fill within 14 days of now keep their
  filling line and fill start, marked 🔒. The steps before the fill follow from the hold times; visual inspection,
  assembly and packaging stay free, so inspection can still group formats to save changeovers. Unpublished orders
  can be placed in free gaps of the frozen zone. The freeze is not absolute:
  - **Incident:** "L2 down from … until (expected) …". A step already running finishes, then the resource is
    blocked. Orders hit by an incident leave the freeze and can move. Update the expected end, or mark it
    "resolved now".
  - **Hold:** a deviation or QA hold on an order (right-click): its remaining steps wait until the hold ends.
  - **Reject:** the batch leaves the schedule and is flagged on the schedule and the dashboard; the planner cancels
    or replaces it in SAP (undo is possible).
  - **Unfreeze:** release a single order from the freeze by hand.
  - If a batch already in process cannot respect its hold times any more (for example a hold between
    compounding and filling), the plan is still built and the batch is reported (warning + rule violation) so it can
    be rejected, instead of the whole solve failing.
- **Stability:** beyond the frozen zone, moving a published order costs `stability_weight` per hour, so a repair
  moves only what it has to.
- **SAP confirmations (actuals):** once the confirmations table has data (from S/4HANA, a COOIS list export, or the
  demo), the plan starts from what was reported instead of assuming that everything before now ran as planned:
  a finished operation ends at its actual end, a running one starts at its actual start (on the reported work
  centre; the vessel of a compounding is chosen by the scheduler, SAP does not record it), and an operation that
  was planned before now but has no confirmation has not started and moves to now or later. A batch whose reported
  times already break a hold time is planned with that hold relaxed and reported (warning + rule violation).
  A fill that has started is history for its line: it blocks the line until its end plus cleaning, and the
  remaining sequence continues from its container and campaign count (an extended cleaning counts as done when the
  gap to the next reported fill allowed it). Only the hold time that the reported times already break is relaxed;
  the other holds of that batch stay hard. If reported data contradicts the model (two operations at once on one
  unit), the scheduler repairs it and says so instead of failing. The not-yet-confirmed steps of a batch move later
  together, keeping their planned spacing, which gives the solver a consistent starting point.
- **Feedback mode** switches on as soon as SAP confirms an operation of an order that is still open; confirmations
  of completed orders alone (the history) do not change how the plan is built. Downtime that lies in the past is
  ignored when scheduling (what happened is in the confirmations).
- **Plan vs. actual:** every publish stores the planned start of each operation not yet started (baseline). The
  dashboard and KPIs compare confirmations against it: share started within ±4 h (`adherence_tolerance_h`), average
  start delay, operations overdue without a confirmation, actual throughput time.
- **Completed orders:** once SAP confirms an order (CNF) it leaves the schedule; equipment it still occupies stays
  blocked and every line keeps its last container and campaign count.
- **Demo without SAP ("▶ 1 day"):** one day passes: the shop floor confirms the operations that started (70 % on
  time, 20 % 1–3 h late, 10 % 4–8 h late; equipment, cleanings and changeovers respected), orders whose last
  operation is finished are confirmed (stock +, lots used up), started ones become partly confirmed, the next ones
  are released, planned orders entering the opening period are
  converted into process orders (new numbers) and the supply plan adds new planned orders at the end. Then the
  schedule is re-optimised. With S/4HANA connected, fetching orders and lots replaces this.

## Process model

Every batch is an ERP **process order** and runs through:

![The process and its hold times](docs/images/guide-process.svg)

```
thaw DS -> dispensing -> compounding -> filling -> [lyophilisation] -> visual inspection -> [assembly] -> packaging
 (thaw     (booth)       (vessel)      (line)     (freeze dryer)      (VI machine)         (syringes)    (vial / syringe
  unit)                                                                                                  packaging line)
```

Constraints in the operational model:

- **Resources never overlap**, and never overlap downtime (maintenance, site shutdowns).
- **Hold times:** thawed drug substance to dispensing ≤ 24 h, dispensing to compounding ≤ 12 h,
  **bulk hold** from compounding end to fill end ≤ 36 h, filled vials into the freeze dryer ≤ 2 h.
  **Safety margin** (`hold_margin_pct`, default 15 %, whole hours rounded down: 3 h, 1 h, 5 h, 0 h): the limit
  stays hard, and plans keep clear of the last part of it, so a delay on the shop floor does not become a deviation.
  Running into the margin costs `hold_margin_weight` (2000) per hour, more than a missed pin (1000) or an hour
  late (500); where a plan still uses it, it says so (note, warning within 72 h), and the dispatch list shows the
  target time with the limit below it.
- **Equipment named in the SAP order:** see SAP S/4HANA readiness; the solver, the warm start and the validator
  restrict that operation to the named unit.
- **Vessel occupancy:** a compounding vessel is held from compounding start until the fill ends and it is CIP/SIP'd.
- **Filling lines:** a line fills either vials (liquid and lyo) or syringes. Batches are sequenced in positions.
  Every batch is followed by **cleaning + sterilisation**, and every 5th batch by an **extended cleaning**.
- **Containers:** each material has a container: vials of 2, 5 or 10 mL, syringes of 1 or 2 mL. The container sets
  batch size, fill speed, inspection/packaging time and, for lyophilised vials, the drying time (larger fill volume,
  longer cycle: about 0.8× for 2 mL, 1.3× for 10 mL compared with 5 mL).
- **Changeovers:** a change of container between consecutive batches costs 6 h on the filling line and 6 h on the
  visual inspection machine (`fill_changeover_h`, `inspection_changeover_h`). Lines are sequenced by position,
  inspection machines by a circuit constraint; a small objective weight avoids needless size switches.
  The 24-month plan reserves one changeover for every extra container size a line or inspection pool runs in a month,
  which pushes it to group sizes.
- **Maintenance and media fills:** every filling line has planned maintenance twice a year, 4 weeks each,
  staggered so the two lines of one type are never down together. A **media fill** (aseptic process simulation, APS;
  default 36 h incl. set-up and cleaning) follows every maintenance automatically, moved past any shutdown, and
  production on the line resumes only after it. The plan warns when a line goes longer than 190 days between media
  fills (EU GMP Annex 1: at least twice a year). Extra media fills can be entered as `MEDIA_FILL` downtime rows.
- **Freeze dryers:** one batch per cycle (62–130 h depending on product and fill volume) plus an 8 h turnaround.
- **Assembly** (prefilled syringes: plunger rod, needle safety device) and **packaging** (all formats) follow inspection.
- **Materials:** each process order explodes its bill of materials and **reserves component lots** first-in-first-out by
  QC release date, in due-date order (earlier orders draw first). With policy `strict` a step starts only once the lots it consumes are released: drug substance gates
  thawing, excipients dispensing, primary packaging filling, devices assembly, cartons/leaflets/labels packaging.
  With policy `conditional` quarantined lots may be used and only the batch release waits for them.
- **QA release (earliest)** = packaging end + QC/QA lead time (default 10 days), but not before the last reserved lot is released.
- **Planner decisions** per order: pin to a line, pin the fill start, or "fill not before". Pins are hard constraints;
  if they cannot all be met, they become targets and the deviation is reported.

The tactical model uses the same data as hours per month for each resource pool. Before a site shutdown it
deducts the hours in which work could not finish any more (`shutdown_tail_h`: thaw 72 h, freeze dryers 96 h,
lines 24 h), and a component lot counts for a month only if it is released at least `material_cutoff_days` (7)
before month end. Extended cleaning is
pro-rated (1/5 per batch), and an efficiency factor per pool keeps headroom (90 % for thaw and lyo, 85 % for lines).

## Synthetic dataset (`data/`)

- 10 products with fictional brand names (Nomirexa, Ovitreza, Enzalure, Durvanto, Fusarelle, Peptivo, Ketrinza,
  Thyvenza, Bivantra, Calvorin; any resemblance to real brands is unintended) in liquid vials (2/5/10 mL), lyophilised vials (2/5/10 mL) and prefilled syringes (1/2 mL):
  **35 ERP material numbers**
- About **21 batches per month, ~500 in 24 months**, with seasonality (autumn peak), 3 %/yr growth and noise;
  finished-goods stock starts at 1.3–1.9 months of demand
- **4 filling lines:** VFL-1 legacy vial, VFL-2 high-speed vial, SFL-1 legacy syringe, SFL-2 high-speed syringe
- 3 thaw units (36–60 h thaw), 1 dispensing booth, 3 compounding vessels, 2 freeze dryers,
  1 vial and 1 syringe inspection machine, 1 syringe assembly line, 1 vial and 1 syringe packaging line

### Step times

Each step takes a set-up time plus batch size divided by an *effective* rate. Effective rates are far below nominal
machine speeds: vial fillers are sold for 50–600 units/min ([Groninger](https://groninger.de/en/pharma/vial-filling-machines-bulk/),
[Syntegon](https://www.syntegon.com/solutions/pharma/bulk-vial-filling)), for example 400/min for 2 mL and 240/min for 10 mL vials on one
line ([Packaging Digest](https://www.packagingdigest.com/packaging-design/vial-filling-line-boosts-capacity)), and fully automatic
inspection machines run 300–600 containers/min ([Körber](https://www.koerber.com/en/solutions/parenteral-and-solids-processing/inspection/automation-level/fully-automatic),
[Stevanato](https://engineering.stevanatogroup.com/en/offering/visual-inspection/automatic-inspection-equipment/cvt-syringes-cvt-nest/)).
A batch still takes hours because of set-up and line clearance, ramp-up, in-process weight checks, interventions,
AQL sampling and reconciliation. The data is calibrated to typical batch durations:

| Step | Model | Typical batch |
|---|---|---|
| Dispensing | fixed | 3 h |
| Compounding | per product | 2–4 h |
| Filling, high-speed lines | 2 h + units / 6,000 per h (lyo 4,800, syringes 7,500); × container speed factor | 5–7 h |
| Filling, legacy lines | 2 h + units / 3,000 per h (lyo 2,400, syringes 3,600) | 7–11 h |
| Visual inspection | 1.5 h + units / 3,000 per h (lyo cake 2,400, syringes 3,500) | 5–12 h, ~8 h typical |
| Assembly (syringes) | 1 h + units / 4,000 per h | 6–8 h |
| Packaging | 1 h + units / 4,000 per h (lyo 3,500) | 4–9 h |
| Freeze drying | per product × fill volume | 62–130 h |

All of these are plain columns in the CSV files, so measured values from the site replace them directly.
- 78 components (drug substances, excipients, vials/stoppers/caps per size, syringes/plungers/rods/safety devices
  per size, cartons, leaflets, labels), a bill of materials per material, and about 1,100 lots with release dates.
  Three lots are deliberately released mid-December (drug substance of P04, plunger rods, a new carton artwork), so
  the first month shows orders waiting for materials.
- Downtime: year-end and 2-week summer site shutdowns, 2 × 4 weeks maintenance per filling line (each followed by a
  media fill), freeze dryer and thaw unit requalification. L4's July maintenance runs into the summer shutdown, which
  pushes its media fill past the 190-day limit: the plan shows that warning on purpose.

**Thawing and lyophilisation are the bottlenecks** (about 55 % average, peaks near 85–90 %); the filling lines have slack.

All master data is plain CSV, so an ERP extract can replace it:

| File | Content |
|---|---|
| `products.csv` | thaw, compounding and lyo cycle hours per product |
| `containers.csv` | vial and syringe sizes, fill speed factor |
| `materials.csv` | ERP material number, product, format, container, batch size, inspection, assembly and packaging hours, freeze-drying cycle |
| `components.csv` | raw and packaging materials: kind, unit of measure |
| `bom.csv` | components per batch of each material and the consuming step |
| `lots.csv` | component lots: quantity, QC release date, stock status, expiry date |
| `lines.csv` | line type, set-up, clean and extended-clean hours, fill rate per format |
| `units.csv` | thaw units, booth, vessels, freeze dryers, inspection machines |
| `process_orders.csv` | SAP process orders: material, quantity, production version, due date, status, planned order |
| `confirmations.csv` | SAP confirmations: order, operation, work centre, actual start / end, final confirmation |
| `planned_orders.csv` | firmed planned orders (look-ahead): material, quantity, start and finish date |
| `demand.csv` | supply plan in units per material and month (capacity check only) |
| `inventory.csv` | on hand and safety stock per material |
| `production_versions.csv` | which line may make which material (SAP production versions) |
| `downtime.csv` | shutdowns, maintenance, requalification, media fills; `kind` column; resource `SITE` blocks everything |
| `params.json` | hold times, campaign size, efficiency factors, cost weights |

## Command line

```bash
pip install -r requirements-dev.txt
python run.py                 # capacity check + schedule of the SAP process orders, about 2 minutes
python run.py --now 2026-12-08T06:00   # schedule from another planning time
python run.py --regen --start 2027-01 --months 24
pytest -q
```

Outputs go to `output/`: `tactical_plan.csv`, `tactical_utilization.csv`, `tactical_service.csv`,
`operational_schedule.csv`, `operational_utilization.csv` and `report.html`
(a capacity heatmap plus a Gantt chart). A sample report is in [`docs/index.html`](docs/index.html).

`pharmasched/validate.py` re-checks every operational schedule against the rules independently of the
solver model, so a modelling error shows up as a violation instead of a plausible-looking Gantt chart.

## Code map

```
pharmasched/          solver core (no web dependencies)
  data.py             master data model, CSV loader, calendar/downtime arithmetic
  synthetic.py        dataset generator
  tactical.py         24-month MILP (optional capacity check)
  operational.py      CP-SAT batch scheduler (greedy warm start) + utilisation KPIs
  materials.py        lot reservation per process order, material readiness
  validate.py         independent constraint checker
  report.py           static HTML report (used by run.py)
server/               FastAPI backend
  main.py             REST API + serves the built UI
  auth.py             users, roles, sessions, audit trail
  connector.py        file connector: uploads, change reports, workbook, outbox
  s4.py, s4_config.json, mock_s4.py   S/4HANA OData connector, its mapping, the demo service
  rolling.py          planning time, freeze, incidents, carry-over, demo simulation of SAP
  dashboard.py        late orders with reasons, weekly capacity, material readiness, disruptions, KPIs
  kpis.py             key figures and their history (snapshot per scheduling run / publish)
  stock.py            component stock monitor: projected balance, QC pipeline, expiry, drug substance
  board.py            line board: line and equipment state, campaign, media fill, hold-time clocks, WIP
  dispatch.py         dispatch lists per day, shift and area
  alerts.py           alert rules and acknowledgements
  store.py            scenarios on disk, data validation, job table (SQLite)
  jobs.py             background solves in a separate process
  serialize.py        results -> JSON for the UI
frontend/             React + TypeScript (Vite), Gantt with vis-timeline
  src/views/          DashboardView, AlertsView, ScheduleView, DispatchView, BoardView, StockView, KpiView, PlanView,
                      DataView, InterfacesView, AdminView
run.py                command-line pipeline
Dockerfile            two stages: build UI, then Python runtime
docker-compose.yml    one service + data volume
```

### Operational solver note

The scheduler builds a greedy schedule first (earliest due date first; pinned orders first; each batch at the
earliest time its whole chain fits). On a re-optimisation, batches already in process keep their previous
placement and the greedy places the rest around them. Because these placements cover only part of the model's
variables, a short first phase completes them into a full assignment, which CP-SAT then improves. 60 s is the
default; 15–30 s already gives a usable plan. The full formulation (sets, variables, objective, constraints,
fallback stages) and the line model are in [docs/optimization-model.md](docs/optimization-model.md).

![Filling line: positional model](docs/images/model-line-slots.svg)

## Modelling assumptions (to revisit)

- The extended-cleaning counter is per line and independent of product; product changes are covered by the per-batch clean.
- Without a previous schedule, each line starts right after an extended cleaning (counter = 0), set up for its first container.
- An inspection changeover is placed in the gap before the next batch; it is not checked against downtime.
- Due date = SAP basic finish date: the batch must be packed by the end of that day; QC/QA release comes after.
- Operations run 24/7; operator shifts and gowning capacity are not modelled yet.
- The capacity check counts each batch in its fill month; lead times across month boundaries are ignored.
- QC/QA release is a fixed lead time after packaging; QC lab capacity is not modelled.
- Lots are reserved in due-date order; reservation does not yet re-sequence to minimise material waits.
- Without confirmations, executed steps come from the last schedule before "now"; a confirmed finished operation is
  placed with its planned duration so that it ends at its actual end.

## Roadmap

1. **Master recipe:** take step durations and resources from the S/4HANA master recipe.
2. **Personnel:** shift calendars and gowned operators per area.
3. **Sequence rules:** product-to-product cleaning matrix, potency ordering, isolator decontamination (VHP) and
   autoclave capacity.
4. **QC/QA lead time and shelf life:** lab capacity, batch record review, expiry-first lot use (FEFO).
5. **Scenario comparison:** KPIs of two scenarios side by side.
6. **Single sign-on:** company directory (SAML / OpenID Connect) instead of local accounts.
