"""Domain-generic learning foundation (stage 0).

Beliefs are held per holder as decayed sufficient statistics plus explicit
hypotheses drawn from a lattice.  Everything domain-specific -- the
hypothesis lattice, what counts as an outcome, and the observation scope --
is supplied by an adapter dict; this module carries no domain knowledge of
its own and never imports engine (rng and log callables are passed in).

World state stays plain dict/list/float, scans are in sorted order, and
stored statistics are rounded to 12 decimal places.

Evidence and adoption semantics (review fixes F1-F4, F6-F9):

- An experience is counted once per holder/domain: re-feeding the same
  event_id is a no-op, and a zero-weight experience never counts as a
  prospective trial or hit.
- Decayed statistics are brought up to the current season whenever they
  are read for a decision or a record, not only when new input arrives.
- The complexity penalty applies to forms other than the baseline, so it
  does not cancel out of every comparison.
- A hypothesis records, alongside its recent evidence refs (a window of
  at most RECENT_REFS_MAX ids), how many experiences its statistics
  actually cover and whether that window is truncated; the prospective
  refs that earned an adoption are merged into the adoption event.
- A taught hypothesis that never had a prospective trial is retired
  silently: it is not reported to its teacher as a failure.
- Teaching track records are read decayed to the current season.
- Adoption chooses the eligible candidate with the highest likelihood
  margin, breaking ties by creation order, never by hyp_id spelling.
"""

import math

import residuals


DEFAULTS = {
    'sigma': 0.15,
    'penalty': 0.5,
    'half_life': 12.0,
    'surprise_decay': 0.7,
    'theta_review': 1.0,
    'n_min': 4.0,
    'theta_cand': math.log(3),
    'theta_adopt': math.log(10),
    'm_hits': 2,
    'm_hits_taught': 1,
    'teach_trust_coef': 0.0,
    'tau_hit': 0.1,
    'dormant_after': 3,
}

REF_KINDS = ('evidence', 'caused_by', 'precedent', 'belief')

RECENT_REFS_MAX = 32


def _round(value):
    return round(value, 12)


# --- flag (sf_mode.configure shape) -------------------------------------

def enabled(w):
    return w.get('learning_enabled') is True


def configure(w, enabled=False):
    if type(enabled) is not bool:
        raise ValueError('learning_enabled must be a bool')
    w['learning_enabled'] = enabled


def teaching_enabled(w):
    return w.get('learning_teaching_enabled') is True


def configure_teaching(w, enabled=False, trust_coef=None):
    if type(enabled) is not bool:
        raise ValueError('learning_teaching_enabled must be a bool')
    w['learning_teaching_enabled'] = enabled
    if trust_coef is not None:
        if isinstance(trust_coef, bool) \
                or not isinstance(trust_coef, (int, float)) \
                or trust_coef < 0:
            raise ValueError(
                'learning_teach_trust_coef must be a non-negative number')
        w['learning_teach_trust_coef'] = float(trust_coef)


# --- learning-only RNG substream -----------------------------------------

def stream_key(holder_id, season, purpose):
    return f'learning:{holder_id}:{season}:{purpose}'


def conservatism(w, rng, holder_id):
    """Deterministic per-holder conservatism in [0, 2), from its own stream."""
    value = _round(rng(w, f'learning:conservatism:{holder_id}').random() * 2.0)
    return value if value < 2.0 else 1.999999999999


# --- refs (the stage-0 minimum of the shared reference layer) ------------

def make_ref(event_id, kind):
    if kind not in REF_KINDS:
        raise ValueError(f'unknown ref kind: {kind!r}')
    return {'id': event_id, 'kind': kind}


def make_experience_ref(event_id, season, access, weight):
    return {'source_event_id': event_id, 'season': season,
            'access': access, 'weight': weight}


def check_experience_ref(ref, intake_season):
    """Invariant: a holder cannot learn from an event dated after intake."""
    if ref['season'] > intake_season:
        raise ValueError('experience ref is from a later season than intake')
    return ref


# --- belief store (world layer) ------------------------------------------

def dkey(domain_key):
    if isinstance(domain_key, str):
        return domain_key
    return '|'.join(str(part) for part in domain_key)


