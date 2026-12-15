# Requirements and evaluation plan

The paper should be built on one thread: **what the plant needs from such a system → how KairOS is
designed to meet it → how we verified it → whether it is met.** The requirements are stated in the
Introduction, derived in Section III, answered by the design principles, tested in the Evaluation and
closed in a verification table at the end of the Evaluation.

## 1. Requirements

Each requirement has a source, an acceptance criterion and a verification method. The methods follow
systems engineering practice: **T**est (experiment), **A**nalysis, **I**nspection (of the design or
code), **D**emonstration.

| # | Requirement (the plant needs a system that ...) | Source | Acceptance criterion | Method |
|---|---|---|---|---|
| R1 | never breaks a validated rule silently | GMP, Annex 1; control friction | 0 unreported violations of holds, equipment eligibility, cleaning and changeover | T |
| R2 | relaxes a rule only when it must, and says which and why | Control friction; information-proportional attention | Every relaxation reported with a reason; ≥ 95% of relaxations confirmed necessary | T |
| R3 | delivers on time | Business need | Tardiness lower than credible baselines on paired cases; gap to the proven lower bound reported | T |
| R4 | keeps the published plan steady | Shop-floor cadence | Fewer moved fills at no significant cost in lateness; the trade-off curve is reported | T |
| R5 | responds to disruptions within the planning cycle | Cadence and feedback | A plan in ≤ 60 s after every disruption; less lateness and fewer changes than rebuilding by rule | T |
| R6 | scales to real plants | Deployment | Usable plans within 60 s up to the largest realistic window (about 150 batches) | T |
| R7 | stays safe with bad master data | Standardise before automate | R1 holds under stale, missing or contradictory data | T |
| R8 | calls on the planner only by exception | Transition from Validation to Delegation | Share of re-plans needing review reported, each with a stated reason | T |
| R9 | leaves decision rights with people and keeps records | Accountability architecture; Annex 11, Part 11 | Signature on publishing, append-only audit trail, ERP remains the system of record, one owner per table | I, D |
| R10 | gives the same plan from the same input | Validation | Repeated runs with a deterministic time limit give identical plans | T |

R1–R8 and R10 are tested; R9 is verified by inspection and demonstration and stays in the
Architecture section and the Discussion of validation.

## 2. Experiments

All comparisons are paired on the same seeds, as now. "Have" means the data exist already.

| Req. | Hypothesis | Design | Data |
|---|---|---|---|
| R1, R7 | No plan has an unreported violation, also under stress variants | 10 base seeds + 8 variants on 2 seeds, 5 solves each | Have (390 solves) |
| R2 | Relaxations are necessary | Re-solve each relaxed re-plan with the relaxation forbidden and a 10× limit; count infeasible or unsolved | **New**, ≈ 2 h |
| R3 | KairOS beats the baselines | EDD rule (have); add a planner-like campaign heuristic; reference CP-SAT run with a long limit | Partly new, ≈ 2 h |
| R4 | Stability costs little lateness | Sweep w_ρ over 6 values, 10 base seeds; trade-off curve of fills moved against lateness | **New**, ≈ 4 h (replaces the sensitivity table for w_ρ) |
| R5 | Re-planning beats rebuild after disruptions | 5 disruptions × 10 seeds (have); add a second severity and one combined disruption | Partly new, ≈ 2 h |
| R6 | Quality holds with size | 4 plant sizes (≈ 20, 45, 90, 150 batches in the window) × 10 seeds, first plan and one re-plan | **New**, ≈ 2 h |
| R5, R6 | 60 s is enough | Time limits 10, 30, 60, 300 s on the base seeds | **New**, ≈ 1 h |
| R8 | Review share and reasons | Fallback-stage shares (have); add: share of relaxations with a reason | Have |
| R10 | Reproducible | Deterministic time limit, 3 repeats on 10 seeds | **New**, ≈ 1 h |

Total new compute: about 14 h, in 2-hour segments.

## 3. Paper structure

- **I. Introduction.** The problem, then the requirements R1–R10 in one compact list.
- **II. Background.** Unchanged; the gap stated against the requirements.
- **III. Requirements.** Derivation of R1–R10 from GMP, the operating model and shop-floor practice
  (the derivation from digital transformation theory is stated in the text of Section III).
- **IV. Design principles.** Each principle names the requirements it serves.
- **V–VI. Architecture and decision core.** Unchanged, compressed where needed.
- **VII. Evaluation.** One subsection per requirement group, then a verification table:
  requirement, criterion, method, result, met / partly met / not met.
- **VIII–IX. Discussion and conclusion.** Organised by what is met, what is only partly met, and what
  needs a pilot.

Space: the verification table and the new results take about one page. It is recovered by shortening
the walkthrough ("A day in operation") and the Architecture text, and by replacing the sensitivity table
with the trade-off figure.
