"""Official hypotheses: the content of the ADOPT_STANCE instrument (P6b).

Design: history package sections 3.2 / 4.2, plan section 4 (P6b
declaration, 2026-12-19). P6a built the instrument (stances.py); this
module loads the recognition-side content into it:

- Institution store (ledger #45): an adoption carrying the full
  content (form + domain_key) registers the hypothesis as held in the
  institution's own belief store (holder_kind 'institution'). The
  store is created by adoption only -- aggregated statistics never
  make a hypothesis official on their own (premise Q4, ledger #39).
- Transmission (ledger #46): each season, members who have not yet
  received the current version of the official hypothesis get it from
  the institution store via learning.teach_candidate. Transmission
  makes a candidate only; adoption is still decided by the receiver's
  own prospective record (the stage-3a condition, kept for official
  transmission too).
- Reports and surprise (design 4.2): the institution's numeric layer
  is built from member reports. The sweep feeds the institution store
  the outcomes of trials its members ran in the stance's domain (the
  mining adapter's rows), so the official hypothesis's prediction
  error accumulates as the institution's surprise.
- Review trigger (ledger #47): when the institution store's surprise
  in the domain exceeds the learning base's review threshold and at
  least REVIEW_COOLDOWN seasons passed since the last review motion
  for the same version, a repeal motion is proposed (origin
  'review:prediction_error'). The trigger only detects and opens the
  opportunity; the vote decides (redesign point 1: no reaction
  tables). The last-review season is recorded per stance version
  (chain['last_review_by_version']), as this text always stated --
  an earlier implementation kept one season for the whole chain, so
  a previous version's review could suppress a new version's first
  review (large review 2026-12-20, U-32).

Convention (2026-12-25, following N-6 units 2-4): REVIEW_COOLDOWN
is a convention of the world, not physical law. Its value lives in
the world state as w['official_hypothesis_conventions']
({'review_cooldown': 4}), seeded from the constant below with the
same value, and its history is recorded in quasi_parameter_history
through quasi_parameters.REGISTRY. The value is one world-wide set,
like the stance proposal cadence: the last-review season is already
recorded per institution and version, and the interval itself is a
property of the review procedure, so per-institution copies would
only multiply state without a procedure that could set them apart.
Readers use params(w), which falls back to the constant when the
state key is absent (a world saved or grafted before this change),
so behaviour is unchanged until a value in the state is changed.
configure() seeds the state when both --learning and --stances are
on (called from cli_commands/advance.py, with season_end as a
backstop for worlds saved before this change). No in-world
procedure for changing the value is added: which institution's vote
would change a world-wide cadence is a separate design question,
the same shape as N-6 unit 2.

Drive point: engine.finish, immediately after
learning_mining.season_end, and only in worlds with both --learning
and --stances. Nothing here runs otherwise, and no main-stream
randomness is consumed (belief stores draw on the learning
substream, keyed by holder).
"""

import history_base
import learning
import stances

# Initial value of the world-state convention (see the module
# docstring); season_end reads params(w), not the constant.
REVIEW_COOLDOWN = 4


def enabled(w):
    return stances.enabled(w) and learning.enabled(w)


def _convention_defaults():
    return {'review_cooldown': REVIEW_COOLDOWN}


def params(w):
    """The review convention in force in this world.

    Pure read: the world-state value over the initial constant.
    A world without the state key (saved or grafted before this
    change) reads exactly the constant, so its behaviour is
    unchanged.
    """
    out = _convention_defaults()
    state = w.get('official_hypothesis_conventions')
    if isinstance(state, dict):
        for key in out:
            if key in state:
                out[key] = state[key]
    return out


def configure(w):
    """Seed the convention state, without overwriting a value
    already in the state. A no-op unless the machinery is enabled
    (both --learning and --stances), so worlds where official
    hypotheses never run gain no state."""
    if not enabled(w):
        return
    state = w.setdefault('official_hypothesis_conventions', {})
    for key, value in _convention_defaults().items():
        state.setdefault(key, value)


def _full(content):
    return bool(content) and bool(content.get('form')) \
        and bool(content.get('domain_key'))


def official_hyp_id(rid, version):
    return f'stance:{rid}:{version}'


def _retire_official(store, season):
    for hyp in store['hypotheses'].values():
        if hyp.get('origin') == 'official_stance' \
                and hyp['status'] == 'held':
            hyp['status'] = 'abandoned'
            hyp['abandoned_season'] = season
            key = hyp['domain_key']
            if store['active'].get(key) == hyp['hyp_id']:
                del store['active'][key]


def build_official_record(store, hyp_id, content, season, period):
    """The official hypothesis record, in the learning base's shape.

    Registration goes through this one builder (large review
    2026-12-20, U-31): the field set is exactly the one the learning
    base's own record construction (learning.review_domain's
    candidates, learning.teach_candidate's taught candidates) writes
    -- hyp_id, holder_id, domain_key, form, status, log_evidence,
    prospective_hits, prospective_trials, origin, evidence_refs,
    created_season, adopted_season, abandoned_season, last_hit_season
    -- with the official values filled in (status 'held' from
    registration, origin 'official_stance', adopted_season the
    stance's adoption period). If the base's record shape changes,
    this builder is the single place that must follow it.
    """
    return {
        'hyp_id': hyp_id,
        'holder_id': store['holder_id'],
        'domain_key': content['domain_key'],
        'form': list(content['form']),
        'status': 'held',
        'log_evidence': 0.0,
        'prospective_hits': 0,
        'prospective_trials': 0,
        'origin': 'official_stance',
        'evidence_refs': list(content.get('evidence_refs', [])),
        'created_season': season,
        'adopted_season': period,
        'abandoned_season': None,
        'last_hit_season': None,
    }


