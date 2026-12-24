"""ADOPT_STANCE: the shared instrument for institutional stances (P6a).

Design: history package sections 3.2 / 4.2 / 4.3 and the (a') five
points (stances design cross-check, 2026-12-17). An institution adopts
or repeals an official stance only through a governance motion -- the
motion field 'stance' handled by governance.propose / governance.vote.
Aggregated statistics never make a stance official on their own
(ledger #39): adoption always passes through a motion.

This unit (P6a) builds the instrument only: the motion field, the
content-type registry, the version chain of adopted stances, and the
read accessor. The first content type, 'hypothesis', is registered
with a minimal content schema (a hypothesis identifier); its full
behaviour (transmission, review triggers in operation, belief-side
scoring) is P6b.

P6b (official_hypothesis.py, plan section 4 declaration of
2026-12-19) adds the content: a hypothesis adoption may carry the
recognition-side content (form, domain_key, evidence_refs) alongside
the identifier; vote_score() below scores stance motions from each
member's own beliefs; and the institution-side store, transmission
and review machinery lives in official_hypothesis.py.

The (a') five points, as shapes in this module:

1. Content types are extensible: CONTENT_TYPES is a registry and
   register_type() adds a type without touching governance.
2. Scope is an attribute of the stance content: every adoption carries
   a scope (default {'kind': 'members'}); the allowed scope kinds are
   declared per content type.
3. Stances are versioned: adoptions and repeals append immutable
   version records to a per-(institution, type) chain; nothing is
   rewritten retroactively. Each version record also stamps the vote
   threshold in force, as the foothold for procedure versions
   (full procedure versioning is N12).
4. The review trigger belongs to the type, not the lineage: each type
   declares its trigger kind, or None for no trigger.
5. The path from a stance to members' learning is not closed: a type
   may declare a learning-effect hook (none does yet), and
   current_stance() is the read accessor a future belief-revision
   read path (design section 6.1) can use. No write-permission table
   is changed by this unit.

Flag off (no stances_version in the world): governance.valid rejects
the 'stance' field, so stance motions cannot exist and none of this
module's code runs during a vote; no RNG is consumed.
"""

import copy

VERSION = 1

ACTIONS = ('adopt', 'repeal')
DEFAULT_SCOPE = {'kind': 'members'}


# --- flag -----------------------------------------------------------------

def enabled(w):
    return w.get('stances_version', 0) >= VERSION


def configure(w, on=True):
    if type(on) is not bool:
        raise ValueError('stances flag must be a bool')
    if on:
        w['stances_version'] = VERSION
    else:
        w.pop('stances_version', None)


# --- content-type registry: (a')-1, (a')-4, (a')-5 ------------------------

CONTENT_TYPES = {}


def register_type(type_id, *, scope_kinds=('members',), review_trigger=None,
                  has_evaluation_axis=False, validate=None,
                  learning_effect=None, requires=None):
    """Register a stance content type.

    review_trigger names the kind of trigger that may open a review
    motion for this type, or None for no trigger (a')-4.
    learning_effect is the reserved hook for an effect path from an
    adopted stance to members' learning parameters (a')-5; no type
    declares one yet, and the slot existing is what keeps the path
    open. validate(content) -> bool checks an adoption's content.
    requires(w) -> bool is the type's own enablement condition beyond
    the stances flag itself (large review 2026-12-20, U-28): a type
    whose machinery needs a second flag (e.g. 'procedure' needs
    procedure_versions) declares it here, and validate_value rejects
    the type's motions while the condition does not hold, so a stance
    cannot be formally adopted into a world where it can never take
    effect.
    """
    if type_id in CONTENT_TYPES:
        raise ValueError(f'stance content type already registered: {type_id}')
    CONTENT_TYPES[type_id] = dict(
        scope_kinds=tuple(scope_kinds), review_trigger=review_trigger,
        has_evaluation_axis=bool(has_evaluation_axis), validate=validate,
        learning_effect=learning_effect, requires=requires)


def _validate_hypothesis(content):
    """Hypothesis stance content (P6a minimal form, P6b full form).

    The minimal form is {'hypothesis': identifier}. The full form
    (P6b) adds the recognition-side content -- 'form' (an [a, b]
    numeric pair), 'domain_key' (a string) and 'evidence_refs' (a
    list of event ids) -- which is what the institution store,
    transmission and review machinery reads. Optional fields are
    shape-checked only when present, so a minimal adoption stays
    valid and is recorded as a version without engaging the P6b
    machinery.
    """
    if not isinstance(content, dict):
        return False
    if type(content.get('hypothesis')) is not str \
            or len(content['hypothesis']) == 0:
        return False
    form = content.get('form')
    if form is not None:
        if not isinstance(form, (list, tuple)) or len(form) != 2:
            return False
        if any(isinstance(x, bool) or not isinstance(x, (int, float))
               for x in form):
            return False
    domain = content.get('domain_key')
    if domain is not None and (type(domain) is not str or not domain):
        return False
    refs = content.get('evidence_refs')
    if refs is not None:
        if not isinstance(refs, list) \
                or any(type(x) is not str for x in refs):
            return False
    return True


register_type('hypothesis', review_trigger='prediction_error',
              has_evaluation_axis=True, validate=_validate_hypothesis)


# --- motion values ----------------------------------------------------------

