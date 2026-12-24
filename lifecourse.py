"""Life-course transitions, reputation and cohorts (P8, C + E).

Design: history package section 3.5; plan section 4 (P8 declaration
2026-12-19 and its hook addendum).

C (transition costs and history): changes of occupation, residence,
membership and faith are recorded on the person, with the cost
actually paid, via record_transition(). The hooks sit at the
existing change sites (community majority and migration,
institutions join/leave, names faith change) and are inert when the
flag is off: no record, no state change, no randomness. On top of
the record, this unit opens the occupation-change path itself:
occupation stops being assignment-only and becomes, rarely and at a
real cost, changeable (section 3.5 C).

E (reputation and inheritance): reputation is a belief about
another person, held on the recognition side as observer -> target
sufficient statistics (count and mean). A parent's reputation
becomes the child's prior initial value at majority, weighted by
the inheritance coefficient (a world parameter, default 0 = no
inheritance, in which case no entries are created at all), and the
prior's weight washes out as evidence about the child accumulates.
Nothing in this unit reads reputation back into decisions
(observation/existence separation); read-back paths are a later
unit's design matter.

Cohorts: a cohort is derived, not labelled -- a group of actors who
share strong recall references to the same events (design 3.5,
section 10-4 reservation: the strength threshold is a designer
default in this unit). recall_sharing() builds the sharing relation
from the world's own decision records and motion refs; cohorts()
and cohort_effect() are pure analysis functions over it.
"""

import math
from collections import Counter
from statistics import median

import sectors

KINDS = ('occupation', 'residence', 'membership', 'faith')

DEFAULTS = {
    # Per eligible adult per year; the pre-registered acceptance band
    # for the measured rate is 0.1%-2.0% per year (plan section 4).
    'occupation_annual_prob': 0.01,
    'occupation_change_cost_cents': 500,
    'occupation_min_age': 20,
    # Annual steps over which receipts move to the median receipts
    # of people already in the new occupation at the same location.
    # The first step is taken at the change itself.
    'occupation_income_adjust_years': 4,
    'reputation_inherit_coef': 0.0,
    'cohort_share_threshold': 2,
}


def configure(w, enabled=False, **params):
    if type(enabled) is not bool:
        raise ValueError('lifecourse_enabled must be a bool')
    unknown = set(params) - set(DEFAULTS)
    if unknown:
        raise ValueError(f'unknown lifecourse params: {sorted(unknown)}')
    years = params.get('occupation_income_adjust_years')
    if years is not None and (type(years) is not int or years < 1):
        raise ValueError(
            'occupation_income_adjust_years must be a positive int')
    w['lifecourse_enabled'] = enabled
    if params:
        w['lifecourse_params'] = dict(params)


def enabled(w):
    return w.get('lifecourse_enabled') is True


def params(w):
    merged = dict(DEFAULTS)
    merged.update(w.get('lifecourse_params', {}))
    return merged


# --- C: transition history -------------------------------------------------

def record_transition(w, actor_id, kind, from_value, to_value,
                      cost_cents=0):
    """Append one transition to the person's life-course history.

    Inert when the flag is off (returns False without touching
    state). The caller performs the change itself; this only
    records it, with the cost that was actually paid.
    """
    if not enabled(w):
        return False
    if kind not in KINDS:
        raise ValueError(f'unknown transition kind: {kind!r}')
    a = w['actors'].get(actor_id)
    if a is None:
        return False
    entry = {'kind': kind, 'from': from_value, 'to': to_value,
             'cost_cents': cost_cents, 'period': w['period'] + 1}
    a.setdefault('transitions', []).append(entry)
    stats = w.setdefault('lifecourse_stats', {})
    by_kind = stats.setdefault('by_kind', {})
    by_kind[kind] = by_kind.get(kind, 0) + 1
    if kind == 'occupation' and from_value is not None:
        by_period = stats.setdefault('occupation_changes', {})
        key = str(w['period'] + 1)
        by_period[key] = by_period.get(key, 0) + 1
    return True


