# Literature review: positioning a paper on KairOS

First pass, 30 November 2026. Based on web searches of abstracts, publisher pages and repository records,
not on full texts. Every claim about a paper below needs checking against the full text before it goes
into a manuscript; items marked *(snippet)* rest only on a search snippet. A systematic search in Scopus or
Web of Science, with backward and forward snowballing from the key papers, should follow.

## 1. Question

Is there a publishable contribution in KairOS, and where does it sit? Candidate contributions (from the
earlier discussion):

1. A formulation of aseptic fill-finish scheduling with coupled hold times along the whole chain (thaw,
   dispensing, compounding, filtration into a storage vessel, filling, lyophilisation) as hard constraints.
2. A hold-time-aware warm start for rolling rescheduling: batches already in process are re-placed so that
   the hint respects the time windows, which the robustness sweep shows to matter.
3. Staged relaxation that always returns a plan and explains what was relaxed.

## 2. What the literature covers

### A. Scheduling in pharmaceutical and biopharmaceutical manufacturing

- **Reviews of batch scheduling.** Méndez et al. (2006) is the standard review of short-term batch
  scheduling: problem classification, discrete- versus continuous-time models, rescheduling, software.
  Harjunkoski et al. (2014) review the industrial use of scheduling methods and conclude that academic
  results transfer poorly; usability, interfacing and integration are the main gaps. Both are the natural
  framing references, and the second directly supports an "integrated system" angle.
- **Pharma secondary manufacturing.** Stefansson et al. (2011, EJOR) compare discrete- and continuous-time
  MILP formulations for a large scheduling problem at a pharmaceutical company (secondary production,
  multistage flow shop); a related moving-horizon multi-scale approach was tested with industrial data.
  Moniz et al. (2013, 2014) give MILP formulations for real chemical-pharmaceutical plants with changeovers,
  limited shared intermediate storage and batch splitting.
- **Biopharma (upstream/downstream).** A line of MILP work on campaign planning and scheduling of
  multistage biopharmaceutical processes (RTN, continuous time) deals with shelf life, storage and campaign
  length; a critical analysis finds recurring flaws in common models (storage violations, shelf-life
  misrepresentation, missing setups) *(snippet)*. Earlier, Lakhdar et al. showed MILP planning beating
  rule-based planning for a multi-product biopharma facility *(snippet)*.
- **Constraint programming in pharma.** A CP model (IBM CP Optimizer) for makespan minimisation in batch
  pharmaceutical facilities, tested on two real plants (Comput. Chem. Eng., about 2021) *(snippet)*. A recent
  paper on rule-informed production scheduling in pharmaceutical manufacturing uses OR-Tools CP-SAT with
  interval variables for an industrial job-shop variant with cleaning, calendars, maintenance and
  tardiness (Comput. Chem. Eng., 2026) *(snippet)*. A CP study of a fermentation plant finds CP Optimizer
  stronger than CP-SAT on large instances and a domain-knowledge warm start helpful (Comput. Chem. Eng.,
  2026) *(snippet)*.
- **Packaging.** A discrete-time MILP for lot sizing and scheduling in pharmaceutical secondary packaging
  with sequence-dependent cleanings and shelf life (Zenodo, recent) *(snippet)*. A packaging-plant study
  finds CP better than MILP on large instances with many unavailability periods.

### B. Fill-finish specifically

Thin. The only academic hit is work on the design and operation of fill-finish facilities using process
simulation, scheduling tools and fuzzy linear programming (campaigns, resource unavailability)
*(snippet)*. Everything else found is vendor or practitioner material (changeover times, the lyophiliser as
bottleneck, hold windows as strict limits). No paper was found that schedules the full aseptic chain with
coupled hold times, storage vessels and the fill-to-lyophilisation window, let alone with rescheduling.
This is the most important gap to confirm in a systematic search, because contribution 1 depends on it.

### C. Hold times as maximum time lags

