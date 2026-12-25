"""Dissonance detection and recording (P6c).

Design: history package section 4 (B-2) and plan section 1.6, unit
P6c. A precedent (an institution's official stance) does not rewrite
a member's belief, and a member's belief does not rewrite the
precedent. When the two nevertheless imply different predictions for
the same domain, and the stance's implied predictions are doing
measurably worse *on the member's own evidence*, that gap is a
dissonance, and it is recorded as a fact -- not acted on here.

Detection (the stance -> prediction mapping): for a full official
hypothesis stance, the stance-implied prediction for an observation
o is learning.predict(stance_form, o). The member-side prediction is
the member's own active form in the same domain. Errors are the
per-weight mean SSE of each form over the member's own calibration
statistics. Dissonance is detected when the stance form's mean error
exceeds the member form's by more than the relative threshold and
the calibration weight is at least the minimum (DEFAULTS; ledger
#62). Detection is read-only: it never creates a belief store and
never writes to one.

Record: {id, actor, institution, period_first, period_last, count,
stance_ref, stance_form, belief_ref {hyp_id, evidence_refs},
err_member, err_stance, err_diff, stake_weight, stake_member,
status ('open' / 'closed'), resolution (None / 'belief_change' /
'review' / 'exit' / 'death')}. For a closed record, period_last is
the last period the dissonance was actually detected, not the
period it was closed in. Resolution is observed, never evaluated: the
readouts are the resolution breakdown and the median lifetime of
closed dissonances (the half-life observation of design B-2).

Connections (design B-2's destinations):
  * voice -- the connection point to the institution-review side
    (B-1 side A) is recorded in state['connections'] only; no motion
    is proposed from here (the review side is another unit's work).
  * comply / deviate -- P7's enforcement reads open dissonances as
    cases through open_dissonances(); the connection point is
    recorded, the reading itself is P7's.
  * exit -- wired here: the sweep checks membership every season, so
    a member leaving with an open dissonance closes it as 'exit';
    a member who died closes it as 'death' instead, and a dissolved
    institution's open dissonances close as 'review'.

Contract v1 judgment (recorded in the plan, section 4, P6c start
declaration): this record lives in this module's own world state and
only *consumes* existing reference forms; the public surface of
history_base / decision_records / gate_log is untouched, so the
record is not a change to the contract v1 public surface.

Detection conditions (N-6 unit 4, 2026-12-25): rel_theta and
min_weight live in w['dissonance']['params'], seeded from DEFAULTS
at configure() time with the same values (a state saved before
this unit, or one missing a key, is filled in with the same values
on configure), and their history is recorded in
quasi_parameter_history through quasi_parameters.REGISTRY as
'dissonance_params'. No in-world procedure for changing the values
is added in this unit: the two values are the measuring rule for
detection, not a condition of an institution's own behaviour, and
a procedure that let an institution change the rule by vote would
let it remove records about itself by changing the definition.
The ranges checked in configure() (rel_theta at least zero,
min_weight above zero) are a boundary check on values handed in
from outside the world, not a value changeable from inside it.
"""

import math

import learning
import learning_mining
import stances

VERSION = 1

DEFAULTS = {
    'rel_theta': 0.10,
    'min_weight': 3.0,
}

CONNECTIONS = {
    'voice': {'target': 'institution review (B-1 side A)',
              'status': 'connection point recorded only; no motion '
                        'is proposed from dissonance'},
    'comply_deviate': {'target': 'P7 enforcement cases',
                       'status': 'open dissonances are readable via '
                                 'open_dissonances()'},
    'exit': {'target': 'institution membership (lifecourse)',
             'status': 'wired: membership is checked every sweep and '
                       'a departure closes the record as exit '
                       '(a death closes it as death)'},
}


def _validate_param(name, value):
    if name not in DEFAULTS:
        raise ValueError(f'unknown dissonance param: {name!r}')
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise ValueError(f'invalid dissonance param: {name!r}={value!r}')
    if name == 'rel_theta' and value < 0:
        raise ValueError(f'invalid dissonance param: {name!r}={value!r}')
    if name == 'min_weight' and value <= 0:
        raise ValueError(f'invalid dissonance param: {name!r}={value!r}')


def configure(w, on=True, **params):
    if on:
        for name, value in params.items():
            _validate_param(name, value)
        w['dissonance_version'] = VERSION
        state = w.setdefault('dissonance', {
            'version': VERSION, 'params': dict(DEFAULTS),
            'events': [], 'open': {}, 'seq': 0,
            'connections': dict(CONNECTIONS)})
        state_params = state.setdefault('params', dict(DEFAULTS))
        for name, value in DEFAULTS.items():
            state_params.setdefault(name, value)
        for name, value in params.items():
            state_params[name] = value
    else:
        w.pop('dissonance_version', None)


