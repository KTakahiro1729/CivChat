"""Precedent reading for governance votes (A-2, P3).

Design: history package section 3.2 (A-2) and implementation plan
section 1.6 unit P3. governance.vote's score calculation is generalized
from the current one-off precedent effect (a dues rise scores higher
when the institution's latest history row distributed) to reading the
institution's own past motions on the same field and applying a small,
bounded correction. The one-off effect is kept as-is; this module's
correction is added on top of it, so a coefficient of 0 returns exactly
to the pre-P3 (run100_B1) behaviour.

Reading is restricted to the institution's recorded archive
(institution_archives, Q5): precedents are never read from the global
event log, and a world without a recorded archive has no precedents.
The archive is a record-layer vessel, so reading it here is the first
simulation-side read of the record layer; it is a pure function of the
world dict -- no api, no RNG, no events -- and the correction is
deterministic. No new RNG key or domain is introduced (rule 3-C).

The correction: each resolved past motion on the same field is
classified by direction relative to the current motion -- for numeric
fields (dues / join_trust / vote_threshold) the sign of
(value - current value), for categorical fields (mandate / practice)
whether the value is the same. A precedent in the same direction
contributes +1 when it passed and -1 when it was rejected; a precedent
in the opposite direction contributes the reverse; a precedent at the
current value contributes nothing and is not counted. The correction
is coefficient * (sum of contributions / number of contributing
precedents), so its magnitude never exceeds the coefficient.
"""

import history_base
import institution_archives

VERSION = 1
DEFAULT_COEFFICIENT = 0.10
MAX_COEFFICIENT = 0.25
NUMERIC_FIELDS = ('dues', 'join_trust', 'vote_threshold')


# --- flag -----------------------------------------------------------------

def enabled(w):
    return w.get('precedent_version', 0) >= VERSION


def coefficient(w):
    if not enabled(w):
        return 0.0
    return float(w.get('precedent_coefficient', DEFAULT_COEFFICIENT))


def configure(w, on=True, coefficient=None):
    if type(on) is not bool:
        raise ValueError('precedent flag must be a bool')
    if coefficient is not None:
        if type(coefficient) not in (int, float) or isinstance(coefficient, bool):
            raise ValueError('precedent coefficient must be a number')
        if not 0.0 <= float(coefficient) <= MAX_COEFFICIENT:
            raise ValueError(
                f'precedent coefficient must be within 0..{MAX_COEFFICIENT}')
    if on:
        w['precedent_version'] = VERSION
        w['precedent_coefficient'] = (
            DEFAULT_COEFFICIENT if coefficient is None
            else float(coefficient))
    else:
        w.pop('precedent_version', None)
        w.pop('precedent_coefficient', None)


# --- precedent reading ------------------------------------------------------

def _direction(field, value, current):
    if value > current:
        return 1
    if value < current:
        return -1
    return 0


def _same_direction(field, precedent_value, value, current):
    """Whether a precedent moved the field the way `value` would.

    Numeric fields compare the sign of (value - current) for the
    precedent and for the motion under vote; a zero sign on either side
    means no direction and returns None. Categorical fields (mandate /
    practice) have no order: the same direction is the same value.
    """
    if field in NUMERIC_FIELDS:
        motion_dir = _direction(field, value, current)
        precedent_dir = _direction(field, precedent_value, current)
        if motion_dir == 0 or precedent_dir == 0:
            return None
        return precedent_dir == motion_dir
    # Categorical fields follow the same rule as numeric ones: a
    # precedent at the current value (or a motion that does not move
    # the field) has no direction and contributes nothing.
    if precedent_value == current or value == current:
        return None
    return precedent_value == value


def precedents(w, institution_id, field):
    """Resolved past motions on `field` in the institution's archive."""
    entry = institution_archives.for_institution(w, institution_id)
    if entry is None:
        return []
    return [row for row in entry.get('motions', [])
            if row.get('field') == field
            and row.get('status') in ('passed', 'rejected')]


def adjustment(w, institution_id, field, value, current, exclude_mid=None):
    """(correction, refs) for a motion proposing `value` for `field`.

    `current` is the field's current value (governance.settings).
    refs are precedent-type motion refs for every contributing
    precedent, in archive order. Disabled, coefficient 0 in effect
    aside, returns (0.0, []) whenever there is nothing to read; with a
    coefficient of 0 the correction is 0.0 but the refs are still
    returned, so the record of what was read does not depend on the
    coefficient (the trajectory does not depend on the refs: they live
    in the record layer only).
    """
    if not enabled(w):
        return 0.0, []
    total = 0
    count = 0
    refs = []
    for row in precedents(w, institution_id, field):
        mid = row.get('motion_id')
        if mid is None or mid == exclude_mid:
            continue
        same = _same_direction(field, row.get('value'), value, current)
        if same is None:
            continue
        total += 1 if same == (row['status'] == 'passed') else -1
        count += 1
        refs.append(history_base.motion_ref(mid))
    if not count:
        return 0.0, []
    return coefficient(w) * total / count, refs
