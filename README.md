# Pharma manufacturing scheduling

Planning and scheduling for **aseptic fill-finish manufacturing**, in two linked levels:

| | Tactical plan | Operational schedule |
|---|---|---|
| Horizon | rolling 24 months | one month (plus overflow) |
| Grain | material x line x month | batch x operation x hour |
| Decides | how many batches, on which line, in which month, within capacity and component supply | exact start/end of every step on every resource unit |
| Method | capacitated lot-sizing, MILP (SCIP via OR-Tools) | constraint programming (OR-Tools CP-SAT) |
| Objective | no backlog > safety stock > low inventory > high-speed lines | **max. utilisation** = min. makespan of the fixed workload |

The tactical plan's batches for a month become the operational model's input. The operational
model then reports what actually fits, for example whether all batches are filled before month end.

![flow](docs/flow.svg)

Live operation (state machines) and architecture, one A4 page each: [docs/diagrams-a4.pdf](docs/diagrams-a4.pdf)
([state machine](docs/live-state-machine.svg), [architecture](docs/architecture.svg); drawn by `python docs/make_diagrams.py`).

## Web app (Docker)

```bash
docker compose up -d --build
```

Then open **http://localhost:8000** and sign in as `admin` (initial password: `docker compose logs | grep "Initial login"`, see [Users, roles, audit trail](#users-roles-audit-trail)). On first start the app creates a *Baseline* scenario from the
synthetic dataset and plans 24 months automatically (about a minute).

- **Tactical plan:** capacity heatmap per resource and month, with a corner mark where maintenance or a media fill
  cuts capacity and a warning when media fills are too far apart. Click a month for its batches by line, the
  downtime that month and any component that limits it, then schedule it.
- **Schedule:** bars are labelled with the **process order number** and coloured by **product**; zoom to a week
  (View buttons or Ctrl + scroll) to read the numbers on short steps. The month's batches become **process orders** (numbered like ERP orders, kept across re-solves).
  A Gantt chart shows every step on every unit, cleanings, downtime, and an orange marker where a step waited for a
  material release.
  - **Drag** a filling bar to another time or compatible line: the order is pinned there (📌).
  - **Right-click** any bar (or table row): show order and linked materials, pin here / unpin, move to the other
    line, push later by a day or a week, set a "fill not before" date, clear constraints, re-optimise.
  - **Re-optimise** rebuilds the rest of the plan around the pins, starting from the current schedule;
    **From scratch** ignores it.
  - The order panel lists the **linked materials**: components, quantities, reserved lots with release status, and
    which component a step waited for, plus packed date and earliest QA release.
- **Master data:** edit demand (with a "+x % from/to" what-if tool), stock, materials, bill of materials,
  components, component lots, products, lines, equipment, downtime and rules (incl. material policy).
  Edits are validated before they are saved.
- **Scenarios:** duplicate a scenario, change its data, re-plan and compare. Every scenario keeps its own data and results.

Solves run in a background process, so the UI stays responsive. Data lives in the Docker volume
`scheduling-data` and survives restarts and rebuilds. The port is bound to `127.0.0.1`; serve it behind HTTPS (reverse proxy) before opening it to other machines.

| Command | Effect |
|---|---|
| `docker compose up -d --build` | build and start (rebuild after pulling new code) |
| `docker compose logs -f` | follow the server log |
| `docker compose down` | stop (data is kept) |
| `docker compose down -v` | stop and **delete all scenarios** |

Upgrading from an earlier version: existing scenarios keep their data, which has no components, lots, assembly or
packaging. Create a scenario with **New** to get the extended synthetic dataset, or add the new CSV tables yourself.

Settings in `docker-compose.yml`: `SOLVER_WORKERS` (solves in parallel, default 1) and
`SOLVER_THREADS` (CPU threads per solve, default all cores).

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
| Planner | schedules, process orders, pins/holds/incidents, publish (signed), advance month, outbox / send to SAP |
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
- **Outbox:** publishing a schedule queues new, changed and cancelled process orders in the structure of the S/4HANA
  process order API (header + operations with work centres). Download as JSON or CSV, enter/upload in SAP, mark as
  exported, or send them with the connector.
- **S/4HANA connector (OData V2):** "Fetch from SAP" reads component lots (batch stock incl. stock type),
  finished-goods stock, production versions, BOMs and planned independent requirements into the same preview as a
  file upload; "Send to SAP" posts the outbox (CREATE = POST, CHANGE = PATCH, CANCEL = deletion flag). Paging,
  CSRF token handshake, basic auth and `sap-client` are handled; failed entries stay open with the error.
  - Configure a live system with `S4_BASE_URL`, `S4_USER`, `S4_PASSWORD`, `S4_CLIENT`.
  - Services, entity sets, field names and code values come from `server/s4_config.json`. The defaults follow common
    S/4HANA conventions but **must be verified against the target system**; point `S4_CONFIG` to an adjusted copy.
  - `S4_MOCK=1` (default in docker-compose) runs a built-in mock S/4HANA service seeded from the synthetic data with
    a few differences (consumed and new batches, a usage decision, changed stock, a BOM quantity, a demand figure),
    so the whole round trip can be tried without SAP.

## Rolling planning and disruptions

- **Planning time ("now"):** steps that started before it count as executed and never move; everything else
  starts at or after it. Set it in the bar above the schedule (or "+1 day").
- **Publish:** makes the current schedule the version the shop floor works with. Later solves report how many
  orders moved against it.