def get_store(w, holder_id, holder_kind, rng):
    if not enabled(w):
        raise ValueError('learning is not enabled in this world')
    stores = w.setdefault('beliefs', {})
    store = stores.get(holder_id)
    if store is None:
        store = {
            'holder_id': holder_id,
            'holder_kind': holder_kind,
            'conservatism': conservatism(w, rng, holder_id),
            'calib': {},
            'hypotheses': {},
            'active': {},
            'surprise': {},
            'surprise_season': {},
            'teaching': {},
            'hyp_seq': 0,
        }
        stores[holder_id] = store
    return store


# --- adapter parameters ----------------------------------------------------

def _params(adapter):
    params = dict(DEFAULTS)
    for name in DEFAULTS:
        if name in adapter:
            params[name] = adapter[name]
    params['origin'] = adapter.get('origin', 'own_review')
    return params


def _form_of(adapter, name):
    for entry_name, a, b in adapter['lattice']:
        if entry_name == name:
            return (a, b)
    raise ValueError(f'baseline form not in lattice: {name!r}')


def predict(form, o):
    a, b = form
    return a + b * o


def _active_form(store, adapter, key):
    hyp_id = store['active'].get(key)
    if hyp_id is not None:
        hyp = store['hypotheses'][hyp_id]
        return (hyp['form'][0], hyp['form'][1])
    return _form_of(adapter, adapter['baseline'])


# --- decayed sufficient statistics -----------------------------------------

def new_stats(season):
    return {'w': 0.0, 's_o': 0.0, 's_r': 0.0, 's_oo': 0.0, 's_or': 0.0,
            's_rr': 0.0, 'last_season': season, 'recent_refs': [],
            'seen_event_ids': []}


def _decay_factor(stats, season, half_life):
    dt = season - stats['last_season']
    if dt <= 0:
        return 1.0, dt
    return 2.0 ** (-dt / half_life), dt


def stats_decay_to(stats, season, half_life):
    """Apply time decay up to `season` in place (no new observation).

    Decisions and records must see the effective (decayed) statistics
    even in seasons where no new experience arrived, so every read path
    that depends on the stored values brings them up to date first.
    """
    gamma, dt = _decay_factor(stats, season, half_life)
    if gamma != 1.0:
        for field in ('w', 's_o', 's_r', 's_oo', 's_or', 's_rr'):
            stats[field] = _round(stats[field] * gamma)
    if dt > 0:
        stats['last_season'] = season
    return stats


def stats_add(stats, o, r, weight, season, half_life, event_id=None):
    seen = stats.setdefault('seen_event_ids', [])
    if event_id is not None and event_id in seen:
        return stats
    stats_decay_to(stats, season, half_life)
    stats['w'] = _round(stats['w'] + weight)
    stats['s_o'] = _round(stats['s_o'] + weight * o)
    stats['s_r'] = _round(stats['s_r'] + weight * r)
    stats['s_oo'] = _round(stats['s_oo'] + weight * o * o)
    stats['s_or'] = _round(stats['s_or'] + weight * o * r)
    stats['s_rr'] = _round(stats['s_rr'] + weight * r * r)
    if event_id is not None:
        seen.append(event_id)
        refs = stats['recent_refs']
        refs.append(event_id)
        del refs[:-RECENT_REFS_MAX]
    return stats


def stats_sse(stats, a, b):
    return _round(stats['s_rr'] - 2 * a * stats['s_r'] - 2 * b * stats['s_or']
                  + a * a * stats['w'] + 2 * a * b * stats['s_o']
                  + b * b * stats['s_oo'])


# --- outcome intake ----------------------------------------------------------

