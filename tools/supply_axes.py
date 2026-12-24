"""Supply-principle experiment (Q7) observation axes S1-S5.

Definitions are fixed by the preregistration document
(~/workspace/civchat/CivChat_供給原理実験_事前登録_2026-12-20.md
section 5.2) before the runs exist:

Naming note (fixed 2026-12-20, large-review package 3 #22): the
condition name 'unconditional' (無条件で) means only that the seasonal
envelope's per-person allocation weights are uniform (weight 1 for
everyone). It is NOT an unconditional benefit: payment still goes
through the common purchase skeleton and is capped by each person's
quoted labour output, so a person with zero labour output receives
zero. The name is kept unchanged because it is a stored world value
('supply_principle') and a CLI flag value: renaming it would break
saved worlds and recorded runs. Read and report results as
"equal weighting of the purchase envelope", never as
"unconditional grants".

    python tools/supply_axes.py --run <run dir> [--label B]

Observation-side only: reads the event journal and the final world,
consumes no RNG and changes nothing. Data sources are limited to
those common to all conditions (payment / activity /
regional_real_economy events, the final world, and the engine's
background_flows ledger). An axis whose data source does not exist
reports None ('not_computable') instead of substituting another
source (preregistration section 5). The eight main axes of the N9a
preregistration are computed by tools/n9a_axes.py unchanged and are
not duplicated here.

Axes:
  S1 supply_distribution
      Per recipient actor, the total background-purchase receipts
      (payment events whose reason is one of SUPPLY_REASONS and
      whose recipient is the actor), over the whole run and per
      100-period block: Gini coefficient over the recipient
      universe, the share of the top 10% of recipients, and the
      share of the universe that received zero. Blocks are the
      100-period ranges starting at period 1 (block 0 is periods
      1-100, block 1 is 101-200, ...), because journal periods start
      at 1. Every block up to the final period is reported, including
      blocks with no supply payment at all (review 126/132). The
      recipient universe is not fixed to the final world: per block
      it is the actors present in that block, derived from the final
      world plus the journal's adult_entry / organization_entry and
      death events and the actors observed in the journal, so an
      actor who joined later is not counted in earlier blocks and
      an actor who left or died is not counted in later blocks and
      is not dropped from earlier ones (review 133). The whole-run
      universe is the union of the per-block universes. A cross-check
      total from background_flows (by_reason outflows for the same
      reasons) is annexed when the ledger exists. When the journal
      itself is missing (or yields no events at all), S1 reports
      None instead of a measured-looking zero row (review 131).
  S2 principle_correlation (manipulation check)
      Per actor, total receipts (as in S1) against each principle
      variable's per-actor total, as Spearman rank correlations.
      All variables use one common population (review 128): the
      actors for whom every computable variable has a recorded
      value. A missing record is not a measured zero (review 129):
      for the world totals (need / creative) only actors present as
      keys in the total are recorded (a key recorded with value 0
      counts as recorded); for relational only final-world actors
      have a recorded degree. Receipts and the event-based activity
      total are recorded for every actor in the whole-run universe
      when the journal exists, because the journal records those
      events for everyone, so absence there is a measured zero:
        activity   activity events with activity in
                   (work, production): hours + successes summed.
        need       per-actor totals from w['supply_need_total'],
                   recorded by engine.begin in configured worlds.
                   Absent key -> this variable is not computable
                   (no substitute source, preregistration 5.2).
        relational neighbour degree in the final world
                   (len of w['neighbors'][actor]); period-resolved
                   relation amounts are not available and that is
                   stated in the output note.
        creative   w['supply_creative_total'] (configured worlds),
                   cross-checked against activity events for
                   create / publication successes; the event-based
                   series is used when the world key is absent.
      Whether the own-principle variable has the highest
      correlation is a manipulation check only, recorded separately
      from the descriptive results. 'Highest' means strictly
      greater than every other computable variable (review 130):
      a tie is reported separately as own_tied_highest, together
      with the margin to the best other variable.
  S3 turnover
      Per 100-period block: recipient set, its Jaccard overlap with
      the immediately preceding block (empty blocks included, so
      the comparison is never silently against the last block that
      had a payment; review 126/127), total receipts and recipient
      count.
  S4 non_fiscal_subtotal
      Total payment flow minus the fiscal circulation: payments
      with reason '集約部門からの公収入' (public revenue, law 8)
      and '通常生活・組織運営費' (living / operating costs,
      law 12) are excluded; the excluded amounts are annexed.
      When the journal is missing, S4 reports None instead of a
      zero total (review 131).
  S5 real_economy_fulfilment
      From regional_real_economy events: per 100-period block, the
      summed unmet and consumed amounts and the unmet ratio
      unmet / (unmet + consumed). Blocks with no such event are
      reported with zero amounts and a None ratio. No such events
      at all -> not computable.
"""

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
sys.path.insert(0, str(BASE / 'tools'))

