"""Stance adoption proposer: the missing driver for ADOPT_STANCE.

Origin: the I3/I4 zero-activity triage (2026-12-20). The stance
instrument (stances.py, P6a) only ever adopts through a governance
motion, and no production code path ever proposed an adoption --
adoptions existed only in tests, so the dissonance detection (P6c)
and the constraint tools (P7), both gated on a current stance,
could never fire. This module builds the candidates; the proposal
itself is an ordinary governance motion and the vote still decides
(ledger #39: aggregated statistics never make a stance official on
their own -- proposing is not adopting).

Shape (start declaration, 2026-12-20):

- The proposer is governance.endogenous_motion: this module only
  assembles candidates (pure reads, no state change, no RNG) and
  governance runs its own cooldown / probability / propose() for
  the dedicated stance segment. No new drive point, no new
  season_end, no engine wiring.
- Hypothesis candidate (the I3 front end): the institution has no
  current hypothesis stance, and a strict majority of the members
  who hold a belief store (at least MIN_SHARERS members) share the
  same active (domain_key, form). The motion carries the full form
  -- only the full form engages the P6b store/transmission and the
  P6c detection gate. The identifier is derived deterministically
  from domain and form (J5), so a repeat proposal of the same
  content is recognisable by string equality.
- Tool candidates (the I4 front end), built only from the closed
  constraint_tools.CATALOG schema, in a fixed priority order:
  motion_fee (motion activity in the recent window), review_cycle
  (institution age), dissonance_fine (an open dissonance exists;
  the enforcer is the proposing member). Fixed catalog defaults
  (J3) keep the causal reading clean. A tool that is already the
  institution's current tool stance is not proposed again, but
  holding one tool does not remove the other tools from the
  candidates: each tool is checked against the current stance's
  tool name only (external review findings 148).

Review fixes (2026-12-21, findings 17/18 and 144-151):

- Duplicate suppression compares the semantic identity of a
  stance value -- the value with the hypothesis evidence list
  removed (semantic_value()). New evidence alone therefore does
  not make the same hypothesis a new proposal inside the window
  (17/144), and governance builds the vote RNG key for stance
  motions from the same semantic value, so an evidence-only
  change does not move the vote's random stream either (151).
- The evidence attached to a hypothesis candidate is drawn
  round-robin, newest first, from every sharer in sorted sharer
  order, so which evidence survives depends neither on the order
  members happen to be listed in nor on one sharer's list crowding
  out the others (18/145).
- Between hypotheses shared by the same number of members, the
  candidate is the one whose sorted sharer tuple is smallest;
  the size of the sharers' combined evidence pool and only then
  the (domain, form) pair break any remaining tie. The domain
  name on its own therefore does not decide a tie between
  different groups of sharers (146).
- Priority is fixed, not drawn: hypothesis, then motion_fee, then
  review_cycle, then dissonance_fine. The hypothesis adoption is
  the prerequisite of every downstream path, so it opens first.

Medium candidate (2026-12-24, hypothesis/medium route fix): the
baseline run showed medium adoptions at zero in all three
conditions because no code built a medium candidate at all, while
the designation shape (media.py designations with dues_units) and
the dues settlement path (institutions.run -> media.settle, cash
fallback) already exist. The candidate mirrors the hypothesis
sharing shape with holdings in place of beliefs: the institution
has no current medium stance, and a strict majority of its
members (at least MIN_SHARERS) hold the same object in inventory.
The designated object therefore comes from the members' holdings,
not from a designer enumeration (media.py: the designer enumerates
no candidates). The motion designates that object for all three
functions with dues_units at the fixed default below -- the same
fixed-default shape as the tool catalog parameters (J3), so the
rate is stated in the institution's own stance content and decided
by its vote; members short of stock keep paying cash dues through
the existing settlement path. The candidate is built only in
--media worlds. Priority: hypothesis, then medium, then the tools.
The tool route is already observed working (1,206 adoption motions
in baseline D0), so placing the unopened medium route behind it
would bury it under tool candidates and make its firing
unobservable -- the same reason the stance segment is separate
from the ordinary endogenous pool.

Flag: --stance-proposals (year0, requires --stances). Species (i)
experimental variable: with the flag off, enabled() is False,
governance never calls candidates(), no RNG is drawn and the
last_stance_proposal state key is never created, so flag-off
trajectories are bit-identical to before. The new premises this
unit introduces (thresholds, cooldown, probability, catalog
defaults below) are fixed constants, registered in the assumptions
ledger (entry #83) and the constant inventory.
"""

import dissonance
import history_base
import media
import stances

VERSION = 1

# Dedicated segment cadence (governance reads these; the segment is
# separate from the ordinary endogenous pool on purpose, so stance
# proposals cannot be crowded out by the ordinary lottery).
COOLDOWN = 4
PROBABILITY = 0.6
DUPLICATE_WINDOW = 8

