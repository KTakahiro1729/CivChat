"""Emotion trait evolution (P9): inheritance with copy error, contact
transmission with a transmission bias, official emotion profiles as
stances, and hybridization from co-occurring emotions.

Design: history package section 5 and plan section 1.6, unit P9. The
stage-0 record (emotion_traits, P1b) stays read-only data; this module
keeps the *evolving* per-bearer rows on its own state:

    w['emotion_evolution'] = {
        'version': 1,
        'params': {copy_error_rate, transmission_rate, hybrid_rate,
                   profile_distance_theta, profile_review_cooldown},
        'traits': {actor: {'m1': {label: tendency},
                           'm2': {label: [dim, ...]},
                           'extra_labels': [child label, ...],
                           'inherited_from': [parent, ...] or None,
                           'transmissions_sent': int,
                           'assigned_period': int}},
        'children': {label: {'parents': [label, label],
                             'bearer': actor,
                             'vector': [dim, ...],
                             'born_period': int}},
        'novel': {key: {'label': label, 'value': float,
                        'bearers': [actor, ...]}},
        'profile_watch': {group: {'stance_ref': str,
                                  'members': [actor, ...],
                                  'streak': int,
                                  'last_review_period': int}},
        'stats': {'inheritances': int, 'transmissions': int,
                  'hybrids': int, 'lost': [row, ...],
                  'lost_seen': [actor, ...],
                  'divergence': [{'period': p, 'value': float or None}, ...]},
    }

Sub-stages (plan 1.6 P9):
  9a inheritance + copy error. The inheritance point is majority: an
     actor who carries 'parents' (set by community.year at majority)
     and has no trait row yet receives one at the season-end sweep.
     Each element (one M1 label, one M2 dimension of one label) is
     taken from one of the two parents by discrete recombination;
     with probability copy_error_rate the element is then perturbed
     (a copy error). Elements created by a copy error are tracked as
     novel elements with their living bearers, so 9a's loss rule
     (below) can see them.
  9b contact. Co-located living adults exchange single M1 elements.
     The sender is drawn with weight (1 + memberships) *
     (1 + transmissions sent): commitment and experience, nothing
     else (assumption #60). Receivers are processed in a fresh
     random order each season, while updates remain asynchronous:
     a trait received earlier in the sweep can be sent on later in
     the same sweep. Both stats['transmissions'] and each sender's
     transmissions_sent count transmission attempts, including
     attempts that leave the receiver's value unchanged; neither is
     a count of realized trait changes. transmission_sweep(
     shuffle=True) is the drift control: receivers draw senders
     from *other* locations, so a divergence that only appears
     without the shuffle is structure, not drift. divergence() is
     the observation readout.
  9c official profile. The ADOPT_STANCE content type
     'emotion_profile' is registered with has_evaluation_axis=False:
     the type carries no notion of a prediction coming true, by
     construction (plan 5.1 authority rule). Its review trigger is
     'profile_distance': the distance between the members' trait
     distribution and the official profile, membership turnover, and
     (connection point only, not wired here) emotion bias in decision
     records. A repeal motion is proposed when the distance stays
     above the threshold for two consecutive sweeps, or after one
     such sweep when the membership has also turned over since the
     stance was first watched (or last reviewed). Turnover by
     itself, with the profile still matching, proposes nothing.
  9d hybridization. A child label is born only from a pair of
     emotions that actually co-occurred in one bearer's records in
     one period. The child's M2 vector is a discrete recombination of
     the parents' vectors (element-wise choice); blend_child() keeps
     the arithmetic blend as a variant but the default path never
     uses it. A child belongs to its bearer's vocabulary only
     (assumption #61). Declared registration scope (H5): the child
     *label and its canonical vector* are registered once,
     world-wide, in state['children'] -- the first bearer to form a
     given label pair (actors are swept in ID order) is recorded as
     its bearer and later bearers do not re-register it. What is
     personal is the vocabulary membership (extra_labels on each
     bearer's own row), not the label's existence or vector.

Loss (P4 policy, reused): when a bearer dies, novel elements whose
only living bearer was the deceased are recorded in stats['lost']
(the trait.lost analogue); nothing is emitted as an event. The
novel ledger is kept in step with the trait rows themselves:
inheritance registers a child who carries a parent's novel value
(with or without a copy error), transmission removes the receiver
from the ledger of the value it overwrote and adds it to the
ledger of the value it received, and the loss sweep reconciles
each entry's bearers against the current rows before deciding.
A novel element is identified at the same precision as the trait
values themselves (6 places), and each element is recorded lost
at most once, however many of its bearers die in the same sweep.

Defaults are all zero rates: with the flag on and default parameters
nothing transmits, hybridizes or copy-errors, so behaviour matches
the flag-off trajectory apart from this module's own bookkeeping.
With the flag off the module never runs and creates no world keys.

Run-level shuffle control (P10 baseline): configure(...,
transmission_shuffle=True) stores w['emotion_transmission_shuffle']
and season_end then runs every transmission sweep with shuffle=True.
The switch lives in the world state, so it is part of the recorded
experiment conditions and survives continuation segments without
re-configuration. Without the switch the key is absent and every
sweep runs unshuffled, exactly as before (assumption #77).

M1 readout connection (2026-12-20): configure(...,
m1_readout=True) stores w['emotion_m1_readout'] and
emotions.observe() then reads the bearer's evolved M1 row back
through m1_tendencies() below, using it as the draw tendencies
instead of the seed/preference re-derivation. The readout is the
row itself: the preference group multiplier of the derivation is
NOT applied a second time (assumption #79). A bearer with no trait
row falls back to the conventional derivation, and observe() never
creates a row (assumption #80). The switch lives in the world
state, in the same manner as the shuffle switch: without the key
the readout does not exist, observe() never calls m1_tendencies(),
and no RNG is consumed by the connection either way.

M2 readout connection (2026-12-20): configure(...,
m2_readout=True) stores w['emotion_m2_readout'] and
affect_dynamics.ingest() then reads the bearer's evolved M2 row
back through m2_vector() below, using it as the base coefficient
vector instead of the species VECTORS entry. The readout is the
row itself as the base: the affective_culture concept correction,
when the row carries a concept, is applied on top of the readout
base exactly as it was applied on top of the species vector
(assumption #81). A bearer with no trait row, a label the row does
not carry, or a row vector whose length differs from DIMS falls
back to the species vector, and ingest() never creates a row
(assumption #82). The switch lives in the world state, in the
same manner as the M1 readout switch: without the key the readout
does not exist, ingest() never calls m2_vector(), and no RNG is
consumed by the connection either way.

Category competition (N-1): configure(...,
category_competition=True) stores w['emotion_category_competition']
and season_end then runs competition_sweep() after the transmission
sweep: within each bearer, two M1 categories compete and tendency
moves from the lower to the higher, conserving the bearer's total.
The switch is an experiment variable (plan 3.9 species (i)): with it
absent the sweep never runs and no RNG is consumed, and the rate
parameter competition_rate is a world parameter (species (iv)),
defaulting to zero. The switch lives in the world state, in the
same manner as the readout switches, so continuation segments keep
the mode without re-configuration.
"""

