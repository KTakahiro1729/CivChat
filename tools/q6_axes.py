"""Q6 law-identification observation axes.

Companion to tools/n9a_axes.py (preregistration J10): the eight N9a
axes are computed by importing that module read-only, and this script
adds the Q6-specific readings fixed by the Q6 preregistration
(2026-12-20, section 5):

  operation_check   per-condition manipulation checks (section 5.3):
                    the payment reasons / recipients / actor counts
                    that must show the condition actually took
                    effect. A condition whose check fails is not
                    described further (preregistration section 5.3).
  measure_split     the three-way measure (need / affordable /
                    consumed) aggregated from the
                    regional_real_economy events, with the gaps
                    purchasing-power shortfall (N-D), supply
                    shortfall (D-C) and total unmet (N-C).
  trade_split       regional trade volume vs realized, aggregated
                    from the same events.
  accounting        background-sector flows from the final world's
                    background_flows ledger (direction and reason
                    breakdown, net inflow), final money stocks and
                    concentration, and the identity check
                    BG balance == -net inflow.
  industries        final market_history snapshot: per-region,
                    per-industry output / planned / price / supply.
  internal_recipients
                    condition (b) only: the distribution of
                    living-cost payments whose payee is not the
                    background sector (recipients, their industries,
                    concentration of received amounts).

The script is observation-side only: it reads the final world and
the event journal of a finished run, consumes no RNG and changes
nothing. A reading whose data source does not exist in the run is
reported as None ('not_computable') instead of being substituted
(preregistration section 5).

Aggregation rules (review fixes for items 63-69):

  * Events are aggregated only from the intervention start period
    recorded in the law_id configuration (one of the keys in
    START_KEYS), when such a record exists. Event-based operation
    checks are reported only when the start period is recorded:
    without it, events from before the intervention cannot be
    separated from events after it, so the check is None instead
    of a count that mixes the two.
  * A field that is not recorded on an event is not treated as
    zero. Per-field totals whose field is missing on any event in
    the aggregation are None, and the recorded/total counts are
    reported alongside ('field_coverage'). The same applies to a
    payment whose 'cents' is not recorded: sums over it are None.
  * The industry breakdown of living-cost receipts uses only the
    industry recorded on the payment event itself (at payment
    time). When a payment carries no such record, the breakdown
    is None instead of classifying past receipts by the final
    world's industry.
  * A background-sector purchase is identified by the payer being
    the background sector together with the payment reason, not
    by the reason alone.
  * The recipient distribution is reported both for recipients
    only and for all actors in the final world (actors who
    received nothing count as zero in the second form).
  * Payment events are aggregated in one streaming pass; no list
    of payment events is kept. Amounts are kept only as a
    value -> count table, from which the percentiles are computed.
  * Percentiles and medians use one rule: the inclusive linear
    interpolation of statistics.quantiles (PERCENTILE_METHOD),
    under which the median of an even-sized sample is the mean
    of the two middle values. The method is named in the output.

    python tools/q6_axes.py --run <run dir> [--label (a)]
"""

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE))
sys.path.insert(0, str(BASE / 'tools'))

import n9a_axes  # noqa: E402

BG = 'BACKGROUND'
LIVING_COST_REASON = '通常生活・組織運営費'
SALE_REASON = '物品・利用権の購入'
BG_PURCHASE_REASONS = ('労働・標準事業の成果購入', '背景読者の購入',
                       '季末未使用需要の精算')
EVENT_KINDS = ('payment', 'sale', 'exchange',
               'regional_real_economy')
START_KEYS = ('started_period', 'start_period', 'applied_period',
              'intervention_period', 'since_period')
PAYEE_INDUSTRY_KEYS = ('payee_industry', 'recipient_industry',
                       'industry')
MEASURE_FIELDS = ('need', 'affordable', 'consumed', 'unmet')
TRADE_FIELDS = ('trade_volume_out', 'trade_realized_out',
                'trade_volume_in', 'trade_realized_in')
