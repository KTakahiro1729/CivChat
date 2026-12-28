"""Constraint tools (P7): the F instruments.

Design: history package sections 3-4 (F1 automatic enforcement, F2
discretionary enforcement) and plan section 1.6, unit P7. Tools are
carried as the ADOPT_STANCE content type 'tool': an institution
adopts a catalog tool through a governance motion, and the tool then
constrains the institution's own operation until it is repealed.

The catalog is a closed schema -- that closedness *is* the physical
boundary check (ledger #64). A tool's content is exactly
{'tool': <catalog id>, 'params': {...}}; params must match the
tool's schema (exact key set, values in range). Contents that would
touch the world's laws or external accounts have no way to be
expressed, and contents carrying reserved keys are rejected
explicitly at adoption time.

Catalog:
  motion_fee (F1, automatic): every motion proposed in the
    institution this period charges its proposer a fee, paid to the
    institution's account. The chain runs whether or not the
    proposer can pay; a shortfall is recorded as 'unpaid'.
  review_cycle (F1, automatic): N periods after adoption a repeal
    motion is proposed automatically. This is not auto-expiry (no
    tool expires on its own); a term is a parameter the proposer
    chooses, and it takes effect as an automatic review motion.
  dissonance_fine (F2, discretionary): for each open dissonance in
    the institution, a case opens. The enforcer named at adoption
    decides case by case, and deciding costs the enforcer personally
    (ledger #65): if the enforcer pays the enforcement cost to the
    institution account, the fine is charged to the target; if not,
    the case is declined and stays declined (a tool can go through
    the motions -- that possibility is part of the design, F2 in
    design section 4). Each case is recorded with both parties.

Every enforcement record carries a precedent reference (the adoption
stance, 'stance:{rid}:{version}') and a cause reference (the motion
or dissonance that triggered it), per design section 4.

Review triggers, read from state per institution: enforcement
accumulation (>= the review_enforcement_count convention records),
departure after enforcement (a fined member has since left), open
dissonance, and membership turnover since adoption. When any holds
past the review_cooldown convention, a repeal motion is proposed
(origin 'tool:review').

Conventions (N-6 unit 3, 2026-12-25): the candidate defaults and
triggers in stance_proposals.py (motion_fee amount, its motion
count and window, review_cycle seasons and minimum institution
age) and the review conditions below (REVIEW_ENFORCEMENT_COUNT,
REVIEW_COOLDOWN) are conventions of the world. Their values live
in w['constraint_tools']['conventions'], seeded from the constants
at configure() time with the same values (a state saved before
this unit is filled in with the same values on configure), and
their history is recorded in quasi_parameter_history through
quasi_parameters.REGISTRY. Readers use conventions(w), which
falls back to the constants when the state is absent, so
behaviour is unchanged until a value in the state is changed. No
in-world procedure for changing the values is added in this unit:
the amount and the seasons are already decided per institution by
its adoption vote, and which institution's vote would change the
world-wide defaults and review conditions is a separate design
question. The catalog parameter ranges stay a boundary check, not
a convention: widening them from inside the world would open a
way past the boundary the closed catalog exists to hold.
"""

import dissonance
import governance
import stance_proposals
import stances

VERSION = 1

# Review conditions. These constants are the initial values of
# the world-state conventions (see the module docstring); readers
# use conventions(w), not the constants.
REVIEW_ENFORCEMENT_COUNT = 10
REVIEW_COOLDOWN = 4

RESERVED_KEYS = ('world_law', 'world_laws', 'external', 'external_account',
                 'physics', 'law', 'background')

CATALOG = {
    'motion_fee': {
        'mode': 'automatic',
        'params': {'amount': (1, 1000)},
    },
    'review_cycle': {
        'mode': 'automatic',
        'params': {'seasons': (2, 40)},
    },
    'dissonance_fine': {
        'mode': 'discretionary',
        'params': {'amount': (1, 1000)},
    },
}