def validate_value(w, g, value):
    """Whether a 'stance' motion value is well-formed in this world.

    Called from governance.valid. Pure: no state change, no RNG.
    """
    if not enabled(w):
        return False
    if not isinstance(value, dict):
        return False
    action = value.get('action')
    if action not in ACTIONS:
        return False
    spec = CONTENT_TYPES.get(value.get('type'))
    if spec is None:
        return False
    requires = spec.get('requires')
    if requires is not None and not requires(w):
        return False
    scope = value.get('scope', DEFAULT_SCOPE)
    if not isinstance(scope, dict) or scope.get('kind') not in spec['scope_kinds']:
        return False
    if action == 'adopt':
        validate = spec['validate']
        if validate is not None and not validate(value.get('content')):
            return False
    return True


# --- stance state -----------------------------------------------------------

def _chains(g):
    return g.setdefault('stances', {})


def current_stance(w, g, type_id):
    """The currently adopted stance of one type, or None.

    Returns dict(content=..., scope=..., version=..., period=...) of
    the latest adoption not superseded by a repeal. This is the read
    accessor for (a')-5: belief revision (design section 6.1) may be
    extended to read official stances through here.

    Pure read (large review 2026-12-20, U-25/U-26): reading an
    institution that has no stances creates no state, and the
    returned content/scope are deep copies, so a caller mutating the
    result cannot rewrite an adopted version -- the chain's records
    are immutable as declared in (a')-3.
    """
    chain = (g.get('stances') or {}).get(type_id)
    if not chain:
        return None
    current = None
    for record in chain['versions']:
        if record['action'] == 'adopt':
            current = record
        elif record['action'] == 'repeal':
            current = None
    if current is None:
        return None
    return dict(content=copy.deepcopy(current['content']),
                scope=copy.deepcopy(current['scope']),
                version=current['version'], period=current['period'])


def apply_stance(w, g, value, vote_threshold):
    """Apply one passed stance motion: append a version record.

    Called from governance._apply_change (immediately, or at the
    season boundary under the T3 flag -- either way the record's
    period is the vote round's period, w['period'] + 1). The version
    chain is append-only; a repeal is a new version, never a rewrite.

    The registration entry point enforces the adoption conditions
    itself (large review 2026-12-20, U-27): the value must pass
    validate_value in this world, so no caller can append a version
    that a motion could not have carried. The stored content and
    scope are deep copies (U-25): later mutation of the caller's
    value -- or of the shared DEFAULT_SCOPE -- cannot rewrite the
    adopted version.
    """
    if not validate_value(w, g, value):
        raise ValueError('stance value fails validate_value')
    type_id = value['type']
    chains = _chains(g)
    chain = chains.setdefault(type_id, {'versions': []})
    record = dict(
        version=len(chain['versions']) + 1,
        action=value['action'],
        period=w['period'] + 1,
        procedure={'vote_threshold': vote_threshold},
    )
    if value['action'] == 'adopt':
        record['content'] = copy.deepcopy(value.get('content'))
        record['scope'] = copy.deepcopy(value.get('scope', DEFAULT_SCOPE))
    chain['versions'].append(record)
    return record


# --- belief-based vote scoring (P6b, ledger #48) ---------------------------

def _belief_score(store, domain_key, form, action):
    """One member's stance-vote score from their own beliefs.

    The member's active hypothesis in the stance's domain decides:
    holding the same form supports adoption and opposes repeal;
    holding a different form does the reverse. A candidate with the
    same form leans toward adoption. No belief in the domain is
    neutral: that case returns None so vote_score falls back to the
    neutral score (with its solidarity term) instead of a fixed
    value that leaned against adoption and toward repeal (C-04,
    2026-12-21 review). Pure: reads the belief store only.
    """
    target = [form[0], form[1]]
    active_id = store['active'].get(domain_key)
    if active_id is not None:
        active = store['hypotheses'][active_id]
        if list(active['form']) == target:
            return 0.85 if action == 'adopt' else 0.3
        return 0.3 if action == 'adopt' else 0.6
    for hyp in store['hypotheses'].values():
        if hyp['domain_key'] == domain_key and hyp['status'] == 'candidate' \
                and list(hyp['form']) == target:
            return 0.65 if action == 'adopt' else 0.45
    return None


def vote_score(w, g, k, a, value):
    """Score member k's vote on a stance motion (governance.vote).

    P6b: for 'hypothesis' motions carrying the full content (form +
    domain_key), the score comes from the member's own beliefs via
    _belief_score. Members without a belief store, members whose
    store holds no belief in the motion's domain, minimal-form
    adoptions and other content types keep the P6a neutral score, so
    a world without learning votes exactly as P6a did.
    """
    score = (0.55 if value['action'] == 'adopt' else 0.45) \
        + (a.get('solidarity', 0.5) - 0.5) * 0.2
    if value.get('type') != 'hypothesis':
        return score
    store = w.get('beliefs', {}).get(k)
    if store is None:
        return score
    if value['action'] == 'adopt':
        content = value.get('content') or {}
        form, domain = content.get('form'), content.get('domain_key')
        if not form or not domain:
            return score
        belief = _belief_score(store, domain, form, 'adopt')
        return score if belief is None else belief
    current = current_stance(w, g, 'hypothesis')
    if current is None:
        return score
    content = current['content'] or {}
    form, domain = content.get('form'), content.get('domain_key')
    if not form or not domain:
        return score
    belief = _belief_score(store, domain, form, 'repeal')
    return score if belief is None else belief
