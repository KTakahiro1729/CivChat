"""Execution cost as in-world gas (N13).

Design: next-package design section 8.5 and plan section 1.7, unit
N13. The complexity of running a procedure is counted as
consumption of in-world resources: the members' time and the
institution's archive capacity.

Metering attaches to basic operations actually performed -- never
to the number of fields a record has, and never to a declared
complexity (ledger #72). One basic operation is one row recorded
this period by the machinery itself:

  * a governance motion proposed this period,
  * a stance version appended this period,
  * an enforcement record written this period (P7),
  * a cross-cutting transition executed this period (N11).

One operation is one gas unit. The in-world consumption is units x
influence, where influence is a quasi-parameter (ledger #73):
registered in the fixed-layer catalog through quasi_parameters
(so its value and changes land in the experiment-condition record,
design 6.1), and mirrored in this module's param_history as an
intervention trace (design 6.6). Influence zero is the control
condition of the separation proposal: the meter records, nothing is
charged, and behaviour is exactly the conventional one.

Charges: the time part is drawn from the institution members'
hours; the archive part accumulates on a per-institution
consumption counter. The machine-side execution budget op_cap is
a metering truncation: when a period's operation count exceeds
op_cap, only op_cap operations are charged, the per-kind charged
counts are the performed counts scaled down proportionally to
op_cap (largest remainder, kinds in OP_KINDS order), and every
charged quantity in the row -- gas, time and archive -- is computed
from those charged counts, so a row never mixes performed and
charged measures. Metering is recorded as truncated
('budget_exceeded') and the world runs on: op_cap limits what is
charged, never which operations the world performs.

Levy vs payment (large-review follow-up, U-46): the per-institution
budget separates the two readings that used to share one field.
'time_charged' is the cumulative gas levied (assessed) in hours;
'time_spent' is the cumulative time actually drawn from members
by begin(). The two differ exactly by the outstanding deficit
plus the sub-hour fraction carry. begin()'s applications are
persisted in the state's 'applied_log' (period, institution,
hours, priority), so the payment side of the record survives in
the world instead of existing only as a return value the caller
dropped.

Archive consumption (U-47/U-48): the archive part is proportional
to influence like the time part -- (charged stance versions +
charged transitions) x influence. It is bounded by a capacity:
the module's own archive_capacity parameter when configured,
otherwise the world's history_archive_capacity (the P4 vessel
bound) when the world carries one. Consumption that would exceed
the capacity is not recorded as used; it accumulates separately
as 'archive_overflow' (the shed excess, P4 semantics), and the
meter row reports both. With no capacity anywhere the vessel is
unbounded and the overflow stays zero.

Collection priority (U-51): outstanding deficits are collected in
a declared, deterministic priority order -- institution id in
sorted order, and within an institution member id in sorted order,
round-robin over the members. That order is the priority rule of
this mechanism (chosen for reproducibility), it is stated here and
recorded in every applied_log entry, not an incidental artefact
of iteration.

Carryover (N13 fix, external audit round 2, finding 1): a
season-end draw alone would never bite, because engine.begin
resets every living actor's hours at the next season boundary,
before any behaviour reads them. The whole-hour charge is
therefore recorded as a per-institution deficit, and begin()
below -- wired into engine.begin immediately after the reset --
draws it from the institution's then-current members, so the
charge bites for exactly one season. Whatever cannot be covered
at that boundary stays in the deficit and carries to later
seasons. The deficit is an obligation in hours, already
converted at charge time; later influence changes do not
rescale it. A dissolved institution's deficit stays on record,
like its budget counters.

A draw never makes hours negative (U-50): a member pays a whole
deficit hour only while their remaining hours are at least one;
a member holding a fractional remainder (e.g. 0.5) pays nothing
and the uncovered deficit carries, instead of the balance being
driven below zero.

Single draw and fraction carryover (external review 2026-12-20,
finding 8): metering no longer draws hours itself -- the deficit
drawn at the next begin is the only draw, and the meter row's
'charged_hours' is that deficit amount, so the record no longer
shows the same hours twice under two names (the old row carried
both 'charged_hours' for the erased season-end draw and
'carried_hours' for the deficit). And the sub-hour fraction of
a period's gas is no longer truncated away each period: it
accumulates in a per-institution fraction carry, so operations
whose gas is below one hour in a single period still charge
once the accumulated fraction reaches a whole hour.

Saved-format migration (large review 2026-12-21, finding 13):
budgets saved before the levy/payment split (U-46) carry a single
'time_spent' field holding the cumulative *levied* gas, and no
'time_charged' field at all. Reading such a budget as if it were
already in the split format would restart the levy at zero and
break the identity charged = spent + outstanding deficit +
fraction carry. _budget() therefore migrates a pre-split budget
on first read: the old field becomes 'time_charged', and the
payment side is reconstructed as the whole hours levied (levy
minus the fraction carry) minus the outstanding deficit -- the
two quantities the old format did record separately, in the
state's 'fraction_carry' and 'deficits'. The presence of
'time_charged' is itself the split-format marker, so the
migration runs exactly once.

Archive capacity shrink (finding 14): the capacity is the bound
on recorded use, so when the capacity in force drops below an
institution's recorded 'archive_used' -- through configure() or
through a smaller world history capacity -- the excess is not
left standing above the bound. It is moved to
'archive_overflow' (the same shed-excess reading meter_period
applies to new consumption), by _enforce_archive_capacity(),
which runs on configure() and at the start of every
meter_period().

Metering scan scope (U-52): the counted sources are append-only
(the design contract of the institution state and of the
enforcement / execution lists), so meter_period counts only the
entries appended since the previous metering, keeping per-source
offsets in the state's 'scan_offsets'. The per-period cost is
proportional to the period's new records, not to the whole
accumulated history. count_operations() below keeps the original
full scan as the reference reading; the two agree on append-only
state, and the incremental path falls back to a full scan of a
source whose length shrank below its recorded offset (history
rewritten rather than appended).
"""