from copy import deepcopy
import math

import affect_dynamics as dynamics
import emotion_traits
import emotions
import stances

VERSION = 1

DEFAULT_PARAMS = {
    'copy_error_rate': 0.0,
    'transmission_rate': 0.0,
    'hybrid_rate': 0.0,
    'profile_distance_theta': 0.25,
    'profile_review_cooldown': 4,
}

_EPS = 1e-9

# Params added after the original state shape was fixed. They are
# accepted by configure() and read with their default when absent,
# but they are NOT part of DEFAULT_PARAMS: storing a new key in the
# params dict (or in stats) of every configured world would change
# the recorded trajectory of worlds that never use the new feature.
_EXTRA_PARAMS = {'competition_rate': 0.0}


def enabled(w):
    return w.get('emotion_evolution_version', 0) >= VERSION


def configure(w, on=True, transmission_shuffle=False, m1_readout=False,
              m2_readout=False, category_competition=False, **params):
    if on:
        w['emotion_evolution_version'] = VERSION
        if transmission_shuffle:
            w['emotion_transmission_shuffle'] = True
        else:
            w.pop('emotion_transmission_shuffle', None)
        if m1_readout:
            w['emotion_m1_readout'] = True
        else:
            w.pop('emotion_m1_readout', None)
        if m2_readout:
            w['emotion_m2_readout'] = True
        else:
            w.pop('emotion_m2_readout', None)
        if category_competition:
            w['emotion_category_competition'] = True
        else:
            w.pop('emotion_category_competition', None)
        state = w.setdefault('emotion_evolution', {
            'version': VERSION, 'params': dict(DEFAULT_PARAMS),
            'traits': {}, 'children': {}, 'novel': {},
            'profile_watch': {},
            'stats': {'inheritances': 0, 'transmissions': 0,
                      'hybrids': 0, 'lost': [], 'lost_seen': [],
                      'divergence': []}})
        for name, value in params.items():
            if name not in DEFAULT_PARAMS and name not in _EXTRA_PARAMS:
                raise ValueError(f'unknown emotion evolution param: {name!r}')
            state['params'][name] = value
    else:
        w.pop('emotion_evolution_version', None)
        w.pop('emotion_transmission_shuffle', None)
        w.pop('emotion_m1_readout', None)
        w.pop('emotion_m2_readout', None)
        w.pop('emotion_category_competition', None)


def _state(w):
    return w['emotion_evolution']


def _params(w):
    return _state(w)['params']


# --- stance content type: official emotion profile (9c) ---------------------

def validate_profile(content):
    """Stance content validation (content only, the registry's form).

    Profiles range over the common vocabulary only: hybrid child
    labels are a bearer's personal vocabulary (assumption #61) and
    cannot be the object of an official profile.
    """
    if not isinstance(content, dict) or set(content) != {'profile'}:
        return False
    profile = content['profile']
    if not isinstance(profile, dict) or not profile:
        return False
    known = set(emotions.ALL)
    for label, target in profile.items():
        if label not in known:
            return False
        if not isinstance(target, (int, float)) or not 0.0 <= target <= 1.0:
            return False
    return True