def register_official(store, hyp_id, content, season, period):
    """Register the official hypothesis in the institution store and
    make it the store's active hypothesis for its domain. This is
    the registration procedure sync_official goes through; nothing
    else in this module writes a hypothesis record directly."""
    store['hypotheses'][hyp_id] = build_official_record(
        store, hyp_id, content, season, period)
    store['active'][content['domain_key']] = hyp_id
    return store['hypotheses'][hyp_id]


def sync_official(w, g, rid, rng, season):
    """Mirror the institution's current stance in its belief store.

    Returns the institution store, or None when there is no full
    official hypothesis to mirror (no stance, a repealed stance, or a
    minimal-form adoption, which stays a version record only).
    """
    current = stances.current_stance(w, g, 'hypothesis')
    store = w.get('beliefs', {}).get(rid)
    if current is None or not _full(current['content']):
        if store is not None:
            _retire_official(store, season)
        return None
    if store is None:
        store = learning.get_store(w, rid, 'institution', rng)
    hyp_id = official_hyp_id(rid, current['version'])
    if hyp_id not in store['hypotheses']:
        _retire_official(store, season)
        register_official(store, hyp_id, current['content'], season,
                          current['period'])
    return store


def transmit(w, g, rid, store, rng, season, log):
    """Teach the current official hypothesis to members not yet served.

    Served members are recorded per stance version in the chain
    state, so a version is never transmitted twice to the same
    member. The record distinguishes the outcome (large review
    2026-12-20, U-33): 'taught' when teach_candidate created the
    candidate, 'already_held' when it declined because the member
    already holds the form as a candidate or held hypothesis (there
    is nothing to add). A decline for any other reason -- the source
    not held in the institution store -- is not recorded as served,
    so a later sweep retries instead of silently dropping the
    member. Records written before this distinction existed are
    plain member ids and are read as 'taught'.
    """
    current = stances.current_stance(w, g, 'hypothesis')
    if current is None or store is None:
        return []
    chain = g['stances']['hypothesis']
    served = chain.setdefault('transmitted', {}) \
        .setdefault(str(current['version']), {})
    if isinstance(served, list):
        # Pre-U-33 saves recorded a plain list of member ids.
        served = {k: 'taught' for k in served}
        chain['transmitted'][str(current['version'])] = served
    hyp_id = official_hyp_id(rid, current['version'])
    source = store['hypotheses'].get(hyp_id)
    out = []
    for k in sorted(g['members']):
        if k in served:
            continue
        receiver = learning.get_store(w, k, 'person', rng)
        new_id = learning.teach_candidate(w, store, receiver, hyp_id,
                                          season, log)
        if new_id is not None:
            served[k] = 'taught'
            out.append({'kind': 'official_taught', 'hyp_id': new_id,
                        'from': rid, 'to': k})
        elif source is not None and source['status'] == 'held' \
                and any(h['domain_key'] == source['domain_key']
                        and list(h['form']) == list(source['form'])
                        and h['status'] in ('candidate', 'held')
                        for h in receiver['hypotheses'].values()):
            served[k] = 'already_held'
    return out


def season_end(w, rng, log, api):
    """One season of official-hypothesis machinery, per institution."""
    if not enabled(w):
        return []
    configure(w)
    import governance
    import learning_mining
    season = w['period']
    transitions = []
    lab = w.get('mining_lab', {})
    rows = [row for row in lab.get('trials', [])
            if row.get('period') == season + 1]
    for rid in sorted(w.get('institutions', {})):
        g = w['institutions'][rid]
        if g.get('status', 'active') != 'active':
            continue
        if 'stances' not in g:
            continue
        store = sync_official(w, g, rid, rng, season)
        if store is None:
            continue
        current = stances.current_stance(w, g, 'hypothesis')
        domain = current['content']['domain_key']
        if domain == learning_mining.DOMAIN_KEY:
            members = set(g['members'])
            for row in rows:
                if row.get('actor') not in members:
                    continue
                oc = learning_mining.outcome(row)
                if oc is None:
                    continue
                o, r = oc
                learning.note_outcome(w, store, learning_mining.ADAPTER,
                                      o, r, season,
                                      event_id=row.get('original'),
                                      weight=1.0)
        transitions.extend(transmit(w, g, rid, store, rng, season, log))
        chain = g['stances']['hypothesis']
        reviews = chain.setdefault('last_review_by_version', {})
        last = reviews.get(str(current['version']))
        surprise = store['surprise'].get(domain, 0.0)
        if surprise > learning.DEFAULTS['theta_review'] \
                and (last is None or season - last >= params(w)['review_cooldown']):
            proposer = next(
                (k for k in sorted(g['members'])
                 if k in w['actors'] and api.live(w['actors'][k])), None)
            if proposer is not None:
                stats = store['calib'].get(domain)
                # Motion refs are history refs: a string evidence id
                # is a learning experience, not an event id, and the
                # stage-0 {'id', 'kind'} form is not a history ref at
                # all -- either form failed record_motion_refs
                # validation in a --history-records world.
                refs = [history_base.evidence_ref(evidence_id)
                        for evidence_id in (stats['recent_refs'][-3:]
                                            if stats is not None else [])]
                if governance.propose(
                        w, api, proposer, rid, 'stance',
                        {'action': 'repeal', 'type': 'hypothesis'},
                        'review:prediction_error', refs=refs):
                    reviews[str(current['version'])] = season
                    transitions.append({'kind': 'review_proposed',
                                        'institution': rid})
    return transitions
