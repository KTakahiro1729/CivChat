"""Item 28 preregistered observation axes (separation and recontact).

The axis definitions are fixed by the preregistration document
(~/workspace/civchat/CivChat_項目28事前登録_2026-12-19.md section 2)
*before* the item-28 runs exist, so that when the runs complete the
measurement runs mechanically:

    python tools/item28_axes.py --run <run dir> [--label SEP]

The script is observation-side only: it reads the final world and
the event journal of a finished run, consumes no RNG and changes
nothing. An axis whose data source does not exist in a condition
reports None ('not_computable') instead of substituting another
source (preregistration section 5).

Axes (preregistration section 2):
  institution_classification
      Classification acts recorded in the econ record layer with
      origin 'institution' (the wiring added by the naming /
      classification record unit, PR #101): founding kind
      assignments (field 'kind') and 'recognizes' relations
      (field 'relation'). For 'recognizes', whether actor and
      target institutions sit at the same site in the final world
      is annexed (same_site / cross_site / unknown).
  all_naming_acts
      The whole econ_namings layer by origin and act, as context:
      the retro check on run100_sfoff found no in-world other-
      group descriptions at all, so the baseline expectation is
      that only the institution-origin acts above are new.
  contact_events
      Cross-site contact in the event journal: travel events by
      origin/destination pair, and exchange events split by mode
      (in person = same location, by mail = different location).
      During a separation window this axis is the integrity check
      (cross-site contact must be zero inside the window); after
      recontact it is the exposure measure.
  institution_merges
      institution_merge / institution_merged events, the only
      inter-group events found by the retro check (66 in
      run100_sfoff, all 'overlap').
"""

import argparse
import json
import sqlite3
import statistics
import sys
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))

EVENT_KINDS = ('travel', 'exchange', 'institution_merge',
               'institution_merged')


def _iter_events(root, kinds):
    """Yield event payloads (dicts) for the given kinds, in journal
    order, following the established reader pattern (cold segments
    via event_archive, hot segments via the events view)."""
    import event_archive
    import event_journal
    from event_codec import decode
    path = root / 'events.sqlite'
    if not path.is_file():
        return
    wanted = set(kinds)
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro',
                         uri=True) as db:
        rows, _base = event_journal.lineage(
            db, (root / 'LATEST').read_text().strip())
        for _parent, segment, _first, _last in rows:
            cold = {}
            for kind in wanted:
                archived = event_archive.rows(root, db, segment,
                                              kind=kind)
                if archived is not None:
                    cold[kind] = [json.loads(x[3]) for x in archived]
            if cold:
                for kind in wanted:
                    yield from cold.get(kind, [])
                continue
            marks = ','.join('?' for _ in wanted)
            query = ('SELECT payload FROM events WHERE segment=? '
                     f'AND kind IN ({marks}) ORDER BY id')
            for (payload,) in db.execute(
                    query, [segment, *sorted(wanted)]):
                yield json.loads(decode(payload))


def _distribution(values):
    if not values:
        return None
    return {'count': len(values), 'min': min(values),
            'median': statistics.median(values),
            'max': max(values),
            'mean': round(statistics.fmean(values), 6)}


def compute_axes(root):
    root = Path(root)
    import run as run_module
    w, _plan = run_module.load(root)

    institutions = w.get('institutions', {})

    namings = w.get('econ_namings')
    if namings is None:
        institution_classification = None
        all_naming_acts = None
    else:
        by_origin_act = Counter()
        inst_periods = []
        by_field = Counter()
        by_value = Counter()
        recognizes_site = Counter()
        for record in namings:
            by_origin_act[(record.get('origin'),
                           record.get('act'))] += 1
            if record.get('origin') != 'institution':
                continue
            inst_periods.append(record.get('period'))
            by_field[record.get('field')] += 1
            by_value[(record.get('field'),
                      record.get('value'))] += 1
            if (record.get('field') == 'relation'
                    and record.get('value') == 'recognizes'):
                actor = institutions.get(record.get('by'), {})
                target = institutions.get(record.get('target'), {})
                a_site = actor.get('site')
                t_site = target.get('site')
                if a_site is None or t_site is None:
                    recognizes_site['unknown'] += 1
                elif a_site == t_site:
                    recognizes_site['same_site'] += 1
                else:
                    recognizes_site['cross_site'] += 1
        institution_classification = {
            'total': sum(by_field.values()),
            'by_field': dict(by_field),
            'by_value': {f'{f}={v}': n
                         for (f, v), n in sorted(by_value.items())},
            'periods': _distribution(
                [p for p in inst_periods if p is not None]),
            'recognizes_site': dict(recognizes_site),
        }
        all_naming_acts = {
            'total': len(namings),
            'by_origin_act': {f'{o}/{a}': n for (o, a), n
                              in sorted(by_origin_act.items())},
        }

    travel_pairs = Counter()
    exchange_modes = Counter()
    merges = 0
    for event in _iter_events(root, EVENT_KINDS):
        kind = event.get('kind')
        if kind == 'travel':
            travel_pairs[(event.get('origin'),
                          event.get('destination'))] += 1
        elif kind == 'exchange':
            exchange_modes[event.get('mode')] += 1
        elif kind in ('institution_merge', 'institution_merged'):
            merges += 1
    contact_events = {
        'travel_total': sum(travel_pairs.values()),
        'travel_pairs': {f'{a}->{b}': n for (a, b), n
                         in sorted(travel_pairs.items())},
        'exchange_by_mode': dict(exchange_modes),
    }

    return {
        'period': w.get('period'),
        'institution_classification': institution_classification,
        'all_naming_acts': all_naming_acts,
        'contact_events': contact_events,
        'institution_merges': merges,
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    parser.add_argument('--label', default=None)
    parser.add_argument('--out', default=None)
    args = parser.parse_args(argv)
    axes = compute_axes(args.run)
    if args.label:
        axes = {'label': args.label, **axes}
    text = json.dumps(axes, ensure_ascii=False, indent=2,
                      sort_keys=True)
    if args.out:
        Path(args.out).write_text(text + '\n')
    print(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