def register_profile_type():
    if 'emotion_profile' not in stances.CONTENT_TYPES:
        stances.register_type(
            'emotion_profile', scope_kinds=('members',),
            review_trigger='profile_distance', has_evaluation_axis=False,
            validate=validate_profile)


register_profile_type()


# --- trait rows ---------------------------------------------------------------

def base_row(w, actor_id, rng):
    """A bearer's starting row: M1 from the stage-0 derivation, M2
    from the species vectors. Pure derivation, no world writes."""
    actor = w['actors'].get(actor_id) or {}
    m1 = emotion_traits.individual_traits(
        w['seed'], actor_id, rng, actor.get('preferences'))
    m2 = {label: list(dynamics.VECTORS[label]) for label in emotions.ALL}
    return {'m1': m1, 'm2': m2, 'extra_labels': [],
            'inherited_from': None, 'transmissions_sent': 0,
            'assigned_period': w['period'] + 1}


def ensure_row(w, actor_id, rng):
    traits = _state(w)['traits']
    row = traits.get(actor_id)
    if row is None:
        row = traits[actor_id] = base_row(w, actor_id, rng)
    return row


def m1_readout_enabled(w):
    """The readout switch is on in this world (and evolution is)."""
    return enabled(w) and bool(w.get('emotion_m1_readout'))


def m1_tendencies(w, actor_id):
    """The bearer's evolved M1 row as draw tendencies (pure readout).

    Returns a new dict over the emotions.ALL labels present in the
    row's 'm1', or None when the module is not enabled in this world
    or the bearer has no trait row. The values are the row itself:
    no preference group multiplier is applied on top (the row's
    starting values already carry the derivation's multiplier, and
    inherited rows are recombinations of such values; assumption
    #79). Labels missing from the row are absent from the result,
    so the caller keeps its conventionally derived value for them
    (assumption #80). This function consumes no RNG, writes nothing
    to the world and never creates a row.
    """
    if not enabled(w):
        return None
    row = _state(w)['traits'].get(actor_id)
    if row is None:
        return None
    m1 = row.get('m1') or {}
    tendencies = {label: m1[label] for label in emotions.ALL if label in m1}
    # Hybrid child labels in the bearer's personal vocabulary carry
    # no M1 entry of their own; their tendency is the mean of their
    # parent labels' tendencies in the same row, so the readout
    # covers them and emotions.observe() can draw them.
    for label, parents in personal_labels(w, actor_id):
        if parents and all(p in tendencies for p in parents):
            tendencies[label] = sum(tendencies[p] for p in parents) / len(parents)
    return tendencies


def personal_labels(w, actor_id):
    """The bearer's hybrid child labels as [(label, parent labels)].

    Pure readout in the same manner as m1_tendencies(): no RNG, no
    world writes, no row creation. Only labels registered in
    state['children'] are returned, in the row's extra_labels order;
    a bearer without a trait row (or a world without the module)
    returns an empty list.
    """
    if not enabled(w):
        return []
    state = _state(w)
    row = state['traits'].get(actor_id)
    if row is None:
        return []
    children = state.get('children') or {}
    return [(label, list(children[label].get('parents', [])))
            for label in row.get('extra_labels', []) if label in children]


def m2_readout_enabled(w):
    """The M2 readout switch is on in this world (and evolution is)."""
    return enabled(w) and bool(w.get('emotion_m2_readout'))


def m2_vector(w, actor_id, label):
    """The bearer's evolved M2 vector for one label (pure readout).

    Returns the row's vector for the label as a new tuple, or None
    when the module is not enabled in this world, the bearer has no
    trait row, the row does not carry the label, or the stored
    vector is malformed (wrong length, or an element that is
    not a finite number in [-1, 1]). The vector
    is the base coefficient itself: the caller applies the
    affective_culture concept correction on top of it exactly as
    it did on top of the species vector (assumption #81), and a
    None result keeps the species vector (assumption #82). Labels
    are not restricted to emotions.ALL: a hybrid child label the
    row carries in 'm2' is read the same way. This function
    consumes no RNG, writes nothing to the world and never creates
    a row.
    """
    if not enabled(w):
        return None
    row = _state(w)['traits'].get(actor_id)
    if row is None:
        return None
    vector = (row.get('m2') or {}).get(label)
    if not isinstance(vector, (list, tuple)) \
            or len(vector) != len(dynamics.DIMS) \
            or any(type(x) not in (int, float) or not math.isfinite(x)
                   or not -1.0 <= x <= 1.0 for x in vector):
        # Finding 94: length alone does not make a stored vector
        # usable. Strings would fail in ingest's arithmetic and
        # NaN/infinity or out-of-range values would distort the
        # affect state; treat all of them as malformed so the
        # caller keeps the species vector.
        return None
    return tuple(vector)


def _novel_key(label, value):
    # Identification precision matches the trait values themselves
    # (M1 values are stored rounded to 6 places): two values that
    # differ at the 6th place are different novel elements.
    return f'{label}@{value:.6f}'


