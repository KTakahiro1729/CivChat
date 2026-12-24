# Occupation change: industry and income follow, skills stay

- Finding: A-03 of the 2026-12-21 review (occupation change rewrote
  only the occupation name; industry, income and skills stayed as
  they were).
- Decision (2026-12-22): in this scene, income gives priority to
  endogeneity and causal consistency, while skills give priority to
  history and accumulation. This is a local judgement about the
  relative strength of those principles here, not a permanent
  ordering of the principles themselves.

## What happens now

- Industry: `lifecourse.occupation_sweep` recomputes
  `a['industry']` with `sectors.classify` after a change (landed
  earlier, fork PR #69). Industry is derived from the occupation by
  an existing rule, so following the new occupation needs no new
  assumption.
- Income: receipts (`finances.annual_receipts`) move towards the
  median receipts of the other people in the new occupation at the
  same location. The target therefore comes from inside the world;
  there is no designer-written occupation -> income table, and one
  occupation does not mean one income.
  - The move takes `occupation_income_adjust_years` annual steps
    (default 4). The first step is taken at the occupation change
    itself; the remaining steps are taken at the following year
    boundaries. Each step closes `1 / years_remaining` of the
    remaining gap, so with a fixed peer median the receipts reach
    it in exactly that many steps.
  - The peer median is recomputed at each year boundary from the
    people then in the occupation at the person's current location.
    All steps in one sweep read a snapshot taken at the start of
    the sweep, so processing order and occupation changes made
    earlier in the same sweep do not change anyone's target.
  - If there is currently no peer with valid receipts, the
    remaining steps stay pending instead of inventing a target.
    Changing occupation again replaces the pending adjustment with
    one for the newest occupation.
  - Each step is recorded as an `occupation_income_adjustment`
    event with the previous and new receipts, the peer median, the
    peer count and the steps remaining.
  - Expenses are not adjusted. Only the income side was decided
    here.
- Skills: `skills` and the `special` activities stay with the
  person. They are treated as the person's own accumulation. There
  is also no occupation -> skill table to derive replacements
  from: `LIB` (legacy_v4.py) maps activities, not occupations, to
  the skill each activity uses, and `legacy_v4.SPECIAL` maps the
  initial actor ids, not occupations, to special activities.

## Why not the other shapes

1. Keeping income as a purely person-level attribute would leave
   the occupation as a name and an industry label with no economic
   consequence of its own.
2. Copying a prototype person's receipts would invent a mapping
   the rest of the code does not have, and would undo the spread
   that `init_pop.spread` deliberately gives people in the same
   occupation (see background-occupation-mix.md).
3. An explicit occupation -> income table would fix the value of
   an occupation from outside the world, which is what the local
   priority given to endogeneity rules out in this scene.
4. Switching receipts at once to the peer median would erase the
   person's previous position in one step; the annual steps keep
   the transition visible as a transition.