def validate_tool(content):
    """Adoption-time boundary check (content only, registry form)."""
    if not isinstance(content, dict) \
            or not {'tool', 'params'} <= set(content) \
            or not set(content) <= {'tool', 'params', 'enforcer'}:
        return False
    if any(key in content for key in RESERVED_KEYS):
        return False
    spec = CATALOG.get(content['tool'])
    if spec is None:
        return False
    params = content['params']
    if not isinstance(params, dict) or set(params) != set(spec['params']):
        return False
    if any(key in params for key in RESERVED_KEYS):
        return False
    for name, (low, high) in spec['params'].items():
        value = params[name]
        if type(value) is not int or not low <= value <= high:
            return False
    if content['tool'] == 'dissonance_fine':
        enforcer = content.get('enforcer')
        # 'enforcer' rides outside params: it names a person, not a
        # quantity, so it is not part of the numeric schema.
        if not isinstance(enforcer, str) or not enforcer:
            return False
    elif 'enforcer' in content:
        return False
    return True


def _register():
    if 'tool' not in stances.CONTENT_TYPES:
        stances.register_type(
            'tool', scope_kinds=('members',), review_trigger='tool_review',
            has_evaluation_axis=False, validate=validate_tool)


_register()


def _convention_defaults():
    out = stance_proposals.tool_convention_defaults()
    out['review_enforcement_count'] = REVIEW_ENFORCEMENT_COUNT
    out['review_cooldown'] = REVIEW_COOLDOWN
    return out


def conventions(w):
    """The tool conventions in force in this world.

    Pure read: the values in w['constraint_tools']['conventions']
    over the initial constants. A world without that state reads
    exactly the constants, so its behaviour is unchanged.
    """
    out = _convention_defaults()
    state = w.get('constraint_tools')
    if isinstance(state, dict):
        stored = state.get('conventions')
        if isinstance(stored, dict):
            for key in out:
                if key in stored:
                    out[key] = stored[key]
    return out


def configure(w, on=True):
    if on:
        w['constraint_tools_version'] = VERSION
        state = w.setdefault('constraint_tools', {
            'version': VERSION, 'enforcements': [], 'cases': [],
            'handled_cases': [], 'seq': 0,
            'adoption_watch': {}})
        stored = state.setdefault('conventions', {})
        for key, value in _convention_defaults().items():
            stored.setdefault(key, value)
    else:
        w.pop('constraint_tools_version', None)


def enabled(w):
    return w.get('constraint_tools_version', 0) >= VERSION \
        and stances.enabled(w)


def _state(w):
    return w['constraint_tools']


def current_tool(w, g):
    stance = stances.current_stance(w, g, 'tool')
    if stance is None:
        return None
    return stance


def _record_enforcement(w, rid, stance, cause_ref, kind, outcome, **extra):
    state = _state(w)
    state['seq'] += 1
    record = {'id': f'enforcement:{state["seq"]}',
              'institution': rid, 'tool': stance['content']['tool'],
              'precedent_ref': f'stance:{rid}:{stance["version"]}',
              'cause_ref': cause_ref, 'kind': kind, 'outcome': outcome,
              'period': w['period'] + 1}
    record.update(extra)
    state['enforcements'].append(record)
    return record


# --- F1: automatic enforcement -------------------------------------------

def _enforce_motion_fee(w, api, rid, g, stance):
    amount = stance['content']['params']['amount']
    period = w['period'] + 1
    made = []
    for idx, motion in enumerate(g.get('motions', [])):
        if motion.get('period') != period:
            continue
        if str(motion.get('origin', '')).startswith('tool:'):
            continue
        cause_ref = f'motion:{rid}:{idx}'
        proposer = motion['actor']
        paid = api.pay(w, proposer, g['account'], amount,
                       '道具による動議手数料')
        made.append(_record_enforcement(
            w, rid, stance, cause_ref, 'automatic',
            'charged' if paid else 'unpaid',
            actor=proposer, amount=amount))
    return made


def _enforce_review_cycle(w, api, rid, g, stance, watch):
    seasons = stance['content']['params']['seasons']
    if w['period'] + 1 - stance['period'] < seasons:
        return []
    if watch.get('cycle_proposed_for') == stance['version']:
        return []
    members = sorted(m for m in g.get('members', [])
                     if w['actors'].get(m, {}).get('alive', True))
    if not members:
        return []
    if governance.propose(w, api, members[0], rid, 'stance',
                           {'action': 'repeal', 'type': 'tool'},
                           'tool:review_cycle'):
        watch['cycle_proposed_for'] = stance['version']
        return [_record_enforcement(
            w, rid, stance, f'stance:{rid}:{stance["version"]}',
            'automatic', 'review_proposed')]
    return []


# --- F2: discretionary enforcement -----------------------------------------