VERSION = 1

OP_KINDS = ('motion', 'stance_version', 'enforcement', 'transition')

# Archive-bearing operation kinds: the ones whose records live in
# the institution archive vessel.
ARCHIVE_KINDS = ('stance_version', 'transition')

# The declared collection priority for outstanding deficits (U-51).
DEFICIT_PRIORITY = 'sorted_institution_then_sorted_member'


def configure(w, on=True, influence=0.0, op_cap=None,
              archive_capacity=None):
    if on:
        state = w.setdefault('execution_gas', {
            'version': VERSION,
            'params': {'influence': 0.0, 'op_cap': None,
                       'archive_capacity': None},
            'param_history': [], 'meters': [], 'budgets': {}})
        w['execution_gas_version'] = VERSION
        params = state['params']
        params.setdefault('archive_capacity', None)
        new = {'influence': influence, 'op_cap': op_cap,
               'archive_capacity': archive_capacity}
        if any(new[k] != params.get(k) for k in new):
            state['param_history'].append({
                'period': w['period'] + 1,
                'before': dict(params),
                'after': new})
            params.update(new)
        # Finding 14: a smaller capacity takes effect on the use
        # already recorded, not only on future consumption.
        _enforce_archive_capacity(
            state, _archive_capacity(w, state['params']))
    else:
        w.pop('execution_gas_version', None)


def enabled(w):
    return w.get('execution_gas_version', 0) >= VERSION


def _state(w):
    return w['execution_gas']


def count_operations(w, rid, g, period):
    """Full-scan reference count of one period's operations."""
    counts = {kind: 0 for kind in OP_KINDS}
    counts['motion'] = sum(1 for m in g.get('motions', [])
                           if m.get('period') == period)
    for chain in (g.get('stances') or {}).values():
        counts['stance_version'] += sum(
            1 for v in chain['versions'] if v['period'] == period)
    tools = w.get('constraint_tools')
    if tools:
        counts['enforcement'] = sum(
            1 for r in tools['enforcements']
            if r['institution'] == rid and r['period'] == period)
    links = w.get('institution_links')
    if links:
        counts['transition'] = sum(
            1 for r in links['executions']
            if r['institution'] == rid and r['period'] == period)
    return counts


def _fingerprint(row):
    import json
    try:
        return json.dumps(row, sort_keys=True, ensure_ascii=False,
                          default=str)
    except (TypeError, ValueError):
        return repr(row)


def _new_slice(rows, offsets, key):
    """Rows appended since the recorded offset for `key`.

    Each offset records the length counted so far and a
    fingerprint of the last counted row. The slice falls back to
    the whole list when the list shrank below the offset or the
    row at the offset no longer matches the fingerprint (the
    list was rewritten or replaced, not appended to), and the
    offset is advanced to the current state either way.
    """
    entry = offsets.get(key)
    if isinstance(entry, dict):
        start = entry.get('n', 0)
        tail = entry.get('tail')
    else:
        start = entry or 0
        tail = None
    if start > len(rows) or (
            start > 0 and tail is not None
            and _fingerprint(rows[start - 1]) != tail):
        start = 0
    offsets[key] = {'n': len(rows),
                    'tail': _fingerprint(rows[-1]) if rows else None}
    return rows[start:]


