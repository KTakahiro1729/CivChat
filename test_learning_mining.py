import random
import unittest

import learning
import learning_mining as lm


def fake_rng(w, key):
    return random.Random(f"{w['seed']}:{key}")


class FakeLog:
    def __init__(self):
        self.events = []
        self._seq = 0

    def __call__(self, w, kind, **kw):
        self._seq += 1
        ev = {'id': self._seq, 'period': w['period'] + 1, 'kind': kind}
        ev.update(kw)
        self.events.append(ev)
        return ev


def make_world(seed=40001, learning_on=True):
    w = {'seed': seed, 'period': 0, 'event_seq': 0, 'events': [],
         'residuals': [], 'value_history': [], 'mining_lab': {'trials': []}}
    if learning_on:
        learning.configure(w, True)
    return w


def add_trial(w, actor, season, o, r, original, chars=1):
    fmt = f'0{chars}b'
    row = {'period': season + 1, 'actor': actor, 'device': 'D001',
           'protocol': 'calibration', 'family': 'calibration',
           'target': 't', 'chars': chars, 'status': 'observed',
           'observed': format(int(round(o * (2 ** chars - 1))), fmt),
           'realized': format(int(round(r * (2 ** chars - 1))), fmt),
           'original': original, 'cost': 0.0}
    lm.annotate(w, row, fake_rng)
    w['mining_lab']['trials'].append(row)
    return row


def run_season(w, log, season):
    w['period'] = season
    return lm.season_end(w, fake_rng, log)


REVERSED = [(0.0, 1.0), (1.0, 0.0), (0.0, 1.0)]


class TestDormancyWithoutTrials(unittest.TestCase):
    def test_quiet_holder_candidate_still_goes_dormant(self):
        # C-12: dormancy must run for a holder with no trial this
        # season, not only for holders in by_holder.
        w = make_world()
        log = FakeLog()
        store = learning.get_store(w, 'quiet', 'person', fake_rng)
        adapter = dict(lm.ADAPTER)
        key = learning.dkey(adapter['domain_key'])
        store['hypotheses']['hyp:quiet:0:1'] = {
            'hyp_id': 'hyp:quiet:0:1', 'holder_id': 'quiet',
            'domain_key': key, 'form': [0.0, 1.0], 'status': 'candidate',
            'prospective_trials': 0, 'prospective_hits': 0,
            'created_season': 0, 'last_hit_season': None,
            'adopted_season': None, 'abandoned_season': None,
            'evidence_refs': [], 'origin': 'self'}
        run_season(w, log, 40)
        self.assertEqual(
            store['hypotheses']['hyp:quiet:0:1']['status'], 'dormant')


class TestOutcomeScope(unittest.TestCase):
    def test_binary(self):
        row = {'status': 'observed', 'family': 'calibration', 'chars': 1,
               'observed': '1', 'realized': '0'}
        self.assertEqual(lm.outcome(row), (1.0, 0.0))

    def test_multi_bit(self):
        row = {'status': 'observed', 'family': 'calibration', 'chars': 2,
               'observed': '10', 'realized': '01'}
        self.assertEqual(lm.outcome(row), (round(2 / 3, 12), round(1 / 3, 12)))

    def test_out_of_scope(self):
        base = {'status': 'observed', 'family': 'calibration', 'chars': 1,
                'observed': '1', 'realized': '0'}
        for change in ({'status': 'no_record'}, {'family': 'ordinary'},
                       {'observed': '高'}, {'observed': None},
                       {'chars': 2}, {'realized': 'x'}):
            row = dict(base)
            row.update(change)
            self.assertIsNone(lm.outcome(row), change)


class TestSeasonTrialCountIndex(unittest.TestCase):
    def test_index_matches_full_scan(self):
        # U7 (F11): the append-extended index must return exactly the
        # full-scan count for every (period, actor), across appends,
        # a replaced list, and a shrunk list.
        trials = []
        lm._trial_index.clear()

        def full_scan(period, actor):
            return sum(1 for t in trials
                       if t.get('period') == period
                       and t.get('actor') == actor)

        for i in range(50):
            period = 1 + i // 7
            actor = ('01', '02', '03')[i % 3]
            self.assertEqual(
                lm._season_trial_count(trials, period, actor),
                full_scan(period, actor))
            trials.append({'period': period, 'actor': actor})
            self.assertEqual(
                lm._season_trial_count(trials, period, actor),
                full_scan(period, actor))
        self.assertEqual(lm._season_trial_count(trials, 99, '01'), 0)
        other = [{'period': 3, 'actor': '02'}]
        self.assertEqual(lm._season_trial_count(other, 3, '02'), 1)
        self.assertEqual(lm._season_trial_count(other, 3, '01'), 0)
        del trials[10:]
        self.assertEqual(lm._season_trial_count(trials, 2, '01'),
                         sum(1 for t in trials if t.get('period') == 2
                             and t.get('actor') == '01'))
        lm._trial_index.clear()


