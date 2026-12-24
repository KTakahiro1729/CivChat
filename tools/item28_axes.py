"""Item 28 preregistered observation axes (separation and recontact).

The axis definitions are fixed by the preregistration document
(docs/item28_preregistration_2026-12-19.md section 2, fixed into
the repository 2026-12-20; the original is
~/workspace/civchat/CivChat_項目28事前登録_2026-12-19.md) *before*
the item-28 runs exist, so that when the runs complete the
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
      is annexed (same_site / cross_site / unknown). The same acts
      are also broken down by site and by period phase
      (by_site / by_period_phase, review package 5 E3), and by
      the two combined (by_site_and_period_phase), because the
      separate breakdowns cannot distinguish accumulation at one
      site inside the window from accumulation at another site
      after it: the site
      is the acting institution's site in the final world -- the
      preregistration section 2 definition, whose measurement
      constraint is recorded in the preregistration (see the E6
      note there); an act whose institution is absent from the
      final world falls under 'unknown'. Period phases are
      relative to the world's separation declaration
      (before_window / in_window / after_window); a run without
      a declaration (a control run) can be given the same periods
      as an analysis window (--window-start / --window-end, or
      compute_axes' analysis_window), recorded in the output as
      period_phase_source; without either, every act is
      'no_separation_window', and an act without a period is
      'unknown_period'.
  all_naming_acts
      The whole econ_namings layer by origin and act, as context:
      the retro check on run100_sfoff found no in-world other-
      group descriptions at all, so the baseline expectation is
      that only the institution-origin acts above are new.
  contact_events
      Cross-site contact in the event journal, all periods: travel
      events by origin/destination pair, and exchange events split
      by mode (in person = same location, by mail = different
      location). This is the exposure measure (before the window,
      inside it, and after recontact, undifferentiated). All
      journal-derived axes (contact_events, separation_integrity,
      institution_merges) are None when the event journal is
      missing or fails the integrity check below (review package
      5 E4): a missing record is 'not computable', never a
      fabricated zero -- in a separation run, zero contact is the
      evidence that the intervention held, so it must not be
      produced by an absent journal.
  event_journal
      The journal integrity check (review package 5 E5): whether
      events.sqlite exists, and whether the lineage of the
      checkpoint pinned at the start of the measurement is
      non-empty, reaches a root checkpoint, is contiguous across
      segments, ends at the world's event_seq, and has every
      segment pass event_archive.check_coverage with full=True
      (block contents / hot-row counts verified, not just
      ranges). The same pinned checkpoint is used for the event
      iteration, so the check and the counts always cover the
      same history. The check result rides along so a reader can
      see which axes were computable and why.
  separation_integrity
      The separation integrity check (external review 2026-12-20,
      finding 4: contact_events alone cannot check it, because it
      never reads the declaration). Reads the world's separation
      declaration and counts, inside the window only, the contact
      between the declared pair of sites: travel between the pair
      (exact: origin/destination and period are all recorded), and
      mail exchanges between the pair (the actor's site is the
      recorded origin; the peer's site is the site recorded for
      the peer at that point of the journal -- the origin of the
      peer's own exchange and travel events, with the final-world
      location only as the last observation -- so a peer who
      moved after an exchange does not change how that exchange
      is classified). The preregistration section 5 stop rule reads
      these two counts: either being non-zero means the separation
      did not hold. A third quantity, third-site in-person
      candidates (residents of the two sites meeting in person at
      a third site, which separation.blocks does not suppress
      because it judges the current location), is reported as
      candidates and is *not* part of the stop rule: the
      intervention's definition covers direct pair contact, and
      the third-site route is measured, not assumed away. When
      the journal records where such a meeting took place (the
      destination of the actor's travel event in the same period)
      and that place is one of the pair's own sites, the meeting
      is direct pair contact at a pair site and is reported
      separately (in_person_between_pair_at_pair_site_in_window)
      instead of as a third-site candidate; a meeting whose place
      is not recorded stays a candidate.
      None when the world carries no declaration, and also None
      when the journal is missing or unverified (a window count of
      zero is only meaningful from a verified journal).
  institution_merges
      institution_merge events, the only inter-group events found
      by the retro check (66 in run100_sfoff, all 'overlap'). One
      merge records both institution_merged (the close record)
      and institution_merge (the merge act); only the latter is
      counted, so one merge counts once (new review F-14).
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

EVENT_KINDS = ('travel', 'exchange', 'institution_merge')


_READ_LATEST = object()


def _iter_events(root, kinds, checkpoint=_READ_LATEST):
    """Yield event payloads (dicts) for the given kinds, in journal
    order, following the established reader pattern (cold segments
    via event_archive, hot segments via the events view).

    'checkpoint' pins the lineage that is read: when a checkpoint
    name is passed, LATEST is not read again here, so the events
    come from the same checkpoint the caller already checked. The
    default (no argument) keeps the previous behaviour of reading
    LATEST at call time. A pinned checkpoint of None means no
    checkpoint was available at pinning time and yields nothing."""
    import event_archive
    import event_journal
    from event_codec import decode
    path = root / 'events.sqlite'
    if not path.is_file():
        return
    if checkpoint is None:
        return
    if checkpoint is _READ_LATEST:
        checkpoint = (root / 'LATEST').read_text().strip()
    wanted = set(kinds)
    with sqlite3.connect(path.resolve().as_uri() + '?mode=ro',
                         uri=True) as db:
        rows, _base = event_journal.lineage(db, checkpoint)
        for _parent, segment, _first, _last in rows:
            cold = {}
            for kind in wanted:
                archived = event_archive.rows(root, db, segment,
                                              kind=kind)
                if archived is not None:
                    cold[kind] = [json.loads(x[3]) for x in archived]
            if cold:
                # Journal order across kinds: grouping by kind made
                # the order depend on set iteration (hash seed),
                # the same defect as new review F-04.
                archived = [event for kind in wanted
                            for event in cold.get(kind, [])]
                archived.sort(key=lambda event: event.get('id', 0))
                yield from archived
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


def journal_status(root, checkpoint=_READ_LATEST,
                   expected_last_id=None):
    """Journal presence and integrity (review package 5 E4/E5).

    Returns a plain dict: 'present' (events.sqlite exists),
    'coverage_ok' (True only when the lineage is non-empty, reaches
    a root checkpoint, is contiguous across segments, and every
    lineage segment passes event_archive.check_coverage with
    full=True; False when any of that fails; None when there is no
    journal to check), the 'errors', and the lineage 'segments'
    count. An empty lineage is a failed check, not a pass: a
    journal whose segments are all missing must not produce a
    verified zero-contact result. When 'expected_last_id' is given
    (the world's event_seq), the lineage must end at exactly that
    event id. 'checkpoint' pins which checkpoint's lineage is
    checked (see _iter_events); the default reads LATEST at call
    time. Any exception while opening or walking the journal is a
    failed check, not a silent pass."""
    root = Path(root)
    path = root / 'events.sqlite'
    if not path.is_file():
        return {'present': False, 'coverage_ok': None,
                'segments': 0, 'errors': ['events.sqlite not found']}
    if checkpoint is None:
        return {'present': True, 'coverage_ok': False,
                'segments': 0,
                'errors': ['no checkpoint available to check']}
    import event_archive
    import event_journal
    try:
        with sqlite3.connect(path.resolve().as_uri() + '?mode=ro',
                             uri=True) as db:
            if checkpoint is _READ_LATEST:
                checkpoint = (root / 'LATEST').read_text().strip()
            rows, base = event_journal.lineage(db, checkpoint)
            errors = []
            if base:
                errors.append(
                    f'lineage stops before a root checkpoint: '
                    f'{base} has no segment row')
            if not rows:
                errors.append(
                    f'lineage is empty for checkpoint {checkpoint}')
            try:
                event_journal.check_lineage_continuity(rows)
            except ValueError as exc:
                errors.append(str(exc))
            if (expected_last_id is not None and rows
                    and rows[-1][3] != expected_last_id):
                errors.append(
                    f'lineage ends at event {rows[-1][3]}, '
                    f'expected {expected_last_id}')
            for _parent, segment, first, last in rows:
                try:
                    event_archive.check_coverage(
                        root, db, segment, first, last, full=True)
                except Exception as exc:  # a failed segment is data
                    errors.append(f'{segment}: {exc}')
    except Exception as exc:  # unreadable journal: not computable
        return {'present': True, 'coverage_ok': False,
                'segments': 0, 'errors': [str(exc)]}
    return {'present': True, 'coverage_ok': not errors,
            'segments': len(rows), 'errors': errors}


def _recognizes_relation(record, institutions):
    """same_site / cross_site / unknown for a 'recognizes' record,
    or None for other records. Sites come from the final world
    (preregistration section 2; the E6 constraint)."""
    if not (record.get('field') == 'relation'
            and record.get('value') == 'recognizes'):
        return None
    a_site = institutions.get(record.get('by'), {}).get('site')
    t_site = institutions.get(record.get('target'), {}).get('site')
    if a_site is None or t_site is None:
        return 'unknown'
    return 'same_site' if a_site == t_site else 'cross_site'


def _window_bounds(window):
    """(start, end) for a window given as a declaration-style dict
    ({'start': ..., 'end': ...}) or a (start, end) pair; None when
    there is no window."""
    if not window:
        return None
    if isinstance(window, dict):
        return window['start'], window['end']
    start, end = window
    return start, end


def _period_phase(period, decl, analysis_window=None):
    """The period phase of an act relative to the separation
    declaration (review package 5 E3). When the world carries no
    declaration but the caller supplies an analysis window (a
    start/end pair independent of any intervention, so a control
    run can be split at the same periods as a separation run), the
    phases are taken from that window instead; only a run with
    neither falls under 'no_separation_window'."""
    if period is None:
        return 'unknown_period'
    bounds = _window_bounds(decl) or _window_bounds(analysis_window)
    if bounds is None:
        return 'no_separation_window'
    start, end = bounds
    if period < start:
        return 'before_window'
    if period < end:
        return 'in_window'
    return 'after_window'


def classification_breakdown(records, institutions, decl,
                             analysis_window=None):
    """Site and period-phase breakdowns of institution-origin
    classification acts (review package 5 E3). Pure: records are
    econ_namings dicts already filtered to origin 'institution';
    the site is the acting institution's ('by') site in the final
    world, 'unknown' when it is not there. Each bucket carries the
    same shape as the world-wide axis (total / by_field / by_value
    / periods / recognizes_site) so the preregistration section 3
    questions -- accumulation inside each site during the window,
    cross_site acts after recontact -- read off directly. Alongside
    the two separate breakdowns, 'by_site_and_period_phase' carries
    the site x period-phase cross-tabulation: the separate margins
    cannot distinguish a world where site A accumulated in the
    window and site B after it from the reverse, and the section 3
    question is exactly about that combination."""
    buckets = {'by_site': {}, 'by_period_phase': {},
               'by_site_and_period_phase': {}}

    def bucket(store, key):
        if key not in store:
            store[key] = {'total': 0, 'by_field': Counter(),
                          'by_value': Counter(), 'periods': [],
                          'recognizes_site': Counter()}
        return store[key]

    for record in records:
        site = institutions.get(
            record.get('by'), {}).get('site') or 'unknown'
        phase = _period_phase(record.get('period'), decl,
                              analysis_window)
        cross = buckets['by_site_and_period_phase'].setdefault(
            site, {})
        targets = (bucket(buckets['by_site'], site),
                   bucket(buckets['by_period_phase'], phase),
                   bucket(cross, phase))
        for entry in targets:
            entry['total'] += 1
            entry['by_field'][record.get('field')] += 1
            entry['by_value'][(record.get('field'),
                               record.get('value'))] += 1
            if record.get('period') is not None:
                entry['periods'].append(record['period'])
            relation = _recognizes_relation(record, institutions)
            if relation is not None:
                entry['recognizes_site'][relation] += 1

    def plain(store):
        return {key: {'total': entry['total'],
                      'by_field': dict(entry['by_field']),
                      'by_value': {f'{f}={v}': n for (f, v), n
                                   in sorted(entry['by_value']
                                             .items())},
                      'periods': _distribution(entry['periods']),
                      'recognizes_site':
                          dict(entry['recognizes_site'])}
                for key, entry in sorted(store.items())}

    return {'by_site': plain(buckets['by_site']),
            'by_period_phase': plain(buckets['by_period_phase']),
            'by_site_and_period_phase': {
                site: plain(phases)
                for site, phases in sorted(
                    buckets['by_site_and_period_phase'].items())}}


def _site_at(entry, period, event_id=None):
    """An actor's site at a given point in the journal, or None.

    'entry' is either a plain site string (a single observation with
    no time attached, e.g. the final-world site: used as-is) or a
    list of observations of that actor's site, each either
    (period, site) or (period, event_id, site) as recorded in the
    journal -- an exchange or travel event's 'origin' is the actor's
    home site at that event. The latest observation at or before
    the given point wins; if every observation is later than the
    point, the earliest one is used (it is the closest record that
    exists). This keeps a contact from being reclassified when the
    peer's site changes after the contact happened."""
    if entry is None or isinstance(entry, str):
        return entry
    observations = []
    for observation in entry:
        if len(observation) == 3:
            o_period, o_id, site = observation
        else:
            o_period, site = observation
            o_id = None
        observations.append((o_period, o_id, site))
    if not observations:
        return None
    observations.sort(
        key=lambda o: (o[0], -1 if o[1] is None else o[1]))
    chosen = None
    for o_period, o_id, site in observations:
        if o_period < period or (
                o_period == period
                and (o_id is None or event_id is None
                     or o_id < event_id)):
            chosen = site
        else:
            break
    return chosen if chosen is not None else observations[0][2]


def _meeting_site(event, travel_events):
    """Where an in-person exchange took place, when the journal
    records it: an exchange that happens during the actor's trip is
    logged before the trip's own travel event, in the same period,
    so the destination of the actor's next travel event in that
    period is the meeting site. Returns None when no such travel
    event is recorded (the meeting site is then unknown)."""
    actor = event.get('actor')
    period = event.get('period')
    event_id = event.get('id')
    for travel in travel_events:
        if travel.get('actor') != actor:
            continue
        if travel.get('period') != period:
            continue
        travel_id = travel.get('id')
        if (event_id is not None and travel_id is not None
                and travel_id < event_id):
            continue
        return travel.get('destination')
    return None


def separation_integrity(decl, travel_events, exchange_events,
                         actor_sites):
    """The window-and-pair filtered integrity counts (see the module
    docstring). Pure: events are journal payloads (dicts with
    'period'), actor_sites maps actor id -> site observations (see
    _site_at: a plain site string, or the actor's recorded sites
    over time). The peer's site is read at the exchange's own point
    in the journal, not from the end of the run, so a peer who
    moved after the exchange does not change how the exchange is
    classified. Returns None when there is no declaration."""
    if not decl:
        return None
    site_a, site_b = decl['sites']
    pair = {site_a, site_b}
    start, end = decl['start'], decl['end']

    def in_window(event):
        period = event.get('period')
        return period is not None and start <= period < end

    travel_between = sum(
        1 for e in travel_events
        if in_window(e)
        and {e.get('origin'), e.get('destination')} == pair)
    mail_from_pair = Counter()
    mail_between = 0
    third_site_candidates = 0
    in_person_at_pair_site = 0
    for e in exchange_events:
        if not in_window(e):
            continue
        origin = e.get('origin')
        if origin not in pair:
            continue
        peer_site = _site_at(actor_sites.get(e.get('peer')),
                             e.get('period'), e.get('id'))
        if e.get('mode') == '郵便':
            mail_from_pair[origin] += 1
            if peer_site in pair and peer_site != origin:
                mail_between += 1
        elif e.get('mode') == '面会':
            if peer_site in pair and peer_site != origin:
                meeting = _meeting_site(e, travel_events)
                if meeting is not None and meeting in pair:
                    # The two met at one of the pair's own sites:
                    # direct pair contact, reported separately
                    # from the third-site candidates.
                    in_person_at_pair_site += 1
                else:
                    # The meeting site is a third site, or is not
                    # recorded: a candidate, as before.
                    third_site_candidates += 1
    return {
        'sites': [site_a, site_b],
        'window': [start, end],
        'travel_between_pair_in_window': travel_between,
        'mail_between_pair_in_window': mail_between,
        'mail_from_pair_site_in_window': dict(mail_from_pair),
        'third_site_in_person_candidates_in_window':
            third_site_candidates,
        'in_person_between_pair_at_pair_site_in_window':
            in_person_at_pair_site,
    }


def compute_axes(root, analysis_window=None):
    root = Path(root)
    # Pin the journal checkpoint once, before anything is read: the
    # integrity check and the event iteration below both use this
    # checkpoint, so a LATEST that moves while the measurement runs
    # cannot mix one checkpoint's check with another's events.
    latest = root / 'LATEST'
    checkpoint = (latest.read_text().strip()
                  if latest.is_file() else None)
    import run as run_module
    w, _plan = run_module.load(root)

    institutions = w.get('institutions', {})

    decl = w.get('separation_window')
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
        inst_records = []
        for record in namings:
            by_origin_act[(record.get('origin'),
                           record.get('act'))] += 1
            if record.get('origin') != 'institution':
                continue
            inst_records.append(record)
            inst_periods.append(record.get('period'))
            by_field[record.get('field')] += 1
            by_value[(record.get('field'),
                      record.get('value'))] += 1
            relation = _recognizes_relation(record, institutions)
            if relation is not None:
                recognizes_site[relation] += 1
        breakdown = classification_breakdown(
            inst_records, institutions, decl, analysis_window)
        institution_classification = {
            'total': sum(by_field.values()),
            'by_field': dict(by_field),
            'by_value': {f'{f}={v}': n
                         for (f, v), n in sorted(by_value.items())},
            'periods': _distribution(
                [p for p in inst_periods if p is not None]),
            'recognizes_site': dict(recognizes_site),
            'by_site': breakdown['by_site'],
            'by_period_phase': breakdown['by_period_phase'],
            'by_site_and_period_phase':
                breakdown['by_site_and_period_phase'],
        }
        all_naming_acts = {
            'total': len(namings),
            'by_origin_act': {f'{o}/{a}': n for (o, a), n
                              in sorted(by_origin_act.items())},
        }

    journal = journal_status(
        root, checkpoint=checkpoint,
        expected_last_id=w.get('event_seq'))
    if journal['present'] and journal['coverage_ok']:
        travel_pairs = Counter()
        exchange_modes = Counter()
        travel_events = []
        exchange_events = []
        merges = 0
        # Each actor's site as recorded at the time: an exchange or
        # travel event's 'origin' is the actor's home site at that
        # event. The final-world location is appended as the last
        # observation, so an actor with no journal observation of
        # their own falls back to it, and an actor who moved is
        # still classified by where they were at each contact.
        site_observations = {}

        def observe(event):
            actor = event.get('actor')
            site = event.get('origin')
            if actor is not None and site is not None:
                site_observations.setdefault(actor, []).append(
                    (event.get('period'), event.get('id'), site))

        for event in _iter_events(root, EVENT_KINDS,
                                  checkpoint=checkpoint):
            kind = event.get('kind')
            if kind == 'travel':
                travel_pairs[(event.get('origin'),
                              event.get('destination'))] += 1
                travel_events.append(event)
                observe(event)
            elif kind == 'exchange':
                exchange_modes[event.get('mode')] += 1
                exchange_events.append(event)
                observe(event)
            elif kind == 'institution_merge':
                merges += 1
        contact_events = {
            'travel_total': sum(travel_pairs.values()),
            'travel_pairs': {f'{a}->{b}': n for (a, b), n
                             in sorted(travel_pairs.items())},
            'exchange_by_mode': dict(exchange_modes),
        }
        for actor, a in w.get('actors', {}).items():
            if a.get('location') is not None:
                site_observations.setdefault(actor, []).append(
                    (w.get('period'), None, a['location']))
        integrity = separation_integrity(
            decl, travel_events, exchange_events, site_observations)
    else:
        # E4: no verified journal, no journal-derived numbers --
        # None ('not computable'), never a fabricated zero.
        contact_events = None
        integrity = None
        merges = None

    if decl:
        phase_source = 'separation_window'
    elif analysis_window:
        phase_source = 'analysis_window'
    else:
        phase_source = 'none'
    return {
        'period': w.get('period'),
        'period_phase_source': phase_source,
        'institution_classification': institution_classification,
        'all_naming_acts': all_naming_acts,
        'contact_events': contact_events,
        'separation_integrity': integrity,
        'institution_merges': merges,
        'event_journal': journal,
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--run', required=True)
    parser.add_argument('--label', default=None)
    parser.add_argument('--out', default=None)
    parser.add_argument('--window-start', type=int, default=None,
                        help='analysis window start period, for runs '
                             'without a separation declaration '
                             '(use with --window-end)')
    parser.add_argument('--window-end', type=int, default=None,
                        help='analysis window end period (exclusive)')
    args = parser.parse_args(argv)
    if (args.window_start is None) != (args.window_end is None):
        parser.error('--window-start and --window-end must be '
                     'given together')
    analysis_window = None
    if args.window_start is not None:
        if not args.window_start < args.window_end:
            parser.error('--window-start must be before --window-end')
        analysis_window = {'start': args.window_start,
                           'end': args.window_end}
    axes = compute_axes(args.run, analysis_window)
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