def _register_novel(w, label, value, bearer):
    novel = _state(w)['novel']
    key = _novel_key(label, value)
    entry = novel.get(key)
    if entry is None:
        entry = novel[key] = {'label': label, 'value': round(value, 6),
                              'bearers': []}
    if bearer not in entry['bearers']:
        entry['bearers'].append(bearer)
    # A bearer joining after a recorded loss is a reappearance: the
    # next disappearance is a new loss, not the one already in
    # stats['lost'] (review 22).
    if entry.get('lost_recorded'):
        entry['lost_recorded'] = False


def _deregister_novel(w, label, value, bearer):
    """Remove a bearer from a novel element's ledger (the element
    itself stays registered, so the loss sweep can still see that
    it existed and record its loss once no holder remains)."""
    entry = _state(w)['novel'].get(_novel_key(label, value))
    if entry is not None and bearer in entry['bearers']:
        entry['bearers'].remove(bearer)
        # Remember the last holder to leave, so the loss sweep can
        # still attribute (and record) the loss when the element was
        # overwritten away rather than its holder dying (review 21).
        entry['last_bearer'] = bearer


def _clamp01(x):
    return max(0.0, min(1.0, x))


def _clamp11(x):
    return max(-1.0, min(1.0, x))


# --- 9a: inheritance ----------------------------------------------------------

def inherit_row(w, child_id, rng):
    """Build a child's row from the parents recorded on the actor.

    Element-wise discrete recombination: every M1 label and every M2
    dimension independently comes from one of the two parents. A copy
    error then perturbs the element with probability
    copy_error_rate; perturbed M1 elements are registered as novel.
    The RNG stream is dedicated per child (assumption: lineage
    streams are separated by the stream key).
    """
    state = _state(w)
    params = _params(w)
    actor = w['actors'][child_id]
    parents = [p for p in actor.get('parents', []) if p in w['actors']]
    if not parents:
        return ensure_row(w, child_id, rng)
    r = rng(w, f'emotion-evolution:inherit:{child_id}')
    # Read the parents without creating their rows: ensure_row here
    # would freeze a parent's derived tendencies into a stored row at
    # this moment (C-14), so a parent who never otherwise gains a row
    # keeps being re-derived.  base_row is the same pure derivation
    # ensure_row stores, so the child's values are unchanged.
    traits = state['traits']
    parent_rows = [traits[p] if p in traits else base_row(w, p, rng)
                   for p in parents]
    rate = params['copy_error_rate']
    m1 = {}
    for label in emotions.ALL:
        source = parent_rows[r.randrange(len(parent_rows))]
        value = source['m1'][label]
        errored = False
        if rate > 0.0 and r.random() < rate:
            value = _clamp01(value + r.uniform(-0.1, 0.1))
            errored = True
        value = round(value, 6)
        m1[label] = value
        # A copy error creates a novel element; carrying a parent's
        # novel value unchanged makes the child one of its bearers
        # too. Either way the child joins the element's ledger, so
        # the element is not recorded lost while the child holds it.
        if errored or _novel_key(label, value) in state['novel']:
            _register_novel(w, label, value, child_id)
    m2 = {}
    labels = list(emotions.ALL)
    # Hybrid labels are inherited from BOTH parents (union, in
    # parent order): taking them from the first parent only would
    # make the child's vocabulary depend on the parents' listing
    # order, which carries no meaning (H10).
    for prow in parent_rows:
        for extra in prow.get('extra_labels', []):
            if extra in state['children'] and extra not in labels:
                labels.append(extra)
    for label in labels:
        vector = []
        for dim in range(len(dynamics.DIMS)):
            source = parent_rows[r.randrange(len(parent_rows))]
            if label in source['m2']:
                value = source['m2'][label][dim]
            elif label in dynamics.VECTORS:
                value = dynamics.VECTORS[label][dim]
            else:
                # Hybrid child label: no species vector exists. The
                # canonical vector is the one registered at birth
                # (state['children']); labels reaches this branch only
                # for extras registered there.
                value = state['children'][label]['vector'][dim]
            if rate > 0.0 and r.random() < rate:
                value = _clamp11(value + r.uniform(-0.05, 0.05))
            vector.append(round(value, 6))
        m2[label] = vector
    inherited_extras = []
    for prow in parent_rows:
        for extra in prow.get('extra_labels', []):
            if extra not in inherited_extras:
                inherited_extras.append(extra)
    row = {'m1': m1, 'm2': m2,
           'extra_labels': inherited_extras,
           'inherited_from': list(actor.get('parents', [])),
           'transmissions_sent': 0, 'assigned_period': w['period'] + 1}
    state['traits'][child_id] = row
    state['stats']['inheritances'] += 1
    return row


def inheritance_sweep(w, rng, log, api):
    state = _state(w)
    assigned = []
    for actor_id in sorted(w['actors']):
        actor = w['actors'][actor_id]
        if actor.get('type') != 'person' or not actor.get('alive', True):
            continue
        if actor_id in state['traits']:
            continue
        if actor.get('parents'):
            inherit_row(w, actor_id, rng)
            assigned.append(actor_id)
    return assigned