def note_outcome(w, store, adapter, o, r, season, event_id=None, weight=1.0):
    params = _params(adapter)
    key = dkey(adapter['domain_key'])
    stats = store['calib'].get(key)
    if stats is None:
        stats = store['calib'][key] = new_stats(season)
    # One experience counts once: re-feeding an event_id that this
    # holder's statistics for this domain already absorbed changes
    # nothing (no statistics, no prospective score, no surprise).
    if event_id is not None \
            and event_id in stats.get('seen_event_ids', []):
        return store['surprise'].get(key, 0.0)
    active_form = _active_form(store, adapter, key)
    active_err = abs(r - predict(active_form, o))
    # Prospective scoring for candidates: predictions are scored against the
    # outcome as it arrives, before any review in this season can adopt.
    # A zero-weight experience carries no evidence, so it is neither a
    # prospective trial nor a prospective hit.
    if weight != 0:
        for hyp_id in sorted(store['hypotheses']):
            hyp = store['hypotheses'][hyp_id]
            if hyp['status'] != 'candidate' or hyp['domain_key'] != key:
                continue
            hyp['prospective_trials'] += 1
            cand_err = abs(r - predict(hyp['form'], o))
            if cand_err < params['tau_hit'] and cand_err < active_err:
                hyp['prospective_hits'] += 1
                hyp['last_hit_season'] = season
                if event_id is not None:
                    refs = hyp.setdefault('prospective_refs', [])
                    if event_id not in refs:
                        refs.append(event_id)
                        del refs[:-RECENT_REFS_MAX]
    stats_add(stats, o, r, weight, season, params['half_life'],
              event_id=event_id)
    surprise = store['surprise'].get(key, 0.0)
    prev_season = store['surprise_season'].get(key)
    if prev_season is not None and season > prev_season:
        surprise *= params['surprise_decay'] ** (season - prev_season)
    surprise = _round(surprise + weight * active_err)
    store['surprise'][key] = surprise
    store['surprise_season'][key] = season
    return surprise


# --- review procedure ---------------------------------------------------------

def _log_likelihood(stats, form, baseline_form, params):
    sse_base = stats_sse(stats, baseline_form[0], baseline_form[1])
    sse = stats_sse(stats, form[0], form[1])
    # The penalty is the cost of departing from the baseline form.  A
    # penalty charged to every form alike (the baseline included) cancels
    # out of every comparison this module makes and could never act as
    # the experimental variable it is registered as.
    penalty = 0.0 if tuple(form) == tuple(baseline_form) \
        else params['penalty']
    return _round((sse_base - sse) / (2 * params['sigma'] ** 2) - penalty)


def _stance_learning_bias(w, store, hyp, key):
    """Bias from the (a')-5 learning_effect slot (C-10).

    For each institution the holder belongs to whose current
    hypothesis stance matches this candidate (by form and domain,
    when the stance carries them), the slot installed in the stance
    type registry is called and its bounded bias summed.  Returns
    0.0 when no slot is installed or no stance matches, so worlds
    without the cognitive interface are unchanged.
    """
    try:
        import stances
    except Exception:
        return 0.0
    if not stances.enabled(w):
        return 0.0
    entry = stances.CONTENT_TYPES.get('hypothesis') or {}
    effect = entry.get('learning_effect')
    if not callable(effect):
        return 0.0
    holder_id = store['holder_id']
    total = 0.0
    for g in w.get('institutions', {}).values():
        if holder_id not in g.get('members', []):
            continue
        current = stances.current_stance(w, g, 'hypothesis')
        if current is None:
            continue
        content = current.get('content') or {}
        form = content.get('form')
        if form is not None and list(form) != list(hyp['form']):
            continue
        domain = content.get('domain_key')
        if domain is not None and domain != key:
            continue
        total += effect(w, g, holder_id, key)
    return max(-0.25, min(0.25, total))