PERCENTILE_METHOD = 'inclusive linear interpolation (statistics.quantiles)'


def _intervention_start(cfg):
    for key in START_KEYS:
        value = cfg.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def _value_at(counts, index):
    seen = 0
    for value in sorted(counts):
        seen += counts[value]
        if index < seen:
            return value
    return None


def _percentile_from_counts(counts, q):
    """Percentile under PERCENTILE_METHOD, from a value->count
    table, without expanding the sample."""
    total = sum(counts.values())
    if not total:
        return None
    if total == 1:
        return next(iter(counts))
    pos = q * (total - 1)
    lo = int(pos)
    frac = pos - lo
    low = _value_at(counts, lo)
    if not frac:
        return low
    high = _value_at(counts, lo + 1)
    return low + frac * (high - low)


def _percentile(values, q):
    return _percentile_from_counts(Counter(values), q)


def _median_from_counts(counts):
    return _percentile_from_counts(counts, 0.5)


class _PaymentGroup:
    """Streaming totals for one class of payment events."""

    def __init__(self):
        self.count = 0
        self.cents_total = 0
        self.cents_missing = 0
        self.amounts = Counter()

    def add(self, event):
        self.count += 1
        cents = event.get('cents')
        if isinstance(cents, (int, float)) \
                and not isinstance(cents, bool):
            self.cents_total += cents
            self.amounts[cents] += 1
        else:
            self.cents_missing += 1

    @property
    def cents(self):
        return None if self.cents_missing else self.cents_total


class _FieldTotals:
    """Streaming totals per field; a field missing on any event
    makes that field's total None (not zero)."""

    def __init__(self, fields):
        self.fields = fields
        self.totals = {f: 0 for f in fields}
        self.recorded = Counter()
        self.events = 0

    def add(self, event):
        self.events += 1
        for f in self.fields:
            if event.get(f) is not None:
                self.totals[f] += event[f]
                self.recorded[f] += 1

    def totals_out(self):
        return {f: (self.totals[f]
                    if self.recorded[f] == self.events else None)
                for f in self.fields}

    def coverage(self):
        return {f: {'recorded': self.recorded[f],
                    'events': self.events}
                for f in self.fields}


