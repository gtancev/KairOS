# Tool paper outline: KairOS

Draft, 30 November 2026. Companion to [literature-review.md](literature-review.md).

## Working title

*Verifiable decision automation for regulated manufacturing: KairOS, a constraint-based scheduler for
aseptic fill-finish, as a counterpoint to agentic AI*

Shorter alternative: *KairOS: automated, auditable scheduling decisions for aseptic fill-finish*

## Thesis

Automated decisions in GMP manufacturing must be correct by construction, reproducible, explainable and
validatable. Agentic AI (LLM agents that plan and act) offers flexibility but not these guarantees: LLMs
cannot plan or verify plans on their own and need external model-based verifiers (Kambhampati et al.,
2024), and LLM scheduling agents remain bounded by classical heuristics on dynamic scheduling
(DynaSchedBench, 2026). KairOS takes the opposite design point: a symbolic decision core (constraint
programming) that decides, a rule check that verifies every plan independently, and humans who approve
and publish. The guiding principle: where a decision problem can be stated precisely and solved by a
method with guarantees, that method should decide; an LLM adds uncertainty without adding capability.
The paper presents the tool as an instance of this design point and discusses, briefly, where agents may
still help around it (data preparation, explanation) without taking the decision.

## Position in the operating model

KairOS makes part of the manufacturing operating model executable: decision rights (planner proposes and
publishes with an e-signature, shop floor executes and confirms, QA holds and rejects, SAP remains the
system of record), data ownership per table, the cadence of re-planning, and the feedback loop from
confirmations to the next plan. The paper uses this as the requirements frame.

## Contributions (as a tool paper)

1. **The artifact.** An end-to-end decision system for aseptic fill-finish: the full chain with coupled
   hold times as hard constraints, rolling re-planning from ERP confirmations, role-specific views, and GMP
   controls (audit trail, e-signature, data ownership).
2. **Design principles for verifiable decision automation**, derived from GMP requirements and contrasted
   with agentic AI: decisions by a model with stated constraints; independent verification of every
   output; a fixed, explained relaxation order instead of silent rule breaking; stability of published
   decisions; humans in the publish loop.
3. **A robustness evaluation method** for such tools: generated plants and order books, stress variants,
   simulated shop-floor days, with failure, quality and stability measures; and what it revealed (defects
   invisible on the demo dataset, among them warm starts that break hold times).

## Structure and source material

| Section | Content | Existing material |
|---|---|---|
| 1 Introduction | Automated decisions in regulated manufacturing; agentic versus symbolic; contributions | new |
| 2 Background | Fill-finish process and hold times (Annex 1); scheduling literature; agentic AI for planning and scheduling; AI regulation (EMA reflection paper, EU AI Act, GAMP 5) | literature-review.md; docs/user-guide.md (process) |
| 3 Requirements | From the operating model: decision rights, data ownership, cadence, compliance, explainability | README (data ownership, roles); user guide |
| 4 Design principles | The five principles, each with the agentic contrast | new |
| 5 Architecture | Data layer and SAP connector; decision core (CP-SAT model, warm start, fallback stages); verification; publishing and outbox; views | README formulation; docs/optimization-model.pdf; diagrams in docs/ |
| 6 Decision core | Model summary, warm start for in-process batches, staged relaxation with explanations | README (solution procedure) |
| 7 Evaluation | Robustness sweep: 26 cases, 4 simulated days, 60 s solves; failures, max lateness, stability; ablation of the warm start (cold, naive, hold-time-aware); a usage walkthrough with screenshots | sweep tooling and results; tests/test_robustness.py; screenshots in docs/ |
| 8 Discussion | Where agents fit around the core; limits (synthetic data, no pilot yet); validation in a GMP setting | new |
| 9 Conclusion | | new |

## Agentic versus symbolic: the contrast to make explicit