# Hypothesis sharing threshold: strict majority of belief holders,
# and at least this many sharers (J2).
MIN_SHARERS = 2
MAX_EVIDENCE_REFS = 3

# Tool triggers and catalog defaults (J3: fixed values).
MOTION_FEE_AMOUNT = 10
MOTION_FEE_MIN_MOTIONS = 4
MOTION_FEE_WINDOW = 4
REVIEW_CYCLE_SEASONS = 8
REVIEW_CYCLE_MIN_AGE = 8
DISSONANCE_FINE_AMOUNT = 10

# Medium dues rate default: one unit of the designated object
# discharges one season's dues (fixed default, J3 shape; the rate
# is part of the institution's stance content and its vote decides
# adoption). Registered in the assumptions ledger (entry #92).
MEDIUM_DUES_UNITS = 1


# --- flag -----------------------------------------------------------------

def configure(w, on=True):
    if type(on) is not bool:
        raise ValueError('stance-proposals flag must be a bool')
    if on:
        w['stance_proposals_version'] = VERSION
    else:
        w.pop('stance_proposals_version', None)


def enabled(w):
    return w.get('stance_proposals_version', 0) >= VERSION \
        and stances.enabled(w)


# --- candidates (pure: reads only, no state change, no RNG) ---------------

def semantic_value(value):
    """A stance motion value with the evidence list removed.

    The hypothesis content carries evidence_refs (the grounds the
    candidate was built from); the identity of the proposal is the
    hypothesis itself. Two values that differ only in
    evidence_refs have the same semantic value. The copy preserves
    the original key order, so for a value without evidence_refs
    its repr is exactly the original's repr. Non-dict values are
    returned unchanged.
    """
    if not isinstance(value, dict):
        return value
    out = {}
    for key, item in value.items():
        if key == 'content' and isinstance(item, dict):
            item = {k: v for k, v in item.items()
                    if k != 'evidence_refs'}
        out[key] = item
    return out


def _evidence_pool(beliefs, sharers, domain):
    pool = []
    for k in sharers:
        stats = beliefs[k].get('calib', {}).get(domain) or {}
        for event_id in stats.get('recent_refs', []):
            if event_id not in pool:
                pool.append(event_id)
    return pool


def _select_evidence(beliefs, sharers, domain):
    """Up to MAX_EVIDENCE_REFS refs, drawn evenly from the sharers.

    Each sharer's recent_refs are in the order that sharer recorded
    them (newest last). The selection walks the sharers in sorted
    order and takes one newest remaining ref from each in turn, so
    the result depends neither on the listing order of the members
    nor on a single sharer's list filling every slot. The returned
    list is the selection reversed, so within it a sharer's own
    refs keep their recorded order.
    """
    per_sharer = []
    for k in sorted(sharers):
        stats = beliefs[k].get('calib', {}).get(domain) or {}
        per_sharer.append(list(reversed(stats.get('recent_refs', []))))
    selected = []
    depth = 0
    while len(selected) < MAX_EVIDENCE_REFS \
            and any(depth < len(refs) for refs in per_sharer):
        for refs in per_sharer:
            if depth < len(refs):
                event_id = refs[depth]
                if event_id not in selected:
                    selected.append(event_id)
                    if len(selected) >= MAX_EVIDENCE_REFS:
                        break
        depth += 1
    return list(reversed(selected))


def _hypothesis_candidate(w, g, members):
    if stances.current_stance(w, g, 'hypothesis') is not None:
        return None
    beliefs = w.get('beliefs', {})
    stores = [(k, beliefs[k]) for k in members if k in beliefs]
    if len(stores) < MIN_SHARERS:
        return None
    shared = {}
    for k, store in stores:
        for domain, hyp_id in store.get('active', {}).items():
            hyp = store.get('hypotheses', {}).get(hyp_id)
            if hyp is None:
                continue
            key = (domain, tuple(hyp['form']))
            shared.setdefault(key, []).append(k)
    eligible = [((domain, form), sharers)
                for (domain, form), sharers in shared.items()
                if len(sharers) >= MIN_SHARERS
                and len(sharers) * 2 > len(stores)]
    if not eligible:
        return None
    # Most sharers first. A tie is decided by the sharers
    # themselves (smallest sorted sharer tuple), then by the size
    # of the sharers' combined evidence pool; the (domain, form)
    # pair is only the last resort, for groups identical in
    # sharers and evidence (finding 146).
    (domain, form), sharers = min(
        eligible,
        key=lambda item: (-len(item[1]), tuple(sorted(item[1])),
                          -len(_evidence_pool(beliefs, item[1],
                                              item[0][0])),
                          item[0][0], item[0][1]))
    first, second = form
    evidence = _select_evidence(beliefs, sharers, domain)
    content = {
        'hypothesis': f'endogenous:{domain}:{first},{second}',
        'form': [first, second],
        'domain_key': domain,
        'evidence_refs': evidence,
    }
    value = {'action': 'adopt', 'type': 'hypothesis', 'content': content}
    refs = [history_base.event_ref(event_id, 'evidence')
            for event_id in evidence]
    return (value, 'endogenous:stance_hypothesis', refs)