def transitions_of(w, actor_id, kind=None):
    a = w['actors'].get(actor_id) or {}
    rows = a.get('transitions', [])
    if kind is None:
        return list(rows)
    return [row for row in rows if row['kind'] == kind]


# --- C: the occupation-change path -----------------------------------------

def _valid_receipts(actor):
    finances = actor.get('finances')
    if not isinstance(finances, dict):
        return None
    value = finances.get('annual_receipts')
    if type(value) is bool or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return value


def _income_snapshot(w, api):
    """Location, occupation and receipts at the start of a sweep.

    Every income step in the sweep reads this snapshot, so the
    result does not depend on the order in which people are
    processed or on occupation changes made earlier in the sweep.
    """
    snapshot = {}
    for actor_id, actor in w['actors'].items():
        receipts = _valid_receipts(actor)
        if (api.live(actor)
                and actor.get('type') != 'organization'
                and actor.get('location') is not None
                and actor.get('occupation')
                and receipts is not None):
            snapshot[actor_id] = (actor['location'],
                                  actor['occupation'], receipts)
    return snapshot


def _peer_receipts_median(snapshot, actor_id, location, occupation):
    values = [receipts
              for peer_id, (peer_location, peer_occupation, receipts)
              in snapshot.items()
              if peer_id != actor_id
              and peer_location == location
              and peer_occupation == occupation]
    if not values:
        return None, 0
    return median(values), len(values)


def _adjust_income_once(w, actor_id, snapshot, years_remaining, log,
                        occupation=None):
    """Take one annual step towards the peer median receipts.

    The step closes 1/years_remaining of the remaining gap. With a
    fixed peer median this reaches it in exactly years_remaining
    steps; the median itself is recomputed from the world at each
    year boundary. Returns None, leaving the adjustment pending,
    when there is currently no peer to derive a target from.
    """
    actor = w['actors'][actor_id]
    current = _valid_receipts(actor)
    if current is None or years_remaining < 1:
        return None
    occupation = occupation or actor.get('occupation')
    target, peer_count = _peer_receipts_median(
        snapshot, actor_id, actor.get('location'), occupation)
    if target is None:
        return None
    updated = round(current + (target - current) / years_remaining)
    actor['finances']['annual_receipts'] = updated
    result = {
        'actor': actor_id,
        'occupation': occupation,
        'previous_receipts': current,
        'annual_receipts': updated,
        'target_receipts': target,
        'peer_count': peer_count,
        'years_remaining': years_remaining - 1,
    }
    log(w, 'occupation_income_adjustment', **result)
    return result


def _advance_income_adjustments(w, snapshot, log, api):
    """Advance adjustments scheduled by earlier occupation changes."""
    for actor_id in sorted(w['actors']):
        actor = w['actors'][actor_id]
        adjustment = actor.get('occupation_income_adjustment')
        if not isinstance(adjustment, dict):
            continue
        years_remaining = adjustment.get('years_remaining')
        if (not api.live(actor)
                or adjustment.get('occupation') != actor.get('occupation')
                or type(years_remaining) is not int
                or years_remaining < 1):
            actor.pop('occupation_income_adjustment', None)
            continue
        result = _adjust_income_once(
            w, actor_id, snapshot, years_remaining, log)
        if result is None:
            # No peer in the occupation at the current location:
            # keep the remaining steps pending rather than inventing
            # a target or silently abandoning the transition.
            continue
        if result['years_remaining']:
            adjustment['years_remaining'] = result['years_remaining']
            adjustment['last_adjusted_period'] = w['period'] + 1
        else:
            actor.pop('occupation_income_adjustment', None)


