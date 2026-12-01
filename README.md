# KairOS

*The right moment for every batch.* KairOS (from Greek *kairos*, the right moment) is **shop-floor scheduling**
for **aseptic fill-finish manufacturing**. What to make and by when comes from the
supply plan: the supply planning system (e.g. Kinaxis) creates firmed planned orders in SAP, and the planner
converts them into **process orders** when they enter the opening period. KairOS decides only **when and on
which equipment** each process order runs, and shows where the shop floor cannot deliver what was planned.

> **Status.** KairOS is a research prototype, released as open source. It has been tested on generated plants and
> order books with simulated shop-floor days (78 runs of 5 plans each; see the [robustness tests](#robustness-tests)
> and the evaluation in [docs/paper](docs/paper)), not yet in a pilot at a site. Using it for real decisions
> requires your own validation against your processes, data and computerised-system requirements.

![The planning cycle: SAP process orders in, schedule, review, publish, changed dates and lines back to SAP](docs/images/guide-cycle.svg)

| | Shop-floor schedule (the tool's job) | Capacity check (optional) |
|---|---|---|
| Horizon | rolling window from "now", 6 weeks by default (= SAP opening period), plus a look-ahead of firmed planned orders | 24 months |
| Input | open SAP process orders with due date (basic finish date), status and production version | supply plan per material and month |
| Grain | batch x operation x hour, every equipment unit | material x line x month |
| Decides | exact start/end of every step, line, sequence | nothing is created: does the supply plan fit lines, thawing, freeze dryers? |
| Method | constraint programming (OR-Tools CP-SAT) | capacitated lot-sizing, MILP (SCIP) |
| Objective | meet due dates, then utilisation, few changeovers, high-speed lines | no backlog > safety stock > low inventory |

## At a glance

<table>
<tr>
<td width="50%" valign="top"><img src="docs/images/guide-schedule.png" alt="Schedule"><br><b>Schedule</b>: a foldable bracket per filling line with the steps of its batches; frozen fills 🔒, an incident, the planning time</td>
<td width="50%" valign="top"><img src="docs/images/readme-chain.png" alt="Equipment"><br><b>Equipment</b>: every unit by type with its utilisation; one selected batch highlighted along its whole chain, with waiting and cleaning of the vessels</td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/images/guide-dashboard.png" alt="Dashboard"><br><b>Dashboard</b>: orders packed late with the reasons, capacity per week, material readiness, disruptions, overdue orders</td>
<td width="50%" valign="top"><img src="docs/images/guide-dispatch.png" alt="Dispatch list"><br><b>Dispatch list</b>: tasks per shift and area, materials to stage with lots, hold-time deadlines with safety margin; printable</td>
</tr>
<tr>
<td width="50%" valign="top"><img src="docs/images/guide-board.png" alt="Line board"><br><b>Line board</b>: what every line and unit does now, campaign counts, media fills, hold-time clocks, work in progress</td>
<td width="50%" valign="top"><img src="docs/images/guide-matrix.png" alt="Equipment matrix"><br><b>Equipment matrix</b>: which compounding and storage vessels each material may use, ticked in the tool</td>
</tr>
</table>

**Using the tool** (planners, shift leads, data stewards, administrators): [docs/user-guide.md](docs/user-guide.md).

**How it optimises** (motivation, variables, objective, constraints, with figures): [Optimisation model](#optimisation-model) (also as a PDF:
[docs/optimization-model.pdf](docs/optimization-model.pdf)).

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
- **Schedule:** the open process orders in the window, grouped around the **filling lines**: a foldable bracket
  per line with the steps of its batches (thawing, dispensing, compounding incl. filtration, filling, freeze-drying
  on vial lines; overlapping batches in lanes), then brackets for visual inspection, assembly, packaging and the
  look-ahead. The **Equipment** tab shows every unit, one bracket per type with its utilisation: thaw units,
  dispensing, compounding and storage vessels, filling lines, freeze dryers, inspection, assembly, packaging, with
  waiting and **cleaning** after each use (`vessel_clean_h`, `thaw_clean_h`). An optional `VI-LYO` pool (machine or
  manual booths) takes over the inspection of lyophilised vials. Clicking a batch highlights its whole chain on both tabs; steps that
  waited because their unit was still occupied (use, waiting, cleaning, changeover) are marked, with the unit and the
  blocking order in the tooltip and the order panel. Units and lines show the readable names from the master data. Bars are labelled with the **process order number** and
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
  material, bulk until filtration (bioburden), filtered bulk until fill end (sterile bulk), filled vials to the freeze
  dryer: elapsed, planned, limit) and the work in progress.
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
  components, lots, products, lines, equipment, equipment matrix, downtime and rules. Edits are validated before they are saved.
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

Renamed to KairOS: the image, container and Compose project are now called `kairos` (before: `pharma-scheduling`), and
the Python package is `kairos` (before: `pharmasched`). When updating an existing installation, run `docker compose down`
with the old version before pulling, then `docker compose up -d --build`. The data volume keeps its old name
(`pharma-manufacturing-scheduling_scheduling-data`, pinned in `docker-compose.yml`), so all scenarios stay, whatever the
repository folder is called.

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
- **Confirmations from SAP:** order, operation (0010 thaw, 0020 dispensing, 0030 compounding incl. filtration, 0040 filling … 0080 packaging), work centre, actual start and end, final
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
  filling line and fill start, marked 🔒. If shop-floor delays make that impossible, the order moves as little as
  possible, and to another line only if its own is unavailable for long (a line change costs as much as two days
  off the pinned start); the note "Not every pin could be met" names the old and new line. The steps before the fill follow from the hold times; visual inspection,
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

Equipment per step: thaw unit, dispensing booth, compounding vessel (compounding ends with the microbial filtration
into a storage vessel),
filling line, freeze dryer (lyophilised products), visual inspection machine, assembly (syringes), vial or syringe
packaging line.

Constraints in the operational model:

- **Resources never overlap**, and never overlap downtime (maintenance, site shutdowns).
- **Hold times:** thawed drug substance to dispensing ≤ 24 h, dispensing to compounding ≤ 12 h,
  **bioburden hold** from compounding end to filtration start ≤ 12 h (`max_compound_to_filter_h`), **sterile bulk
  hold** from filtration end to fill end ≤ 24 h (`max_filter_to_fill_end_h`), filled vials into the freeze dryer ≤ 2 h.
  **Safety margin** (`hold_margin_pct`, default 15 %, whole hours rounded down: 3 h, 1 h, 1 h, 3 h, 0 h): the limit
  stays hard, and plans keep clear of the last part of it, so a delay on the shop floor does not become a deviation.
  Running into the margin costs `hold_margin_weight` (2000) per hour, more than a missed pin (1000) or an hour
  late (500); where a plan still uses it, it says so (note, warning within 72 h), and the dispatch list shows the
  target time with the limit below it.
- **Microbial filtration** (`filtration_h`, 3 h incl. filter integrity tests) is the last phase of compounding, not
  a step of its own: one SAP operation (0030) runs from the start of mixing to the end of the filtration, which moves
  the bulk from the compounding vessel into a **storage vessel** (pool `RECV`; no SAP operation of its own, the
  equipment matrix decides which). Between mixing and filtration the bulk may wait (bioburden hold). The compounding vessel is held from compounding start until
  filtration has ended and it is CIP/SIP'd (`vessel_clean_h`); the storage vessel from filtration start until the
  fill has ended and it is cleaned. Data without storage vessels keeps the bulk in the compounding vessel until the
  fill ends (as before filtration was modelled).
- **Allowed vessels (equipment matrix):** which compounding and storage vessels a material number may use comes
  from the manufacturing instructions, as an **equipment matrix** (Master data → Equipment matrix: a grid of
  materials × vessels with a tick per allowed vessel, edited and saved in the tool; also importable from Excel, SAP work
  centres are translated to units). A unit named in the SAP
  process order takes precedence (it is the executable instruction); a conflict with the matrix is reported by the
  rule check. Materials without matrix rows may use the whole pool.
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

## Optimisation model

The tool solves two optimisation problems:

1. **Shop-floor schedule** (the main job): a constraint-programming model, solved with OR-Tools CP-SAT
   (`kairos/operational.py`). For every open process order it decides the start of each step, the equipment
   unit and the position on a filling line.
2. **Capacity check** (optional): a mixed-integer linear programme over 24 months, solved with SCIP
   (`kairos/tactical.py`). It checks whether the monthly supply plan fits the lines, thawing and freeze dryers.
   It creates no orders.

The formulas render on GitHub; elsewhere read the PDF version, [docs/optimization-model.pdf](docs/optimization-model.pdf).
All times are integer **hours** relative to the start of the scheduling window. Names in `code font` are the
settings under *Master data → Rules* (`data/params.json`); the values given are the defaults.

### Motivation

- **Why optimise at all.** A batch occupies seven to nine pieces of equipment in a fixed order (thaw unit, dispensing booth, compounding vessel,
  storage vessel, filling line, freeze dryer for lyophilised products, inspection, assembly for syringes, packaging), and the steps are
  tied together by validated hold times: a thawed drug substance must be dispensed within 24 h, the bulk filtered
  within 12 h of compounding and filled within 24 h of filtration, filled vials loaded into the freeze dryer within 2 h. A decision on one line (which
  batch next, which container) moves vessels, freeze dryers and inspection, and through the hold times also the
  thawing a day or two earlier. Finding a plan that respects all of this by hand is possible; finding one that also
  packs as many orders as possible by their due date, with few changeovers, and re-planning it within a minute after
  a breakdown, is what the optimiser is for.
- **What "good" means.** The SAP basic finish date is the date the supply plan relies on, so the main goal is to
  pack every order by the end of that day. Lateness is counted in **hours summed over all orders**: ten orders one
  hour late weigh as much as one order ten hours late, so both how many orders are late and by how much count. After the due
  dates come plan stability (published orders move only when it pays), few container changeovers, the fast lines
  and an early finish, in this order of weight. GMP limits (validated hold times, equipment named in the master
  recipe, cleaning after every batch) are never traded off.
- **Why constraint programming.** The problem is a scheduling problem with optional intervals ("this step runs on
  this unit"), no-overlap conditions, sequence-dependent changeovers and hour granularity. CP-SAT handles these
  directly and stops at any time with the best plan found, which suits a planner waiting for an answer.
- **Why positions on the filling lines.** Two line rules depend on the order of the batches: a changeover is needed
  only when the container differs from the previous batch, and an extended cleaning follows every fifth batch.
  Modelling the line as numbered positions makes both rules simple constraints on the position.
- **Why weights and fallback stages.** One weighted objective, with the weights ordered by priority (from 10 000
  per hour for a broken hold time down to 30 per hour for moving a published order), solves in a single run under
  a time limit. Where a hard rule cannot be met (a pin after a breakdown, a hold already broken
  on the shop floor), the model is solved again with that rule as a heavily weighted target, so the planner gets a
  plan and a clear report instead of "no solution".
- **Why a rolling window.** Process orders exist for the SAP opening period (6 weeks); everything before "now" is
  history taken from the SAP confirmations, and the model is rebuilt when time moves on (every hour with *follow
  real time*).
- **Why a second, monthly model.** Whether the supply plan fits over two years is a question of hours per month,
  not of sequences; an aggregate linear model answers it in seconds and over a horizon the detailed model could
  not cover.

### 1. Shop-floor schedule (CP-SAT)

The steps and hold times are those of the figure in [Process model](#process-model).

#### 1.1 Sets and indices

| Symbol | Meaning |
|---|---|
| $`b \in \mathcal{B}`$ | batches = open SAP process orders in the window |
| $`s \in \mathcal{S}_b`$ | steps of batch $`b`$: thaw `th`, dispensing `dp`, compounding `cp` (mixing) and its last phase, the microbial filtration `ft` (together one SAP operation and one step on the screens), filling `fl`, freeze-drying `ly` (lyophilised products), visual inspection `vi`, assembly `as` (syringes), packaging `pk` |
| $`\ell \in \mathcal{L}`$ | filling lines |
| $`\mathcal{L}_b \subseteq \mathcal{L}`$ | lines batch $`b`$ may use: format, SAP production version, planner's line pin |
| $`u \in \mathcal{U}`$ | equipment units (thaw units, dispensing booth, compounding and storage vessels, freeze dryers, inspection machines, assembly, packaging lines) |
| $`\mathcal{U}_{b,s} \subseteq \mathcal{U}`$ | units step $`s`$ of batch $`b`$ may use: the unit named in the SAP process order (master recipe); otherwise the units the equipment matrix allows for the material; otherwise the whole pool |
| $`k \in \mathcal{K}_\ell = \{1,\dots,\lvert\mathcal{B}_\ell\rvert\}`$ | positions ("slots") on line $`\ell`$, $`\mathcal{B}_\ell = \{b : \ell \in \mathcal{L}_b\}`$ |
| $`c \in \mathcal{C}`$ | container types (vials 2/5/10 mL, syringes 1/2 mL) |
| $`j \in \mathcal{J}`$ | hold times: `th→dp`, `dp→cp`, bioburden `cp→ft`, sterile bulk `ft→fl`, `fl→ly` |
| $`\mathcal{W}_r`$ | blocked windows of resource $`r`$: maintenance, shutdowns, media fills, incidents, filling history |

#### 1.2 Parameters

| Symbol | Meaning | Default / source |
|---|---|---|
| $`p_{b,s}`$ | duration of step $`s`$ (thaw and compounding per product, dispensing `dispensing_h`, freeze-drying cycle per material, inspection, assembly, packaging per material) | master data |
| $`f_{b,\ell}`$ | fill time of $`b`$ on line $`\ell`$ (batch size / fill rate) | master data |
| $`r_{b,s}`$ | earliest start: planning time, release of the components the step consumes (QC), end of a hold, "fill not before" | data, planner |
| $`\delta_b`$ | due time: end of the SAP basic finish date | SAP |
| $`\bar h_j`$ | validated hold-time limit | 24, 12, 12, 24, 2 h |
| $`\mu_j = \lfloor \bar h_j \cdot \eta / 100 \rfloor`$ | safety margin, $`\eta`$ = `hold_margin_pct` | 15 % → 3, 1, 1, 3, 0 h |
| $`c_\ell,\; e_\ell`$ | cleaning after every fill; extended cleaning after every $`n`$-th fill | per line |
| $`n`$ | campaign size `campaign_size` | 5 |
| $`o_\ell`$ | fills since the last extended cleaning (from history) | data |
| $`\gamma,\; \gamma^{\mathrm{vi}}`$ | container changeover on a filling line / inspection machine | 6 h, 6 h |
| $`\tau^{\mathrm{v}},\; \tau^{\mathrm{ly}}`$ | vessel CIP/SIP once it is empty; freeze-dryer turnaround | 4 h, 8 h |
| $`\kappa_\ell`$ | line preference cost (legacy lines 1, high-speed 0) | per line |
| $`\hat S_{b,s},\; \hat u_{b,s}`$ | start and unit of steps that started before "now" (SAP confirmations or the last plan) | history |
| $`\pi^{\mathrm{pin}}_b`$ | pinned fill start (planner, or frozen zone: published fill within `frozen_h` = 336 h) | planner, publish |
| $`\theta_b`$ | published fill start (stability target) | publish |

#### 1.3 Decision variables

| Variable | Domain | Meaning |
|---|---|---|
| $`S_{b,s}`$ | $`\mathbb{Z}`$ | start of step $`s`$; end $`E_{b,s} = S_{b,s} + p_{b,s}`$ (filling: $`E_{b,\mathrm{f\kern0.03em l}} = S_{b,\mathrm{f\kern0.03em l}} + d_b`$) |
| $`d_b`$ | $`\{f_{b,\ell} : \ell \in \mathcal{L}_b\}`$ | fill duration (depends on the line) |
| $`x_{b,s,u}`$ | $`\{0,1\}`$ | step $`s`$ of $`b`$ runs on unit $`u`$ |
| $`a_{b,\ell,k}`$ | $`\{0,1\}`$ | batch $`b`$ fills in slot $`k`$ of line $`\ell`$ |
| $`y_{\ell,k}`$ | $`\{0,1\}`$ | slot $`k`$ of line $`\ell`$ is used |
| $`\sigma_{\ell,k},\; D_{\ell,k}`$ | $`\mathbb{Z}`$ | start and fill duration of slot $`k`$ |
| $`\chi_{\ell,k}`$ | $`\{0,1\}`$ | container changeover before slot $`k`$ |
| $`z^u_{b,b'}`$ | $`\{0,1\}`$ | on inspection machine $`u`$, $`b'`$ follows $`b`$ directly |
| $`T_b \ge 0`$ | $`\mathbb{Z}`$ | tardiness: hours packed after the due time |
| $`m_{b,j} \in [0, \mu_j]`$ | $`\mathbb{Z}`$ | hours of the safety margin used |
| $`\varepsilon_{b,j} \ge 0`$ | $`\mathbb{Z}`$ | hold time exceeded (only in fallback stage 3, batches already in process) |
| $`\psi_b \ge 0`$ | $`\mathbb{Z}`$ | deviation from a pinned fill start (only in fallback stage 2) |
| $`\rho_b \ge 0`$ | $`\mathbb{Z}`$ | deviation from the published fill start (stability) |
| $`M`$ | $`\mathbb{Z}`$ | makespan: end of the last step of all batches |

Let $`E_b = E_{b,\mathrm{last}(b)}`$ be the end of the last step (packaging) of batch $`b`$.

#### 1.4 Objective

The objective is lexicographic in spirit (due dates first, then a stable and efficient plan), implemented as one
weighted sum:

```math
\begin{aligned}
\min \quad & \underbrace{w_T \sum_{b} T_b}_{\text{lateness}}
\;+\; \underbrace{w_\mu \sum_{b,j} m_{b,j}}_{\text{safety margin}}
\;+\; \underbrace{w_\varepsilon \sum_{b,j} \varepsilon_{b,j}}_{\text{hold exceeded}}
\;+\; \underbrace{w_\psi \sum_b \psi_b}_{\text{missed pins}}
\;+\; \underbrace{w_\lambda \sum_{b \in \mathcal{F}} \sum_{\ell \ne \lambda_b,\,k} a_{b,\ell,k}}_{\text{frozen line changed}}
\;+\; \underbrace{w_\rho \sum_b \rho_b}_{\text{plan stability}} \\
& +\; \underbrace{w_\chi \Big(\sum_{\ell,k} \chi_{\ell,k} + \sum_{u}\sum_{b,b' : c_b \ne c_{b'}} z^u_{b,b'}\Big)}_{\text{changeovers}}
\;+\; \underbrace{10 \sum_{b,\ell,k} \kappa_\ell \, a_{b,\ell,k}}_{\text{line preference}}
\;+\; \underbrace{20\, M + \sum_b E_b}_{\text{utilisation, early finish}}
\end{aligned}
```

| Weight | Setting | Value (per hour or per event) |
|---|---|---|
| $`w_\varepsilon`$ | fixed | 10 000 |
| $`w_\mu`$ | `hold_margin_weight` | 2 000 |
| $`w_\psi`$ | fixed | 1 000 |
| $`w_\lambda`$ | fixed, per line change | 48 000 (two days off the pinned start) |
| $`w_T`$ | `tardiness_weight` | 500 |
| $`w_\chi`$ | fixed | 50 |
| $`w_\rho`$ | `stability_weight` | 30 |

$`\mathcal{F}`$ are the frozen orders and $`\lambda_b`$ their published line; the line-change term exists only in
fallback stage 2 and later (see constraint 7). The order of the weights encodes the priorities: never exceed a validated hold time; keep the safety margin;
keep pins and the frozen zone; then meet due dates; then avoid changeovers, keep the published plan, prefer the
fast lines and finish early. The weights for lateness and stability are per hour, so one hour late costs as
much as moving a published order by about 17 hours.

#### 1.5 Constraints

**(1) Step sequence and earliest starts.** For every batch:

```math
\begin{aligned}
& S_{b,\mathrm{dp}} \ge E_{b,\mathrm{th}}, \quad S_{b,\mathrm{cp}} \ge E_{b,\mathrm{dp}}, \quad S_{b,\mathrm{ft}} \ge E_{b,\mathrm{cp}}, \quad S_{b,\mathrm{f\kern0.03em l}} \ge E_{b,\mathrm{ft}}, \\
& S_{b,\mathrm{ly}} \ge E_{b,\mathrm{f\kern0.03em l}} \;\;\text{(lyophilised)}, \qquad
  S_{b,\mathrm{vi}} \ge \begin{cases} S_{b,\mathrm{ly}} + p_{b,\mathrm{ly}} & \text{lyophilised} \\ E_{b,\mathrm{f\kern0.03em l}} & \text{otherwise} \end{cases} \\
& S_{b,\mathrm{as}} \ge E_{b,\mathrm{vi}} \;\;\text{(syringes)}, \qquad S_{b,\mathrm{pk}} \ge E_{b,\mathrm{as}} \text{ or } E_{b,\mathrm{vi}}, \\
& S_{b,s} \ge r_{b,s} \qquad \forall s \in \mathcal{S}_b .
\end{aligned}
```

**(2) Hold times with safety margin.** With the five hold intervals
$`g_{b,1} = S_{b,\mathrm{dp}} - E_{b,\mathrm{th}}`$, $`g_{b,2} = S_{b,\mathrm{cp}} - E_{b,\mathrm{dp}}`$,
$`g_{b,3} = S_{b,\mathrm{ft}} - E_{b,\mathrm{cp}}`$ (bioburden hold), $`g_{b,4} = E_{b,\mathrm{f\kern0.03em l}} - E_{b,\mathrm{ft}}`$ (sterile
bulk hold, to the end of the fill) and $`g_{b,5} = S_{b,\mathrm{ly}} - E_{b,\mathrm{f\kern0.03em l}}`$:

```math
g_{b,j} \le \bar h_j + \varepsilon_{b,j}, \qquad
g_{b,j} \le \bar h_j - \mu_j + m_{b,j} + \varepsilon_{b,j}, \qquad 0 \le m_{b,j} \le \mu_j .
```

In the normal stages $`\varepsilon_{b,j} = 0`$: the validated limit is hard and the margin is soft. The excess
variable exists only for a hold that the SAP confirmations already show as broken, and, in fallback stage 3, for
batches already in process.

**(3) Equipment units.** Every step that occupies a unit chooses exactly one allowed unit:

```math
\sum_{u \in \mathcal{U}_{b,s}} x_{b,s,u} = 1 .
```

Each step occupies its unit for an interval $`I_{b,s}`$:

| Step | Occupied interval |
|---|---|
| thaw, dispensing, inspection, assembly, packaging | $`[S_{b,s},\, E_{b,s})`$ |
| compounding (compounding vessel) | $`[S_{b,\mathrm{cp}},\, E_{b,\mathrm{ft}} + \tau^{\mathrm{v}})`$: the bulk stays until filtration has ended, then CIP/SIP |
| filtration phase (storage vessel) | $`[S_{b,\mathrm{ft}},\, E_{b,\mathrm{f\kern0.03em l}} + \tau^{\mathrm{v}})`$: the filtered bulk waits until the fill has ended, then CIP/SIP |
| freeze-drying | $`[S_{b,\mathrm{ly}},\, S_{b,\mathrm{ly}} + p_{b,\mathrm{ly}} + \tau^{\mathrm{ly}})`$ |

On every unit, the intervals of the steps assigned to it and its blocked windows do not overlap
(CP-SAT `NoOverlap` over optional intervals):

```math
x_{b,s,u} = x_{b',s',u} = 1 \;\Rightarrow\; I_{b,s} \cap I_{b',s'} = \emptyset, \qquad
x_{b,s,u} = 1 \;\Rightarrow\; I_{b,s} \cap W = \emptyset \;\; \forall W \in \mathcal{W}_u .
```

**(4) Filling lines: positional model.** See the figure below. Every batch takes exactly one slot on one allowed line; slots
are used from the front; the batch in slot $`k`$ fills at the slot start:

```math
\begin{aligned}
& \sum_{\ell \in \mathcal{L}_b} \sum_{k \in \mathcal{K}_\ell} a_{b,\ell,k} = 1, \qquad
  \sum_{b \in \mathcal{B}_\ell} a_{b,\ell,k} = y_{\ell,k}, \qquad y_{\ell,k} \le y_{\ell,k-1}, \\
& a_{b,\ell,k} = 1 \;\Rightarrow\; S_{b,\mathrm{f\kern0.03em l}} = \sigma_{\ell,k} \;\wedge\; d_b = f_{b,\ell}, \qquad
  D_{\ell,k} = \sum_{b} f_{b,\ell}\, a_{b,\ell,k} .
\end{aligned}
```

A changeover is needed when the container of slot $`k`$ differs from slot $`k-1`$ (for the first slot: from the
container the line ended with). With $`\xi_{\ell,k,c} = \sum_{b : c_b = c} a_{b,\ell,k}`$:

```math
\chi_{\ell,k} \ge \xi_{\ell,k-1,c} - \xi_{\ell,k,c} + y_{\ell,k} - 1 \qquad \forall c .
```

Slot $`k`$ occupies the line from the changeover until the end of its cleaning; an extended cleaning follows every
$`n`$-th fill, counted from the last one in the history ($`o_\ell`$):

```math
O_{\ell,k} = \Big[\, \sigma_{\ell,k} - \gamma\,\chi_{\ell,k},\;\;
\sigma_{\ell,k} + D_{\ell,k} + c_\ell + e_\ell \cdot \mathbf{1}\!\left[(k + o_\ell) \bmod n = 0\right] \Big) .
```

Consecutive used slots follow each other, and slots, downtime and filling history do not overlap:

```math
y_{\ell,k} = 1 \;\Rightarrow\; \min O_{\ell,k} \ge \max O_{\ell,k-1}, \qquad
\mathrm{NoOverlap}\big(\{O_{\ell,k} : y_{\ell,k} = 1\} \cup \mathcal{W}_\ell\big) .
```

![Filling line: positional model](docs/images/model-line-slots.svg)

*Slots on a filling line, with changeover, cleaning, extended cleaning and blocked time.*

**(5) Visual inspection: sequence with changeovers.** For each inspection machine $`u`$, the batches assigned to it
form a single path (CP-SAT `AddCircuit` with a dummy node 0; a batch not on $`u`$ takes its self-loop
$`z^u_{b,b} = 1 - x_{b,\mathrm{vi},u}`$). A direct successor with another container waits for the changeover:

```math
z^u_{b,b'} = 1 \;\Rightarrow\; S_{b',\mathrm{vi}} \ge E_{b,\mathrm{vi}} + \gamma^{\mathrm{vi}}\cdot \mathbf{1}[c_b \ne c_{b'}] .
```

The machine continues from the last inspection that already finished on it: a batch with another container
starts at least $`\gamma^{\mathrm{vi}}`$ after it.

**(6) History stays fixed.** Steps that started before the planning time keep their start and unit, whether they
come from SAP confirmations or from the last plan:

```math
S_{b,s} = \hat S_{b,s}, \qquad x_{b,s,\hat u_{b,s}} = 1 \qquad \text{for all started steps.}
```

A fill that has started is history for its line: it enters $`\mathcal{W}_\ell`$ (fill plus cleaning) and sets
$`o_\ell`$ and the container the line continues from, instead of taking a slot.

**(7) Pins, frozen zone and stability.**

```math
\begin{aligned}
& S_{b,\mathrm{f\kern0.03em l}} = \pi^{\mathrm{pin}}_b && \text{(stage 1: pins hard)} \\
& \psi_b \ge \lvert S_{b,\mathrm{f\kern0.03em l}} - \pi^{\mathrm{pin}}_b \rvert && \text{(stage 2: pins as targets)} \\
& \rho_b \ge \lvert S_{b,\mathrm{f\kern0.03em l}} - \theta_b \rvert && \text{(published orders without a pin)}
\end{aligned}
```

A planner's line pin restricts $`\mathcal{L}_b`$ to one line in all stages. The line of a frozen order
(its published line $`\lambda_b`$) does so in stage 1; from stage 2 on, it becomes a target like its fill start:
$`\mathcal{L}_b`$ is the full set of lines that can fill it, and a change costs $`w_\lambda`$. Otherwise a frozen order
whose slot became impossible would wait out a shutdown or maintenance of its line instead of moving.

**(8) Lateness and makespan.**

```math
T_b \ge E_b - \delta_b, \qquad T_b \ge 0, \qquad M \ge E_b \qquad \forall b .
```

**(9) Symmetry breaking.** Interchangeable batches (same material, same allowed lines, same earliest starts, no
planner constraints) keep their order-number sequence: $`S_{b,\mathrm{f\kern0.03em l}} \le S_{b',\mathrm{f\kern0.03em l}}`$ for $`b`$ before $`b'`$.

#### 1.6 Solution procedure

![Time zones of the schedule](docs/images/guide-timeline.svg)

*What the model treats as history, frozen, optimised and look-ahead.*

- **Rolling window.** The model covers the open process orders from the planning time over `horizon_days` (42);
  batches may end up to 28 days later, so late orders still get a position and show their lateness. If even that
  is too short (too little capacity for the order book), the model is solved again with 120 days and a warning
  says so, instead of returning no plan. Firmed planned
  orders after the window are only shown as a look-ahead. With *follow real time* the model is rebuilt every hour.
- **Warm start.** A greedy schedule (pinned orders first, then earliest due date; each batch at the earliest time
  its whole chain of steps fits) gives a first solution. On a re-optimisation, the greedy first places the batches
  in process, furthest along first (equally far along: in the previous plan's fill order): what already ran stays
  where and when it ran (SAP confirmations applied), the remaining steps go to the earliest free time after their
  predecessor, and a storage vessel must be free when a bulk is filtered into it. If the line is free only later,
  the steps not yet run (dispensing, compounding, filtration) move later within their hold times, so the bulk does
  not wait longer than allowed; likewise a lyophilised batch fills only when a freeze dryer will be free within
  the fill-to-lyo hold (a hold time already broken does not block the placement). Then it places all other
  orders around them, pinned (frozen) orders first at their pinned fill start. Old positions are not reused: with
  unconfirmed steps merely moved to "now", they collide with what ran since. Because the placement covers only
  part of the variables, a short phase with `fix_variables_to_their_hinted_value` completes it (first with the
  units, then with the times only); if neither fits, a short solve finds the complete plan closest to it. The
  result is passed to CP-SAT as a solution hint.
- **Fallback stages.** If a stage is infeasible or finds no solution within its time:
  1. all pins hard ($`\psi`$ absent);
  2. pins become targets with weight $`w_\psi`$, the frozen line too, with $`w_\lambda`$ ("Not every pin could be
     met");
  3. hold times of batches already in process may be exceeded with weight $`w_\varepsilon`$, and the batch is
     reported so QA can decide (reject or deviation). A bulk whose filtration is confirmed may sit in an unknown
     storage vessel (at a prohibitive cost, with a warning) when the confirmations put more bulk into the allowed
     storage vessels than they hold. Likewise, when the confirmations put two batches into one compounding
     vessel at the same time (a late posting or a correction in SAP), that occupancy is not enforced (at a
     prohibitive cost) and the conflict is reported for a check in SAP; the rule check still shows the overlap.

  If confirmations contradict each other on the equipment (two operations at once on one unit), the stages are
  repeated with the scheduler choosing the equipment of confirmed operations, and finally with running
  operations planned from now on; each with a warning to check the confirmations in SAP.
- **Time limit.** 60 s by default (selectable 15–300 s); CP-SAT runs with all cores (`SOLVER_THREADS`).
- **Check.** An independent validator (`kairos/validate.py`) re-checks every result against the rules above
  (durations, sequence, hold limits, unit eligibility, no overlaps, line sequence and cleanings).
- **Isolation.** Each solve runs in its own child process (`server/jobs.py`, `run_job_isolated`). OR-Tools can
  abort the whole process on an internal check (a known, rare upstream issue that comes with solution hints);
  the job is then retried once as before and once without the hint, with a note on the plan, and fails with a
  clear message only if all three attempts crash. The server keeps running either way.

---

### 2. Capacity check (MILP)

An aggregate model of the supply plan by month, used to test whether a plan fits before process orders exist.

**Sets.** Materials $`m \in \mathcal{M}`$, lines $`\ell \in \mathcal{L}`$ (with $`\ell \in \mathcal{L}_m`$ when the
material may run on the line), months $`t \in \mathcal{T}`$ (24), capacity resources $`r \in \mathcal{R}`$ (each line,
the thaw units, freeze dryers, vessels, dispensing, inspection, assembly and packaging pools), containers
$`c \in \mathcal{C}`$, components $`q \in \mathcal{Q}`$.

**Parameters.** Demand $`D_{m,t}`$; batch size $`Q_m`$; opening stock and safety stock $`I_{m,0}`$, $`SS_m`$; hours a batch
of $`m`$ on line $`\ell`$ needs on resource $`r`$, $`\lambda_{r,m,\ell}`$ (cleanings and media fills included); available
hours $`A_{r,t}`$ (calendar minus maintenance, shutdowns, end-of-month tail `shutdown_tail_h`, times the efficiency
`tactical_efficiency`); changeover hours $`\gamma_r`$; component per batch $`\beta_{q,m}`$; released component supply
by month $`\Sigma_{q,t}`$ (lots released at least `material_cutoff_days` before the month ends); costs $`c^B, c^S, c^H`$
(backlog, below safety stock, holding, per batch-month), $`\kappa_\ell`$, $`c^\Delta`$ (plan change).

**Variables.** Batches $`X_{m,\ell,t} \in \mathbb{Z}_{\ge 0}`$; stock $`I_{m,t}`$, backlog $`B_{m,t}`$, safety-stock
shortfall $`U_{m,t}`$ (all $`\ge 0`$); container in use $`Y_{r,t,c} \in \{0,1\}`$; changeovers $`Z_{r,t} \ge 0`$; plan
change $`\Delta_{m,t} \ge 0`$.

```math
\begin{aligned}
\min \quad & \sum_{m,t} \frac{c^B B_{m,t} + c^S U_{m,t} + c^H I_{m,t}}{Q_m}
  + \sum_{m,\ell,t} \kappa_\ell X_{m,\ell,t} + 0.5 \sum_{r,t} Z_{r,t} + c^\Delta \sum_{m,t \in \text{slushy}} \Delta_{m,t} \\
\text{s.t.} \quad
& I_{m,t} - B_{m,t} = I_{m,t-1} - B_{m,t-1} + Q_m \sum_{\ell} X_{m,\ell,t} - D_{m,t} && \text{stock balance} \\
& U_{m,t} \ge SS_m - I_{m,t} && \text{safety stock} \\
& \sum_{m,\ell} \lambda_{r,m,\ell} X_{m,\ell,t} + \gamma_r Z_{r,t} \le A_{r,t} && \text{capacity} \\
& X_{m,\ell,t} \le 40\, Y_{r,t,c_m}, \qquad Z_{r,t} \ge \sum_c Y_{r,t,c} - 1 && \text{changeovers} \\
& \sum_{t' \le t} \sum_{m,\ell} \beta_{q,m} X_{m,\ell,t'} \le \Sigma_{q,t} && \text{released components} \\
& \sum_\ell X_{m,\ell,t} = N_{m,t} && \text{frozen months} \\
& \Delta_{m,t} \ge \Big\lvert \sum_\ell X_{m,\ell,t} - X^{\mathrm{prev}}_{m,t} \Big\rvert && \text{slushy months}
\end{aligned}
```

Changeovers are counted for each filling line and each visual-inspection pool. In *frozen months* the number of
batches per material equals the existing process orders $`N_{m,t}`$; in the *slushy months* after them
(`slushy_months`, 2) a change against the previous plan $`X^{\mathrm{prev}}_{m,t}`$ costs $`c^\Delta`$ per batch.

The capacity check runs with a 0.2 % MIP gap and a time limit (default 60 s).

---

### 3. Where the numbers come from

| Input | Source | See |
|---|---|---|
| Process orders, due dates, status, production versions, operations (units named in the recipe) | SAP | [user guide, section 7](docs/user-guide.md#7-working-with-sap), [SAP mapping](docs/sap-mapping.md) |
| Confirmations (history, $`\hat S`$, $`\hat u`$) | SAP | [user guide: confirmations](docs/user-guide.md#confirmations-from-sap) |
| Component lots and release dates ($`r_{b,s}`$) | SAP | [user guide: stock](docs/user-guide.md#stock) |
| Durations, lines, units, hold times, weights | master data and rules in the tool | [user guide, section 8](docs/user-guide.md#8-master-data-rules-and-scenarios) |
| Pins, holds, incidents, publish (frozen zone) | planner in the tool | [user guide: disruptions](docs/user-guide.md#6-disruptions) |

Where the model sits in the system: [architecture](docs/architecture.svg) · live operation:
[state machine](docs/live-state-machine.svg) · both on one A4 page each: [diagrams-a4.pdf](docs/diagrams-a4.pdf).

## Synthetic dataset (`data/`)

- 10 products with fictional brand names (Nomirexa, Ovitreza, Enzalure, Durvanto, Fusarelle, Peptivo, Ketrinza,
  Thyvenza, Bivantra, Calvorin; any resemblance to real brands is unintended) in liquid vials (2/5/10 mL), lyophilised vials (2/5/10 mL) and prefilled syringes (1/2 mL):
  **35 ERP material numbers**
- About **21 batches per month, ~500 in 24 months**, with seasonality (autumn peak), 3 %/yr growth and noise;
  finished-goods stock starts at 1.3–1.9 months of demand
- **4 filling lines:** Vial line 1 (legacy), Vial line 2 (high-speed), Syringe line 1 (legacy), Syringe line 2 (high-speed)
- 3 thaw units (36–60 h thaw), 1 dispensing booth, 3 compounding vessels, 4 storage vessels (each material may use
  two of each, from the equipment matrix), 2 freeze dryers,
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
| Microbial filtration (incl. filter integrity tests) | `filtration_h` | 3 h |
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

`kairos/validate.py` re-checks every operational schedule against the rules independently of the
solver model, so a modelling error shows up as a violation instead of a plausible-looking Gantt chart.

### Robustness tests

The demo dataset comes from one fixed seed (42), so passing tests could mean "works for that dataset". `tests/test_robustness.py`
therefore generates datasets from other seeds and stress variants of them, and rolls each forward over simulated SAP days
with random shop-floor delays (schedule → publish → one day of confirmations → schedule again, four times):

| Variant | What it stresses |
|---|---|
| `base` (10 seeds) | other product mixes, order books, due dates and stock |
| `one_vessel`, `one_recv`, `no_recv` | one compounding vessel; one storage vessel; no storage vessels at all |
| `no_matrix`, `stale_matrix` | no equipment matrix; a matrix naming units that were removed outside the tool |
| `tight_holds` | hold times of 8, 4, 2, 12 and 1 h |
| `long_cleaning` | 16 h vessel and 8 h thaw-unit cleaning |
| `one_thaw` | far too little capacity for the order book |

Each run must produce a plan; the rule check may only report hold times a reported delay already broke (with a warning);
every screen's API must answer. One case runs with `pytest -q`; the full sweep (about 30–40 minutes) with
`pytest -q --robust`.

## Code map

![Architecture](docs/architecture.svg)

```
kairos/          solver core (no web dependencies)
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

## License

KairOS is open source under the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) for attribution.
Third-party dependencies keep their own licences.
