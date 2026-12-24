"""PA (causal audit of the current world): measure the causal pathways
that actually exist in a frozen checkpoint.

Read-only. Two layers are measured separately because they fail
differently:

- The motion layer (institutions and their motions) exists in every
  long run: origins say whether each motion was raised endogenously
  (with a recorded reason) or by the bare fallback path.
- The record layer (history package P1: decision records, motion
  refs, beliefs, emotion traits, institution archives) is opt-in.
  When it is off, the checkpoint carries no records at all and ref
  soundness is vacuous -- the audit reports the layer as inactive
  instead of reporting a meaningless 100%.

Ref soundness, when records exist, is checked with
history_base.check_refs (no future refs, no dangling refs). Learning
refs in the stage-0 minimal form ({'id', 'kind'}) are converted with
history_base.from_learning_ref first; unconvertible refs are counted,
not silently dropped.

Usage:
    python3 tools/causal_audit.py --checkpoint-root <run dir>
    python3 tools/causal_audit.py --checkpoint <season dir>
    python3 tools/causal_audit.py --checkpoint-root <run dir> --json out.json
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import engine
import history_base


def audit_record_layer(w):
    """Presence and ref soundness of the P1 record layer."""
    layer = {
        'history_record_version': w.get('history_record_version'),
        'active': history_base.enabled(w),
        'decision_records': len(w.get('decision_records') or []),
        'motions_with_refs': len(w.get('motion_refs') or {}),
        'recorded_refs': 0,
        'belief_stores': len(w.get('beliefs') or {}),
        'hypotheses': 0,
        'learning_refs': 0,
        'learning_refs_unconvertible': 0,
        'emotion_trait_actors': len(w.get('emotion_traits') or {}),
        'institution_archives': len(w.get('institution_archives') or {}),
        'extinction_log': len(w.get('extinction_log') or []),
    }
    errors = Counter()
    unverifiable = Counter()
    checked = 0
    period = w.get('period', 0)
    for mid, refs in (w.get('motion_refs') or {}).items():
        layer['recorded_refs'] += len(refs)
        checked += len(refs)
        # Ref soundness is judged at the period the motion was made,
        # not at the world's current period: a ref that was a future
        # ref when the motion was submitted stays an error even after
        # the world advances past the target (review 92). A motion
        # that cannot be found, or carries no period, falls back to
        # the current period (its refs are still checked, and a
        # missing motion is itself reported by check_refs).
        found = history_base.find_motion(w, mid)
        motion_period = period
        if found is not None:
            row_period = found[2].get('period')
            if isinstance(row_period, int):
                motion_period = row_period
        for err in history_base.check_refs(w, refs, motion_period):
            errors[err] += 1
        for note in history_base.unverifiable_refs(w, refs):
            unverifiable[note] += 1
    for record in w.get('decision_records') or []:
        refs = record.get('refs') or []
        layer['recorded_refs'] += len(refs)
        checked += len(refs)
        for err in history_base.check_refs(
                w, refs, record.get('period', period)):
            errors[err] += 1
        for note in history_base.unverifiable_refs(w, refs):
            unverifiable[note] += 1
    for store in (w.get('beliefs') or {}).values():
        for hyp in (store.get('hypotheses') or {}).values():
            layer['hypotheses'] += 1
            for ref in hyp.get('refs') or []:
                layer['learning_refs'] += 1
                try:
                    converted = history_base.from_learning_ref(ref)
                except Exception:
                    layer['learning_refs_unconvertible'] += 1
                    continue
                checked += 1
                for err in history_base.ref_errors(
                        w, converted, hyp.get('created_season', period)):
                    errors[err] += 1
                for note in history_base.ref_unverifiable(w, converted):
                    unverifiable[note] += 1
    layer['refs_checked'] = checked
    layer['ref_errors'] = dict(errors)
    layer['ref_error_total'] = sum(errors.values())
    layer['ref_unverifiable'] = dict(unverifiable)
    layer['refs_unverifiable'] = sum(unverifiable.values())
    return layer


def audit_motions(w):
    """Motion pathways: origins, fields, feedback chains, margins."""
    origins = Counter()
    fields = Counter()
    statuses = Counter()
    chain_followups = 0
    max_chain = 0
    yes_shares = {'passed': [], 'rejected': []}
    total = 0
    for g in (w.get('institutions') or {}).values():
        seen_fields = set()
        run_field = None
        run_len = 0
        for m in g.get('motions') or []:
            total += 1
            origin = m.get('origin')
            origins[origin if isinstance(origin, str) else repr(origin)] += 1
            fields[m.get('field')] += 1
            statuses[m.get('status')] += 1
            if m.get('field') in seen_fields:
                chain_followups += 1
            seen_fields.add(m.get('field'))
            if m.get('field') == run_field:
                run_len += 1
            else:
                run_field, run_len = m.get('field'), 1
            max_chain = max(max_chain, run_len)
            if m.get('status') in yes_shares and 'yes' in m and 'no' in m:
                votes = m['yes'] + m['no']
                if votes:
                    yes_shares[m['status']].append(m['yes'] / votes)
    bare = sum(n for o, n in origins.items() if o == 'ordinary')
    reasoned = sum(n for o, n in origins.items()
                   if isinstance(o, str) and o.startswith('ordinary:'))
    other = total - bare - reasoned
    margins = {}
    for status, shares in yes_shares.items():
        if shares:
            margins[status] = {
                'n': len(shares),
                'mean_yes_share': round(sum(shares) / len(shares), 4),
            }
    return {
        'total': total,
        'bare_ordinary': bare,
        'reasoned_endogenous': reasoned,
        'other_origin': other,
        'origins': dict(origins.most_common()),
        'fields': dict(fields.most_common()),
        'statuses': dict(statuses.most_common()),
        'followup_motions_on_seen_field': chain_followups,
        'max_same_field_run': max_chain,
        'vote_margins': margins,
    }


def audit_institutions(w):
    groups = w.get('institutions') or {}
    statuses = Counter()
    origins = Counter()
    history_entries = 0
    with_close_evidence = 0
    for g in groups.values():
        statuses[g.get('status', 'active')] += 1
        origins[g.get('origin')] += 1
        history_entries += len(g.get('history') or [])
        if g.get('close_evidence'):
            with_close_evidence += 1
    return {
        'total': len(groups),
        'statuses': dict(statuses.most_common()),
        'origins': dict(origins.most_common()),
        'history_entries': history_entries,
        'with_close_evidence': with_close_evidence,
    }


def audit_population_and_phenomena(w):
    actors = w.get('actors') or {}
    alive = sum(1 for a in actors.values() if a.get('alive', True))
    with_parents = sum(1 for a in actors.values() if a.get('parents'))
    ph = w.get('phenomena') or {}
    return {
        'actors': len(actors),
        'actors_alive': alive,
        'actors_with_parents_recorded': with_parents,
        'affect_state_actors': len(w.get('affect_state') or {}),
        'phenomena_items': len(ph.get('items') or {}),
        'phenomena_active': len(ph.get('active') or []),
        'phenomena_latent_causes': len(ph.get('latent_causes') or {}),
        'phenomena_derived': len(ph.get('derived') or {}),
        'phenomena_counterparts': len(ph.get('counterparts') or {}),
        'quasi_parameter_history_periods': len(
            w.get('quasi_parameter_history') or {}),
    }


def audit_world(w):
    return {
        'period': w.get('period'),
        'event_seq': w.get('event_seq'),
        'record_layer': audit_record_layer(w),
        'motions': audit_motions(w),
        'institutions': audit_institutions(w),
        'population_and_phenomena': audit_population_and_phenomena(w),
    }


def load_checkpoint(root_or_dir):
    path = Path(root_or_dir)
    if (path / 'LATEST').exists():
        path = path / (path / 'LATEST').read_text().strip()
    return engine.load(path / 'world.json')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--checkpoint-root')
    group.add_argument('--checkpoint')
    parser.add_argument('--json')
    args = parser.parse_args()
    w = load_checkpoint(args.checkpoint_root or args.checkpoint)
    result = audit_world(w)
    text = json.dumps(result, ensure_ascii=False, indent=1, sort_keys=True)
    if args.json:
        Path(args.json).write_text(text + '\n')
    print(text)


if __name__ == '__main__':
    main()