class TestAnnotate(unittest.TestCase):
    def test_disabled_is_noop(self):
        w = make_world(learning_on=False)
        row = {'period': 1, 'actor': '01', 'family': 'calibration',
               'chars': 1, 'status': 'observed', 'observed': '1',
               'realized': '0', 'original': 'O1'}
        lm.annotate(w, row, fake_rng)
        self.assertNotIn('interpretation', row)
        self.assertNotIn('beliefs', w)

    def test_direct_before_adoption(self):
        w = make_world()
        log = FakeLog()
        row = add_trial(w, '01', 0, 1.0, 0.0, 'O1')
        self.assertEqual(row['method'], 'direct_read')
        self.assertEqual(row['interpretation'], 1.0)
        self.assertIsNone(row['belief_ref'])
        self.assertIn('explore', row)

    def test_corrected_after_adoption(self):
        w = make_world()
        log = FakeLog()
        seq = 0
        for season in range(3):
            for (o, r) in REVERSED:
                seq += 1
                add_trial(w, '01', season, o, r, f'O{seq}')
            run_season(w, log, season)
        store = w['beliefs']['01']
        active = store['active'][lm.DOMAIN_KEY]
        self.assertEqual(store['hypotheses'][active]['form'], [1.0, -1.0])
        row = add_trial(w, '01', 3, 1.0, 0.0, 'O99')
        if row['explore']:
            self.assertEqual(row['method'], 'direct_read')
        else:
            self.assertEqual(row['method'], 'corrected_read')
            self.assertEqual(row['belief_ref'], active)
            self.assertEqual(row['interpretation'], 0.0)


class TestSeasonEnd(unittest.TestCase):
    def test_adoption_and_reclassification(self):
        w = make_world()
        log = FakeLog()
        seq = 0
        for season in range(3):
            for (o, r) in REVERSED:
                seq += 1
                add_trial(w, '01', season, o, r, f'O{seq}')
            run_season(w, log, season)
        adopted = [e for e in log.events
                   if e['kind'] == 'belief.hypothesis_adopted']
        self.assertEqual(len(adopted), 1)
        self.assertEqual(adopted[0]['form'], [1.0, -1.0])
        reclass = [e for e in log.events
                   if e['kind'] == 'belief.trial_reclassified']
        self.assertTrue(reclass)
        originals = {t['original'] for t in w['mining_lab']['trials']}
        for e in reclass:
            self.assertIn(e['trial'], originals)
            self.assertEqual(e['actor'], '01')
        self.assertIn('belief_history', w)

    def test_idempotent_per_season(self):
        w = make_world()
        log = FakeLog()
        add_trial(w, '01', 0, 1.0, 0.0, 'O1')
        first = run_season(w, log, 0)
        n_events = len(log.events)
        second = run_season(w, log, 0)
        self.assertEqual(second, [])
        self.assertEqual(len(log.events), n_events)

    def test_disabled(self):
        w = make_world(learning_on=False)
        log = FakeLog()
        self.assertEqual(lm.season_end(w, fake_rng, log), [])
        self.assertNotIn('beliefs', w)


class TestProbeReplay(unittest.TestCase):
    """The measured (o, r) streams of the gemini_probe operators, periods
    1-8, replayed through the adapter: both main operators must adopt
    the complement form, as the premise check's counts predict."""

    STREAMS = {
        '01': [(1, 1.0, 0.0), (1, 1.0, 0.0), (2, 0.0, 1.0), (2, 1.0, 0.0),
               (2, 1.0, 0.0), (3, 1.0, 0.0), (3, 1.0, 0.0), (4, 0.0, 1.0),
               (4, 0.0, 1.0), (4, 1.0, 0.0), (5, 1.0, 0.0), (5, 1.0, 0.0),
               (6, 1.0, 0.0), (6, 1.0, 0.0), (6, 1.0, 0.0), (7, 0.0, 1.0),
               (7, 1.0, 0.0), (8, 0.0, 1.0), (8, 1.0, 0.0)],
        '02': [(1, 0.0, 1.0), (1, 1.0, 0.0), (2, 1.0, 0.0), (2, 1.0, 0.0),
               (3, 1.0, 0.0), (4, 0.0, 1.0), (4, 1.0, 0.0), (5, 0.0, 1.0),
               (5, 1.0, 0.0), (6, 1.0, 0.0), (6, 1.0, 0.0), (7, 0.0, 1.0),
               (7, 1.0, 0.0), (8, 1.0, 0.0)],
    }

    def test_both_operators_adopt_complement(self):
        w = make_world()
        log = FakeLog()
        seq = 0
        by_season = {}
        for actor, rows in self.STREAMS.items():
            for (period, o, r) in rows:
                by_season.setdefault(period - 1, []).append((actor, o, r))
        for season in range(8):
            for (actor, o, r) in by_season.get(season, []):
                seq += 1
                add_trial(w, actor, season, o, r, f'O{seq:06d}')
            run_season(w, log, season)
        for actor in ('01', '02'):
            store = w['beliefs'][actor]
            active = store['active'][lm.DOMAIN_KEY]
            self.assertEqual(store['hypotheses'][active]['form'],
                             [1.0, -1.0], actor)