def _medium_candidate(w, g, members):
    if not media.enabled(w):
        return None
    if stances.current_stance(w, g, 'medium') is not None:
        return None
    actors = w.get('actors', {})
    holders = {}
    for k in members:
        inventory = actors.get(k, {}).get('inventory', {})
        for oid, qty in inventory.items():
            if isinstance(qty, (int, float)) \
                    and not isinstance(qty, bool) \
                    and qty >= MEDIUM_DUES_UNITS:
                holders.setdefault(oid, []).append(k)
    eligible = [(oid, ks) for oid, ks in holders.items()
                if len(ks) >= MIN_SHARERS
                and len(ks) * 2 > len(members)]
    if not eligible:
        return None
    # Most holders first; a tie is decided by the holders
    # themselves (smallest sorted holder tuple), and only then by
    # the object id, mirroring the hypothesis tie shape (finding
    # 146) so the object name alone does not decide.
    oid, _ks = min(eligible,
                   key=lambda item: (-len(item[1]),
                                     tuple(sorted(item[1])),
                                     item[0]))
    content = {'designations': [{
        'object': oid,
        'functions': list(media.FUNCTIONS),
        'dues_units': MEDIUM_DUES_UNITS,
    }]}
    value = {'action': 'adopt', 'type': 'medium', 'content': content}
    return (value, 'endogenous:stance_medium', [])


def _motion_fee_candidate(w, g, p):
    recent = [m for m in g.get('motions', [])
              if p - m['period'] < MOTION_FEE_WINDOW]
    if len(recent) < MOTION_FEE_MIN_MOTIONS:
        return None
    value = {'action': 'adopt', 'type': 'tool',
             'content': {'tool': 'motion_fee',
                         'params': {'amount': MOTION_FEE_AMOUNT}}}
    return (value, 'endogenous:stance_tool:motion_fee', [])


def _review_cycle_candidate(w, g, p):
    if p - g.get('formed', p) < REVIEW_CYCLE_MIN_AGE:
        return None
    value = {'action': 'adopt', 'type': 'tool',
             'content': {'tool': 'review_cycle',
                         'params': {'seasons': REVIEW_CYCLE_SEASONS}}}
    return (value, 'endogenous:stance_tool:review_cycle', [])


def _dissonance_fine_candidate(w, g, rid, actor):
    if actor is None:
        return None
    if not dissonance.open_dissonances(w, institution=rid):
        return None
    value = {'action': 'adopt', 'type': 'tool',
             'content': {'tool': 'dissonance_fine',
                         'params': {'amount': DISSONANCE_FINE_AMOUNT},
                         'enforcer': actor}}
    return (value, 'endogenous:stance_tool:dissonance_fine', [])


def _already_proposed(g, value, p):
    """Same stance motion inside the duplicate window.

    The comparison is on semantic_value(): a motion for the same
    hypothesis with a changed evidence list is the same proposal
    (findings 17/144), while any other difference in the value
    (form, domain, tool, parameters, enforcer) is a new proposal.
    """
    identity = semantic_value(value)
    for m in g.get('motions', []):
        if m['field'] == 'stance' \
                and semantic_value(m['value']) == identity \
                and p - m['period'] < DUPLICATE_WINDOW:
            return True
    return False


def candidates(w, g, rid, members, actor=None):
    """Adoption candidates for one institution, in priority order.

    Returns a list of (value, origin, refs) triples shaped for
    governance.propose(w, api, actor, rid, 'stance', value, origin,
    refs=refs). Pure: reads the world only -- no state change, no
    RNG. `actor` is the member who would propose (the endogenous
    leader); it is only used as the dissonance_fine enforcer.
    """
    if not enabled(w):
        return []
    p = w['period'] + 1
    out = []
    hyp = _hypothesis_candidate(w, g, members)
    if hyp is not None:
        out.append(hyp)
    med = _medium_candidate(w, g, members)
    if med is not None:
        out.append(med)
    if 'tool' in stances.CONTENT_TYPES:
        # Per-tool check (finding 148): the tool already held is
        # not proposed again, but holding it does not remove the
        # other tools from the candidates.
        current_tool = stances.current_stance(w, g, 'tool')
        held = current_tool['content'].get('tool') \
            if current_tool is not None else None
        for tool, candidate in (
                ('motion_fee', _motion_fee_candidate(w, g, p)),
                ('review_cycle', _review_cycle_candidate(w, g, p)),
                ('dissonance_fine',
                 _dissonance_fine_candidate(w, g, rid, actor))):
            if candidate is not None and tool != held:
                out.append(candidate)
    return [(value, origin, refs) for value, origin, refs in out
            if not _already_proposed(g, value, p)]