def _compute_q6(w, events, journal_available=True):
    # journal_available=False means the run has no event journal:
    # event-based readings are then None ('not computable'), never
    # measured zeros (review 78). Final-world readings (accounting,
    # industries, population, the noprof end-state check) remain.
    cfg = w.get('law_id', {})
    start = _intervention_start(cfg)

    all_payments = _PaymentGroup()
    bg_purchase = _PaymentGroup()
    living_to_bg = _PaymentGroup()
    living_to_actors = _PaymentGroup()
    sale_payments = 0
    sales = 0
    exchange_by_activity = Counter()
    received = Counter()
    received_cents_missing = 0
    by_industry = Counter()
    industry_missing = 0
    measure_acc = _FieldTotals(MEASURE_FIELDS)
    trade_acc = _FieldTotals(TRADE_FIELDS)

    for event in events:
        period = event.get('period')
        if start is not None and not (
                isinstance(period, int)
                and not isinstance(period, bool)
                and period >= start):
            continue
        kind = event.get('kind')
        if kind == 'payment':
            all_payments.add(event)
            reason = event.get('reason')
            if reason in BG_PURCHASE_REASONS \
                    and event.get('payer') == BG:
                bg_purchase.add(event)
            if reason == LIVING_COST_REASON:
                if event.get('payee') == BG:
                    living_to_bg.add(event)
                else:
                    living_to_actors.add(event)
                    payee = event.get('payee')
                    cents = event.get('cents')
                    if isinstance(cents, (int, float)) \
                            and not isinstance(cents, bool):
                        received[payee] += cents
                        industry = next(
                            (event[k] for k in PAYEE_INDUSTRY_KEYS
                             if event.get(k) is not None), None)
                        if industry is None:
                            industry_missing += 1
                        else:
                            by_industry[industry] += cents
                    else:
                        received_cents_missing += 1
            if reason == SALE_REASON:
                sale_payments += 1
        elif kind == 'sale':
            sales += 1
        elif kind == 'exchange':
            exchange_by_activity[event.get('activity')] += 1
        elif kind == 'regional_real_economy':
            measure_acc.add(event)
            trade_acc.add(event)

    measure = measure_acc.totals_out()
    measure_coverage = measure_acc.coverage()
    trade = trade_acc.totals_out()
    trade_coverage = trade_acc.coverage()

    out = {'journal_available': journal_available,
           'condition': dict(cfg),
           'background_strength': w.get('background_strength'),
           'aggregation_period': {
               'from_period': start,
               'source': ('law_id configuration' if start is not None
                          else 'not_recorded')}}

    # --- operation checks (preregistration section 5.3) -------------
    # Event-based checks are only reported when the intervention
    # start period is recorded; otherwise pre-intervention events
    # cannot be separated and the check would mix the two.
    check = {}
    if start is not None and journal_available:
        if cfg.get('bothstop') or cfg.get('internal'):
            check['bg_purchase_payments'] = bg_purchase.count
            check['bg_purchase_cents'] = bg_purchase.cents
        if cfg.get('bothstop'):
            check['living_cost_to_bg_payments'] = living_to_bg.count
            check['living_cost_to_bg_cents'] = living_to_bg.cents
            check['living_cost_to_actor_payments'] = \
                living_to_actors.count
        if cfg.get('internal'):
            check['living_cost_to_actor_payments'] = \
                living_to_actors.count
            check['living_cost_to_actor_cents'] = \
                living_to_actors.cents
            check['living_cost_to_bg_cents'] = living_to_bg.cents
        if cfg.get('notrade'):
            check['sale_events'] = sales
            check['sale_payments'] = sale_payments
            check['exchange_events_by_activity'] = dict(
                exchange_by_activity)
    if cfg.get('noprof'):
        import law_id
        excluded = [k for k, a in w['actors'].items()
                    if a.get('alive', a.get('active', True))
                    and law_id.industry_of(a)
                    == law_id.EXCLUDED_INDUSTRY]
        check['excluded_industry_actors_at_end'] = len(excluded)
        check['excluded_actors_at_creation'] = cfg.get(
            'excluded_actors')
    out['operation_check'] = check or None

    # --- (b) recipient distribution ---------------------------------
    if cfg.get('internal'):
        amounts = Counter(received.values())
        total_received = sum(received.values())
        n_recipients = len(received)
        top_n = max(1, -(-n_recipients // 10)) if n_recipients else 0
        ordered = sorted(received.values(), reverse=True)
        universe = [k for k in w['actors'] if k != BG]
        all_counts = Counter()
        for k in universe:
            all_counts[received.get(k, 0)] += 1
        n_all = len(universe)
        top_n_all = max(1, -(-n_all // 10)) if n_all else 0
        ordered_all = []
        for value in sorted(all_counts, reverse=True):
            ordered_all.extend([value] * all_counts[value])
        out['internal_recipients'] = {
            'recipients': n_recipients,
            'actors_at_end': n_all,
            'actors_without_receipts': sum(
                1 for k in universe if k not in received),
            'total_cents': (None if received_cents_missing
                            else total_received),
            'by_industry_cents': (
                dict(by_industry) if not industry_missing
                and not received_cents_missing else None),
            'by_industry_basis': (
                'recorded on the payment event'
                if not industry_missing and not received_cents_missing
                else 'not_recorded'),
            'top_decile_share': (round(sum(ordered[:top_n])
                                       / total_received, 6)
                                 if total_received else None),
            'top_decile_share_all_actors': (
                round(sum(ordered_all[:top_n_all]) / total_received, 6)
                if total_received and n_all else None),
            'median_cents': (_median_from_counts(amounts)
                             if n_recipients else None),
            'median_cents_all_actors': (
                _median_from_counts(all_counts) if n_all else None),
            'median_method': PERCENTILE_METHOD,
        } if all_payments.count and journal_available else None
    else:
        out['internal_recipients'] = None

    # --- three-way measure and trade split ---------------------------
    if measure_acc.events:
        def gap(a, b):
            return None if a is None or b is None else a - b
        out['measure_split'] = {
            'need': measure['need'],
            'affordable': measure['affordable'],
            'consumed': measure['consumed'],
            'purchasing_power_shortfall': gap(measure['need'],
                                              measure['affordable']),
            'supply_shortfall': gap(measure['affordable'],
                                    measure['consumed']),
            'total_unmet': gap(measure['need'], measure['consumed']),
            'recorded_unmet': measure['unmet'],
            'field_coverage': measure_coverage,
        }
    else:
        out['measure_split'] = None
    if trade_acc.events:
        trade_out = dict(trade)
        trade_out['field_coverage'] = trade_coverage
        out['trade_split'] = trade_out
    else:
        out['trade_split'] = None

    # --- accounting structure ---------------------------------------
    flows = w.get('background_flows', {})
    if flows:
        by_reason = {}
        net = 0
        for row in flows.values():
            net += row.get('out', 0) - row.get('in', 0)
            for reason, tag in row.get('by_reason', {}).items():
                agg = by_reason.setdefault(reason, {'in': 0, 'out': 0})
                agg['in'] += tag.get('in', 0)
                agg['out'] += tag.get('out', 0)
        stocks = [v for k, v in w['money'].items() if k != BG]
        total_stock = sum(stocks)
        ordered = sorted(stocks, reverse=True)
        top_n = max(1, -(-len(ordered) // 10)) if ordered else 0
        out['accounting'] = {
            'net_bg_inflow_to_actors': net,
            'by_reason': by_reason,
            'bg_balance': w['money'].get(BG),
            'identity_bg_balance_eq_minus_net': (
                w['money'].get(BG) == -net),
            'final_stocks': {
                'actors': len(stocks),
                'total_cents': total_stock,
                'zero_balance_share': (round(
                    sum(1 for v in stocks if v == 0) / len(stocks), 6)
                    if stocks else None),
                'top_decile_share': (round(
                    sum(ordered[:top_n]) / total_stock, 6)
                    if total_stock else None),
            },
            'payment_cents_percentiles': {
                'p50': _percentile_from_counts(all_payments.amounts,
                                               0.5),
                'p90': _percentile_from_counts(all_payments.amounts,
                                               0.9),
                'p99': _percentile_from_counts(all_payments.amounts,
                                               0.99),
                'method': PERCENTILE_METHOD,
            } if all_payments.amounts else None,
        }
    else:
        out['accounting'] = None

    # --- industry snapshot -------------------------------------------
    history = w.get('market_history') or []
    if history:
        out['industries'] = {
            region: {ind: {k: row.get(k) for k in
                           ('output', 'planned', 'price', 'supply')}
                     for ind, row in m.get('industries', {}).items()}
            for region, m in history[-1].items()
        }
    else:
        out['industries'] = None

    out['population'] = {
        'actors_at_end': len(w['actors']),
        'population_history_last': (w['population_history'][-1]
                                    if w.get('population_history')
                                    else None),
    }
    return out


def compute_q6(root):
    root = Path(root)
    import run as run_module
    w, _plan = run_module.load(root)
    if not n9a_axes.journal_available(root):
        return _compute_q6(w, (), journal_available=False)
    return _compute_q6(w, n9a_axes._iter_events(root, EVENT_KINDS))


def compute_all(root):
    return {'axes': n9a_axes.compute_axes(root), 'q6': compute_q6(root)}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    parser.add_argument('--label')
    args = parser.parse_args(argv)
    result = compute_all(args.run)
    out = {'run': str(args.run), 'label': args.label, **result}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