def review_domain(w, store, adapter, season, log, dormancy_only=False):
    """Run one review pass for a domain; returns the transitions that occurred.

    Stage 0 stops at recording evidence_refs on the adoption event; past
    trials are not reclassified here.
    """
    params = _params(adapter)
    key = dkey(adapter['domain_key'])
    holder_id = store['holder_id']
    transitions = []

    # Dormancy does not wait for surprise: a candidate that never predicts
    # prospectively within dormant_after seasons of its last hit (or of its
    # creation) is retired to the residuals.
    for hyp_id in sorted(store['hypotheses']):
        hyp = store['hypotheses'][hyp_id]
        if hyp['status'] != 'candidate' or hyp['domain_key'] != key:
            continue
        reference = hyp['last_hit_season']
        if reference is None:
            reference = hyp['created_season']
        if season - reference >= params['dormant_after']:
            hyp['status'] = 'dormant'
            hyp['dormant_season'] = season
            residuals.append(
                w, site='learning', kind='hypothesis', ref=hyp_id,
                reason='dormant',
                payload={'holder_id': holder_id, 'domain_key': key,
                         'form': list(hyp['form']), 'season': season})
            transitions.append({'kind': 'dormant', 'hyp_id': hyp_id})
            if hyp.get('origin') == 'taught' \
                    and hyp.get('prospective_trials', 0) > 0:
                # Only a taught candidate that actually had prospective
                # trials and failed to be adopted counts as a teaching
                # failure; one that never got a trial says nothing
                # about its teacher.
                _teaching_feedback(w, hyp, False, season, params)

    if dormancy_only:
        return transitions
    stats = store['calib'].get(key)
    if stats is None:
        return transitions
    # Judge and record on the statistics as they stand this season:
    # decay applies to elapsed time, not only to seasons with input.
    stats_decay_to(stats, season, params['half_life'])
    if stats['w'] < params['n_min']:
        return transitions
    if store['surprise'].get(key, 0.0) <= params['theta_review']:
        return transitions

    baseline_form = _form_of(adapter, adapter['baseline'])
    active_id = store['active'].get(key)
    if active_id is not None:
        active_hyp = store['hypotheses'][active_id]
        active_form = (active_hyp['form'][0], active_hyp['form'][1])
    else:
        active_form = baseline_form
    l_active = _log_likelihood(stats, active_form, baseline_form, params)
    scores = {}
    for name, a, b in adapter['lattice']:
        scores[name] = _log_likelihood(stats, (a, b), baseline_form, params)

    # Candidate creation, in lattice order.
    held_forms = {
        tuple(store['hypotheses'][hyp_id]['form'])
        for hyp_id in sorted(store['hypotheses'])
        if store['hypotheses'][hyp_id]['domain_key'] == key
        and store['hypotheses'][hyp_id]['status'] in ('candidate', 'held')
    }
    for name, a, b in adapter['lattice']:
        if (a, b) == active_form or (a, b) in held_forms:
            continue
        if scores[name] - l_active < params['theta_cand']:
            continue
        store['hyp_seq'] += 1
        hyp_id = f'hyp:{holder_id}:{season}:{store["hyp_seq"]}'
        store['hypotheses'][hyp_id] = {
            'hyp_id': hyp_id,
            'holder_id': holder_id,
            'domain_key': key,
            'form': [a, b],
            'status': 'candidate',
            'log_evidence': _round(scores[name] - l_active),
            'prospective_hits': 0,
            'prospective_trials': 0,
            'origin': params['origin'],
            'evidence_refs': list(stats['recent_refs']),
            # evidence_refs is only the most recent RECENT_REFS_MAX ids,
            # while the likelihood is computed from sufficient statistics
            # covering every absorbed experience.  Record the covered
            # total and whether the window is truncated, so the scope
            # mismatch is visible instead of silent.
            'evidence_total': len(stats.get('seen_event_ids',
                                            stats['recent_refs'])),
            'evidence_refs_truncated':
                len(stats.get('seen_event_ids', stats['recent_refs']))
                > len(stats['recent_refs']),
            'prospective_refs': [],
            'created_season': season,
            'adopted_season': None,
            'abandoned_season': None,
            'last_hit_season': None,
        }
        held_forms.add((a, b))
        transitions.append({'kind': 'candidate_created', 'hyp_id': hyp_id,
                            'form': [a, b]})

    # Adoption: among the candidates that clear the adoption threshold
    # and have enough prospective hits, the one with the highest
    # likelihood margin over the active form replaces it.  Ties are
    # broken by creation order (season, then the numeric sequence in the
    # hyp_id), so the outcome never depends on the hyp_id's spelling --
    # a lexicographic scan would visit seq 10 before seq 2.
    eligible = []
    for hyp_id in sorted(store['hypotheses']):
        hyp = store['hypotheses'][hyp_id]
        if hyp['status'] != 'candidate' or hyp['domain_key'] != key:
            continue
        score = _log_likelihood(stats, hyp['form'], baseline_form, params)
        threshold = params['theta_adopt'] + store['conservatism']
        required_hits = params['m_hits']
        if hyp.get('origin') == 'taught':
            # A transmitted hypothesis is adopted on the receiver's own
            # prospective record, with the pre-registered lower hit count;
            # the sender's teaching track record enters the adoption score
            # as a single term, scaled by teach_trust_coef (0 = absent).
            # The track record is read decayed to the current season, not
            # as of its last write.
            required_hits = params['m_hits_taught']
            stance_bias = _stance_learning_bias(w, store, hyp, key)
            if stance_bias:
                threshold = _round(threshold - stance_bias)
            sender = w.get('beliefs', {}).get(hyp.get('taught_from'))
            if sender is not None:
                tstats = sender['teaching'].get(key)
                if tstats is not None:
                    mean, sd = teaching_mean_sd(
                        tstats, season=season,
                        half_life=params['half_life'])
                    # The trust term uses the record's lower
                    # confidence bound, not its mean alone (review3
                    # G3 #203): a record with the same mean but few
                    # observations (large sd) earns less threshold
                    # relief than a well-observed one, and a record
                    # whose bound is not positive earns none.
                    trust = max(0.0, mean - sd)
                    threshold = _round(
                        threshold - params['teach_trust_coef'] * trust)
        if score - l_active < threshold:
            continue
        if hyp['prospective_hits'] < required_hits:
            continue
        eligible.append((hyp_id, hyp, score - l_active))
    if eligible:
        def _rank(entry):
            hyp_id, hyp, margin = entry
            try:
                seq = int(hyp_id.rpartition(':')[2])
            except ValueError:
                seq = 1 << 30
            return (-margin, hyp.get('created_season', 0), seq, hyp_id)
        hyp_id, hyp, _margin = min(eligible, key=_rank)
        old_id = store['active'].get(key)
        hyp['status'] = 'held'
        hyp['adopted_season'] = season
        store['active'][key] = hyp_id
        # The adoption event must reference the evidence that actually
        # earned the adoption: the candidate's creation-time refs plus
        # the prospective hits recorded since (for a taught candidate,
        # the receiver's own hits, not only the sender's refs).
        merged_refs = list(dict.fromkeys(
            list(hyp['evidence_refs'])
            + list(hyp.get('prospective_refs', []))))
        hyp['evidence_refs'] = merged_refs
        refs = [make_ref(event_id, 'evidence') for event_id in merged_refs]
        if old_id is not None:
            refs.append(make_ref(old_id, 'belief'))
        log(w, 'belief.hypothesis_adopted', actor=holder_id, hyp=hyp_id,
            form=list(hyp['form']), refs=refs,
            evidence_total=hyp.get('evidence_total', len(merged_refs)),
            evidence_refs_truncated=bool(
                hyp.get('evidence_refs_truncated', False)))
        transitions.append({'kind': 'adopted', 'hyp_id': hyp_id,
                            'form': list(hyp['form'])})
        if hyp.get('origin') == 'taught':
            _teaching_feedback(w, hyp, True, season, params)
        if old_id is not None:
            old = store['hypotheses'][old_id]
            old['status'] = 'abandoned'
            old['abandoned_season'] = season
            residuals.append(
                w, site='learning', kind='hypothesis', ref=old_id,
                reason='superseded',
                payload={'holder_id': holder_id, 'domain_key': key,
                         'form': list(old['form']), 'season': season,
                         'superseded_by': hyp_id})
            transitions.append({'kind': 'superseded', 'hyp_id': old_id,
                                'by': hyp_id})
    return transitions