def enabled(w):
    return w.get('dissonance_version', 0) >= VERSION \
        and learning.enabled(w) and stances.enabled(w)


def _state(w):
    return w['dissonance']


def _params(w):
    return _state(w)['params']


# Real adapters by domain, keyed by learning.dkey of the adapter's
# domain_key. The member-side form must be read through the adapter
# the learning side actually uses for the domain: a member with no
# active hypothesis predicts with that adapter's baseline form, not
# with the stance's form. learning_mining imports only learning, so
# importing it here does not create a cycle.
ADAPTERS = {
    learning.dkey(learning_mining.ADAPTER['domain_key']):
        learning_mining.ADAPTER,
}


def _real_adapter(content):
    """The real adapter for the stance's domain, or None when the
    domain has none (the forms then cannot be compared)."""
    if 'domain_key' not in content:
        return None
    return ADAPTERS.get(learning.dkey(content['domain_key']))


def stance_prediction(form, o):
    """The stance -> prediction mapping: a stance's form applied to
    an observation, exactly learning.predict."""
    return learning.predict(tuple(form), o)


def member_errors(store, adapter_key, member_form, stance_form):
    """(err_member, err_stance, weight) as per-weight mean SSE over
    the member's own calibration statistics, or None when the member
    has no usable statistics for the domain."""
    stats = store['calib'].get(adapter_key)
    if stats is None or stats['w'] <= 0:
        return None
    err_member = learning.stats_sse(stats, member_form[0], member_form[1]) \
        / stats['w']
    err_stance = learning.stats_sse(stats, stance_form[0], stance_form[1]) \
        / stats['w']
    return round(err_member, 6), round(err_stance, 6), stats['w']


def _stake(w, store, actor, rid, key):
    stats = store['calib'].get(key)
    weight = stats['w'] if stats is not None else 0.0
    g = w.get('institutions', {}).get(rid, {})
    return round(weight, 6), actor in g.get('members', [])


def detect(w, g, rid, store, actor):
    """One member against one institution's official hypothesis.

    Returns a detection dict or None. Read-only.
    """
    stance = stances.current_stance(w, g, 'hypothesis')
    if stance is None:
        return None
    content = stance['content']
    if 'form' not in content or 'domain_key' not in content:
        return None
    key = learning.dkey(content['domain_key'])
    adapter = _real_adapter(content)
    if adapter is None:
        # No real adapter for this domain: the member's form cannot
        # be determined, so no detection is made for the domain.
        return None
    member_form = learning._active_form(store, adapter, key)
    stance_form = (content['form'][0], content['form'][1])
    if tuple(member_form) == tuple(stance_form):
        return None
    errors = member_errors(store, key, member_form, stance_form)
    if errors is None:
        return None
    err_member, err_stance, weight = errors
    params = _params(w)
    if weight < params['min_weight']:
        return None
    if err_stance - err_member <= params['rel_theta'] * max(err_member, 1e-9):
        return None
    hyp_id = store['active'].get(key)
    stats = store['calib'].get(key)
    stake_weight, stake_member = _stake(w, store, actor, rid, key)
    return {
        'actor': actor, 'institution': rid,
        'stance_ref': f'stance:{rid}:{stance["version"]}',
        'stance_form': list(stance_form),
        'belief_ref': {'hyp_id': hyp_id,
                       'evidence_refs': list(stats['recent_refs'])},
        'err_member': err_member, 'err_stance': err_stance,
        'err_diff': round(err_stance - err_member, 6),
        'stake_weight': stake_weight, 'stake_member': stake_member,
        'domain_key': key,
    }


def _close(state, key, resolution, period):
    record = state['events'][state['open'].pop(key)]
    record['status'] = 'closed'
    record['resolution'] = resolution
    # period_last stays at the last period the dissonance was
    # detected: the closing period is one where detection was
    # already absent, so writing it here would stretch every
    # lifetime by one period (half_life counts period_last -
    # period_first + 1).
    return record


def _is_dead(w, api, actor):
    """Whether the actor's record shows the actor as no longer
    living, following api.live (engine.live) when available."""
    a = w.get('actors', {}).get(actor)
    if a is None:
        return False
    if api is not None and hasattr(api, 'live'):
        return not api.live(a)
    return not a.get('alive', a.get('active', True))


