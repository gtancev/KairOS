# Optimisation models

The tool solves two optimisation problems:

1. **Shop-floor schedule** (the main job): a constraint-programming model, solved with OR-Tools CP-SAT
   (`pharmasched/operational.py`). It decides, for every open process order, the start of each step, the equipment
   unit and the position on a filling line.
2. **Capacity check** (optional): a mixed-integer linear programme over 24 months, solved with SCIP
   (`pharmasched/tactical.py`). It checks whether the monthly supply plan fits the lines, thawing and freeze dryers.
   It creates no orders.

All times are integer **hours** relative to the start of the scheduling window. The parameter names in
`code font` are the settings under *Master data → Rules* (`data/params.json`); the values given are the defaults.

**Contents**

1. [Shop-floor schedule (CP-SAT)](#1-shop-floor-schedule-cp-sat)
   - [Sets and indices](#11-sets-and-indices) · [Parameters](#12-parameters) · [Decision variables](#13-decision-variables)
   - [Objective](#14-objective) · [Constraints](#15-constraints) · [Solution procedure](#16-solution-procedure)
2. [Capacity check (MILP)](#2-capacity-check-milp)
3. [Where the numbers come from](#3-where-the-numbers-come-from)

---

## 1. Shop-floor schedule (CP-SAT)

![The process and its hold times](images/guide-process.svg)

*Figure 1: the steps of a process order and the hold times between them (see the [user guide](user-guide.md#hold-times)).*

### 1.1 Sets and indices

| Symbol | Meaning |
|---|---|
| $b \in \mathcal{B}$ | batches = open SAP process orders in the window |
| $s \in \mathcal{S}_b$ | steps of batch $b$: thaw `th`, dispensing `dp`, compounding `cp`, filling `fl`, freeze-drying `ly` (lyophilised products), visual inspection `vi`, assembly `as` (syringes), packaging `pk` |
| $\ell \in \mathcal{L}$ | filling lines |
| $\mathcal{L}_b \subseteq \mathcal{L}$ | lines batch $b$ may use: format, SAP production version, planner's line pin |
| $u \in \mathcal{U}$ | equipment units (thaw units, dispensing booth, vessels, freeze dryers, inspection machines, assembly, packaging lines) |
| $\mathcal{U}_{b,s} \subseteq \mathcal{U}$ | units step $s$ of batch $b$ may use: the unit named in the SAP process order (master recipe), otherwise the whole pool |
| $k \in \mathcal{K}_\ell = \{1,\dots,\lvert\mathcal{B}_\ell\rvert\}$ | positions ("slots") on line $\ell$, $\mathcal{B}_\ell = \{b : \ell \in \mathcal{L}_b\}$ |
| $c \in \mathcal{C}$ | container types (vials 2/5/10 mL, syringes 1/2 mL) |
| $j \in \mathcal{J}$ | hold times: `th→dp`, `dp→cp`, bulk `cp→fl`, `fl→ly` |
| $\mathcal{W}_r$ | blocked windows of resource $r$: maintenance, shutdowns, media fills, incidents, filling history |

### 1.2 Parameters

| Symbol | Meaning | Default / source |
|---|---|---|
| $p_{b,s}$ | duration of step $s$ (thaw and compounding per product, dispensing `dispensing_h`, freeze-drying cycle per material, inspection, assembly, packaging per material) | master data |
| $f_{b,\ell}$ | fill time of $b$ on line $\ell$ (batch size / fill rate) | master data |
| $r_{b,s}$ | earliest start: planning time, release of the components the step consumes (QC), end of a hold, "fill not before" | data, planner |
| $\delta_b$ | due time: end of the SAP basic finish date | SAP |
| $\bar h_j$ | validated hold-time limit | 24, 12, 36, 2 h |
| $\mu_j = \lfloor \bar h_j \cdot \eta / 100 \rfloor$ | safety margin, $\eta$ = `hold_margin_pct` | 15 % → 3, 1, 5, 0 h |
| $c_\ell,\; e_\ell$ | cleaning after every fill; extended cleaning after every $n$-th fill | per line |
| $n$ | campaign size `campaign_size` | 5 |
| $o_\ell$ | fills since the last extended cleaning (from history) | data |
| $\gamma,\; \gamma^{vi}$ | container changeover on a filling line / inspection machine | 6 h, 6 h |
| $\tau^{v},\; \tau^{ly}$ | vessel CIP/SIP after the fill; freeze-dryer turnaround | 4 h, 8 h |
| $\kappa_\ell$ | line preference cost (legacy lines 1, high-speed 0) | per line |
| $\hat S_{b,s},\; \hat u_{b,s}$ | start and unit of steps that started before "now" (SAP confirmations or the last plan) | history |
| $\pi^{pin}_b$ | pinned fill start (planner, or frozen zone: published fill within `frozen_h` = 336 h) | planner, publish |
| $\theta_b$ | published fill start (stability target) | publish |

### 1.3 Decision variables

| Variable | Domain | Meaning |
|---|---|---|
| $S_{b,s}$ | $\mathbb{Z}$ | start of step $s$; end $E_{b,s} = S_{b,s} + p_{b,s}$ (filling: $E_{b,fl} = S_{b,fl} + d_b$) |
| $d_b$ | $\{f_{b,\ell} : \ell \in \mathcal{L}_b\}$ | fill duration (depends on the line) |
| $x_{b,s,u}$ | $\{0,1\}$ | step $s$ of $b$ runs on unit $u$ |
| $a_{b,\ell,k}$ | $\{0,1\}$ | batch $b$ fills in slot $k$ of line $\ell$ |
| $y_{\ell,k}$ | $\{0,1\}$ | slot $k$ of line $\ell$ is used |
| $\sigma_{\ell,k},\; D_{\ell,k}$ | $\mathbb{Z}$ | start and fill duration of slot $k$ |
| $\chi_{\ell,k}$ | $\{0,1\}$ | container changeover before slot $k$ |
| $z^u_{b,b'}$ | $\{0,1\}$ | on inspection machine $u$, $b'$ follows $b$ directly |
| $T_b \ge 0$ | $\mathbb{Z}$ | tardiness: hours packed after the due time |
| $m_{b,j} \in [0, \mu_j]$ | $\mathbb{Z}$ | hours of the safety margin used |
| $\varepsilon_{b,j} \ge 0$ | $\mathbb{Z}$ | hold time exceeded (only in fallback stage 3, batches already in process) |
| $\psi_b \ge 0$ | $\mathbb{Z}$ | deviation from a pinned fill start (only in fallback stage 2) |
| $\rho_b \ge 0$ | $\mathbb{Z}$ | deviation from the published fill start (stability) |
| $M$ | $\mathbb{Z}$ | makespan: end of the last step of all batches |

Let $E_b = E_{b,\mathrm{last}(b)}$ be the end of the last step (packaging) of batch $b$.

### 1.4 Objective

The objective is lexicographic in spirit (due dates first, then a stable and efficient plan), implemented as one
weighted sum:

$$
\begin{aligned}
\min \quad & \underbrace{w_T \sum_{b} T_b}_{\text{lateness}}
\;+\; \underbrace{w_\mu \sum_{b,j} m_{b,j}}_{\text{safety margin}}
\;+\; \underbrace{w_\varepsilon \sum_{b,j} \varepsilon_{b,j}}_{\text{hold exceeded}}
\;+\; \underbrace{w_\psi \sum_b \psi_b}_{\text{missed pins}}
\;+\; \underbrace{w_\rho \sum_b \rho_b}_{\text{plan stability}} \\
& +\; \underbrace{w_\chi \Big(\sum_{\ell,k} \chi_{\ell,k} + \sum_{u}\sum_{b,b' : c_b \ne c_{b'}} z^u_{b,b'}\Big)}_{\text{changeovers}}
\;+\; \underbrace{10 \sum_{b,\ell,k} \kappa_\ell \, a_{b,\ell,k}}_{\text{line preference}}
\;+\; \underbrace{20\, M + \sum_b E_b}_{\text{utilisation, early finish}}
\end{aligned}
$$

| Weight | Setting | Value (per hour or per event) |
|---|---|---|
| $w_\varepsilon$ | fixed | 10 000 |
| $w_\mu$ | `hold_margin_weight` | 2 000 |
| $w_\psi$ | fixed | 1 000 |
| $w_T$ | `tardiness_weight` | 500 |
| $w_\chi$ | fixed | 50 |
| $w_\rho$ | `stability_weight` | 30 |

The order of the weights encodes the priorities: never exceed a validated hold time; keep the safety margin;
keep pins and the frozen zone; then meet due dates; then avoid changeovers, keep the published plan, prefer the
fast lines and finish early. The weights for lateness and stability are per hour, so one hour late costs as
much as moving a published order by about 17 hours.

### 1.5 Constraints

**(1) Step sequence and earliest starts.** For every batch:

$$
\begin{aligned}
& S_{b,dp} \ge E_{b,th}, \quad S_{b,cp} \ge E_{b,dp}, \quad S_{b,fl} \ge E_{b,cp}, \\
& S_{b,ly} \ge E_{b,fl} \;\;\text{(lyophilised)}, \qquad
  S_{b,vi} \ge \begin{cases} S_{b,ly} + p_{b,ly} & \text{lyophilised} \\ E_{b,fl} & \text{otherwise} \end{cases} \\
& S_{b,as} \ge E_{b,vi} \;\;\text{(syringes)}, \qquad S_{b,pk} \ge E_{b,as} \text{ or } E_{b,vi}, \\
& S_{b,s} \ge r_{b,s} \qquad \forall s \in \mathcal{S}_b .
\end{aligned}
$$

**(2) Hold times with safety margin.** With the four hold intervals
$g_{b,1} = S_{b,dp} - E_{b,th}$, $g_{b,2} = S_{b,cp} - E_{b,dp}$, $g_{b,3} = E_{b,fl} - E_{b,cp}$ (bulk hold, to the
end of the fill) and $g_{b,4} = S_{b,ly} - E_{b,fl}$:

$$
g_{b,j} \le \bar h_j + \varepsilon_{b,j}, \qquad
g_{b,j} \le \bar h_j - \mu_j + m_{b,j} + \varepsilon_{b,j}, \qquad 0 \le m_{b,j} \le \mu_j .
$$

In the normal stages $\varepsilon_{b,j} = 0$: the validated limit is hard and the margin is soft. The excess
variable exists only for a hold that the SAP confirmations already show as broken, and, in fallback stage 3, for
batches already in process.

**(3) Equipment units.** Every step that occupies a unit chooses exactly one allowed unit:

$$
\sum_{u \in \mathcal{U}_{b,s}} x_{b,s,u} = 1 .
$$

Each step occupies its unit for an interval $I_{b,s}$:

| Step | Occupied interval |
|---|---|
| thaw, dispensing, inspection, assembly, packaging | $[S_{b,s},\, E_{b,s})$ |
| compounding (vessel) | $[S_{b,cp},\, E_{b,fl} + \tau^{v})$: the bulk stays in the vessel until the fill has ended, then CIP/SIP |
| freeze-drying | $[S_{b,ly},\, S_{b,ly} + p_{b,ly} + \tau^{ly})$ |

On every unit, the intervals of the steps assigned to it and its blocked windows do not overlap
(CP-SAT `NoOverlap` over optional intervals):

$$
x_{b,s,u} = x_{b',s',u} = 1 \;\Rightarrow\; I_{b,s} \cap I_{b',s'} = \emptyset, \qquad
x_{b,s,u} = 1 \;\Rightarrow\; I_{b,s} \cap W = \emptyset \;\; \forall W \in \mathcal{W}_u .
$$

**(4) Filling lines: positional model.** See Figure 2. Every batch takes exactly one slot on one allowed line; slots
are used from the front; the batch in slot $k$ fills at the slot start:

$$
\begin{aligned}
& \sum_{\ell \in \mathcal{L}_b} \sum_{k \in \mathcal{K}_\ell} a_{b,\ell,k} = 1, \qquad
  \sum_{b \in \mathcal{B}_\ell} a_{b,\ell,k} = y_{\ell,k}, \qquad y_{\ell,k} \le y_{\ell,k-1}, \\
& a_{b,\ell,k} = 1 \;\Rightarrow\; S_{b,fl} = \sigma_{\ell,k} \;\wedge\; d_b = f_{b,\ell}, \qquad
  D_{\ell,k} = \sum_{b} f_{b,\ell}\, a_{b,\ell,k} .
\end{aligned}
$$

A changeover is needed when the container of slot $k$ differs from slot $k-1$ (for the first slot: from the
container the line ended with). With $\xi_{\ell,k,c} = \sum_{b : c_b = c} a_{b,\ell,k}$:

$$
\chi_{\ell,k} \ge \xi_{\ell,k-1,c} - \xi_{\ell,k,c} + y_{\ell,k} - 1 \qquad \forall c .
$$

Slot $k$ occupies the line from the changeover until the end of its cleaning; an extended cleaning follows every
$n$-th fill, counted from the last one in the history ($o_\ell$):

$$
O_{\ell,k} = \Big[\, \sigma_{\ell,k} - \gamma\,\chi_{\ell,k},\;\;
\sigma_{\ell,k} + D_{\ell,k} + c_\ell + e_\ell \cdot \mathbf{1}\!\left[(k + o_\ell) \bmod n = 0\right] \Big) .
$$

Consecutive used slots follow each other, and slots, downtime and filling history do not overlap:

$$
y_{\ell,k} = 1 \;\Rightarrow\; \min O_{\ell,k} \ge \max O_{\ell,k-1}, \qquad
\mathrm{NoOverlap}\big(\{O_{\ell,k} : y_{\ell,k} = 1\} \cup \mathcal{W}_\ell\big) .
$$

![Filling line: positional model](images/model-line-slots.svg)

*Figure 2: slots on a filling line, with changeover, cleaning, extended cleaning and blocked time.*

**(5) Visual inspection: sequence with changeovers.** For each inspection machine $u$, the batches assigned to it
form a single path (CP-SAT `AddCircuit` with a dummy node 0; a batch not on $u$ takes its self-loop
$z^u_{b,b} = 1 - x_{b,vi,u}$). A direct successor with another container waits for the changeover:

$$
z^u_{b,b'} = 1 \;\Rightarrow\; S_{b',vi} \ge E_{b,vi} + \gamma^{vi}\cdot \mathbf{1}[c_b \ne c_{b'}] .
$$

**(6) History stays fixed.** Steps that started before the planning time keep their start and unit, whether they
come from SAP confirmations or from the last plan:

$$
S_{b,s} = \hat S_{b,s}, \qquad x_{b,s,\hat u_{b,s}} = 1 \qquad \text{for all started steps.}
$$

A fill that has started is history for its line: it enters $\mathcal{W}_\ell$ (fill plus cleaning) and sets
$o_\ell$ and the container the line continues from, instead of taking a slot.

**(7) Pins, frozen zone and stability.**

$$
\begin{aligned}
& S_{b,fl} = \pi^{pin}_b && \text{(stage 1: pins hard)} \\
& \psi_b \ge \lvert S_{b,fl} - \pi^{pin}_b \rvert && \text{(stage 2: pins as targets)} \\
& \rho_b \ge \lvert S_{b,fl} - \theta_b \rvert && \text{(published orders without a pin)}
\end{aligned}
$$

A line pin restricts $\mathcal{L}_b$ to one line in all stages.

**(8) Lateness and makespan.**

$$
T_b \ge E_b - \delta_b, \qquad T_b \ge 0, \qquad M \ge E_b \qquad \forall b .
$$

**(9) Symmetry breaking.** Interchangeable batches (same material, same allowed lines, same earliest starts, no
planner constraints) keep their order-number sequence: $S_{b,fl} \le S_{b',fl}$ for $b$ before $b'$.

### 1.6 Solution procedure

![Time zones of the schedule](images/guide-timeline.svg)

*Figure 3: what the model treats as history, frozen, optimised and look-ahead.*

- **Rolling window.** The model covers the open process orders from the planning time over `horizon_days` (42);
  batches may end up to 28 days later, so late orders still get a position and show their lateness. Firmed planned
  orders after the window are only shown as a look-ahead. With *follow real time* the model is rebuilt every hour.
- **Warm start.** A greedy schedule (pinned orders first, then earliest due date; each batch at the earliest time
  its whole chain of steps fits) gives a first solution. On a re-optimisation, batches in process and frozen
  orders keep their previous placement and the greedy places the rest around them. Because these placements cover
  only part of the variables, a short phase with `fix_variables_to_their_hinted_value` completes them (first with
  the units, then with the times only); the full assignment is then passed to CP-SAT as a solution hint.
- **Fallback stages.** If the model has no solution:
  1. all pins hard ($\psi$ absent);
  2. pins become targets with weight $w_\psi$ ("Not every pin could be met");
  3. hold times of batches already in process may be exceeded with weight $w_\varepsilon$, and the batch is
     reported so QA can decide (reject or deviation).
- **Time limit.** 60 s by default (selectable 15–300 s); CP-SAT runs with all cores (`SOLVER_THREADS`).
- **Check.** An independent validator (`pharmasched/validate.py`) re-checks every result against the rules above
  (durations, sequence, hold limits, unit eligibility, no overlaps, line sequence and cleanings).

---

## 2. Capacity check (MILP)

An aggregate model of the supply plan by month, used to test whether a plan fits before process orders exist.

**Sets.** Materials $m \in \mathcal{M}$, lines $\ell \in \mathcal{L}$ (with $\ell \in \mathcal{L}_m$ when the
material may run on the line), months $t \in \mathcal{T}$ (24), capacity resources $r \in \mathcal{R}$ (each line,
the thaw units, freeze dryers, vessels, dispensing, inspection, assembly and packaging pools), containers
$c \in \mathcal{C}$, components $q \in \mathcal{Q}$.

**Parameters.** Demand $D_{m,t}$; batch size $Q_m$; opening stock and safety stock $I_{m,0}$, $SS_m$; hours a batch
of $m$ on line $\ell$ needs on resource $r$, $\lambda_{r,m,\ell}$ (cleanings and media fills included); available
hours $A_{r,t}$ (calendar minus maintenance, shutdowns, end-of-month tail `shutdown_tail_h`, times the efficiency
`tactical_efficiency`); changeover hours $\gamma_r$; component per batch $\beta_{q,m}$; released component supply
by month $\Sigma_{q,t}$ (lots released at least `material_cutoff_days` before the month ends); costs $c^B, c^S, c^H$
(backlog, below safety stock, holding, per batch-month), $\kappa_\ell$, $c^\Delta$ (plan change).

**Variables.** Batches $X_{m,\ell,t} \in \mathbb{Z}_{\ge 0}$; stock $I_{m,t}$, backlog $B_{m,t}$, safety-stock
shortfall $U_{m,t}$ (all $\ge 0$); container in use $Y_{r,t,c} \in \{0,1\}$; changeovers $Z_{r,t} \ge 0$; plan
change $\Delta_{m,t} \ge 0$.

$$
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
& \Delta_{m,t} \ge \Big\lvert \sum_\ell X_{m,\ell,t} - X^{prev}_{m,t} \Big\rvert && \text{slushy months}
\end{aligned}
$$

Changeovers are counted for each filling line and each visual-inspection pool. In *frozen months* the number of
batches per material equals the existing process orders $N_{m,t}$; in the *slushy months* after them
(`slushy_months`, 2) a change against the previous plan $X^{prev}_{m,t}$ costs $c^\Delta$ per batch.

The capacity check runs with a 0.2 % MIP gap and a time limit (default 60 s).

---

## 3. Where the numbers come from

| Input | Source | See |
|---|---|---|
| Process orders, due dates, status, production versions, operations (units named in the recipe) | SAP | [user guide, section 7](user-guide.md#7-working-with-sap), [SAP mapping](sap-mapping.md) |
| Confirmations (history, $\hat S$, $\hat u$) | SAP | [user guide: confirmations](user-guide.md#confirmations-from-sap) |
| Component lots and release dates ($r_{b,s}$) | SAP | [user guide: stock](user-guide.md#stock) |
| Durations, lines, units, hold times, weights | master data and rules in the tool | [user guide, section 8](user-guide.md#8-master-data-rules-and-scenarios) |
| Pins, holds, incidents, publish (frozen zone) | planner in the tool | [user guide: disruptions](user-guide.md#6-disruptions) |

Where the model sits in the system: [architecture](architecture.svg) · live operation:
[state machine](live-state-machine.svg) · both on one A4 page each: [diagrams-a4.pdf](diagrams-a4.pdf).