# --- loss (P4 policy) ---------------------------------------------------------

def loss_sweep(w, rng, log, api):
    state = _state(w)
    stats = state['stats']
    traits = state['traits']
    if stats.get('lost_seen'):
        stats['lost_seen'] = []
    lost_now = []
    newly_dead = []
    for actor_id in sorted(w['actors']):
        actor = w['actors'][actor_id]
        if actor.get('type') != 'person' or actor.get('alive', True):
            continue
        if actor_id not in traits:
            continue
        # No separate seen-list is kept (C-18): whether a loss was
        # already recorded is derived from stats['lost'] below, and
        # re-scanning a dead bearer is harmless because that derived
        # set guards the record.  A stored list only grew by one entry
        # per death, forever.
        newly_dead.append(actor_id)
    # Reconcile every ledger entry with the trait rows as they now
    # stand: a bearer is exactly an actor whose current M1 row holds
    # the element's value. This drops bearers who lost the element
    # (e.g. by transmission) and picks up holders a registration
    # path missed, before any loss is decided.
    holders = {}
    for actor_id in sorted(traits):
        for label, value in traits[actor_id].get('m1', {}).items():
            key = _novel_key(label, value)
            if key in state['novel']:
                holders.setdefault(key, []).append(actor_id)
    # One loss record per disappearance: several bearers dying in
    # one sweep, or a repeated sweep, produce a single record, but
    # an element that reappears after a recorded loss and then
    # disappears again is recorded again (review 22). The per-entry
    # 'lost_recorded' flag carries that state; entries from worlds
    # saved before the flag existed derive it from stats['lost']
    # (a recorded loss with living holders means it reappeared).
    recorded = {_novel_key(row['label'], row['value'])
                for row in stats['lost']}
    for key, entry in sorted(state['novel'].items()):
        former = list(entry['bearers'])
        entry['bearers'] = holders.get(key, [])
        living = [b for b in entry['bearers']
                  if w['actors'].get(b, {}).get('alive', True)]
        if living:
            if entry.get('lost_recorded'):
                entry['lost_recorded'] = False
            continue
        if entry.get('lost_recorded', key in recorded):
            entry['lost_recorded'] = True
            continue
        dead_holders = [b for b in entry['bearers'] if b in newly_dead]
        # Attribute a re-loss to a holder of this disappearance, not
        # to the actor a previous loss of the same element recorded.
        previous_actors = {row.get('actor') for row in stats['lost']
                           if _novel_key(row['label'], row['value'])
                           == key}
        fresh = [b for b in dead_holders + former
                 if b not in previous_actors]
        candidates = fresh or dead_holders or entry['bearers'] or former
        if not candidates and entry.get('last_bearer'):
            candidates = [entry['last_bearer']]
        row = {'actor': candidates[0] if candidates else None,
               'period': w['period'] + 1,
               'label': entry['label'], 'value': entry['value'],
               'kind': 'trait.lost'}
        stats['lost'].append(row)
        entry['lost_recorded'] = True
        lost_now.append(row)
    return lost_now


# --- 9b: contact transmission ---------------------------------------------------

def _membership_count(w, actor_id):
    # Current commitment only: memberships of institutions that
    # have closed (dissolved / merged) do not count, even though
    # their member lists remain on the record (H13).
    return sum(1 for g in w.get('institutions', {}).values()
               if g.get('status', 'active') == 'active'
               and actor_id in g.get('members', []))


def _membership_counts(w):
    """Membership counts for every actor, aggregated in one pass over
    the institutions. Same values as _membership_count per actor (an
    actor listed twice by one institution still counts once for it)."""
    counts = {}
    for g in w.get('institutions', {}).values():
        for member in set(g.get('members', [])):
            counts[member] = counts.get(member, 0) + 1
    return counts


def sender_weight(w, actor_id, membership_counts=None):
    """Transmission bias: commitment (institution memberships) and
    experience (transmissions already sent). Nothing else enters.

    membership_counts, when given, is the result of _membership_counts
    for the same world and is used instead of recounting this actor's
    memberships from the full institution list.

    Declared counting (H12): a transmission attempt counts as sent
    experience whether or not it changed the receiver's value, so
    this weight measures transmission opportunities taken, not
    realized trait changes. The same reading applies to
    stats['transmissions']: it is an attempt count, not a count of
    successful trait changes."""
    row = _state(w)['traits'].get(actor_id)
    sent = row['transmissions_sent'] if row else 0
    count = _membership_count(w, actor_id) if membership_counts is None \
        else membership_counts.get(actor_id, 0)
    return (1.0 + count) * (1.0 + sent)


