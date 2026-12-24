"""Cognitive-layer interface (N14): stance -> learning, via trust.

Design: next-package design section 8.6 and plan section 1.7, unit
N14. The path from an adopted stance to a member's learning runs
through the (a')-5 seam -- the learning_effect slot of the stance
type registry and the current_stance read accessor -- and it runs
*through trust only* (ledger #74): "being official" never enters
the bias as a weight of its own.

Trust. For each (member, source institution) pair, trust is learned
from the fate of hypotheses the institution's belief store taught
the member (teach_candidate leaves taught_from on every transmitted
hypothesis; ledger #75): a taught candidate that becomes held is a
success for the source; one that goes dormant or is abandoned is a
failure. Trust is a decayed success/failure count; its mean is
(success - failure) / (success + failure) in [-1, 1]. Nothing else
moves trust -- not adoption of a stance, not membership, not the
source's status.

Bias. The effect installed into the 'hypothesis' type's
learning_effect slot returns

    bias = MAX_BIAS * trust_mean(member, institution)

with MAX_BIAS a type-level constant (0.25): the bound is guaranteed
by the function's shape, not by callers' care. With no trust
history the bias is exactly 0.0 -- an official stance with no
learned trust behind it weighs nothing. Conversely, repealing the
stance does not erase the bias: what was learned from the source's
track record remains, because the path runs through the record,
not through the office.

The sweep also records the current bias per (member, institution,
domain) into state['applied'] each season, which is the readout
the observation side uses. Review triggers stay per-type in the
stance registry ((a')-4); this module sets none globally.
"""

import learning
import stances

VERSION = 1

MAX_BIAS = 0.25
HALF_LIFE = 8

_SUCCESS = 'held'
_FAILURE = ('dormant', 'abandoned')


def configure(w, on=True):
    if on:
        w['cognitive_interface_version'] = VERSION
        w.setdefault('cognitive_interface', {
            'version': VERSION, 'trust': {}, 'observed': {},
            'applied': []})
        install_learning_effect()
    else:
        w.pop('cognitive_interface_version', None)


def enabled(w):
    return w.get('cognitive_interface_version', 0) >= VERSION \
        and learning.enabled(w) and stances.enabled(w)


def _state(w):
    return w['cognitive_interface']


def install_learning_effect():
    """Fill the reserved (a')-5 slot of the 'hypothesis' type with
    the trust-mediated effect. The slot exists so this path can be
    installed without touching governance (stances.py, (a')-5)."""
    entry = stances.CONTENT_TYPES.get('hypothesis')
    if entry is not None and entry.get('learning_effect') is None:
        entry['learning_effect'] = learning_effect


def _decay(entry, season):
    dt = season - entry['last_season']
    if dt > 0:
        factor = 2.0 ** (-dt / HALF_LIFE)
        entry['success'] = round(entry['success'] * factor, 6)
        entry['failure'] = round(entry['failure'] * factor, 6)
        entry['last_season'] = season


def note_outcome(w, member, source, success, season):
    trust = _state(w)['trust']
    key = f'{member}|{source}'
    entry = trust.get(key)
    if entry is None:
        entry = trust[key] = {'success': 0.0, 'failure': 0.0,
                              'last_season': season}
    _decay(entry, season)
    entry['success' if success else 'failure'] += 1.0


def trust_mean(w, member, source):
    entry = _state(w)['trust'].get(f'{member}|{source}')
    if entry is None:
        return 0.0
    total = entry['success'] + entry['failure']
    if total <= 0:
        return 0.0
    return round((entry['success'] - entry['failure']) / total, 6)


def learning_effect(w, g, member, domain_key=None):
    """The (a')-5 effect: a bounded bias toward the institution's
    stance in the member's learning, computed *only* from learned
    trust in the institution as a source. Officialness is not an
    input: no stance is even read here."""
    if not enabled(w):
        return 0.0
    rid = None
    for key, other in w.get('institutions', {}).items():
        if other is g:
            rid = key
            break
    if rid is None:
        return 0.0
    bias = MAX_BIAS * trust_mean(w, member, rid)
    return max(-MAX_BIAS, min(MAX_BIAS, bias))


def trust_sweep(w, rng, log, api):
    """Learn trust from the fates of taught hypotheses, and record
    the applied bias per (member, institution, domain)."""
    if not enabled(w):
        return {}
    state = _state(w)
    season = w['period'] + 1
    learned = 0
    for holder_id in sorted(w.get('beliefs', {})):
        store = w['beliefs'][holder_id]
        if store.get('holder_kind') != 'person':
            continue
        for hyp_id in sorted(store['hypotheses']):
            hyp = store['hypotheses'][hyp_id]
            if hyp.get('origin') != 'taught':
                continue
            source = hyp.get('taught_from')
            source_store = w['beliefs'].get(source or '')
            if source_store is None \
                    or source_store.get('holder_kind') != 'institution':
                continue
            obs_key = f'{holder_id}|{hyp_id}'
            previous = state['observed'].get(obs_key)
            status = hyp['status']
            if previous is None:
                state['observed'][obs_key] = status
                if status == _SUCCESS:
                    note_outcome(w, holder_id, source, True, season)
                    learned += 1
                elif status in _FAILURE:
                    note_outcome(w, holder_id, source, False, season)
                    learned += 1
            elif status != previous:
                state['observed'][obs_key] = status
                if status == _SUCCESS:
                    note_outcome(w, holder_id, source, True, season)
                    learned += 1
                elif status in _FAILURE and previous != _SUCCESS:
                    note_outcome(w, holder_id, source, False, season)
                    learned += 1
    applied = []
    for rid in sorted(w.get('institutions', {})):
        g = w['institutions'][rid]
        if stances.current_stance(w, g, 'hypothesis') is None:
            continue
        for member in sorted(g.get('members', [])):
            bias = learning_effect(w, g, member)
            if bias != 0.0:
                applied.append({'member': member, 'institution': rid,
                                'period': season, 'bias': bias})
    state['applied'].extend(applied)
    # Bounded retention (C-18): keep the most recent 4096 entries;
    # the cumulative total stays available as applied_dropped +
    # len(applied) (tools/n9a_axes reads it that way).
    if len(state['applied']) > 4096:
        dropped = len(state['applied']) - 4096
        del state['applied'][:dropped]
        state['applied_dropped'] = state.get('applied_dropped', 0) + dropped
    return {'trust_outcomes': learned, 'applied': len(applied)}


def season_end(w, rng, log, api):
    return trust_sweep(w, rng, log, api)