def _count_operations_incremental(state, w, rid, g, period,
                                  world_new):
    """count_operations over only the entries appended since the
    previous metering (U-52). `world_new` carries the new slices of
    the two world-wide lists, computed once per meter_period call
    (their offsets are shared by every institution)."""
    offsets = state.setdefault('scan_offsets', {}).setdefault(rid, {})
    counts = {kind: 0 for kind in OP_KINDS}
    counts['motion'] = sum(
        1 for m in _new_slice(g.get('motions', []), offsets, 'motions')
        if m.get('period') == period)
    stance_offsets = offsets.setdefault('stances', {})
    for chain_id, chain in (g.get('stances') or {}).items():
        counts['stance_version'] += sum(
            1 for v in _new_slice(chain['versions'], stance_offsets,
                                  chain_id)
            if v['period'] == period)
    counts['enforcement'] = sum(
        1 for r in world_new['enforcement']
        if r['institution'] == rid and r['period'] == period)
    counts['transition'] = sum(
        1 for r in world_new['transition']
        if r['institution'] == rid and r['period'] == period)
    return counts


def _capped_counts(counts, cap):
    """Scale per-kind counts down proportionally to sum to `cap`
    (largest remainder; ties and the remainder walk follow
    OP_KINDS order, so the result is deterministic)."""
    total = sum(counts.values())
    if total <= cap:
        return dict(counts)
    exact = {k: counts[k] * cap / total for k in OP_KINDS}
    charged = {k: int(exact[k]) for k in OP_KINDS}
    remainder = cap - sum(charged.values())
    by_fraction = sorted(
        OP_KINDS, key=lambda k: (-(exact[k] - charged[k]),
                                 OP_KINDS.index(k)))
    for kind in by_fraction[:remainder]:
        charged[kind] += 1
    return charged


def _archive_capacity(w, params):
    if params.get('archive_capacity') is not None:
        return params['archive_capacity']
    return w.get('history_archive_capacity')


def _budget(state, rid):
    budget = state['budgets'].setdefault(rid, {})
    if 'time_charged' not in budget and 'time_spent' in budget:
        # Pre-split saved format (finding 13): the single
        # 'time_spent' field held the cumulative levy. Move it to
        # 'time_charged' and reconstruct the payment side from
        # the quantities the old format recorded separately --
        # whole hours levied are the levy minus the fraction
        # carry, and the part of those not yet drawn is exactly
        # the outstanding deficit.
        levy = budget['time_spent']
        fraction = (state.get('fraction_carry') or {}).get(rid, 0.0)
        deficit = (state.get('deficits') or {}).get(rid, 0)
        budget['time_charged'] = round(levy, 6)
        budget['time_spent'] = round(
            max(levy - fraction - deficit, 0.0), 6)
    budget.setdefault('time_charged', 0.0)
    budget.setdefault('time_spent', 0.0)
    budget.setdefault('archive_used', 0.0)
    budget.setdefault('archive_overflow', 0.0)
    return budget


def _enforce_archive_capacity(state, capacity):
    """Bring every recorded budget back under `capacity`
    (finding 14): use above the bound is shed into
    'archive_overflow', so a capacity shrink applies to existing
    use as well as to new consumption. No-op without a capacity
    or when every budget is already within it."""
    if capacity is None:
        return
    for rid in list(state.get('budgets', {})):
        budget = _budget(state, rid)
        if budget['archive_used'] > capacity:
            excess = round(budget['archive_used'] - capacity, 6)
            budget['archive_used'] = round(capacity, 6)
            budget['archive_overflow'] = round(
                budget['archive_overflow'] + excess, 6)