def enforcement_cost(amount):
    return max(1, amount // 10)


def _enforce_dissonance_fine(w, api, rid, g, stance):
    content = stance['content']
    amount = content['params']['amount']
    enforcer = content.get('enforcer')
    state = _state(w)
    made = []
    if enforcer is None or enforcer not in g.get('members', []):
        return made
    for record in dissonance.open_dissonances(w, institution=rid):
        if record['id'] in state['handled_cases']:
            continue
        state['handled_cases'].append(record['id'])
        target = record['actor']
        cost = enforcement_cost(amount)
        paid_cost = api.amount(w, enforcer) >= cost and api.pay(
            w, enforcer, g['account'], cost, '道具の執行費用')
        if paid_cost:
            paid_fine = api.pay(w, target, g['account'], amount,
                                '道具による罰金')
            decision = 'enforced'
            outcome = 'fined' if paid_fine else 'fine_unpaid'
        else:
            decision = 'declined'
            outcome = 'declined'
        state['seq'] += 1
        case = {'id': f'case:{state["seq"]}', 'institution': rid,
                'tool': 'dissonance_fine',
                'precedent_ref': f'stance:{rid}:{stance["version"]}',
                'cause_ref': record['id'], 'target': target,
                'enforcer': enforcer, 'decision': decision,
                'cost_paid': cost if paid_cost else 0,
                'amount': amount, 'period': w['period'] + 1}
        state['cases'].append(case)
        made.append(_record_enforcement(
            w, rid, stance, record['id'], 'discretionary', outcome,
            actor=target, enforcer=enforcer, amount=amount))
    return made


# --- review triggers ---------------------------------------------------------

def review_signals(w, rid, g, stance, watch):
    state = _state(w)
    signals = []
    own = [r for r in state['enforcements'] if r['institution'] == rid]
    if len(own) >= conventions(w)['review_enforcement_count']:
        signals.append('enforcement_accumulation')
    fined = {r['actor'] for r in own if r['outcome'] in ('fined',)}
    members = set(g.get('members', []))
    if any(actor not in members for actor in fined):
        signals.append('departure_after_enforcement')
    if dissonance.open_dissonances(w, institution=rid):
        signals.append('dissonance')
    if watch is not None and set(watch.get('members', [])) != members:
        signals.append('membership_turnover')
    return signals


def _review_sweep(w, api, rid, g, stance, watch):
    signals = review_signals(w, rid, g, stance, watch)
    if not signals:
        return []
    last = watch.get('last_review_period')
    if last is not None and w['period'] + 1 - last \
            < conventions(w)['review_cooldown']:
        return []
    members = sorted(m for m in g.get('members', [])
                     if w['actors'].get(m, {}).get('alive', True))
    if not members:
        return []
    if governance.propose(w, api, members[0], rid, 'stance',
                           {'action': 'repeal', 'type': 'tool'},
                           'tool:review'):
        watch['last_review_period'] = w['period'] + 1
        return [_record_enforcement(
            w, rid, stance, f'stance:{rid}:{stance["version"]}',
            'review', 'review_proposed', signals=signals)]
    return []


# --- season end ----------------------------------------------------------------

def season_end(w, rng, log, api):
    if not enabled(w):
        return {}
    state = _state(w)
    made = []
    for rid in sorted(w.get('institutions', {})):
        g = w['institutions'][rid]
        if g.get('status', 'active') != 'active':
            continue
        stance = current_tool(w, g)
        watch = state['adoption_watch'].get(rid)
        if stance is None:
            state['adoption_watch'].pop(rid, None)
            continue
        ref = f'stance:{rid}:{stance["version"]}'
        if watch is None or watch.get('ref') != ref:
            watch = state['adoption_watch'][rid] = {
                'ref': ref, 'period': stance['period'],
                'members': sorted(g.get('members', [])),
                'last_review_period': None, 'cycle_proposed_for': None}
        tool = stance['content']['tool']
        if tool == 'motion_fee':
            made += _enforce_motion_fee(w, api, rid, g, stance)
        elif tool == 'review_cycle':
            made += _enforce_review_cycle(w, api, rid, g, stance, watch)
        elif tool == 'dissonance_fine':
            made += _enforce_dissonance_fine(w, api, rid, g, stance)
        made += _review_sweep(w, api, rid, g, stance, watch)
        watch['members'] = sorted(g.get('members', []))
    return {'enforcements': len(made)}
