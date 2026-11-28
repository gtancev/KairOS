# Pharma manufacturing scheduling

Planning and scheduling for **aseptic fill-finish manufacturing**, in two linked levels:

| | Tactical plan | Operational schedule |
|---|---|---|
| Horizon | rolling 24 months | one month (plus overflow) |
| Grain | material x line x month | batch x operation x hour |
| Decides | how many batches, on which line, in which month | exact start/end of every step on every resource unit |
| Method | capacitated lot-sizing, MILP (SCIP via OR-Tools) | constraint programming (OR-Tools CP-SAT) |
| Objective | no backlog > safety stock > low inventory > high-speed lines | **max. utilisation** = min. makespan of the fixed workload |

The tactical plan's batches for a month become the operational model's input. The operational
model then reports what actually fits, for example whether all batches are filled before month end.

![flow](docs/flow.svg)

## Process model

Every batch runs through:

```
thaw DS -> dispensing -> compounding -> filling -> [lyophilisation] -> visual inspection
 (thaw     (booth)       (vessel)      (line)     (freeze dryer)      (VI machine)
  unit)
```

Constraints in the operational model:

- **Resources never overlap**, and never overlap downtime (maintenance, site shutdowns).
- **Hold times:** thawed drug substance to dispensing ≤ 24 h, dispensing to compounding ≤ 12 h,
  **bulk hold** from compounding end to fill end ≤ 36 h, filled vials into the freeze dryer ≤ 2 h.
- **Vessel occupancy:** a compounding vessel is held from compounding start until the fill ends and it is CIP/SIP'd.
- **Filling lines:** a line fills either vials (liquid and lyo) or syringes. Batches are sequenced in positions.
  Every batch is followed by **cleaning + sterilisation**, and every 5th batch by an **extended cleaning**.
- **Freeze dryers:** one batch per cycle (72–108 h depending on product) plus an 8 h turnaround.

The tactical model uses the same data as hours per month for each resource pool. Extended cleaning is
pro-rated (1/5 per batch), and an efficiency factor per pool keeps headroom (90 % for thaw and lyo, 85 % for lines).

## Synthetic dataset (`data/`)

- 10 products x 3 formats (liquid vial, lyophilised vial, prefilled syringe) = **30 ERP material numbers**
- About **32 batches per month**, with seasonality (autumn peak), 3 %/yr growth and noise
- **4 filling lines:** VFL-1 legacy vial (1,800 vials/h), VFL-2 high-speed vial (4,000/h),
  SFL-1 legacy syringe (2,400/h), SFL-2 high-speed syringe (6,000/h)
- 3 thaw units (36–60 h thaw), 1 dispensing booth, 3 compounding vessels, 2 freeze dryers,
  1 vial and 1 syringe inspection machine
- Downtime: year-end and 2-week summer site shutdowns, annual maintenance per line and freeze dryer

**Thawing and lyophilisation are the bottlenecks** (about 80–95 % loaded); the filling lines have slack.

All master data is plain CSV, so an ERP extract can replace it:

| File | Content |
|---|---|
| `products.csv` | thaw, compounding and lyo cycle hours per product |
| `materials.csv` | ERP material number, product, format, batch size, inspection hours |
| `lines.csv` | line type, set-up, clean and extended-clean hours, fill rate per format |
| `units.csv` | thaw units, booth, vessels, freeze dryers, inspection machines |
| `demand.csv` | demand in units per material and month |
| `inventory.csv` | on hand and safety stock per material |
| `downtime.csv` | maintenance and shutdowns (resource `SITE` blocks everything) |
| `params.json` | hold times, campaign size, efficiency factors, cost weights |

## Run

```bash
pip install -r requirements.txt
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
pharmasched/
  data.py         master data model, CSV loader, calendar/downtime arithmetic
  synthetic.py    dataset generator
  tactical.py     24-month MILP
  operational.py  CP-SAT batch scheduler + utilisation KPIs
  validate.py     independent constraint checker
  report.py       HTML report (heatmap, bars, Gantt), no external assets
run.py            end-to-end pipeline
```

## Modelling assumptions (to revisit)

- The extended-cleaning counter is per line and independent of product; product changes are covered by the per-batch clean.
- Each line starts the month right after an extended cleaning (counter = 0).
- Thawing for the first batches may begin up to 72 h before the month starts.
- Operations run 24/7; operator shifts and gowning capacity are not modelled yet.
- The tactical model counts each batch in its fill month; lead times across month boundaries are ignored.
- QC testing and release lead time after inspection are not modelled.

## Roadmap

1. **Rolling execution:** carry the operational state over between months (WIP, line counter, freeze dryer occupancy).
2. **Feedback loop:** feed operational infeasibility or overflow back as tactical capacity cuts.
3. **Personnel:** shift calendars and a cumulative constraint on gowned operators in grade A/B.
4. **Sequence rules:** product-family changeover matrix, potency ordering, campaign windows (media-fill validated durations).
5. **Scenarios:** line outage, demand shock, new freeze dryer, compared side by side.
6. **ERP interface:** import demand and stock from SAP extracts, export planned orders.
7. **UI:** interactive Gantt with drag-and-drop and re-optimisation.