In scheduling terms, hold times are maximum time lags (also called limited waiting times or generalised
precedences with negative offsets). The job shop with minimum and maximum time lags is an established
problem with CP approaches (generalised resource propagation, LAAS 2010; Grimes and Hébrard's CP models)
and metaheuristics; papers note that comparatively few articles address time lags. In process systems
engineering, the related storage policies are unlimited, finite, no and zero-wait intermediate storage
(UIS/FIS/NIS/ZW). The regulatory basis is EU GMP Annex 1 (2022), which requires maximum permitted times
for each stage, from start of preparation through filtration to the end of aseptic filling, and validated
pre-filtration hold times.

So the constraint type is well known; the novelty in contribution 1 can only be the domain model (which
holds, which equipment stays occupied, how storage vessels decouple compounding from filling) and its
combination with rescheduling, not the time lags as such.

### D. Rescheduling, online scheduling and stability

- **Frameworks.** Vieira, Herrmann and Lin (2003) classify rescheduling strategies, policies (periodic,
  event-driven, hybrid) and methods (repair, complete regeneration); the standard reference.
- **Online scheduling in process systems.** Gupta and Maravelias (2016, 2019) study deterministic online
  scheduling: re-optimisation frequency, horizon length, feedback, and the paradoxes that arise. A 2025
  arXiv preprint treats dynamic scheduling of multipurpose batch processes with explicit nervousness
  costs and shows the trade-off between rescheduling frequency and nervousness *(snippet)*.
- **Stability and nervousness.** Pfeiffer, Kádár and Monostori (2007) evaluate rescheduling strategies for
  stability (number of changes, deviation of start times or sequences) in simulation with an industrial
  case. The lot-sizing literature shows that change penalties and frozen horizons improve stability, and
  proposes stability measures for rolling schedules. A rolling-horizon heuristic for reactive batch
  scheduling limits disruption near each deviation (Engineering Optimization, 1999).
- **Match-up and minimal perturbation.** Match-up rescheduling (Bean et al., 1991, and successors)
  restores the original schedule after a disruption; CP has been used for disruption handling in
  low-volume manufacturing. Minimal-perturbation terms in the objective are standard in other domains
  (for example nurse rostering).

KairOS uses known stability devices (frozen zone, soft pins with change costs, frozen line as a target).
These place it in the literature but are not new.

### E. Warm starts, solution hints and repair

A CP 2021 paper on industrial workload balancing reports that warm-starting OR-Tools and Gurobi with a
greedy solution improves results considerably, including for reactive rescheduling during the day; the
fermentation-plant paper above reports the same for a domain-knowledge warm start. Practitioner notes
observe that a hint violating a single constraint can be discarded entirely.

Not found: work on *why* rescheduling hints become infeasible when time windows are present, and how to
build hints for partly executed batches that respect maximum time lags. This matches what the KairOS sweep
showed (hints that compound early and let the bulk wait beyond its hold time; vials waiting for a busy
freeze dryer), and is the most promising methodological contribution (contribution 2). It needs a
targeted search in the CP and scheduling literature (hint repair, LNS seeding, schedule repair with
temporal constraints) before it can be claimed.

### F. Explaining infeasibility and relaxation

Lauffer and Topcu explain infeasibility in resource-constrained scheduling with minimal constraint
relaxations (2019; IJCAI 2022); related work covers counterfactual explanations through relaxations,
bottleneck identification via relaxation in project scheduling, and MUS/MCS-based explanations in a
laboratory-scheduling thesis (TU Wien, 2025). A fixed priority order of relaxations exists in practice
(patents, a care-worker scheduling paper). KairOS's staged relaxation fits here; on its own it is unlikely
to be a main contribution, but it is a good secondary one in an applied paper.

## 3. Positioning

| Contribution | Closest work | Assessment |
|---|---|---|
| 1. Fill-finish formulation with coupled holds and storage vessels | Pharma secondary scheduling (Stefansson, Moniz); time-lag job shops; biopharma storage and shelf-life models | Likely new as a domain model; must be confirmed by a systematic search |
| 2. Hold-time-aware warm start for rolling rescheduling | Greedy warm starts (CP 2021, fermentation plant); rescheduling frameworks | Most promising method contribution; measurable with the existing sweep |
| 3. Staged relaxation with explanations | Lauffer and Topcu; relaxation-based explanations | Known idea; secondary contribution |
| Integration with ERP/MES, GMP features | Harjunkoski et al. (2014) on the transfer gap | Supports motivation, not a research contribution by itself |

**Recommended framing:** "Stable rolling rescheduling of aseptic fill-finish operations under coupled hold
times", with contribution 2 as the core method, contribution 1 as the problem definition, and an
experimental section built on the robustness sweep (cold start versus naive warm start versus
hold-time-aware warm start; lateness, optimality gap, stability, fallback frequency).

**Venues to consider:** Computers & Chemical Engineering (several of the closest papers appeared there),
Computers & Industrial Engineering, International Journal of Production Research, Journal of Scheduling;
application tracks at CPAIOR or ICAPS for a shorter method paper.

## 4. Next steps

1. Systematic search (Scopus/WoS) with strings such as
   `("fill-finish" OR "fill finish" OR "aseptic" OR "parenteral" OR "sterile") AND (schedul*)`,
   `("hold time" OR "time lag*" OR "limited wait*") AND (reschedul* OR "rolling horizon")`,
   `(warm start OR "solution hint" OR "schedule repair") AND (time window* OR time lag*)`.
2. Full-text check of the core references below; snowballing from Méndez (2006), Harjunkoski (2014),
   Gupta and Maravelias (2016) and the 2026 CP-SAT pharma paper.
3. Check the fill-finish gap specifically (section B): conference proceedings (ESCAPE, FOCAPO, PSE),
   PDA Journal of Pharmaceutical Science and Technology, Pharmaceutical Engineering.
4. Then the experimental design on top of the sweep tooling.

## 5. References found

Metadata confirmed on publisher or index pages:

- Méndez, C.A., Cerdá, J., Grossmann, I.E., Harjunkoski, I., Fahl, M. (2006). State-of-the-art review of
  optimization methods for short-term scheduling of batch processes. *Comput. Chem. Eng.* 30, 913–946.
  [CONICET](https://ri.conicet.gov.ar/handle/11336/26403)
- Harjunkoski, I. et al. (2014). Scope for industrial applications of production scheduling models and
  solution methods. *Comput. Chem. Eng.* 62, 161–193. doi:10.1016/j.compchemeng.2013.12.001.
  [Princeton](https://collaborate.princeton.edu/en/publications/scope-for-industrial-applications-of-production-scheduling-models/)
- Gupta, D., Maravelias, C.T. (2016). On deterministic online scheduling: Major considerations, paradoxes
  and remedies. *Comput. Chem. Eng.* 94, 312–330.
  [Princeton](https://collaborate.princeton.edu/en/publications/on-deterministic-online-scheduling-major-considerations-paradoxes/)
- Gupta, D., Maravelias, C.T. (2019). On the design of online production scheduling algorithms.
  *Comput. Chem. Eng.* [dblp](https://dblp.uni-trier.de/rec/journals/cce/GuptaM19.html)
- Vieira, G.E., Herrmann, J.W., Lin, E. (2003). Rescheduling manufacturing systems: A framework of
  strategies, policies, and methods. *J. Scheduling* 6(1), 39–62. doi:10.1023/A:1022235519958.
  [dblp](https://dblp.uni-trier.de/rec/journals/scheduling/VieiraHL03.html)
- Pfeiffer, A., Kádár, B., Monostori, L. (2007). Stability-oriented evaluation of rescheduling strategies,
  by using simulation. *Computers in Industry* 58(7), 630–643. doi:10.1016/j.compind.2007.05.009.
  [SZTAKI](https://eprints.sztaki.hu/4950/)
- Stefansson, H., Sigmarsdottir, S., Jensson, P., Shah, N. (2011). Discrete and continuous time
  representations and mathematical models for large production scheduling problems: A case study from
  the pharmaceutical industry. *EJOR* 215(2), 383–392. [RePEc](https://ideas.repec.org/a/eee/ejores/v215y2011i2p383-392.html)
- Lauffer, N., Topcu, U. (2022). Explaining soft-goal conflicts through constraint relaxations. *IJCAI 2022*.
  [IJCAI](https://ijcai.org/proceedings/2022/641)
- EU GMP Annex 1 (2022), Manufacture of sterile medicinal products (Health Canada reproduction).
  [canada.ca](https://www.canada.ca/en/health-canada/services/drugs-health-products/compliance-enforcement/good-manufacturing-practices/guidance-documents/gmp-guidelines-annex-1-manufacture-sterile-drugs-0119/production-specific-technologies.html)

Seen only in abstracts or snippets (authors, years and details to verify):

- Utilizing constraint optimization for industrial machine workload balancing. *CP 2021*, LIPIcs 210, 36.
  [Dagstuhl](https://drops.dagstuhl.de/storage/00lipics/lipics-vol210-cp2021/LIPIcs.CP.2021.36/LIPIcs.CP.2021.36.pdf)
- Constraint programming for scheduling a fermentation plant. *Comput. Chem. Eng.* (2026).
  [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0098135426001924)
- Efficient rule-informed production scheduling in pharmaceutical manufacturing. *Comput. Chem. Eng.*
  (2026). [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0098135426002371)
- A constraint programming model for makespan minimisation in batch manufacturing pharmaceutical
  facilities. *Comput. Chem. Eng.* (about 2021).
  [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0098135421003434)
- Optimizing the design of operation of fill-finish facilities using process simulation and scheduling
  tools. [ResearchGate](https://www.researchgate.net/publication/290197566_Optimizing_the_design_of_operation_of_fill-finish_facilities_using_process_simulation_and_scheduling_tools)
- Moniz, S. et al. Discrete-time MILP for multipurpose batch plants (2013) and a solution methodology for
  chemical-pharmaceutical scheduling (2014).
  [INESC TEC](https://repositorio.inesctec.pt/items/7f577770-80d0-4982-b228-e9fcae8e3b25),
  [ULisboa](https://researchportal.ulisboa.pt/en/publications/solution-methodology-for-scheduling-problems-in-batch-plants/)
- Optimal planning and campaign scheduling of biopharmaceutical processes using a continuous-time
  formulation. [ResearchGate](https://www.researchgate.net/publication/301352865_Optimal_planning_and_campaign_scheduling_of_biopharmaceutical_processes_using_a_continuous-time_formulation)
- Analysis of commonly used scheduling models for multistage biopharmaceutical processes.
  [ResearchGate](https://www.researchgate.net/publication/356571856_Analysis_of_commonly_used_scheduling_models_for_multistage_biopharmaceutical_processes)
- Medium term planning of biopharmaceutical manufacture using mathematical programming (Lakhdar et al.).
  [ResearchGate](https://www.researchgate.net/publication/7555318_Medium_Term_Planning_of_Biopharmaceutical_Manufacture_using_Mathematical_Programming)
- MILP for capacitated lot-sizing and scheduling in pharmaceutical manufacturing with sequence-dependent
  cleanings and shelf-life constraints. [Zenodo](https://zenodo.org/records/23817125)
- MILP, CP and a dedicated heuristic for production scheduling in a packaging plant. *Applied Sciences*
  13(10), 6003 (2023). [MDPI](https://www.mdpi.com/2076-3417/13/10/6003)
- Generalized constraint propagation for solving job shop problems with time lags (LAAS, 2010).
  [PDF](https://homepages.laas.fr/lopez/publis/PAPERS/PMS2010-111.pdf)
- Models and strategies for variants of the job shop scheduling problem (Grimes, Hébrard).
  [arXiv](https://arxiv.org/html/1109.5920.pdf)
- A memetic algorithm for the job-shop with time-lags. *Comput. Oper. Res.*
  [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0305054806002930)
- Bayesian dynamic scheduling of multipurpose batch processes under incomplete look-ahead information
  (preprint, 2025). [arXiv](https://arxiv.org/pdf/2512.01093)
- Stability measures for rolling schedules with applications to capacity expansion planning, master
  production scheduling, and lot sizing. [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S030504839700056X)
- New lot-sizing formulations for less nervous production schedules.
  [ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0305054899000763)
- A rolling horizon heuristic for reactive scheduling of batch process operations. *Engineering
  Optimization* 31(6) (1999). [T&F](https://www.tandfonline.com/doi/abs/10.1080/03052159908941396)
- Match-up approaches to a dynamic rescheduling problem.
  [ResearchGate](https://www.researchgate.net/publication/254307689_Match-up_approaches_to_a_dynamic_rescheduling_problem)
- Dealing with disruptions in low-volume manufacturing (CP Optimizer).
  [ScienceDirect](https://www.sciencedirect.com/science/article/pii/S2212827119306444)
- Lauffer, N., Topcu, U. (2019). Human-understandable explanations of infeasibility for
  resource-constrained scheduling problems. [PDF](https://niklaslauffer.github.io/files/explain2019.pdf)
- Finding counterfactual explanations through constraint relaxations. [arXiv](https://arxiv.org/pdf/2204.03429)
- Bottleneck identification in resource-constrained project scheduling via constraint relaxation.
  [arXiv](https://arxiv.org/pdf/2504.07495)