def sweep(w, rng, log, api):
    """One season-end detection pass. Returns (opened, closed)."""
    if not enabled(w):
        return [], []
    state = _state(w)
    period = w['period'] + 1
    opened, closed = [], []
    beliefs = w.get('beliefs', {})
    for rid in sorted(w.get('institutions', {})):
        g = w['institutions'][rid]
        if g.get('status', 'active') != 'active':
            continue
        stance = stances.current_stance(w, g, 'hypothesis')
        for actor in sorted(g.get('members', [])):
            store = beliefs.get(actor)
            if store is None or store.get('holder_kind') != 'person':
                continue
            key = f'{actor}|{rid}'
            detection = detect(w, g, rid, store, actor)
            if detection is not None:
                if key in state['open']:
                    record = state['events'][state['open'][key]]
                    record['period_last'] = period
                    record['count'] += 1
                    for field in ('err_member', 'err_stance', 'err_diff',
                                  'stake_weight'):
                        record[field] = detection[field]
                else:
                    state['seq'] += 1
                    record = dict(detection)
                    record.update({'id': f'dissonance:{state["seq"]}',
                                   'period_first': period,
                                   'period_last': period, 'count': 1,
                                   'status': 'open', 'resolution': None})
                    state['open'][key] = len(state['events'])
                    state['events'].append(record)
                    opened.append(record)
            elif key in state['open']:
                record = state['events'][state['open'][key]]
                if stance is None or record['stance_ref'] != \
                        f'stance:{rid}:{stance["version"]}':
                    closed.append(_close(state, key, 'review', period))
                elif _forms_agree(w, g, store):
                    closed.append(_close(state, key, 'belief_change', period))
                else:
                    # The forms still differ; the member's evidence
                    # stopped supporting the gap (decay / new
                    # outcomes). Recorded separately so the belief
                    # side is not misread as a form change.
                    closed.append(_close(state, key, 'gap_closed', period))
    # Exit: an open record whose actor is no longer a member closes
    # as 'exit' (checked after the main pass so a departure in the
    # same season is not mistaken for a belief change), except that
    # a member who died closes as 'death'. A vanished institution
    # closes its records as 'review', and so does a dissolved one:
    # governance.close leaves a dissolved institution and its
    # members in the world, so without this its open records would
    # never close.
    for key in sorted(state['open']):
        actor, rid = key.split('|', 1)
        g = w.get('institutions', {}).get(rid)
        if g is None or g.get('status', 'active') != 'active':
            closed.append(_close(state, key, 'review', period))
        elif actor not in g.get('members', []):
            if _is_dead(w, api, actor):
                closed.append(_close(state, key, 'death', period))
            else:
                closed.append(_close(state, key, 'exit', period))
    return opened, closed


def _forms_agree(w, g, store):
    stance = stances.current_stance(w, g, 'hypothesis')
    if stance is None or 'form' not in stance['content']:
        return False
    content = stance['content']
    if 'domain_key' not in content:
        return False
    key = learning.dkey(content['domain_key'])
    adapter = _real_adapter(content)
    if adapter is None:
        # No real adapter for this domain: agreement cannot be
        # established, so the forms are not treated as agreeing.
        return False
    member_form = learning._active_form(store, adapter, key)
    return tuple(member_form) == (content['form'][0], content['form'][1])


def open_dissonances(w, institution=None):
    state = w.get('dissonance')
    if state is None:
        return []
    return [state['events'][i] for i in state['open'].values()
            if institution is None
            or state['events'][i]['institution'] == institution]


def resolution_breakdown(w):
    state = w.get('dissonance')
    counts = {'open': 0, 'belief_change': 0, 'review': 0, 'exit': 0,
              'gap_closed': 0, 'death': 0}
    if state is None:
        return counts
    for record in state['events']:
        if record['status'] == 'open':
            counts['open'] += 1
        else:
            counts[record['resolution']] += 1
    return counts


def half_life(w):
    """Median lifetime (periods) of closed dissonances; the
    observation readout of design B-2. None when nothing closed."""
    state = w.get('dissonance')
    if state is None:
        return None
    spans = sorted(r['period_last'] - r['period_first'] + 1
                   for r in state['events'] if r['status'] == 'closed')
    if not spans:
        return None
    mid = len(spans) // 2
    if len(spans) % 2:
        return spans[mid]
    return (spans[mid - 1] + spans[mid]) / 2


def season_end(w, rng, log, api):
    if not enabled(w):
        return {}
    opened, closed = sweep(w, rng, log, api)
    return {'opened': len(opened), 'closed': len(closed),
            'breakdown': resolution_breakdown(w)}