| Property needed in GMP | Agentic AI (LLM agents) | KairOS |
|---|---|---|
| Rules respected | Probabilistic; needs external checking | Hard constraints in the model; independent rule check |
| Reproducibility | Sampling, prompt and model drift | Same data and settings give an equivalent plan; versioned model |
| Explainability | Natural-language rationale, not guaranteed faithful | Explicit constraints, stated relaxations, pins missed with reasons |
| Validation (CSV, GAMP 5) | Hard to specify and test | Specification is the model; testable with generated cases |
| Behaviour when infeasible | May improvise | Fixed relaxation order, warnings, never silent |
| Flexibility for new situations | High | Limited to what the model encodes |

The fair point for the discussion: flexibility is the agentic side's strength, which matters where a
problem cannot be stated precisely. Fill-finish scheduling can be, so the robust method should decide.
The contrast is argued from properties and the literature, not from an experimental comparison with an
agent (a deliberate choice: the paper does not need an LLM baseline to make its point).

## Evaluation plan (to finish)

- Final sweep results (current status: no failures in all but one rare case under investigation; lateness
  jumps of more than 100 h reduced from 13 to 7–9 per 80 re-plans, large spikes from 6 to 1–2).
- Ablation: cold start, naive warm start, hold-time-aware warm start, on the same cases and seeds.
- Stability metrics per re-plan: fills moved, mean shift, line changes.
- Solve time and fallback frequency.
- Reproducibility: the sweep, generator and simulator are part of the open-source release, so every
  number in the paper can be regenerated from a seed.
- Later (not for this paper): a pilot with a real site and planner feedback, for a deployed-application
  paper.

## Venues

- **AAAI IAAI**, emerging applications track (primary target) (AI applied to a real problem, not yet fully deployed,
  pilot-stage results welcome; 8 pages). The IAAI-27 deadline (8 September 2026) has passed; the next
  call is expected mid-2027.
- **ECAI PAIS** (applications of intelligent systems) and the **ICAPS** application track: calls to check.
- Journals: *Engineering Applications of Artificial Intelligence*, *Expert Systems with Applications*,
  *Journal of Intelligent Manufacturing*.
- *SoftwareX* or the *Journal of Open Source Software*: an additional short software paper, since the code
  is open source.

## Decisions

1. **Open source.** The code, the data generator, the simulator and the sweep are released. Still to
   choose: the licence (none in the repository yet). Apache-2.0 is a common choice for tools meant for
   industrial use (explicit patent grant); MIT is simpler; GPL-3.0 keeps derivatives open.
2. **No comparison against an LLM agent.** The contrast is made conceptually and from the literature.
3. **Emerging-application paper** (IAAI emerging track or equivalent): AI applied to a real problem,
   not yet deployed; robustness evaluation on generated data; a deployed-application paper may follow a
   pilot.

## Additional references for the AI framing

- Kambhampati, S. et al. (2024). LLMs can't plan, but can help planning in LLM-Modulo frameworks.
  [arXiv:2402.01817](https://arxiv.org/abs/2402.01817)
- DynaSchedBench: Calibrated dynamic scheduling benchmarks and observability paradox in LLM-based
  scheduling agents (2026, preprint). [arXiv:2605.27566](https://arxiv.org/pdf/2605.27566)
- Agentic AI-assisted modeling for production scheduling: assessment in constraint programming (2026,
  preprint). [arXiv:2610.10184](https://arxiv.org/html/2610.10184v1)
- Agent-written heuristics versus commercial solvers on unsolved job-shop benchmark instances (2026,
  preprint). [arXiv:2611.17682](https://arxiv.org/html/2611.17682)
- APEX: An extensible model for agent-assisted production scheduling (2026, preprint).
  [arXiv:2609.33430](https://arxiv.org/pdf/2609.33430)
- Starjob: Dataset for LLM-driven job shop scheduling (2025). [arXiv:2503.01877](https://arxiv.org/pdf/2503.01877)
- EMA (2024). Reflection paper on the use of artificial intelligence in the medicinal product lifecycle.
  [EMA](https://www.ema.europa.eu/use-artificial-intelligence-ai-medicinal-product-lifecycle)
- AAAI IAAI-27 call for papers. [aaai.org](https://aaai.org/conference/aaai/aaai-27/iaai-27-call/)