def occupation_sweep(w, rng, log, api):
    """Year-boundary occupation changes (rare, costly, paid).

    Eligible adults (age >= occupation_min_age) may move to another
    occupation present at their location, with probability
    occupation_annual_prob per year, paying
    occupation_change_cost_cents to the background; those who cannot
    pay do not change. Randomness uses the dedicated domain
    'lifecourse-occupation-v1' (rule 3-C).

    Receipts then move in occupation_income_adjust_years annual
    steps towards the median receipts of the other people in the
    new occupation at the same location, recomputed at each year
    boundary. Skills and special activities stay with the person.
    """
    if not enabled(w):
        return []
    if (w['period'] + 1) % 4 != 0:
        return []
    p = params(w)
    years = p['occupation_income_adjust_years']
    if type(years) is not int or years < 1:
        raise ValueError(
            'occupation_income_adjust_years must be a positive int')
    # The base rng is seeded by key only, so the stream is keyed per
    # period inside the dedicated domain (the codebase convention);
    # a fixed key would redraw the same actors every year.
    r = rng(w, f'lifecourse-occupation-v1:{w["period"] + 1}')
    actors = w['actors']
    snapshot = _income_snapshot(w, api)
    _advance_income_adjustments(w, snapshot, log, api)
    out = []
    for k in sorted(actors):
        a = actors[k]
        if not api.live(a):
            continue
        if a.get('age', 0) < p['occupation_min_age']:
            continue
        if r.random() >= p['occupation_annual_prob']:
            continue
        targets = sorted({
            b.get('occupation') for b in actors.values()
            if b is not a and api.live(b)
            and b.get('location') == a.get('location')
            and b.get('occupation')
            and b.get('occupation') != a.get('occupation')})
        if not targets:
            continue
        target = r.choice(targets)
        cost = p['occupation_change_cost_cents']
        if cost and not api.pay(w, k, 'BACKGROUND', cost,
                                '職業変更の費用'):
            continue
        old = a.get('occupation')
        a['occupation'] = target
        # Industry is derived from the occupation (sectors.classify,
        # the same derivation sectors.begin uses at first sight);
        # leaving the stored value would keep allocation and sector
        # planning on the old industry after the change (A-03).
        a['industry'] = sectors.classify(a)
        # Income follows the new occupation gradually: the target is
        # the median receipts of the other people in that occupation
        # at this location, derived from inside the world rather
        # than from a designer's occupation -> income table. The
        # first of the annual steps is taken now, from the snapshot
        # taken before this sweep changed anyone's occupation; the
        # rest are scheduled on the person. Skills and special
        # activities stay as they are: they are the person's own
        # accumulation, and no occupation -> skill table exists to
        # derive replacements from (A-03; see
        # docs/decisions/occupation-change-income-skills.md).
        if _valid_receipts(a) is not None:
            adjustment = {
                'occupation': target,
                'years_remaining': years,
                'started_period': w['period'] + 1,
            }
            result = _adjust_income_once(
                w, k, snapshot, years, log, occupation=target)
            if result is not None:
                adjustment['years_remaining'] = result['years_remaining']
                adjustment['last_adjusted_period'] = w['period'] + 1
            if adjustment['years_remaining']:
                a['occupation_income_adjustment'] = adjustment
            else:
                a.pop('occupation_income_adjustment', None)
        else:
            a.pop('occupation_income_adjustment', None)
        record_transition(w, k, 'occupation', old, target, cost)
        log(w, 'occupation_change', actor=k, previous=old,
            occupation=target, cost_cents=cost,
            income_adjust_years=years)
        out.append({'actor': k, 'from': old, 'to': target})
    return out


def season_end(w, rng, log, api):
    return occupation_sweep(w, rng, log, api)


def occupation_change_rate(w, adult_years):
    """Measured occupation-change rate per adult-year, from the
    recorded history (the acceptance measurement of plan 1.6 P8)."""
    stats = w.get('lifecourse_stats', {})
    changes = sum(stats.get('occupation_changes', {}).values())
    if not adult_years:
        return 0.0
    return changes / adult_years


# --- E: reputation adapter and inheritance ---------------------------------

def note_reputation(w, observer, target, value):
    """Record one observation of target by observer (sufficient
    statistics: count and running mean)."""
    if not enabled(w):
        return False
    rep = w.setdefault('reputation', {})
    row = rep.setdefault(observer, {}).setdefault(
        target, {'n': 0, 'mean': 0.0, 'inherited_mean': None,
                 'prior_weight': 0.0})
    row['n'] += 1
    row['mean'] += (value - row['mean']) / row['n']
    return True