import n9a_axes  # noqa: E402  (reuses the journal reader)

SUPPLY_REASONS = ('労働・標準事業の成果購入', '背景読者の購入',
                  '季末未使用需要の精算')
FISCAL_REASONS = ('集約部門からの公収入', '通常生活・組織運営費')
BG = 'BACKGROUND'
BLOCK = 100


def _gini(values):
    values = sorted(values)
    n = len(values)
    total = sum(values)
    if not n or total <= 0:
        return None
    cum = sum((i + 1) * v for i, v in enumerate(values))
    return round((2 * cum) / (n * total) - (n + 1) / n, 6)


def _block_of(period):
    """Block index for a journal period. Journal periods start at
    1 (engine.log records w['period'] + 1), so block 0 must cover
    periods 1-100 inclusive (review 132)."""
    return (max(period, 1) - 1) // BLOCK


def _distribution_row(totals, universe):
    vals = [totals.get(k, 0) for k in universe]
    total = sum(vals)
    if not universe:
        return {'recipients': 0, 'universe': 0, 'total_cents': 0,
                'gini': None, 'top_decile_share': None,
                'zero_share': None}
    ordered = sorted(vals, reverse=True)
    top_n = max(1, -(-len(ordered) // 10))
    return {
        'recipients': sum(1 for v in vals if v > 0),
        'universe': len(universe),
        'total_cents': total,
        'gini': _gini(vals),
        'top_decile_share': (round(sum(ordered[:top_n]) / total, 6)
                             if total else None),
        'zero_share': round(sum(1 for v in vals if v == 0)
                            / len(vals), 6),
    }


def _ranks(values):
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for t in range(i, j + 1):
            ranks[order[t]] = avg
        i = j + 1
    return ranks


def _spearman(xs, ys):
    if len(xs) < 3:
        return None
    rx, ry = _ranks(xs), _ranks(ys)
    n = len(xs)
    mx = sum(rx) / n
    my = sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = (sum((a - mx) ** 2 for a in rx)
           * sum((b - my) ** 2 for b in ry)) ** 0.5
    if not den:
        return None
    return round(num / den, 6)


def compute_axes(root):
    root = Path(root)
    import run as run_module
    w, _plan = run_module.load(root)
    final_actors = [k for k in w.get('actors', {}) if k != BG]
    final_set = set(final_actors)

    receipts = Counter()
    receipts_block = defaultdict(Counter)
    activity_totals = Counter()
    creative_events = Counter()
    fiscal = Counter()
    total_payment = 0
    unmet_block = Counter()
    consumed_block = Counter()
    saw_real = False
    saw_any_event = False
    max_period = 0
    entry_period = {}
    death_period = {}
    first_seen = {}
    last_seen = {}

    kinds = ('payment', 'activity', 'regional_real_economy',
             'adult_entry', 'organization_entry', 'death')
    # A missing journal is not zero events (reviews 78/131): the
    # reader now raises on a missing journal, so check first and
    # let the journal_available logic below report None axes.
    events = (n9a_axes._iter_events(root, kinds)
              if n9a_axes.journal_available(root) else ())
    for event in events:
        saw_any_event = True
        kind = event.get('kind')
        period = event.get('period', 0)
        max_period = max(max_period, period)
        block = _block_of(period)
        observed = [event.get('actor')]
        if kind == 'payment':
            observed.append(event.get('payee'))
        for actor in observed:
            if actor in (None, BG):
                continue
            if actor not in first_seen or period < first_seen[actor]:
                first_seen[actor] = period
            if actor not in last_seen or period > last_seen[actor]:
                last_seen[actor] = period
        if kind == 'payment':
            cents = event.get('cents', 0)
            total_payment += cents
            reason = event.get('reason')
            if reason in FISCAL_REASONS:
                fiscal[reason] += cents
            if reason in SUPPLY_REASONS and event.get('payee') not in (None, BG):
                receipts[event['payee']] += cents
                receipts_block[block][event['payee']] += cents
        elif kind == 'activity':
            name = event.get('activity')
            actor = event.get('actor')
            if name in ('work', 'production'):
                activity_totals[actor] += (event.get('hours', 0)
                                           + event.get('successes', 0))
            if name in ('create', 'publication'):
                creative_events[actor] += event.get('successes', 0)
        elif kind == 'regional_real_economy':
            saw_real = True
            unmet_block[block] += event.get('unmet', 0)
            consumed_block[block] += event.get('consumed', 0)
        elif kind in ('adult_entry', 'organization_entry'):
            actor = event.get('actor')
            if actor not in (None, BG):
                entry_period[actor] = min(
                    period, entry_period.get(actor, period))
        elif kind == 'death':
            actor = event.get('actor')
            if actor not in (None, BG):
                death_period[actor] = period

    # Review 131: a missing journal (no events.sqlite, hence no
    # events at all) is 'not computable', not a measured zero.
    journal_available = (root / 'events.sqlite').is_file() and saw_any_event
    end_period = max(w.get('period', 0), max_period)
    block_ids = (list(range(_block_of(end_period) + 1))
                 if end_period >= 1 else [])

    # Review 133: per-block universes. An actor is present in a
    # block when its presence interval overlaps the block: entry
    # actors from their entry period, final-world actors without an
    # entry event from period 1, actors no longer in the final world
    # from their first to their last journal observation, and any
    # actor only up to its death period when a death event exists.
    def _present(actor, block):
        start_b = block * BLOCK + 1
        end_b = (block + 1) * BLOCK
        if actor in entry_period:
            start = entry_period[actor]
        elif actor in final_set:
            start = 1
        else:
            start = first_seen.get(actor, 1)
        if actor in death_period:
            end = death_period[actor]
        elif actor in final_set:
            end = end_period
        else:
            end = last_seen.get(actor, start)
        return start <= end_b and end >= start_b

    all_actors = sorted(
        (final_set | set(first_seen) | set(entry_period)
         | set(death_period)) - {BG, None})
    block_universes = {b: [k for k in all_actors if _present(k, b)]
                       for b in block_ids}
    universe = [k for k in all_actors
                if any(k in block_universes[b] for b in block_ids)]

    axes = {}

    # S1 (reviews 126, 131, 132, 133): every block in range is
    # reported, with that block's own universe.
    if journal_available and universe:
        blocks = {}
        for block in block_ids:
            blocks[str(block)] = _distribution_row(
                receipts_block.get(block, {}), block_universes[block])
        s1 = _distribution_row(receipts, universe)
        s1['blocks'] = blocks
        ledger = w.get('background_flows')
        if ledger:
            cross = 0
            for row in ledger.values():
                for reason in SUPPLY_REASONS:
                    cell = row.get('by_reason', {}).get(reason, {})
                    cross += cell.get('out', 0) - cell.get('in', 0)
            s1['background_flows_crosscheck_cents'] = cross
    else:
        s1 = None
    axes['S1_supply_distribution'] = s1

    # S2
    variables = {}
    variables['activity'] = dict(activity_totals)
    if 'supply_need_total' in w:
        variables['need'] = dict(w['supply_need_total'])
    else:
        variables['need'] = None
    neighbors = w.get('neighbors', {})
    variables['relational'] = {k: len(neighbors.get(k, []))
                               for k in universe}
    if 'supply_creative_total' in w:
        variables['creative'] = dict(w['supply_creative_total'])
    elif creative_events:
        variables['creative'] = dict(creative_events)
    else:
        variables['creative'] = None
    # Reviews 128/129: one common population for every variable --
    # the actors with a recorded value for every computable
    # variable. Missing records are excluded, never filled with 0;
    # a value recorded as 0 (key present) stays in the population.
    recorded = {}
    if journal_available:
        recorded['activity'] = set(universe)
        recorded['relational'] = set(final_actors)
        if variables['need'] is not None:
            recorded['need'] = set(variables['need'])
        if variables['creative'] is not None:
            recorded['creative'] = set(variables['creative'])
    common = [k for k in universe
              if all(k in recorded[name] for name in recorded
                     if variables.get(name) is not None)]
    if not journal_available:
        common = []
    correlations = {}
    for name, series in variables.items():
        if series is None or not journal_available:
            correlations[name] = None
            continue
        xs = [receipts.get(k, 0) for k in common]
        ys = [series.get(k, 0) for k in common]
        correlations[name] = _spearman(xs, ys)
    own = {'activity': 'activity', 'need': 'need',
           'unconditional': None, 'random': None,
           'relational': 'relational', 'creative': 'creative',
           'none': None}.get(w.get('supply_principle'))
    check = None
    if own and correlations.get(own) is not None:
        others = [v for k2, v in correlations.items()
                  if k2 != own and v is not None]
        if others:
            best_other = max(others)
            check = {'own_variable': own,
                     'own_correlation': correlations[own],
                     # Review 130: a tie is not 'highest'.
                     'own_is_highest': correlations[own] > best_other,
                     'own_tied_highest': (correlations[own] == best_other),
                     'margin_to_best_other': round(
                         correlations[own] - best_other, 6)}
        else:
            check = {'own_variable': own,
                     'own_correlation': correlations[own],
                     'own_is_highest': None,
                     'own_tied_highest': None,
                     'margin_to_best_other': None}
    axes['S2_principle_correlation'] = {
        'correlations': correlations,
        'population_size': len(common),
        'recorded_counts': {name: (len(recorded[name])
                                   if name in recorded else None)
                            for name in variables},
        'manipulation_check': check,
        'note': ('relational uses the final-world degree only; '
                 'period-resolved relation amounts are not '
                 'available in the journal'),
    }

    # S3 (reviews 126/127): every block in range, compared with the
    # immediately preceding block even when that block was empty.
    if journal_available and block_ids:
        s3 = {}
        prev_set = None
        for block in block_ids:
            current = {k for k, v in receipts_block.get(block, {}).items()
                       if v > 0}
            s3[str(block)] = {
                'recipients': len(current),
                'total_cents': sum(receipts_block.get(block, {}).values()),
                'jaccard_with_previous': (
                    round(len(current & prev_set)
                          / len(current | prev_set), 6)
                    if prev_set is not None and (current | prev_set)
                    else None),
            }
            prev_set = current
        axes['S3_turnover'] = s3
    else:
        axes['S3_turnover'] = None

    # S4 (review 131)
    if journal_available:
        axes['S4_non_fiscal_subtotal'] = {
            'total_payment_cents': total_payment,
            'excluded_fiscal_cents': dict(fiscal),
            'non_fiscal_cents': total_payment - sum(fiscal.values()),
        }
    else:
        axes['S4_non_fiscal_subtotal'] = None

    # S5: every block in range when the data source exists at all.
    if saw_real:
        s5 = {}
        for block in block_ids:
            unmet = unmet_block.get(block, 0)
            consumed = consumed_block.get(block, 0)
            s5[str(block)] = {
                'unmet': unmet,
                'consumed': consumed,
                'unmet_ratio': (round(unmet / (unmet + consumed), 6)
                                if unmet + consumed else None),
            }
        axes['S5_real_economy_fulfilment'] = s5
    else:
        axes['S5_real_economy_fulfilment'] = None

    return axes


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    parser.add_argument('--label')
    args = parser.parse_args(argv)
    axes = compute_axes(args.run)
    out = {'run': str(args.run), 'label': args.label, 'axes': axes}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
