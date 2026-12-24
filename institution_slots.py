"""Institutions as functional slot compositions (N10).

Design: next-package section 8.2 (D1 = B); plan section 4 (N10
declaration, 2026-12-19).

An institution is expressed not by a kind label but by a
combination of six functional slots -- membership, procedure,
resources, records, enforcement, scope -- where Scope (who and
what a decision reaches) is its own slot, set independently of
membership (who belongs). Slot values are named choices with
parameters: the slots are a template distributed as an initial
condition (section 8.2 correction), not a world type, and the
existing KINDS survive as the initial preset library -- standard
combinations a world starts with, from which deviation is the
object of study.

This unit adds the representation layer only. Execution stays on
the existing institutions/governance paths (trajectory equality is
the gate); the vote scoring functions and endogenous motion
generation (the designer's mould (c)/(d)) are explicitly not
opened here (section 8.2).

Inter-institution relations (mutual recognition of authority,
priority in conflicts, effects on exit) cannot be written as slot
values of a single institution, so they live in a separate
relation record (section 8.2). This unit provides the record and
its read/write accessors; wiring relations into behaviour is a
later unit's design matter.

One wiring exception: recording a 'recognizes' relation also
records the act in the econ record layer (design 6.6) when that
layer is on -- institution A classifying institution B as a
recognized authority is an institution-side classification act.
The relation record itself is unchanged by the wiring.
"""

from copy import deepcopy

import econ_records

SLOTS = ('membership', 'procedure', 'resources', 'records',
         'enforcement', 'scope')

SCOPE_KINDS = ('members', 'site', 'all')

RELATION_KINDS = ('recognizes', 'priority', 'exit_effect')

# The initial preset library: the existing KINDS, re-expressed as
# slot combinations. dues_required mirrors the founding rule in
# institutions.found (a pool kind may not be founded with zero
# dues); the preference key mirrors governance.preference.
_PRESETS = {
    'mutual_aid': {
        'membership': {'choice': 'trust_or_solidarity', 'params': {}},
        'procedure': {'choice': 'governance_vote', 'params': {}},
        'resources': {'choice': 'pool_and_distribute_aid',
                      'params': {'dues_required': True,
                                 'preference_key': 'aid'}},
        'records': {'choice': 'archive', 'params': {}},
        'enforcement': {'choice': 'exclusion_after_arrears',
                        'params': {}},
        'scope': {'kind': 'members'},
    },
    'knowledge_commons': {
        'membership': {'choice': 'trust', 'params': {}},
        'procedure': {'choice': 'governance_vote', 'params': {}},
        'resources': {'choice': 'share_knowledge_objects',
                      'params': {'dues_required': False,
                                 'preference_key': 'learn'}},
        'records': {'choice': 'archive', 'params': {}},
        'enforcement': {'choice': 'exclusion_after_arrears',
                        'params': {}},
        'scope': {'kind': 'members'},
    },
    'open_license': {
        'membership': {'choice': 'trust', 'params': {}},
        'procedure': {'choice': 'governance_vote', 'params': {}},
        'resources': {'choice': 'license_objects',
                      'params': {'dues_required': False,
                                 'preference_key': 'learn'}},
        'records': {'choice': 'archive', 'params': {}},
        'enforcement': {'choice': 'exclusion_after_arrears',
                        'params': {}},
        'scope': {'kind': 'members'},
    },
    'research_pool': {
        'membership': {'choice': 'trust', 'params': {}},
        'procedure': {'choice': 'governance_vote', 'params': {}},
        'resources': {'choice': 'pool_and_fund_research',
                      'params': {'dues_required': True,
                                 'preference_key': 'research'}},
        'records': {'choice': 'archive', 'params': {}},
        'enforcement': {'choice': 'exclusion_after_arrears',
                        'params': {}},
        'scope': {'kind': 'members'},
    },
    'practice_network': {
        'membership': {'choice': 'trust', 'params': {}},
        'procedure': {'choice': 'governance_vote', 'params': {}},
        'resources': {'choice': 'shared_practice',
                      'params': {'dues_required': False,
                                 'preference_key': 'practice'}},
        'records': {'choice': 'archive', 'params': {}},
        'enforcement': {'choice': 'exclusion_after_arrears',
                        'params': {}},
        'scope': {'kind': 'members'},
    },
}


def configure(w, enabled=False):
    if type(enabled) is not bool:
        raise ValueError('institution_slots_enabled must be a bool')
    w['institution_slots_enabled'] = enabled


def enabled(w):
    return w.get('institution_slots_enabled') is True


def preset_names():
    return sorted(_PRESETS)


def preset(kind):
    """The preset library entry for an existing kind, as a fresh
    slot-composition dict (deep-copied one level per slot)."""
    if kind not in _PRESETS:
        raise ValueError(f'unknown preset kind: {kind!r}')
    return {slot: {'choice': row['choice'], 'params': dict(row['params'])}
            if slot != 'scope' else dict(row)
            for slot, row in _PRESETS[kind].items()}


def validate(expression):
    """Shape-check a slot composition. Scope is a slot of its own
    and is validated independently of membership."""
    if not isinstance(expression, dict):
        return False
    if set(expression) != set(SLOTS):
        return False
    for slot in SLOTS:
        row = expression[slot]
        if slot == 'scope':
            if not isinstance(row, dict) \
                    or row.get('kind') not in SCOPE_KINDS:
                return False
            continue
        if not isinstance(row, dict):
            return False
        if type(row.get('choice')) is not str or not row['choice']:
            return False
        if not isinstance(row.get('params', {}), dict):
            return False
    return True


def legacy_view(expression):
    """The attributes the existing execution paths read, derived
    from a slot composition: whether founding requires dues, and
    the preference key members judge the institution by. For a
    preset this must reproduce the kind's current behaviour (the
    N10 trajectory-equality gate, at the representation level)."""
    resources = expression['resources']
    return {
        'dues_required': bool(
            resources['params'].get('dues_required', False)),
        'preference_key': resources['params'].get('preference_key'),
    }


def describe(w, g):
    """The slot expression of an existing institution: its preset,
    with the practice parameter filled in for practice networks.
    Pure derivation; stores nothing."""
    expression = preset(g['kind'])
    if g['kind'] == 'practice_network':
        expression['resources']['params']['practice'] = g.get('practice')
    return expression


# --- inter-institution relations (separate record, section 8.2) --------------

def record_relation(w, a, b, kind, note=''):
    if not enabled(w):
        return False
    if kind not in RELATION_KINDS:
        raise ValueError(f'unknown relation kind: {kind!r}')
    if a not in w.get('institutions', {}) \
            or b not in w.get('institutions', {}):
        return False
    w.setdefault('institution_relations', []).append(
        {'a': a, 'b': b, 'kind': kind, 'note': note,
         'period': w['period'] + 1})
    if kind == 'recognizes' and econ_records.enabled(w):
        econ_records.record_classification_act(
            w, 'institution', b, 'relation', 'recognizes', a,
            'institution', [], w['period'] + 1)
    return True


def relations(w, institution=None):
    # Deep copies: returning the stored row dicts would let a caller
    # rewrite the recorded relations (and desync them from the econ
    # record of the same act) by mutating a row (U-44).
    rows = w.get('institution_relations', [])
    if institution is None:
        return deepcopy(rows)
    return [deepcopy(row) for row in rows
            if row['a'] == institution or row['b'] == institution]