def reputation_prior(w, observer, target):
    """The observer's current prior mean for target: the inherited
    prior blended with the observer's own evidence, the prior's
    weight washing out as evidence accumulates. None when the
    observer holds nothing about the target."""
    row = w.get('reputation', {}).get(observer, {}).get(target)
    if row is None:
        return None
    if row['n'] == 0:
        return row['inherited_mean']
    if row['inherited_mean'] is None or not row['prior_weight']:
        return row['mean']
    weight = row['prior_weight']
    return (row['inherited_mean'] * weight
            + row['mean'] * row['n']) / (weight + row['n'])


def inherit_reputation(w, child, parents):
    """At majority: observers who hold a reputation of a parent hold
    a prior for the child, weighted by coefficient x the evidence
    behind the parent's reputation. With coefficient 0 nothing is
    created (the present behaviour, unchanged)."""
    if not enabled(w):
        return 0
    coef = params(w)['reputation_inherit_coef']
    if not coef:
        return 0
    rep = w.get('reputation', {})
    created = 0
    for observer in sorted(rep):
        if observer == child:
            continue
        rows = rep[observer]
        sources = [rows[p] for p in parents if p in rows]
        if not sources:
            continue
        total_n = sum(s['n'] for s in sources)
        if not total_n:
            continue
        mean = sum(s['mean'] * s['n'] for s in sources) / total_n
        rows[child] = {'n': 0, 'mean': 0.0, 'inherited_mean': mean,
                       'prior_weight': coef * total_n}
        created += 1
    return created


# --- E: cohorts from shared recall ------------------------------------------

def recall_sharing(w):
    """actor -> Counter(event target -> recall-reference count),
    derived from the world's decision records: a party to a decision
    whose motion carried recall-type refs shares those references.
    """
    import decision_records
    import history_base
    sharing = {}
    for row in decision_records.records(w):
        refs = [ref for ref in history_base.motion_refs(w, row['motion_id'])
                if ref.get('type') == 'recall']
        if not refs:
            continue
        for party in row['parties']:
            counter = sharing.setdefault(party['actor'], Counter())
            for ref in refs:
                counter[ref['target']] += 1
    return sharing


def shared_strength(counter_a, counter_b):
    return sum(min(n, counter_b.get(target, 0))
               for target, n in counter_a.items())


def cohorts(sharing, threshold=None):
    """Connected groups (size >= 2) whose pairwise sharing strength
    reaches the threshold, as sorted lists of actor ids."""
    if threshold is None:
        threshold = DEFAULTS['cohort_share_threshold']
    actors = sorted(sharing)
    parent = {k: k for k in actors}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for i, a in enumerate(actors):
        for b in actors[i + 1:]:
            if shared_strength(sharing[a], sharing[b]) >= threshold:
                ra, rb = find(a), find(b)
                if ra != rb:
                    parent[rb] = ra
    groups = {}
    for k in actors:
        groups.setdefault(find(k), []).append(k)
    return sorted(sorted(members) for members in groups.values()
                  if len(members) >= 2)


def cohort_effect(birth_years, sharing, threshold=None):
    """Mean sharing strength within same-birth-year pairs minus the
    mean across different-birth-year pairs. Positive when shared
    recall clusters by birth year; the birth-year shuffle control
    (relabel the years, keep the sharing) must make it vanish.
    """
    actors = sorted(k for k in sharing if k in birth_years)
    within, across = [], []
    for i, a in enumerate(actors):
        for b in actors[i + 1:]:
            strength = shared_strength(sharing[a], sharing[b])
            if birth_years[a] == birth_years[b]:
                within.append(strength)
            else:
                across.append(strength)
    if not within or not across:
        return 0.0
    return (sum(within) / len(within)) - (sum(across) / len(across))


def birth_years(w):
    """actor -> birth year, derived from the current period and age
    (analysis-side derivation; the world stores no birth year)."""
    return {k: (w['period'] + 1) - a.get('age', 0)
            for k, a in w['actors'].items()}
