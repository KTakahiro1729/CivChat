# Experimental endogenous structural evolution

Enable on a **new independent branch**:

```sh
python run.py advance --start year0 --out trial_structure --years 1 --phase off --structural-evolution
python run.py advance --run RESOLVED_SAVE --out trial_structure_late --years 1 --phase off --structural-evolution
```

For a measurement-only control, use `--interaction-metrics` instead of
`--structural-evolution`. It records the same seasonal counts in the checkpoint
without changing legacy dynamics or emitting new stream events. It does not
require the structural reform flag. Since the 2026-12-16 opt-in inventory,
`--interaction-metrics` is enabled by default for a new year0 world (marker
`interaction_metrics_version=1`); `--legacy-run` restores the previous opt-in
behaviour, and existing saves keep their own marker.

A source with pending gates must be resolved before enabling. The flag is persisted as
`structural_evolution_version=1`; an unmodified existing save retains the legacy
rules. The feature uses no additional LLM calls, and can run in either phase.

## Collective phenomena
- The legacy `phenomenon_interaction` event remains a directed first relationship
  record, not a measure of all recurring pair interactions. A new seasonal
  `phenomenon_interaction_summary` and `phenomena.history[].interactions` report
  candidate pairs, raw paired-contact contributions (before the existing strength cap),
  evaluated pairs, first versus recurring relationships, and effect direction.
  A pair is classified as recurring when both related lists already contain the
  other; pre-existing asymmetric ancestry links alone are not counted as recurring.
- The attention index still has 12 places: up to eight strongest, two newest among
  remaining experienced memberships, and two deterministically sampled remaining
  experienced memberships. With fewer than 13 memberships all are retained.
  At any real contact at most six common active topics enter pair comparison;
  four priority slots plus rotating tail slots, not global all-pairs comparisons.
- Positive parent intersection can reinforce an existing compound after four
  seasons, or form a successor when the previous compound is extinct. Actual
  shared membership, existing strength and the original probability remain
  required. An active polarized source may split up to three times with an
  eight-season cooldown, retaining pre-existing origin histories and moving
  members rather than cloning memberships.
- A real institution outcome (transfer or distribution) reinforces only existing
  holders of its linked phenomenon who actually paid/participated. It does not
  create new holders or revive extinct sources.

## Institution evolution
- Generate at most one autonomous motion per group per four seasons; a given
  field cannot be retried for eight seasons. Motions arise from participation,
  funding shortfall, contacts below the trust threshold, changed practices,
  poor realized returns, or contested decisions. Existing voting, validation
  and ledger rules determine the outcome. No proposal has an automatic success.
- A lower-dues alternative group can form when an existing member with trusted
  peer members has evidence of low returns or a recently rejected reform.
  Supporters must afford joining; they leave the parent voluntarily, keeping
  its treasury and their historic contributions intact. At most one active
  alternative per parent, with an eight-season cooldown. Alternatives with
  divergent settings do not automatically merge with their parent.
- Departures retain a temporary reason and period to avoid immediate
  re-enrollment (four seasons for benefit-related/alternative departures,
  two for affordability). Departures are pruned after eight seasons.

## Norm genealogy
- A person can recombine prior composites as well as base norms when confident
  and the two activity sets are genuinely distinct. The resulting identity
  uses a canonical set of up to four base parents, not an unbounded tree of
  syntactically different combinations. The first definition retains its
  direct parent IDs, and later adopters can retain a different stance.
- Stance is the direction of confidence-weighted prior beliefs; equal opposed
  evidence remains unresolved. This is still a numeric practice combination,
  not semantic moral reasoning.
- The default active composite budget is 512, configurable with the existing
  a fixed cap of 512 in `ordinary_innovation.combine_norms` (no cap when structural evolution is off). It is not configurable by environment variable: `CIVCHAT_NORM_COMPOSITE_CAP` is not read by any code (D-05).
  At most one eviction per season; historical definitions are retained in
  `ordinary_norm_archive` to keep parent links interpretable. This bounds
  live computation but does not bound all archived history.

## Limitations
The system does not add new institutional kinds, semantic political ideology,
artistic movements, religion formation, financial markets, scientific theory
competition, or new affective concept types. It is independently mergeable
from the separate affective-concept PR. Rates and thresholds are experiments,
not empirically fitted constants. A one-season comparison does not establish
long-run diversity or stable performance; measure over multi-seed decades.
