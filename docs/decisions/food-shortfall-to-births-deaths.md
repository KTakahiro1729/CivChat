# Food supply shortfall shifts births and deaths

対応 PR: #9
Decision: a region's food shortfall `u = max(0, 1 - supply / reference_supply)` (`sectors.shortfall`, from the food `supply` that `sectors.update` already computes, which includes `supply_factors`) changes two rates of the tracked cohort. The reference is the region's unshocked supply at the first year-end update, recorded by `sectors.update` in `w['food_supply_ref']` before the supply factor is applied (year-end is when births and deaths read the shortfall, so an unshocked world's first year-end shortfall is still exactly 0); `shortfall` itself is a pure read and writes nothing. Until a reference is recorded (or if the stored value is not positive), the nominal supply 1.0 (`sectors.NOMINAL_FOOD_SUPPLY`, the supply when output matches capacity) is the reference. This replaces the first-seen-supply reference, under which a shock starting in the first year became its own reference and showed almost no shortfall (review B-14).

- yearly couple birth chance (community.year): `0.18 * (1 - min(0.9, 1.5u))`
- yearly death chance (engine.finish): `p * (1 + 2u)`, still capped at 0.35

- New worlds and new year0 branches get `w['food_pressure']=1`. Old saves are unchanged. Legacy behaviour: there is no environment-variable switch (`CIVCHAT_LEGACY_FOOD` is not read by any code; removed from this guidance, B-17).
- Basis (3 seeds, temporary patch, 10 years, food supply x0.7 via `supply_factors`): cumulative births 192-220 -> 71-104 (minors -40%), cash median unchanged by the births effect. The death side was not visible then because adults were refilled each year; refill is now removed, so it acts.
- Check on the real code (shock x0.7 from year 1, 6 years, seed 40001): births 142 -> 81, deaths 49 -> 79, adults 900 -> 888 (no refill). Legacy flag gives 142/49/900.
- Not used: the basket `unmet` in `real_economy` (a write-only ledger; regions with zero food output are 100% unmet even without a shock).
- Coefficients (1.5 and 2) are design assumptions, not calibrated.

Revisit if: births collapse in regions with a structurally low food supply, or a calibrated demographic table becomes available.
Out of scope: marriage frequency; feedback of fewer births to the economy.
