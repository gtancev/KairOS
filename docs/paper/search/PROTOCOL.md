# Literature search: scheduling of aseptic fill-finish

Run on 2026-12-01. Rerun with `python search.py` (OpenAlex; results grow with the index).

## Question

Is there a published scheduling model for sterile drug product (fill-finish) manufacturing, and does any
model the full chain from thawing to packaging with coupled hold times and storage vessels, or re-plan
from ERP confirmations?

## Sources and queries

OpenAlex (title and abstract, boolean, stemmed), arXiv (abstract), forward citations in OpenAlex.

| Query | Terms | Hits |
|---|---|---|
| Q1 | (fill finish OR aseptic filling OR aseptic processing OR sterile drug product OR parenteral/injectable manufacturing OR lyophilisation OR freeze-drying OR vial filling OR drug product manufacturing) AND (scheduling OR rescheduling OR production planning) | 301 |
| Q2 | (pharmaceutical OR biopharmaceutical) AND (scheduling OR rescheduling OR production planning) AND (hold time OR time lag OR waiting time OR time window OR zero-wait OR storage OR shelf life) | 313 |
| Q3 | (pharmaceutical OR biopharmaceutical) AND (constraint programming OR CP-SAT OR CP Optimizer) AND scheduling | 10 |
| Q4 | (pharmaceutical OR biopharmaceutical OR drug product) AND (rescheduling OR reactive scheduling OR rolling horizon OR online scheduling) | 135 |
| arXiv | (fill finish OR aseptic OR sterile OR lyophilization OR freeze-drying OR drug product) AND (scheduling OR rescheduling) | 4 |
| Citations | works citing Eberle et al. (2016) | 25 |

Q1 to Q3 gave 617 unique records (`hits.json`); Q4 and arXiv are in `hits_extra.json`, the citing works in
`citing_eberle2016.json`.

## Screening

Included: an optimisation or simulation model for scheduling or planning of sterile drug product
manufacturing. Screened by title (all records with "scheduling" or "planning" in the title, excluding
clinical, food and logistics topics) and by abstract where available. Clinical "schedules" (vaccination,
dosing) make up most of the hits.

## Result

Sterile drug product scheduling and analysis:

- Eberle, Capón-García, Sugiyama, Graser, Schmidt, Hungerbühler (2016), *Rigorous approach to scheduling of
  sterile drug product manufacturing*, Comput. Chem. Eng. 94, 221–234 (verified against the full text in
  Eberle's open-access ETH dissertation, 2016, doi:10.3929/ethz-a-010833109, chapter 4): precedence-based MILP
  for the sequence and timing of batches in liquid drug product manufacturing; sequence-dependent setups,
  operation modes (campaigns), weekends, release dates and deadlines, and the sterile holding time of the
  filling equipment (when decontamination is needed); lexicographic objectives (makespan, workload, total
  completion time); materials and storage assumed unlimited; four industrial horizons of up to 38 batches,
  makespan up to 7.9 % shorter than expert schedules. Outlook: models spanning several consecutive stages,
  and uncertainty of material or equipment availability. Precursor: Eberle et al. (2015), ESCAPE, slot-based
  model with holding times and operation modes. Casola, Eberle, Siegmund, Mattern, Sugiyama (2016), ESCAPE:
  state-task network with plant-specific constraints.
- Yabuta, Futamura, Kawasaki, Sugiyama (2020/2021), J. Pharm. Innov. 16(2), 213–225, and ESCAPE (2020):
  integrated design of H2O2 decontamination processes and scheduling for sterile drug product (filling).
- Spindler, Kec, Ley (2021), Comput. Chem. Eng. 152, 107401: lead-time and risk assessment of a sterile drug
  product line by simulation.

Pharmaceutical scheduling with constraint programming: Awad et al. (2022), Comput. Chem. Eng. 156, 107565
(batch facilities, makespan); Balatsos et al. (2026), Comput. Chem. Eng. 214, 109784 (job shop, rules from
site data).

No record found that (a) models the chain from thawing to packaging with several coupled hold times
(thawed substance, dispensing to compounding, bioburden, sterile bulk to end of fill, fill to freeze dryer)
and storage-vessel occupancy, or (b) re-plans from ERP confirmations of executed operations with stability
of published decisions. Rescheduling work in pharmaceutical manufacturing (Q4) concerns other process types.

## Limits

One index (OpenAlex) plus arXiv; abstracts are missing for some records, so screening relied on titles
for those; the three sterile drug product papers above were found that way. Subscription databases
(Scopus, Web of Science) were not searched.