def meter_period(w, rng, log, api):
    if not enabled(w):
        return {}
    state = _state(w)
    params = state['params']
    influence = params['influence']
    period = w['period'] + 1
    # New slices of the world-wide sources, once for all
    # institutions (their scan offsets are world-level, U-52).
    world_offsets = state.setdefault('scan_offsets', {}) \
        .setdefault('__world__', {})
    tools = w.get('constraint_tools')
    links = w.get('institution_links')
    world_new = {
        'enforcement': _new_slice(
            tools['enforcements'] if tools else [],
            world_offsets, 'enforcements'),
        'transition': _new_slice(
            links['executions'] if links else [],
            world_offsets, 'executions')}
    capacity = _archive_capacity(w, params)
    # Finding 14: the bound in force at this metering applies to
    # use recorded under an earlier, larger capacity as well.
    _enforce_archive_capacity(state, capacity)
    rows = []
    for rid in sorted(w.get('institutions', {})):
        g = w['institutions'][rid]
        counts = _count_operations_incremental(
            state, w, rid, g, period, world_new)
        total = sum(counts.values())
        truncated = params['op_cap'] is not None \
            and total > params['op_cap']
        charged_counts = _capped_counts(counts, params['op_cap']) \
            if truncated else dict(counts)
        charged_total = sum(charged_counts.values())
        gas = round(charged_total * influence, 6)
        budget = _budget(state, rid)
        charged_hours = 0
        archive_charged = 0.0
        archive_overflow = 0.0
        if gas > 0:
            # Time: whole hours are recorded as a deficit and drawn
            # once, by begin() after the next season boundary's
            # hours reset (a draw here would be erased by that
            # reset before any behaviour reads it). The sub-hour
            # fraction carries over per institution instead of
            # being truncated away each period.
            fractions = state.setdefault('fraction_carry', {})
            available = round(fractions.get(rid, 0.0) + gas, 6)
            charged_hours = int(available)
            fractions[rid] = round(available - charged_hours, 6)
            if charged_hours > 0:
                deficits = state.setdefault('deficits', {})
                deficits[rid] = deficits.get(rid, 0) + charged_hours
            # Levy side of the budget (U-46): what was assessed.
            # 'time_spent' is the payment side and moves only in
            # begin(), when hours are actually drawn.
            budget['time_charged'] = round(
                budget['time_charged'] + gas, 6)
            # Archive: proportional to influence (U-47) and bounded
            # by the capacity when one applies (U-48); the excess
            # is shed into archive_overflow, never silently used.
            raw_archive = round(
                sum(charged_counts[k] for k in ARCHIVE_KINDS)
                * influence, 6)
            if capacity is not None:
                remaining = round(capacity - budget['archive_used'], 6)
                archive_charged = min(raw_archive,
                                      max(remaining, 0.0))
                archive_overflow = round(
                    raw_archive - archive_charged, 6)
            else:
                archive_charged = raw_archive
            budget['archive_used'] = round(
                budget['archive_used'] + archive_charged, 6)
            budget['archive_overflow'] = round(
                budget['archive_overflow'] + archive_overflow, 6)
        row = {'institution': rid, 'period': period, 'counts': counts,
               'charged_counts': charged_counts,
               'operations': charged_total, 'gas': gas,
               'charged_hours': charged_hours,
               'archive_charged': archive_charged,
               'archive_overflow': archive_overflow,
               'archive_capacity': capacity,
               'budget_exceeded': truncated}
        state['meters'].append(row)
        rows.append(row)
    return {'meters': rows}


def begin(w):
    """Apply outstanding deficits at the season boundary (N13 fix).

    Called from engine.begin immediately after the hours reset.
    Each institution's recorded deficit is drawn from its current
    living members under the declared priority DEFICIT_PRIORITY
    (institution ids in sorted order; within an institution,
    members in sorted order, round-robin). A member pays a whole
    hour only while their hours are at least one, so a balance
    never goes negative (U-50); what no member can cover stays in
    the deficit and carries to later seasons. Applications are
    persisted in the state's 'applied_log' and in each budget's
    'time_spent' (the payment side, U-46). Creates no state and
    consumes no randomness while no deficit is outstanding -- in
    particular at influence zero, where no deficit is ever
    recorded.
    """
    if not enabled(w):
        return {}
    state = w.get('execution_gas') or {}
    deficits = state.get('deficits')
    if not deficits:
        return {}
    applied = {}
    for rid in sorted(deficits):
        owed = deficits[rid]
        if owed <= 0:
            continue
        g = w.get('institutions', {}).get(rid)
        if g is None:
            continue
        members = sorted(m for m in g.get('members', [])
                         if w['actors'].get(m, {}).get('alive', True))
        paid = 0
        while owed > 0 and members:
            progressed = False
            for member in members:
                if owed <= 0:
                    break
                actor = w['actors'][member]
                if actor.get('hours', 0) >= 1:
                    actor['hours'] -= 1
                    owed -= 1
                    paid += 1
                    progressed = True
            if not progressed:
                break
        if paid:
            applied[rid] = paid
            budget = _budget(state, rid)
            budget['time_spent'] = round(
                budget['time_spent'] + paid, 6)
            state.setdefault('applied_log', []).append({
                'period': w['period'] + 1, 'institution': rid,
                'hours': paid, 'priority': DEFICIT_PRIORITY})
        if owed > 0:
            deficits[rid] = owed
        else:
            del deficits[rid]
    return {'deficits_applied': applied}


def season_end(w, rng, log, api):
    return meter_period(w, rng, log, api)