- **Frozen zone (default 72 h, `frozen_h`):** published orders that fill within 72 h of now stay where they are,
  marked 🔒. The freeze is not absolute:
  - **Incident:** "L2 down from … until (expected) …". A step already running finishes, then the resource is
    blocked. Orders hit by an incident leave the freeze and can move. Update the expected end, or mark it
    "resolved now".
  - **Hold:** a deviation or QA hold on an order (right-click): its remaining steps wait until the hold ends.
  - **Reject:** the batch is cancelled and a replacement order (new number) is created.
  - **Unfreeze:** release a single order from the freeze by hand.
  - If a batch already in process cannot respect its hold times any more (for example a hold between
    compounding and filling), the plan is still built and the batch is reported (warning + rule violation) so it can
    be rejected, instead of the whole solve failing.
- **Stability:** beyond the frozen zone, moving a published order costs `stability_weight` per hour, so a repair
  moves only what it has to.
- **Advance to next month** (Tactical plan): the first month is closed. Its batches go into stock, the components
  they used are taken off the lots, its demand leaves the horizon, and a new last month is added (same month a year
  earlier +3 %). The plan is recomputed with **time fences**: the next month follows its process orders (frozen) and
  changes in the two months after (`slushy_months`) cost `cost_plan_change_per_batch` per batch.
- **Carry-over:** a month is scheduled from the real end of the previous one. Steps still running block their
  equipment, and every line starts with the container and campaign count it ended with.

## Process model

Every batch is an ERP **process order** and runs through:

```
thaw DS -> dispensing -> compounding -> filling -> [lyophilisation] -> visual inspection -> [assembly] -> packaging
 (thaw     (booth)       (vessel)      (line)     (freeze dryer)      (VI machine)         (syringes)    (vial / syringe
  unit)                                                                                                  packaging line)
```

Constraints in the operational model:

- **Resources never overlap**, and never overlap downtime (maintenance, site shutdowns).
- **Hold times:** thawed drug substance to dispensing ≤ 24 h, dispensing to compounding ≤ 12 h,
  **bulk hold** from compounding end to fill end ≤ 36 h, filled vials into the freeze dryer ≤ 2 h.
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
  QC release date. Batches the tactical plan puts in earlier months draw first, so a month sees the stock that will
  really be left. With policy `strict` a step starts only once the lots it consumes are released: drug substance gates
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
| `lots.csv` | component lots: quantity and QC release date |
| `lines.csv` | line type, set-up, clean and extended-clean hours, fill rate per format |
| `units.csv` | thaw units, booth, vessels, freeze dryers, inspection machines |
| `demand.csv` | demand in units per material and month |
| `inventory.csv` | on hand and safety stock per material |
| `production_versions.csv` | which line may make which material (SAP production versions) |
| `downtime.csv` | shutdowns, maintenance, requalification, media fills; `kind` column; resource `SITE` blocks everything |
| `params.json` | hold times, campaign size, efficiency factors, cost weights |

## Command line

```bash
pip install -r requirements-dev.txt
python run.py                 # tactical + operational for the first month, about 2 minutes
python run.py --month 2027-09 # detail a different month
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
  tactical.py         24-month MILP
  operational.py      CP-SAT batch scheduler (greedy warm start) + utilisation KPIs
  materials.py        lot reservation per process order, material readiness
  validate.py         independent constraint checker
  report.py           static HTML report (used by run.py)
server/               FastAPI backend
  main.py             REST API + serves the built UI
  auth.py             users, roles, sessions, audit trail
  connector.py        file connector: uploads, change reports, workbook, outbox
  s4.py, s4_config.json, mock_s4.py   S/4HANA OData connector, its mapping, the demo service
  rolling.py          planning time, freeze, incidents, carry-over, roll forward
  store.py            scenarios on disk, data validation, job table (SQLite)
  jobs.py             background solves in a separate process
  serialize.py        results -> JSON for the UI
frontend/             React + TypeScript (Vite), Gantt with vis-timeline
  src/views/          PlanView, ScheduleView, DataView
run.py                command-line pipeline
Dockerfile            two stages: build UI, then Python runtime
docker-compose.yml    one service + data volume
```

### Operational solver note

A month's schedule has a "cliff" around shutdowns: either every batch finishes before the year-end shutdown
or one batch spills over and the end jumps by more than a week. The scheduler therefore first builds a greedy
schedule (place each batch at the earliest time its whole chain fits) and gives it to CP-SAT as a warm start,
which then improves it. 15–30 s is usually enough.

## Modelling assumptions (to revisit)

- The extended-cleaning counter is per line and independent of product; product changes are covered by the per-batch clean.
- Each line starts the month right after an extended cleaning (counter = 0) and set up for its first container.
- An inspection changeover is placed in the gap before the next batch; it is not checked against downtime.
- Thawing for the first batches may begin up to 72 h before the month starts.
- Operations run 24/7; operator shifts and gowning capacity are not modelled yet.
- The tactical model counts each batch in its fill month; lead times across month boundaries are ignored.
- QC/QA release is a fixed lead time after packaging; QC lab capacity is not modelled.
- Lot reservation follows process order number; it does not yet re-sequence to minimise material waits.

## Roadmap

1. **Scenario comparison:** KPIs of two scenarios side by side.
2. **Material planning:** propose lot call-offs for the components that limit the plan.
3. **Actuals:** take actual start/end times from MES instead of treating the last schedule before "now" as executed.
4. **Feedback loop:** feed operational infeasibility or overflow back as tactical capacity cuts.
5. **Personnel:** shift calendars and a cumulative constraint on gowned operators in grade A/B.
6. **Sequence rules:** product-family changeover matrix, potency ordering, campaign windows (media-fill validated durations).
7. **ERP interface:** import demand and stock from SAP extracts, export planned orders.
8. **Single sign-on:** connect the sign-in to the company directory (SAML / OpenID Connect) instead of local accounts.