def transmission_sweep(w, rng, log, api, shuffle=False):
    """Process receivers in a fresh random order each season.

    The order is drawn from a dedicated stream keyed by the period,
    so actor IDs and location names do not decide who is processed
    first. Updates remain asynchronous: each receiver's row is
    updated immediately, a trait received earlier in the sweep can
    be re-transmitted later in that sweep, and transmissions_sent
    increments take effect for later sender draws in the same
    sweep. This is not a synchronous snapshot.

    The returned rows and stats['transmissions'] count transmission
    attempts. An attempt is counted even when the sender's and
    receiver's values are already equal, so these counts must not
    be read as counts of realized trait changes.
    """
    state = _state(w)
    rate = _params(w)['transmission_rate']
    if rate <= 0.0:
        return []
    by_location = {}
    for actor_id in sorted(w['actors']):
        actor = w['actors'][actor_id]
        if actor.get('type') == 'person' and actor.get('alive', True) \
                and actor.get('age', 0) >= 18:
            by_location.setdefault(actor['location'], []).append(actor_id)
    locations = sorted(by_location)
    # Memberships do not change during this sweep, so aggregate them
    # once here instead of recounting them for every pool member of
    # every receiver.
    membership_counts = _membership_counts(w)
    # Shuffle the full receiver list before applying the lone-location
    # rule below. The relative order of the receivers common to the
    # ordinary and shuffle-control sweeps is then the same in both.
    receivers = [(location, receiver)
                 for location in locations
                 for receiver in by_location[location]]
    order_rng = rng(
        w, f'emotion-evolution:transmit-order:{w["period"]}')
    order_rng.shuffle(receivers)
    moved = []
    for location, receiver in receivers:
        members = by_location[location]
        if len(members) < 2 and not shuffle:
            continue
        # With shuffle on, a lone resident still receives from other
        # locations (review 123): skipping the location here would
        # remove exactly the receivers the shuffle pool exists for.
        # The pool construction below falls back to the local pool
        # when no other location exists, which is empty for a lone
        # resident, so that case still transmits nothing.
        r = rng(w, f'emotion-evolution:transmit:{w["period"]}:{receiver}')
        if r.random() >= rate:
            continue
        if shuffle:
            pool = [a for loc in locations if loc != location
                    for a in by_location[loc]]
            if not pool:
                # No actor exists outside the receiver's
                # location (a single-location world): fall back
                # to the local pool rather than cancelling the
                # transmission. The shuffle control must change
                # who the partner is, never how many
                # transmissions happen -- otherwise the
                # baseline's realized transmission count differs
                # from the treatment's for a reason that has
                # nothing to do with drift (review2 H9).
                pool = [a for a in members if a != receiver]
        else:
            pool = [a for a in members if a != receiver]
        if not pool:
            continue
        weights = [sender_weight(w, a, membership_counts)
                   for a in pool]
        sender = r.choices(pool, weights=weights)[0]
        srow = ensure_row(w, sender, rng)
        label = r.choice(list(emotions.ALL))
        rrow = ensure_row(w, receiver, rng)
        value = srow['m1'][label]
        if abs(rrow['m1'][label] - value) > _EPS:
            old_value = rrow['m1'][label]
            rrow['m1'][label] = value
            # The receiver no longer holds the overwritten value:
            # leave its ledger, and join the received value's
            # ledger when that value is a tracked novel element.
            if _novel_key(label, old_value) in state['novel']:
                _deregister_novel(w, label, old_value, receiver)
            if _novel_key(label, value) in state['novel']:
                _register_novel(w, label, value, receiver)
        # Count the attempt even when the value did not change.
        srow['transmissions_sent'] += 1
        state['stats']['transmissions'] += 1
        moved.append({'sender': sender, 'receiver': receiver,
                      'label': label, 'shuffled': shuffle})
    return moved


def divergence(w, rng):
    """Mean pairwise L1 distance of M1 rows over living adults.

    The population is every living adult, not only the bearers a
    trait row happens to be registered for: rows are created by
    inheritance, transmission and hybridization, so a
    registered-only population would make the readout's
    composition depend on the very treatment activity it is meant
    to observe, and a condition could move the index by moving
    who is counted (review2 H7). A bearer without a row
    contributes their base row -- a pure derivation, computed
    here without writing it into the state.

    Returns None when fewer than two living adults exist: a mean
    over zero or one bearer is not zero divergence but not
    computable, and recording 0.0 would let a missing population
    masquerade as perfect agreement (review2 H8)."""
    state = _state(w)
    rows = []
    for actor_id in sorted(w['actors']):
        actor = w['actors'][actor_id]
        if actor.get('type') != 'person' \
                or not actor.get('alive', True) \
                or actor.get('age', 0) < 18:
            continue
        row = state['traits'].get(actor_id)
        if row is None:
            row = base_row(w, actor_id, rng)
        rows.append(row)
    if len(rows) < 2:
        return None
    n = len(rows)
    pair_sum = 0.0
    for label in emotions.ALL:
        values = sorted(row['m1'][label] for row in rows)
        label_sum = 0.0
        for k, v in enumerate(values):
            label_sum += v * (2 * k - n + 1)
        pair_sum += label_sum
    total = pair_sum / len(emotions.ALL)
    pairs = n * (n - 1) // 2
    return round(total / pairs, 6)


# --- category competition (N-1, step (4) of the package order) -----------------