# --- teaching: transmission (stage 3a) and outcome feedback (stage 2) -------

def teach_candidate(w, sender_store, receiver_store, hyp_id, season, log):
    """Transmit a held hypothesis to another holder as a candidate.

    The candidate carries the sender hypothesis's evidence refs verbatim,
    so the learning invariant -- an adoption event references only real
    experiences -- survives transmission.  Transmission alone adopts
    nothing: the receiver's own prospective scoring decides adoption.
    Returns the new hyp_id, or None when the source is not held or the
    receiver already holds the same form as a candidate or as held.
    """
    source = sender_store['hypotheses'].get(hyp_id)
    if source is None or source['status'] != 'held':
        return None
    key = source['domain_key']
    form = tuple(source['form'])
    for other in receiver_store['hypotheses'].values():
        if other['domain_key'] == key and tuple(other['form']) == form \
                and other['status'] in ('candidate', 'held'):
            return None
    receiver_store['hyp_seq'] += 1
    new_id = (f"hyp:{receiver_store['holder_id']}:{season}:"
              f"{receiver_store['hyp_seq']}")
    receiver_store['hypotheses'][new_id] = {
        'hyp_id': new_id,
        'holder_id': receiver_store['holder_id'],
        'domain_key': key,
        'form': list(source['form']),
        'status': 'candidate',
        'log_evidence': 0.0,
        'prospective_hits': 0,
        'prospective_trials': 0,
        'origin': 'taught',
        'taught_from': sender_store['holder_id'],
        'source_hyp_id': hyp_id,
        'evidence_refs': list(source['evidence_refs']),
        'evidence_total': source.get('evidence_total',
                                     len(source['evidence_refs'])),
        'evidence_refs_truncated': bool(
            source.get('evidence_refs_truncated', False)),
        'prospective_refs': [],
        'created_season': season,
        'adopted_season': None,
        'abandoned_season': None,
        'last_hit_season': None,
    }
    # Keep rule_experience's teacher index current for the new
    # taught_from-bearing hypothesis (lazy import: rule_experience
    # imports this module).
    import rule_experience
    rule_experience.index_note_taught(
        w, sender_store['holder_id'], receiver_store['holder_id'],
        new_id)
    refs = [make_ref(event_id, 'evidence')
            for event_id in source['evidence_refs']]
    refs.append(make_ref(hyp_id, 'belief'))
    log(w, 'belief.hypothesis_taught', actor=sender_store['holder_id'],
        receiver=receiver_store['holder_id'], hyp=new_id,
        source_hyp=hyp_id, form=list(source['form']), refs=refs)
    return new_id


