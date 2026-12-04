# KairOS user guide

KairOS (from Greek *kairos*, the right moment) schedules the aseptic fill-finish shop floor. This guide is for
the people who work with it every day: production planners, shift leads,
QA and supply planning colleagues who read the dashboard, data stewards and administrators. Installation, the
SAP connection and the solver are described in the [README](../README.md).

**Contents**

1. [What the tool does](#1-what-the-tool-does)
2. [Getting started](#2-getting-started)
3. [Key concepts](#3-key-concepts)
4. [Daily work](#4-daily-work)
5. [The pages](#5-the-pages)
6. [Disruptions](#6-disruptions)
7. [Working with SAP](#7-working-with-sap)
8. [Master data, rules and scenarios](#8-master-data-rules-and-scenarios)
9. [Administration](#9-administration)
10. [Questions and troubleshooting](#10-questions-and-troubleshooting)
11. [Glossary](#11-glossary)

---

## 1. What the tool does

The tool schedules the **shop floor** of an aseptic fill-finish plant: it decides **when** and **on which
equipment** each SAP process order runs, step by step from thawing the drug substance to packaging.

![The planning cycle](images/guide-cycle.svg)

| The tool does | The tool does not |
|---|---|
| Sequence and time every step of the open process orders | Create, cancel or change the quantity of orders |
| Choose the filling line (within the production versions), vessel, freeze dryer, inspection and packaging unit | Decide what to make or how much (that is the supply plan) |
| Respect cleaning, changeovers, campaigns, hold times, maintenance, material release | Replace SAP, MES or the batch record |
| Show which orders will be packed after their SAP due date, and why | Release batches (QA release stays in your quality system) |
| Send changed dates and lines back to SAP (after you publish) | |

**Objective, in this order:** pack every order by its due date (lateness in hours counts), then use the lines
well, with few changeovers and on the fastest line that may make the product. The mathematical formulation is in the [README](../README.md#optimisation-model).

---

## 2. Getting started

### Signing in

Open the address your administrator gave you and sign in with your user name and password. At the first
sign-in, and after a reset, you set your own password (at least 10 characters, upper and lower case and a digit).
A session lasts 12 hours.

### Roles

| Role | Can |
|---|---|
| **Viewer** | Read every page (dashboard, schedule, dispatch list, stock, KPIs, history) |
| **Planner** | Everything a viewer can, plus: schedule, pin, hold, reject, report incidents, acknowledge alerts, publish (with electronic signature), send changes to SAP |
| **Data steward** | Master data, imports, data ownership, fetch from SAP, audit trail |
| **Administrator** | Everything, plus users and roles |

Buttons you are not allowed to use are hidden or greyed out.

### The screen

- **Left: navigation**, in groups:
  - *Operations*: Dashboard, Alerts, Schedule, Equipment, Dispatch list, Line board
  - *Monitoring*: Stock, KPIs, Production history
  - *Planning*: Capacity check
  - *Data*: Master data, SAP interface
  - *Administration* (administrators)
- **Top bar:** the current **scenario** (see [scenarios](#scenarios)), the **alert bell** with the number of open
  alerts, running scheduling jobs, and your name with *Sign out*.
- **Planning bar** (above the schedule): planning time, *follow real time*, publish, report incident.

Click any order number on any page to open it in the schedule with its details.

---

## 3. Key concepts

### Process orders and due dates

The tool works on the **open SAP process orders** (status CRTD, REL, PCNF). Orders that SAP reports as
**CNF** or **TECO** are finished: they leave the schedule and move to the production history.

The **due date** is the SAP **basic finish date**: the batch must be **packed by the end of that day**. QA release
comes after that and is shown as an estimate. An order packed later is *late*; the dashboard shows by how much
and why.

**Firmed planned orders** (from the supply plan, not yet converted) are shown as a look-ahead after the
scheduling window. They are not scheduled.

![The life of an order](images/guide-lifecycle.svg)

### Planning time ("now")

Everything is planned from the **planning time**:

- steps that started before it are **history** and never move;
- every other step starts at or after it.

There are two ways to set it (planning bar):

| Mode | Planning time | Use |
|---|---|---|
| **Follow real time** (switch on) | The real clock at the full hour (plant time). The schedule is rebuilt automatically every hour. | Live operation with SAP |
| **Fixed** (switch off) | A date and time you set. Nothing moves on its own. | Demos, what-if analyses, training |

![Planning bar with "follow real time" switched on](images/guide-planning-bar.png)

The automatic hourly schedule is **not published**: the shop floor keeps working from the published version
until a planner publishes again.

### Scheduling window

The tool schedules the orders in a **window of 42 days** from the planning time (the SAP opening period). Orders
may finish up to four weeks after the window, so late orders still get a place and show up as late.

![Time zones of the schedule](images/guide-timeline.svg)

### Publishing and the frozen zone

**Publishing** makes the current schedule the version the shop floor works with. It needs your password and a
comment (electronic signature) and queues the changed dates and lines for SAP.

After publishing, the **frozen zone** protects the near future:

- Published orders whose **fill starts within 14 days** of the planning time keep their **filling line and fill
  start** (🔒 in the schedule).
- The steps before the fill (thaw, dispensing, compounding) follow from the fill and the hold times.
- Visual inspection, assembly and packaging stay free, so inspection can group formats to save changeovers.
- New, unpublished orders may still be placed in free gaps.

A frozen order moves only if an **incident** or **hold** affects it, if a planner **unfreezes** it, or if delays
on the shop floor make its slot impossible. In that case it moves as little as possible, and the alerts say so.
If its line is then unavailable for a long time (a shutdown or maintenance), it may move to another line that can
fill it, rather than wait: a line change costs as much as two days off the pinned start. The note above the
schedule says "wanted 10.12. 06:00 on Syringe line 2, got 11.12. 02:00 on Syringe line 1". A line you pinned
yourself (right-click → pin to line) is never changed.

Beyond the frozen zone, published orders can move, but every hour of movement has a cost, so the tool moves only
what it must.

### Confirmations from SAP

When the shop floor confirms operations in SAP (start, finish, work centre), the tool plans from **what really
happened**: a finished step ends at its actual end, a running one started at its actual start, and a step that
should have started but has no confirmation is treated as not started and moved to now or later. The schedule
shows confirmed steps with their actual times (hatched bars).

### Hold times

Some steps must follow each other within a maximum time, for example thawed drug substance must be dispensed
within 24 h, the bulk must be filtered within 12 h of compounding, and the filtered bulk must be filled within 24 h. The tool never plans beyond these limits.
If a batch in process has already exceeded one (for example after an incident), the tool still builds the plan,
marks the batch and raises a critical alert, so QA can decide. The limits are set under *Master data → Rules*.

**Safety margin.** To keep a delay on the shop floor from turning into a deviation, the scheduler keeps clear of
the last 15 % of every hold time (whole hours, rounded up, so short holds keep a margin too):

| Hold time | Limit | Margin | Planned at most |
|---|---|---|---|
| Thawed drug substance → dispensing | 24 h | 4 h | 20 h |
| Dispensing → compounding | 12 h | 2 h | 10 h |
| Compounding → filtration (bioburden hold) | 12 h | 2 h | 10 h |
| Filtration → end of filling (sterile bulk hold) | 24 h | 4 h | 20 h |
| Filling → freeze dryer | 2 h | 1 h | 1 h |

Times reported by SAP have minutes, plans whole hours. The scheduler rounds both ways to the safe side: a
confirmed operation occupies its equipment until the hour after its actual end, and a hold that started with
a confirmed operation ends at the exact time plus the limit, rounded down to the hour before.

The margin is a strong preference, not a rule: the scheduler would rather make an order late than plan into it.
If it cannot avoid it (for example after an incident), it plans into the margin, never beyond the limit, and says
so in the notes and with a warning when the hold starts within 72 h. The dispatch list shows the **target** (limit
minus margin) as the deadline, with the validated limit below it.

![The process and its hold times](images/guide-process.svg)

### Filtration and vessels

Compounding ends with the **microbial filtration** (3 h including the filter integrity tests) of the bulk from the
compounding vessel into a **storage vessel**, where it waits for the fill. It is part of the compounding operation
(one SAP operation, 0030, from the start of mixing to the end of filtration; one bar on the Schedule tab) and not a
step of its own. The bulk may wait between mixing and filtration, within the bioburden hold; hover over a
compounding bar to see when mixing ends and filtration starts. The compounding vessel is free again
once filtration has ended and it is cleaned; the storage vessel once the fill has ended and it is cleaned.

**Which vessels a material may use** is set in the manufacturing instructions. The tool decides it in this order:

1. **SAP process order:** if the order (copied from the master recipe) names a specific vessel for the operation,
   only that vessel is used. The order panel marks it *per SAP order*.
2. **Equipment matrix** (*Master data → Equipment matrix*): a grid of material numbers and vessels; a tick means
   the material may use that compounding or storage vessel. The scheduler picks among the ticked vessels.
3. **Neither:** every vessel of the type may be used.

If an SAP order names a vessel the matrix does not allow, the order is followed and the rule check reports the
conflict, so the matrix or the recipe can be corrected. Tick and untick in the grid and save (data stewards;
recorded in the audit trail), or import the matrix from Excel on the SAP interface page (one row per material and
vessel, vessel IDs or SAP work centres). Click a column heading to tick or clear a vessel for all materials shown.

![Equipment matrix: materials and the compounding and storage vessels they may use](images/guide-matrix.png)
 Filling lines remain governed by
the production versions, so the scheduler can still move an order between the lines it is released for.

### Pins and holds

Planners can steer the schedule:

- **Pin**: fix an order's line and/or fill start (📌). Dragging a filling bar pins it.
- **Fill not before**: the order may not fill before a date (e.g. material arriving).
- **Hold**: the order's remaining steps wait until a date (deviation, QA hold).

Everything else is decided by the optimiser on the next scheduling run.

---

## 4. Daily work

### Planner: every morning

1. **Alerts:** open the alert bell. Work through the *critical* ones first (hold time running out, frozen order
   hit, orders that cannot be scheduled), then the *warnings*. Acknowledge what you have handled.
2. **Dashboard:** check *Orders at risk*: which orders will be packed late, and why (material release, capacity,
   hold, incident, due date shorter than the throughput time).
3. **Schedule:** if *data changed – reschedule* is shown, or after you changed pins or holds, click
   **Re-optimise**. With *follow real time* on, this happens every hour on its own.
4. **Review** the result: the order list (late orders in red), rule violations, notes, and what moved.
5. **Publish** when the schedule is right. Enter your password and a comment.
6. **SAP:** the changed dates go to the outbox (*SAP interface*). Send them, or let your SAP colleague enter them.

### Shift lead: start of every shift

1. Open the **Dispatch list**. It opens on the current shift.
2. Choose your area, or *All areas*, and **Print**.
3. Use the list to stage materials (component, quantity, lot, *in QC* if not yet released) and to watch the
   deadlines ("dispense by …", "fill must end by …").
4. Check the **Line board** for the hold-time clocks of batches in progress.
5. Report breakdowns with **⚠ Report incident** (or ask the planner to).

### Weekly

- **KPIs:** on-time share, utilisation, changeovers, plan stability, schedule adherence: trends since last week.
- **Stock:** components that will run short, lots that must be released by QC in time, lots about to expire.
- **Production history:** what was produced last week, on time or late.
- **Capacity check** (when the supply plan changes): does the plan fit the lines and freeze dryers over 24
  months?

---

## 5. The pages

### Dashboard

A read-only summary, also for supply planning and management:

![Dashboard](images/guide-dashboard.png)

- **Key figures:** on-time share, late orders (and days late in total), orders that cannot be scheduled,
  critical material releases, open incidents, orders moved since publishing, changeovers, line utilisation.
- **Orders at risk:** packed after the due date or not schedulable, with the reasons.
- **Capacity per week:** booked share of the available hours per line and equipment group, and the firmed
  planned orders coming after the window.
- **Material readiness:** components of scheduled orders that are not released yet. *Critical* means short, or
  released less than 24 h before use.
- **Disruptions:** open incidents, holds and rejected batches.
- **Plan vs. actual:** once SAP confirmations arrive, the share of operations started on schedule (within ±4 h),
  the average start delay, and operations overdue.
- **Overdue orders** (at the end): open process orders whose SAP due date has already passed, oldest first, with
  how many days overdue, how far each order is (not started, running step, steps done) and when the plan expects
  it to be packed. *Packed per plan, SAP confirmation missing* means the order should be done: confirm it in SAP.
  For the others, agree a new date with supply planning and update the basic finish date in SAP.

### Alerts

Situations to act on, ranked:

![Alerts](images/guide-alerts.png)

| Severity | Meaning | Examples |
|---|---|---|
| **Critical** | Act now | Hold time exceeded, frozen order hit by an incident or hold, order cannot be scheduled, QC release of a lot overdue, lot expiring before its planned use |
| **Warning** | Act this shift | Hold time about to run out, plan uses the safety margin of a hold, order became late since publishing, QC release less than 12 h before use, step not started although planned, open incident |
| **Info** | Good to know | Late start of a step, SAP data changed since the last schedule |

*Acknowledge* records your name and the time; *Reopen* undoes it. An alert disappears by itself when the
situation is gone. Filter by category, or show acknowledged alerts.

### Schedule

The main planning page.

![Schedule: Gantt chart with frozen fills (🔒), an incident on L2 and the planning time (blue line)](images/guide-schedule.png)

- **Gantt chart, grouped around the filling lines:** one **bracket per filling line** with the steps of the
  batches filled on it (thawing, dispensing, compounding including filtration, filling, and freeze-drying on vial lines), so
  one batch's chain reads top to bottom inside its bracket. Then brackets for **visual inspection** (one machine for
  vials, one for syringes), **assembly** and **packaging**, and the **look-ahead**. Batches that overlap in time
  share a step row in separate lanes. Click a bracket's name to fold it in or out (remembered for you). Which units
  and vessels are occupied, and their cleaning, is on the [Equipment](#equipment) tab. Bars are labelled with the
  process order number and
  coloured by product. A red edge marks an order packed after its due date. Grey hatched bars are cleaning and
  changeovers; dashed rows at the bottom show firmed planned orders after the window.
  - **Zoom** with the *View* buttons or Ctrl + scroll.
  - **Show** chooses which brackets you see, with *All*, *Filling lines only* and *Downstream only*. Your browser
    remembers the choice; hidden brackets are only hidden for you.
  - **show produced batches** (above the chart) adds the completed orders of the last year (grey, read-only); scroll left to see
    them.
- **Click** a bar: the whole chain of that batch stays in full colour, everything else fades, on the Schedule and
  the Equipment tab alike (the selection is shared). Click an empty spot to clear it.
- **Waits for equipment** are marked with a red-pink edge on the left of the bar; the tooltip says how long and
  for which unit (e.g. "waited 3 h for Storage vessel 2 (vessel cleaning of 1000017)"). A step only counts as
  waiting for equipment if its unit was occupied the whole time since the step could have started. The orange edge
  marks a wait for material release.
- **Drag** a filling bar to another time or a compatible line: the order is pinned there.
- **Right-click** a bar or a table row:
  - *Show order, steps and linked materials*
  - *Pin here* / *Unpin*, *Move to* another line, *Let the scheduler choose the line*
  - *Push later by 1 day* / *by 1 week*, *Fill not before …*
  - *Hold* until a date with a reason, *Release hold*
  - *Reject batch (flag for SAP)*
  - *Unfreeze* / *Freeze again*
  - *Clear all planner constraints*
  - *Re-optimise around planner constraints*

  ![Right-click menu of a filling bar](images/guide-context-menu.png)

- **Toolbar:**
  - **Re-optimise** rebuilds the plan around your pins, starting from the current schedule (small changes).
  - **From scratch** ignores the current schedule (can change a lot; use rarely).
  - **Keep SAP lines** keeps the line of each order's production version in SAP.
  - **Solver time:** 60 s is recommended; shorter gives rougher plans.
- **Order panel** (click an order): SAP data (status, due date, quantity, planned order), every step with planned
  and actual times and its unit, the components with their reserved lots and release status, and what the order
  waited for: material releases and equipment.

  ![Process orders and the order panel with linked materials](images/guide-order-panel.png)

- **Tables** below the chart: process orders (fill start, packed, due, QA release estimate), orders that cannot
  be scheduled (with the reason), rule violations, notes, line utilisation.

### Equipment

Everything the batches occupy, one bracket per equipment type with its utilisation in the header: thaw units,
dispensing, compounding vessels, storage vessels, filling lines, freeze dryers, visual inspection, assembly and
packaging. One row per unit.

![Equipment: a bracket per equipment type, one row per unit](images/guide-equipment.png)

- **Compounding vessel:** compounding including the filtration (full colour), then **cleaning** (grey, CIP/SIP, `vessel_clean_h`). The vessel cannot be used again before it is clean.
- **Storage vessel:** receives the bulk at the filtration and holds it until the fill has ended (lighter bar), then cleaning.
- **Thaw unit:** the thaw, then cleaning if a cleaning time is set (`thaw_clean_h`, default 0 h).
- **Filling line:** fills, cleanings, extended cleanings and changeovers. **Freeze dryer:** cycle and turnaround.
- **Visual inspection:** one machine for vials and one for syringes, with format changeovers. Lyophilised vials use
  the vial machine, unless a separate *Visual inspection lyo* unit (machine or manual booth, pool `VI-LYO`) is added
  to the equipment list.
- **Click** a bar to see the order; **right-click** for the same actions as on the Schedule tab. Fold brackets
  and choose groups as on the Schedule tab; remembered separately.

### Dispatch list

What each area has to do in one shift (default shifts 06–14, 14–22, 22–06), from the current schedule:

![Dispatch list](images/guide-dispatch.png)

- per task: time, order, step and work centre, **materials to stage** with lots and QC status, the **hold-time
  deadline** that follows, the status (done or running from SAP confirmations, planned, not started), and a
  sign-off box. The deadline is the target with the safety margin; the validated limit is shown below it;
- cleanings and changeovers on the filling lines;
- tasks that started in the previous shift are marked *from …*.

Choose the day (‹ › or the date field), the shift and the area. **Print** gives a clean A4 list. Past days show
what actually ran, with the times confirmed in SAP.

### Line board

The situation on the shop floor at the planning time:

![Line board](images/guide-board.png)

- per line and unit: what it does now (batch, cleaning, changeover, maintenance) and until when, the next fill,
  the campaign count since the last extended cleaning, last and next media fill and maintenance;
- **hold-time clocks** for batches inside a hold window: elapsed time, planned time and limit (dark bar: elapsed);
- work in progress.

### Stock

Components (not finished goods, which stay in supply planning):

![Stock](images/guide-stock.png)

- **Projected balance** per component over the window (firm: scheduled orders) and the look-ahead (estimate:
  planned orders), with released stock, lots in QC and planned receipts. Status: *short*, *needs QC release*,
  *short in the look-ahead*, *ok*.
- **QC pipeline:** every lot still in inspection, when it is first needed and the slack.
- **Expiry:** lots expiring before their planned use or within 90 days.
- **Drug substance (frozen):** coverage and thaws booked.
- **Blocked lots:** never used by the scheduler.

### KPIs

Current values with the change against the last published version, a trend line per KPI, and the definition of
each. A snapshot is taken after every scheduling run and every publish. KPIs that need actual data (schedule
adherence, start delay, actual on-time delivery) appear once SAP confirmations arrive.

![KPIs](images/guide-kpis.png)

### Production history

Every batch packed in the last 12 months, from the completed SAP orders and their confirmations:

![Production history](images/guide-history.png)

- per month: batches produced, on-time share (packed by the due date), average throughput time;
- per order: line, start, packed, due, days late, and every step with its actual times and work centre.

Filter by product, show only late orders, or search for an order or material.

### Capacity check

Optional, for supply planning discussions: does the monthly supply plan fit the lines, thawing and freeze dryers
over 24 months? A heatmap per resource and month, with maintenance and media fill marks. It creates no orders.

### Master data and SAP interface

See [section 7](#7-working-with-sap) and [section 8](#8-master-data-rules-and-scenarios).

---

## 6. Disruptions

| Situation | What to do | What the tool does |
|---|---|---|
| **Equipment breakdown** | *⚠ Report incident*: resource, start, expected end, reason. Update the end when you know more; *Resolved now* when it runs again. | A running step finishes, then the resource is blocked. Affected orders leave the frozen zone and are rescheduled. |
| **Deviation / QA hold on an order** | Right-click → *Hold* with a date and a reason | The order's remaining steps wait until the hold ends. |
| **Batch rejected** | Right-click → *Reject batch (flag for SAP)* | The batch leaves the schedule and is shown as rejected. Cancel or replace it **in SAP**; the tool does not. Undo is possible. |
| **Material late** | Right-click → *Fill not before …* (or update the lot's expected release in the data) | The order waits; the dashboard shows the reason. |
| **Shop floor runs late** | Nothing: confirmations from SAP do it | The next schedule starts from the actual times; following steps move. |
| **A frozen order must move** | Right-click → *Unfreeze*, then re-optimise | The order can move like any other. |

After any of these, **re-optimise** (or wait for the hourly run), review, and **publish** again.

---

## 7. Working with SAP

### Data from SAP

| Data | From SAP | How |
|---|---|---|
| Process orders | Order, material, quantity, production version, basic finish date, status | S/4HANA connection or COOIS list export |
| Firmed planned orders | For the look-ahead | S/4HANA or MD16 list |
| Confirmations | Actual start and end per operation | S/4HANA or COOIS confirmation list |
| Order operations | Work centre per operation, copied from the master recipe | S/4HANA or COOIS operation list |
| Component lots, stock, BOMs, production versions | Master and stock data | S/4HANA or list exports (MB52, CS12, C223, …) |

On *SAP interface*:

- **Fetch from SAP** (when connected) or **upload a file** (Excel or CSV, also exported SAP lists in English or
  German) per table.
- Every import shows a **preview** first: new, changed and removed rows, and errors. Choose *replace* or *merge*,
  then apply. Applied imports are listed in the **import log**.
- Tables marked *from SAP* are read-only in the tool; they change only by import.

### Changes to SAP

Publishing queues one **CHANGE** per process order whose dates or line changed (the **outbox**). Nothing is created
or cancelled in SAP.

- **Send to SAP** (when connected); failed entries stay open with the error, or
- download the outbox (JSON or CSV), enter the changes in SAP, and **mark them as exported**.

---

## 8. Master data, rules and scenarios

### Master data

*Master data* shows every table: process and planned orders (from SAP, read-only), stock, materials, bill of
materials, components, lots, products, lines, equipment, equipment matrix (allowed vessels per material), downtime (maintenance, shutdowns, media fills) and
**Rules**. Edits are checked before they are saved and recorded in the audit trail with old and new values.

### Rules

*Master data → Rules* holds the parameters the scheduler follows, among others:

| Rule | Default | Meaning |
|---|---|---|
| Thawed drug substance → dispensing | 24 h | Maximum hold |
| Dispensing → compounding | 12 h | Maximum hold |
| Compounding → filtration | 12 h | Maximum bioburden hold |
| Filtration → end of filling | 24 h | Maximum sterile bulk hold |
| Microbial filtration (`filtration_h`) | 3 h | Including the filter integrity tests |
| Vessel cleaning (`vessel_clean_h`) | 4 h | CIP/SIP of a compounding or storage vessel once it is empty |
| Thaw unit cleaning (`thaw_clean_h`) | 0 h | Cleaning after each thaw; 0 = free again right away |
| Filling → freeze dryer | 2 h | Maximum hold for lyophilised products |
| Safety margin on hold times (`hold_margin_pct`) | 15 % | Last part of every hold the plans keep clear of |
| Frozen zone (`frozen_h`) | 336 h (14 days) | Published fills that stay fixed |
| Scheduling window (`horizon_days`) | 42 days | Orders scheduled from the planning time |
| Shifts (`shifts`) | 6, 14, 22 | Shift start hours for the dispatch list |
| Adherence tolerance | 4 h | A start within this of the plan counts as on schedule |
| Production history (`history_days`) | 365 days | How far back completed batches are shown |

The default hold times are **examples**. Set them to your validated hold times before using the tool for real
planning; they apply to all products. A change applies from the next scheduling run.

### Scenarios

A **scenario** is a complete copy of the data with its own schedules. The *Baseline* scenario is the one you
work with. Use a copy for what-if questions (an extra maintenance week, a new line, a different hold time):

1. *Duplicate* the scenario in the top bar (*Rename* and *Delete* are next to it; *New* creates a scenario with
   synthetic demo data).
2. Change its data or rules (you can mark SAP tables as *local override* for the what-if).
3. Schedule it and compare with the baseline.

What-if scenarios are never sent to SAP unless someone publishes them, so name them clearly.

---

## 9. Administration

*Administration* (administrators only):

- **Users and roles:** create users, assign a role, reset a password (the user sets a new one at the next
  sign-in), deactivate users (they are signed out at once).
- **Audit trail:** every change, refused attempt and sign-in, with user, role, time, action, scenario and result.
  Master data edits show old and new values. The audit trail cannot be changed or deleted.

For GMP use (EU GMP Annex 11, 21 CFR Part 11), the tool provides the technical controls: individual accounts,
roles, audit trail and electronic signature on publish. Your site still needs computerised system validation and
procedures (account management, backups, periodic audit trail review).

### Where the data is stored

Everything the tool holds is kept in **one data folder on the server**: plain files and two small SQLite
databases. There is no separate database server, and nothing is sent anywhere except changes you send to SAP.

- **Docker installation:** the Docker volume `pharma-manufacturing-scheduling_scheduling-data` (the name is fixed in
  `docker-compose.yml`, from before the tool was called KairOS), mounted in the container as `/data`. It survives
  restarts, rebuilds and updates; only `docker compose down -v` deletes it.
- **Without Docker:** the folder set with `APP_DATA`.

```
/data
├── security.db                users, roles, password hashes, sessions, audit trail (append-only)
├── jobs.db                    scheduling runs: queued, running, done, failed
├── import_profiles.json       saved column assignments for file imports
├── initial-admin-password.txt first admin password (only if none was set; delete after the first sign-in)
├── mock_s4/                   data of the built-in demo SAP service (only with S4_MOCK=1)
└── scenarios/
    └── <scenario id>/
        ├── scenario.json      name, planning time, "follow real time", data version
        ├── data/              input data, one CSV file per table
        │   ├── process_orders.csv, planned_orders.csv, confirmations.csv    copies of SAP data
        │   ├── lots.csv, inventory.csv, bom.csv, components.csv, …          stock and master data
        │   ├── lines.csv, units.csv, downtime.csv, production_versions.csv
        │   └── params.json    the rules (hold times, safety margin, frozen zone, …)
        └── results/           what the tool and its users produce
            ├── operational.json    current schedule
            ├── published.json      last published schedule, with the electronic signature
            ├── baseline.json       planned times at publish (plan vs. actual)
            ├── orders.json         planner decisions: pins, holds, rejections, unfreezes
            ├── incidents.json      reported breakdowns
            ├── outbox.json         changes for SAP, with their status
            ├── alerts_ack.json     acknowledged alerts (who, when)
            ├── import_log.json     applied imports
            └── kpi_history.json    KPI snapshots
```

**What is the master where**

| Data | Master | In the tool |
|---|---|---|
| Process orders, planned orders, confirmations, stock, lots | SAP | A copy, replaced on every fetch or import |
| Master data maintained in the tool (e.g. downtime, rules) | The tool | Only here |
| Planner decisions, incidents, published schedules, audit trail | The tool | Only here |

Each scenario is a complete copy of the data, so a what-if scenario never changes the baseline. The browser only
remembers conveniences (the last page and scenario), no planning data.

### Backups

The tool has **no built-in backup**. Include the data folder in your site's regular server backup; for GMP use
this is required (EU GMP Annex 11, section 7.2), together with a tested restore.

What matters most is what exists only in the tool: `security.db` (audit trail, users) and each scenario's
`results/` and `data/params.json`. SAP data can be fetched again, but back up the whole folder anyway: it is small
(typically a few MB per scenario) and a complete copy restores faster.

For a consistent copy, take it outside a scheduling run, or stop the application for the few seconds it takes.
Run these in the folder with `docker-compose.yml`; `docker compose run` mounts the right volume by itself, and
`/backup` stands for your backup location:

```bash
docker compose stop
docker compose run --rm --no-deps --user root -v /backup:/backup --entrypoint tar app \
  czf /backup/scheduling-$(date +%F).tgz -C /data .
docker compose start
```

To restore, stop the application, replace the contents of the data folder with the archive, and start it again:

```bash
docker compose stop
docker compose run --rm --no-deps --user root -v /backup:/backup --entrypoint sh app \
  -c 'find /data -mindepth 1 -delete && tar xzf /backup/scheduling-2026-12-01.tgz -C /data'
docker compose start
```

The restore deletes the current data first, so check the archive name. After a restore, check that you can sign
in, that the scenarios are there, and that the audit trail shows the latest entries you expect.

---

## 10. Questions and troubleshooting

**The schedule says "data changed – reschedule".**
SAP data or master data changed after the last scheduling run. Click *Re-optimise* (or wait for the hourly run
with *follow real time*).

**An order cannot be scheduled.**
The table *Orders that cannot be scheduled* gives the reason, typically: no line may make the material (production
version), a component is missing or blocked, or the order is on hold beyond the window.

**Why did an order move although it is published?**
Outside the frozen zone, orders may move when it helps the due dates. Inside it, only incidents, holds, unfreezing
or shop floor delays move an order. The order panel and the notes show what happened; *moved since publish* on
the dashboard counts them.

**Why are many orders late right after I start using the tool?**
Orders whose due dates have already passed are late from the start; the *Overdue orders* box at the end of the
dashboard lists them. Agree new dates with supply planning and update them in SAP.

**A step is shown as "not started" although it was done.**
The confirmation has not reached the tool yet. Check that it was posted in SAP and that the data was fetched.

**Scheduling takes about a minute.** That is normal: the optimiser tries many sequences. The page stays usable
meanwhile; the jobs indicator in the top bar shows progress.

**Scheduling failed ("no feasible schedule").**
Usually contradictory pins (two orders pinned to the same time on one line) or a very long incident inside the
frozen zone. Remove or loosen pins (right-click → *clear all planner constraints*) and re-optimise. With *follow
real time*, a failed hourly run waits an hour before trying again.

**"⚠ capacity: the open orders do not fit within the window plus 28 days".**
There is too little equipment time for the order book (for example a unit taken out of service, long maintenance).
The tool still plans every order, up to about five months ahead, so you can see how far it reaches. Check the
equipment list, the downtime and the order volume.

**Can I undo a publish?** There is no undo button. Adjust the schedule (pins, re-optimise) and publish again;
only the changes against the last published version go to the outbox. Every publish is kept in the audit trail.

---

## 11. Glossary

| Term | Meaning |
|---|---|
| **Basic finish date** | SAP due date of a process order; here: packed by the end of that day |
| **Campaign** | Consecutive fills on a line between two extended cleanings |
| **Changeover** | Retooling a line or inspection machine for another container format |
| **Confirmation** | SAP record that an operation started or finished (actual times, work centre) |
| **Equipment matrix** | Which compounding and storage vessels each material number may use (from the manufacturing instructions) |
| **Filtration** | Microbial filtration of the bulk from the compounding vessel into a storage vessel; the last phase of compounding |
| **Frozen zone** | The next 14 days, in which published fills keep their line and time |
| **Hold time** | Maximum time allowed between two steps (validated) |
| **Media fill** | Aseptic process simulation; a line needs one at regular intervals |
| **Outbox** | Changed process order dates and lines waiting to be sent to SAP |
| **Pin** | A planner's fixed line and/or time for an order |
| **Planning time** | The "now" the schedule starts from |
| **Production version** | SAP master data saying which line may make which material |
| **Publish** | Releasing a schedule to the shop floor and SAP (with electronic signature) |
| **Re-optimise** | Rebuild the schedule, starting from the current one |
| **Storage vessel** | Vessel that holds the filtered bulk until the fill has ended |
| **Scenario** | A copy of the data with its own schedules, for what-if analyses |
| **Window** | The 42 days from the planning time that are scheduled |