_COMPETITION_STEP = 0.05


def category_competition_enabled(w):
    """The category competition switch is on in this world (and
    evolution is)."""
    return enabled(w) and bool(w.get('emotion_category_competition'))


def competition_sweep(w, rng, log, api):
    """Pairwise competition between M1 categories within one bearer.

    For each living adult who already carries a trait row, with
    probability competition_rate two distinct labels of the common
    vocabulary (emotions.ALL) are drawn and the higher-tendency
    label gains tendency from the lower one: the transferred amount
    is at most _COMPETITION_STEP, never more than the lower label's
    current value and never pushing the higher label above 1.0, so
    the bearer's total M1 tendency is conserved and no label is
    created or removed (label creation is the vocabulary step's
    territory, not this unit's). Hybrid child labels are not M1
    keys and never take part. The sweep creates no trait row: a
    bearer without a row is skipped, exactly as the readout
    connections never create one. Novel-element ledgers are kept in
    step with the changed values in the same manner as in
    transmission. With the switch off or the rate at zero the sweep
    returns at the entry point and consumes no RNG, so the flag-off
    and zero-rate trajectories are unchanged. The RNG stream is
    dedicated per bearer and period ('emotion-evolution:compete:'),
    in the same manner as the transmission and hybrid streams.
    """
    if not category_competition_enabled(w):
        return []
    state = _state(w)
    rate = _params(w).get('competition_rate', 0.0)
    if rate <= 0.0:
        return []
    stats = state['stats']
    stats.setdefault('competitions', 0)
    labels = list(emotions.ALL)
    moved = []
    for actor_id in sorted(state['traits']):
        actor = w['actors'].get(actor_id) or {}
        if actor.get('type') != 'person' or not actor.get('alive', True) \
                or actor.get('age', 0) < 18:
            continue
        row = state['traits'][actor_id]
        r = rng(w, f'emotion-evolution:compete:{w["period"]}:{actor_id}')
        if r.random() >= rate:
            continue
        label_a = r.choice(labels)
        label_b = r.choice([label for label in labels if label != label_a])
        value_a = row['m1'].get(label_a, 0.0)
        value_b = row['m1'].get(label_b, 0.0)
        if abs(value_a - value_b) <= _EPS:
            continue
        if value_a > value_b:
            winner, loser = label_a, label_b
            winner_value, loser_value = value_a, value_b
        else:
            winner, loser = label_b, label_a
            winner_value, loser_value = value_b, value_a
        step = min(_COMPETITION_STEP, loser_value, 1.0 - winner_value)
        if step <= _EPS:
            continue
        for label, old_value, new_value in (
                (winner, winner_value, round(winner_value + step, 6)),
                (loser, loser_value, round(loser_value - step, 6))):
            row['m1'][label] = new_value
            if _novel_key(label, old_value) in state['novel']:
                _deregister_novel(w, label, old_value, actor_id)
            if _novel_key(label, new_value) in state['novel']:
                _register_novel(w, label, new_value, actor_id)
        stats['competitions'] += 1
        moved.append({'actor': actor_id, 'winner': winner,
                      'loser': loser, 'step': round(step, 6)})
    return moved


# --- 9c: official profile -------------------------------------------------------

def profile_distance(w, g):
    """Mean absolute distance between the members' M1 rows and the
    institution's official emotion profile, over profile labels."""
    stance = stances.current_stance(w, g, 'emotion_profile')
    if stance is None:
        return None
    profile = stance['content']['profile']
    members = [m for m in g.get('members', [])
               if m in _state(w)['traits']
               and w['actors'].get(m, {}).get('alive', True)]
    if not members:
        return None
    total = 0.0
    for m in members:
        row = _state(w)['traits'][m]
        total += sum(abs(row['m1'].get(label, 0.0) - target)
                     for label, target in profile.items()) / len(profile)
    return round(total / len(members), 6)


def profile_review_sweep(w, rng, log, api):
    if not stances.enabled(w):
        return []
    import governance
    state = _state(w)
    params = _params(w)
    proposed = []
    for rid in sorted(w.get('institutions', {})):
        g = w['institutions'][rid]
        stance = stances.current_stance(w, g, 'emotion_profile')
        watch = state['profile_watch'].get(rid)
        if stance is None:
            state['profile_watch'].pop(rid, None)
            continue
        ref = f'stance:{rid}:{stance["version"]}'
        members = sorted(m for m in g.get('members', [])
                         if w['actors'].get(m, {}).get('alive', True))
        if watch is None or watch['stance_ref'] != ref:
            watch = state['profile_watch'][rid] = {
                'stance_ref': ref, 'members': members, 'streak': 0,
                'last_review_period': -10 ** 9}
        distance = profile_distance(w, g)
        # Turnover is measured against the membership when this
        # stance was first watched (or last reviewed), as the module
        # docstring states -- the baseline is not overwritten every
        # sweep, so a change seen during the cooldown is not erased
        # before it can act (C-05, 2026-12-21 review).
        turned_over = watch['members'] != members
        far = distance is not None \
            and distance > params['profile_distance_theta']
        if far:
            watch['streak'] += 1
        else:
            watch['streak'] = 0
        # Turnover alone does not make a review due: one member
        # joining or leaving while the profile still matches the
        # members proposes nothing. Turnover only shortens the
        # distance requirement from two consecutive sweeps to one.
        due = watch['streak'] >= 2 or (turned_over and far)
        cooldown = params['profile_review_cooldown']
        if not due or not members:
            continue
        if w['period'] + 1 - watch['last_review_period'] < cooldown:
            continue
        if not governance.propose(
                w, api, members[0], rid, 'stance',
                {'action': 'repeal', 'type': 'emotion_profile'},
                'review:profile_distance'):
            continue
        watch['last_review_period'] = w['period'] + 1
        watch['streak'] = 0
        watch['members'] = members
        proposed.append(rid)
    return proposed