def _teaching_feedback(w, hyp, success, season, params):
    """Record the outcome of a transmitted hypothesis with its sender."""
    sender = w.get('beliefs', {}).get(hyp.get('taught_from'))
    if sender is None:
        return
    teaching_add(sender, hyp['domain_key'], success, season,
                 params['half_life'])


# --- teaching statistics (container for the stage-2 adapter) -----------------

def new_teaching_stats(season):
    return {'alpha': 1.0, 'beta': 1.0, 'last_season': season,
            'recent_refs': []}


def teaching_add(store, key, success, season, half_life, event_id=None,
                 bonus=0.0):
    tkey = dkey(key)
    stats = store['teaching'].get(tkey)
    if stats is None:
        stats = store['teaching'][tkey] = new_teaching_stats(season)
    dt = season - stats['last_season']
    if dt > 0:
        gamma = 2.0 ** (-dt / half_life)
        stats['alpha'] = _round(1.0 + gamma * (stats['alpha'] - 1.0))
        stats['beta'] = _round(1.0 + gamma * (stats['beta'] - 1.0))
        stats['last_season'] = season
    stats['alpha'] = _round(stats['alpha'] + (1.0 if success else 0.0) + bonus)
    stats['beta'] = _round(stats['beta'] + (0.0 if success else 1.0))
    if event_id is not None:
        refs = stats['recent_refs']
        refs.append(event_id)
        del refs[:-RECENT_REFS_MAX]
    return stats


def teaching_mean_sd(stats, season=None, half_life=None):
    """Mean/sd of a teaching track record.

    When `season` and `half_life` are given, the record is first decayed
    towards the Beta(1, 1) prior as of that season (the same decay
    teaching_add applies at write time), so a stale record does not read
    at its last-written strength.  The stored record is not mutated.
    """
    alpha, beta = stats['alpha'], stats['beta']
    if season is not None and half_life is not None:
        dt = season - stats['last_season']
        if dt > 0:
            gamma = 2.0 ** (-dt / half_life)
            alpha = 1.0 + gamma * (alpha - 1.0)
            beta = 1.0 + gamma * (beta - 1.0)
    total = alpha + beta
    mean = alpha / total
    sd = math.sqrt(alpha * beta / (total * total * (total + 1.0)))
    return (_round(mean), _round(sd))


# --- value history (recording only; simulation code never reads it) ----------

def record_values(w, season, half_life=None):
    if half_life is None:
        half_life = DEFAULTS['half_life']
    history = w.setdefault('belief_history', {})
    season_row = history.setdefault(str(season), {})
    for holder_id in sorted(w.get('beliefs', {})):
        store = w['beliefs'][holder_id]
        keys = sorted(set(store['calib']) | set(store['active'])
                      | set(store['surprise']))
        row = {}
        for key in keys:
            form = None
            hyp_id = store['active'].get(key)
            if hyp_id is not None:
                form = list(store['hypotheses'][hyp_id]['form'])
            stats = store['calib'].get(key)
            if stats is not None:
                # Record the effective evidence at this season, decayed
                # over any input-free interval since the last update.
                stats_decay_to(stats, season, half_life)
            row[key] = {
                'form': form,
                'w': stats['w'] if stats is not None else 0.0,
                'surprise': store['surprise'].get(key, 0.0),
            }
        season_row[holder_id] = row
    return history