if __name__ == '__main__':
    unittest.main()


class TestTeachingPhase(unittest.TestCase):
    """P5 wiring: season_end transmits adopted hypotheses (stage 3a)
    and adoption of a transmitted hypothesis references only real
    trials; with teaching off nothing is transmitted."""

    def _world_with_adopter(self, teaching):
        w = make_world()
        log = FakeLog()
        if teaching:
            learning.configure_teaching(w, True)
        seq = 0
        for season in range(3):
            for (o, r) in REVERSED:
                seq += 1
                add_trial(w, '01', season, o, r, f'O{seq}')
            # '02' is present in the world with direct-read trials.
            for (o, r) in [(0.0, 0.0), (1.0, 1.0), (0.0, 0.0)]:
                seq += 1
                add_trial(w, '02', season, o, r, f'O{seq}')
            run_season(w, log, season)
        return w, log, seq

    def test_teaching_off_transmits_nothing(self):
        w, log, _seq = self._world_with_adopter(False)
        store = w['beliefs']['02']
        self.assertFalse(any(h.get('origin') == 'taught'
                             for h in store['hypotheses'].values()))
        self.assertFalse(any(e['kind'] == 'belief.hypothesis_taught'
                             for e in log.events))

    def test_transmission_and_adoption_reference_real_trials(self):
        w, log, seq = self._world_with_adopter(True)
        store = w['beliefs']['02']
        taught = [h for h in store['hypotheses'].values()
                  if h.get('origin') == 'taught']
        self.assertEqual(len(taught), 1)
        real_ids = {row['original'] for row in w['mining_lab']['trials']}
        self.assertTrue(taught[0]['evidence_refs'])
        self.assertTrue(set(taught[0]['evidence_refs']) <= real_ids)
        # The receiver now sees reversed outcomes and adopts the
        # transmitted hypothesis on its own prospective record.
        for season in range(3, 6):
            for (o, r) in REVERSED:
                seq += 1
                add_trial(w, '02', season, o, r, f'O{seq}')
            run_season(w, log, season)
        adopted = [e for e in log.events
                   if e['kind'] == 'belief.hypothesis_adopted'
                   and e.get('actor') == '02']
        self.assertEqual(len(adopted), 1)
        self.assertEqual(adopted[0]['form'], [1.0, -1.0])
        # Recompute the real trial ids: the adoption event now also
        # references the receiver's own prospective trials from seasons
        # 3-5 (the evidence that actually earned the adoption, F1).
        real_ids = {row['original'] for row in w['mining_lab']['trials']}
        self.assertTrue(all(r['id'] in real_ids or r['kind'] == 'belief'
                            for r in adopted[0]['refs']))
        self.assertTrue(any(r['id'] in real_ids
                            and r['kind'] == 'evidence'
                            for r in adopted[0]['refs']))
        sender_stats = w['beliefs']['01']['teaching'][lm.DOMAIN_KEY]
        self.assertGreater(sender_stats['alpha'], 1.0)

    def test_shuffled_recipient_keeps_the_refs_invariant(self):
        # Shuffle control: transmitting to a different recipient than
        # the phase would choose still yields adoption events whose
        # evidence refs are real trials of the sender.
        w, log, seq = self._world_with_adopter(False)
        sender = w['beliefs']['01']
        active_id = sender['active'][lm.DOMAIN_KEY]
        receiver = learning.get_store(w, '03', 'person', fake_rng)
        new_id = learning.teach_candidate(w, sender, receiver,
                                          active_id, 3, log)
        self.assertIsNotNone(new_id)
        real_ids = {row['original'] for row in w['mining_lab']['trials']}
        self.assertTrue(
            set(receiver['hypotheses'][new_id]['evidence_refs'])
            <= real_ids)