# --- 9d: hybridization ----------------------------------------------------------

def recombine_child(label_a, label_b, rng):
    """Discrete recombination: each dimension from one parent.

    Declared source (H6): the parents here are the *species
    prototype* vectors (dynamics.VECTORS), not the forming bearer's
    evolved m2 rows. A hybrid's vector therefore does not inherit
    the individual bearer's trait evolution; the evolved m2 reaches
    downstream behaviour through the M2 readout path, not through
    hybrid formation."""
    va = dynamics.VECTORS[label_a]
    vb = dynamics.VECTORS[label_b]
    return [round(va[i] if rng.random() < 0.5 else vb[i], 6)
            for i in range(len(dynamics.DIMS))]


def blend_child(label_a, label_b):
    """Arithmetic blend variant. Kept as a variant only; the default
    hybridization path never calls this (plan 1.6 P9)."""
    va = dynamics.VECTORS[label_a]
    vb = dynamics.VECTORS[label_b]
    return [round((va[i] + vb[i]) / 2, 6) for i in range(len(dynamics.DIMS))]


def cooccurring_pairs(w, actor_id, period):
    records = w.get('emotion_records', {})
    rows = records.get(actor_id, []) if hasattr(records, 'get') else []
    if isinstance(rows, emotions.HistoryRows) and rows.ordered:
        # Chronological rows carry their period order as an index:
        # slice out only this period's rows instead of scanning the
        # actor's whole history (the same fast path emotions.between
        # uses). Periods are integers, so period - 1 < p <= period is
        # exactly p == period.
        rows = emotions.between(rows, period - 1, period)
        labels = sorted({row['emotion'] for row in rows})
    else:
        labels = sorted({row['emotion'] for row in rows
                         if row.get('period') == period})
    return [(labels[i], labels[j]) for i in range(len(labels))
            for j in range(i + 1, len(labels))]


def hybridization_sweep(w, rng, log, api):
    state = _state(w)
    rate = _params(w)['hybrid_rate']
    if rate <= 0.0:
        return []
    born = []
    period = w['period'] + 1
    for actor_id in sorted(w['actors']):
        actor = w['actors'][actor_id]
        if actor.get('type') != 'person' or not actor.get('alive', True):
            continue
        pairs = cooccurring_pairs(w, actor_id, period)
        if not pairs:
            continue
        r = rng(w, f'emotion-evolution:hybrid:{period}:{actor_id}')
        for label_a, label_b in pairs:
            if r.random() >= rate:
                continue
            child_label = f'{label_a}×{label_b}'
            if child_label in state['children']:
                continue
            row = ensure_row(w, actor_id, rng)
            vector = recombine_child(label_a, label_b, r)
            state['children'][child_label] = {
                'parents': [label_a, label_b], 'bearer': actor_id,
                'vector': vector, 'born_period': period}
            row['m2'][child_label] = list(vector)
            if child_label not in row['extra_labels']:
                row['extra_labels'].append(child_label)
            state['stats']['hybrids'] += 1
            born.append(child_label)
    return born


# --- season end -------------------------------------------------------------------

def season_end(w, rng, log, api):
    if not enabled(w):
        return {}
    inheritance_sweep(w, rng, log, api)
    transmission_sweep(w, rng, log, api,
                       shuffle=bool(w.get('emotion_transmission_shuffle')))
    competition_sweep(w, rng, log, api)
    hybridization_sweep(w, rng, log, api)
    profile_review_sweep(w, rng, log, api)
    loss_sweep(w, rng, log, api)
    stats = _state(w)['stats']
    stats['divergence'].append({'period': w['period'] + 1,
                                'value': divergence(w, rng)})
    # Bounded retention (C-18): the series keeps the most recent
    # 4096 seasons (1024 years, beyond any registered run length);
    # older entries are dropped and counted, not silently lost.
    if len(stats['divergence']) > 4096:
        dropped = len(stats['divergence']) - 4096
        del stats['divergence'][:dropped]
        stats['divergence_dropped'] = \
            stats.get('divergence_dropped', 0) + dropped
    return {'inheritances': stats['inheritances'],
            'transmissions': stats['transmissions'],
            'competitions': stats.get('competitions', 0),
            'hybrids': stats['hybrids'], 'lost': len(stats['lost'])}
