"""Tests for the P4 loss application (history_loss).

The loss policy attaches to P1b's extinction enumeration: beliefs of
a dead bearer are lost (removed, with the loss itself recorded as a
trace), a dissolved institution's archive is lost (a trace stub
remains and the rebuild respects the loss), and a merged institution
is a transfer, not a loss. Flag off, nothing changes.
"""
import math
import unittest

import extinction as ex
import history_base as hb
import history_loss as hl
import institution_archives as ia


def synthetic_world(loss_on=True):
    w = {
        'period': 7,
        'event_seq': 0, 'events': [],
        'actors': {
            '01': {'type': 'person', 'alive': False},
            '02': {'type': 'person', 'alive': True},
            '03': {'type': 'person', 'alive': False},
            'bg': {'type': 'background', 'alive': False},
        },
        'beliefs': {
            '01': {'hypotheses': {
                'hyp:01:1:1': {'status': 'held', 'form': 'f1'},
                'hyp:01:2:1': {'status': 'candidate', 'form': 'f2'},
                'hyp:01:3:1': {'status': 'dormant', 'form': 'f3'}}},
            '02': {'hypotheses': {'hyp:02:1:1': {'status': 'held'}}},
        },
        'emotion_records': {'01': [{'period': 1}, {'period': 2}],
                            '03': []},
        'affect_state': {'01': {'vector': {}}},
        'institutions': {
            'a': {'status': 'dissolved', 'closed': 5,
                  'close_reason': 'inactive_members',
                  'history': [{'period': 3}, {'period': 4}],
                  'motions': [{'field': 'dues', 'period': 3}]},
            'b': {'status': 'merged', 'closed': 6,
                  'close_reason': 'overlap', 'merged_into': 'a',
                  'history': [{'period': 2}],
                  'motions': []},
            'c': {'status': 'active', 'history': [], 'motions': []},
        },
    }
    hb.configure(w, True)
    if loss_on:
        hl.configure(w, True)
    return w


def swept_world(loss_on=True):
    w = synthetic_world(loss_on)
    ex.sweep(w)
    return w


class LossApplicationTests(unittest.TestCase):
    def test_dead_bearers_hypotheses_are_lost_and_traced(self):
        w = swept_world()
        appended = hl.apply(w)
        belief = [e for e in appended if e['kind'] == 'belief_lost']
        self.assertEqual({e['holder'] for e in belief}, {'01', '03'})
        lost01 = next(e for e in belief if e['holder'] == '01')
        self.assertEqual(lost01['count'], 3)
        self.assertEqual([h['id'] for h in lost01['hypotheses']],
                         ['hyp:01:1:1', 'hyp:01:2:1', 'hyp:01:3:1'])
        # The store no longer holds them; the living bearer is untouched.
        self.assertEqual(w['beliefs']['01']['hypotheses'], {})
        self.assertEqual(list(w['beliefs']['02']['hypotheses']),
                         ['hyp:02:1:1'])

    def test_dissolved_archive_is_lost_merged_is_not(self):
        w = swept_world()
        hl.apply(w)
        stub = ia.for_institution(w, 'a')
        self.assertTrue(stub['lost'])
        self.assertEqual(stub['history'], [])
        self.assertEqual(stub['motions'], [])
        self.assertEqual(stub['trace_counts'],
                         {'history': 2, 'motions': 1})
        merged = ia.for_institution(w, 'b')
        self.assertNotIn('lost', merged)
        self.assertEqual(len(merged['history']), 1)
        self.assertEqual(hl.lost_archive_ids(w), {'a'})

    def test_rebuild_does_not_resurrect_a_lost_archive(self):
        w = swept_world()
        hl.apply(w)
        ia.record(w)
        stub = ia.for_institution(w, 'a')
        self.assertTrue(stub['lost'])
        self.assertEqual(stub['motions'], [])

    def test_apply_is_idempotent(self):
        w = swept_world()
        first = hl.apply(w)
        self.assertTrue(first)
        self.assertEqual(hl.apply(w), [])
        self.assertEqual(len(w[hl.LOG_KEY]), len(first))

    def test_flag_off_changes_nothing(self):
        w = swept_world(loss_on=False)
        self.assertEqual(hl.apply(w), [])
        self.assertEqual(len(w['beliefs']['01']['hypotheses']), 3)
        archive = ia.for_institution(w, 'a')
        self.assertNotIn('lost', archive)
        self.assertEqual(len(archive['history']), 2)
        self.assertNotIn(hl.LOG_KEY, w)

    def test_extinction_counts_still_match_the_baseline_shape(self):
        # The P1b enumeration is untouched by the loss application:
        # loss counts derive from the same candidates it recorded.
        w = swept_world()
        appended = hl.apply(w)
        candidates = {e['holder']: e['belief_lost_candidates']
                      for e in w['extinction_log']
                      if e['holder_kind'] == 'person'}
        for e in appended:
            if e['kind'] == 'belief_lost':
                self.assertEqual(e['count'], candidates[e['holder']])


class ArchiveCapacityTests(unittest.TestCase):
    def test_capacity_sheds_oldest_history_then_motions(self):
        w = swept_world()
        hl.apply(w)
        hl.configure_capacity(w, 2)
        ia.record(w)
        entry = ia.for_institution(w, 'c')
        self.assertEqual(len(entry['history']) + len(entry['motions']), 0)
        big = {'version': 1, 'institution': 'x',
               'history': [{'period': p} for p in range(5)],
               'motions': [{'period': p} for p in range(3)]}
        trimmed = ia.apply_capacity(dict(big, history=list(big['history']),
                                         motions=list(big['motions'])), 4)
        self.assertEqual(len(trimmed['history']), 1)
        self.assertEqual(len(trimmed['motions']), 3)
        self.assertEqual(trimmed['history'][0]['period'], 4)
        self.assertEqual(trimmed['shed_counts'],
                         {'history': 4, 'motions': 0})
        trimmed2 = ia.apply_capacity(
            {'version': 1, 'institution': 'x',
             'history': [{'period': 1}],
             'motions': [{'period': p} for p in range(4)]}, 2)
        self.assertEqual(len(trimmed2['history']), 0)
        self.assertEqual(len(trimmed2['motions']), 2)
        self.assertEqual(trimmed2['shed_counts'],
                         {'history': 1, 'motions': 2})

    def test_no_capacity_key_leaves_record_unchanged(self):
        w = swept_world()
        hl.apply(w)
        ia.record(w)
        entry = ia.for_institution(w, 'a')
        self.assertNotIn('shed_counts', entry)


class ReactivationTests(unittest.TestCase):
    def test_probability_is_monotonic_in_trace_and_flat_is_not(self):
        w = swept_world()
        hl.configure_reactivation(w, scale=2.0)
        probs = [hl.reactivation_probability(w, t)
                 for t in (0, 1, 2, 5, 20)]
        self.assertEqual(probs[0], 0.0)
        self.assertTrue(all(a < b for a, b in zip(probs, probs[1:])))
        hl.configure_reactivation(w, flat_rate=0.25)
        flat = [hl.reactivation_probability(w, t) for t in (0, 1, 20)]
        self.assertEqual(flat, [0.25, 0.25, 0.25])

    def test_tiny_scale_reactivates_beliefs_and_archive(self):
        w = swept_world()
        hl.apply(w)
        hl.configure_reactivation(w, scale=0.001)
        w['period'] = 8
        appended = hl.reactivate(w)
        kinds = {(e['kind'], e['holder']) for e in appended}
        self.assertIn(('belief_reactivated', '01'), kinds)
        self.assertIn(('archive_reactivated', 'a'), kinds)
        # U-55: the dead bearer's live store is not repopulated; the
        # hypotheses come back as rediscovered records.
        self.assertEqual(w['beliefs']['01']['hypotheses'], {})
        self.assertEqual(len(w['beliefs']['01']['rediscovered']), 3)
        stub = ia.for_institution(w, 'a')
        self.assertNotIn('lost', stub)
        self.assertEqual(len(stub['history']), 2)
        ia.record(w)
        rebuilt = ia.for_institution(w, 'a')
        self.assertNotIn('lost', rebuilt)
        self.assertEqual(len(rebuilt['history']), 2)
        self.assertEqual(hl.reactivate(w), [])

    def test_huge_scale_reactivates_nothing(self):
        w = swept_world()
        hl.apply(w)
        hl.configure_reactivation(w, scale=1e18)
        w['period'] = 8
        self.assertEqual(hl.reactivate(w), [])
        self.assertEqual(w['beliefs']['01']['hypotheses'], {})

    def test_no_reactivation_without_parameters(self):
        w = swept_world()
        hl.apply(w)
        w['period'] = 8
        self.assertEqual(hl.reactivate(w), [])
        self.assertNotIn('history_reactivation_scale', w)

    def test_same_period_loss_is_not_trialled(self):
        w = swept_world()
        hl.apply(w)
        hl.configure_reactivation(w, scale=0.001)
        self.assertEqual(hl.reactivate(w), [])


if __name__ == '__main__':
    unittest.main()


class ReviewU55ToU61Tests(unittest.TestCase):
    """Regression tests for review items U-55..U-61 (2026-12-20)."""

    def _rich_world(self):
        w = synthetic_world()
        w['beliefs']['01']['hypotheses']['hyp:01:1:1'].update({
            'origin': 'own_review', 'domain_key': 'd1',
            'evidence_refs': ['ev:1', 'ev:2'], 'created_season': 3,
            'adopted_season': 4, 'log_evidence': 1.5})
        ex.sweep(w)
        hl.apply(w)
        return w

    def test_loss_preserves_the_complete_hypothesis_record(self):
        # U-56: not just id/form/status.
        w = self._rich_world()
        lost = next(e for e in w[hl.LOG_KEY]
                    if e['kind'] == 'belief_lost' and e['holder'] == '01')
        hyp = next(h for h in lost['hypotheses']
                   if h['id'] == 'hyp:01:1:1')
        self.assertEqual(hyp['origin'], 'own_review')
        self.assertEqual(hyp['domain_key'], 'd1')
        self.assertEqual(hyp['evidence_refs'], ['ev:1', 'ev:2'])
        self.assertEqual(hyp['created_season'], 3)
        self.assertEqual(hyp['adopted_season'], 4)
        self.assertEqual(hyp['log_evidence'], 1.5)

    def test_reactivation_restores_full_record_as_rediscovered(self):
        # U-55/U-56/U-57: complete restoration, on the rediscovered
        # shelf (not the dead bearer's live store), marked, with the
        # trace and the restored amount stated separately.
        w = self._rich_world()
        hl.configure_reactivation(w, scale=0.001)
        w['period'] = 8
        appended = hl.reactivate(w)
        record = next(e for e in appended
                      if e['kind'] == 'belief_reactivated'
                      and e['holder'] == '01')
        self.assertEqual(record['restored_as'], 'rediscovered_record')
        self.assertEqual(record['trace'], 3)
        self.assertEqual(record['restored'], 'full')
        self.assertEqual(w['beliefs']['01']['hypotheses'], {})
        restored = w['beliefs']['01']['rediscovered']['hyp:01:1:1']
        self.assertEqual(restored['evidence_refs'], ['ev:1', 'ev:2'])
        self.assertEqual(restored['created_season'], 3)
        self.assertTrue(restored['reactivated'])
        self.assertEqual(restored['reactivated_period'], 8)
        self.assertNotIn('id', restored)

    def test_reactivation_draws_depend_on_the_world_seed(self):
        # U-58: same losses, different seeds -> different trials.
        def run(seed):
            w = synthetic_world()
            w['seed'] = seed
            for n in range(20):
                holder = f'x{n:02d}'
                w['actors'][holder] = {'type': 'person', 'alive': False}
                w['beliefs'][holder] = {'hypotheses': {
                    f'hyp:{holder}:1:1': {'status': 'held',
                                          'form': 'f'}}}
            ex.sweep(w)
            hl.apply(w)
            hl.configure_reactivation(w, flat_rate=0.5)
            w['period'] = 8
            return {e['holder'] for e in hl.reactivate(w)
                    if e['kind'] == 'belief_reactivated'}
        self.assertNotEqual(run(1), run(2))

    def test_flat_rate_can_be_cleared_back_to_trace_dependent(self):
        # U-59: CLEAR removes the flat rate; the scale then governs.
        w = swept_world()
        hl.configure_reactivation(w, scale=2.0, flat_rate=0.25)
        self.assertEqual(hl.reactivation_probability(w, 5), 0.25)
        hl.configure_reactivation(w, flat_rate=hl.CLEAR)
        self.assertNotIn(hl.FLAT_KEY, w)
        self.assertAlmostEqual(hl.reactivation_probability(w, 5),
                               1 - math.exp(-5 / 2.0))
        hl.configure_reactivation(w, scale=hl.CLEAR)
        self.assertIsNone(hl.reactivation_probability(w, 5))

    def test_capacity_shedding_is_reversible(self):
        # U-61: capacity binds the record, not the past; removing it
        # and re-recording restores the shed rows. (Institution 'a'
        # is dissolved but its archive was not lost in this world:
        # hl.apply is never called.)
        w = synthetic_world()
        ex.sweep(w)
        hl.configure_capacity(w, 1)
        ia.record(w)
        trimmed = ia.for_institution(w, 'a')
        # U-60: history rows are shed before motion rows.
        self.assertEqual(len(trimmed['history']), 0)
        self.assertEqual(len(trimmed['motions']), 1)
        self.assertEqual(trimmed['shed_counts'],
                         {'history': 2, 'motions': 0})
        hl.configure_capacity(w, None)
        ia.record(w)
        restored = ia.for_institution(w, 'a')
        self.assertEqual(len(restored['history']), 2)
        self.assertEqual(len(restored['motions']), 1)
        self.assertNotIn('shed_counts', restored)


class TransmittedBeliefTest(unittest.TestCase):
    def test_transmitted_hypotheses_are_not_lost(self):
        # Ledger #32 refinement (P5): a hypothesis the dead bearer
        # transmitted survives as the receiver's taught candidate and
        # is excluded from belief.lost; the rest are lost as before.
        w = synthetic_world()
        w['beliefs']['02']['hypotheses']['hyp:02:9:1'] = {
            'status': 'candidate', 'origin': 'taught',
            'taught_from': '01', 'source_hyp_id': 'hyp:01:1:1'}
        ex.sweep(w)
        records = hl.apply(w)
        lost = [r for r in records if r['kind'] == 'belief_lost'
                and r['holder'] == '01']
        self.assertEqual(len(lost), 1)
        self.assertEqual(lost[0]['count'], 2)
        self.assertEqual([h['id'] for h in lost[0]['hypotheses']],
                         ['hyp:01:2:1', 'hyp:01:3:1'])
        self.assertEqual(w['beliefs']['01']['hypotheses'], {})


class Review19_20_157Tests(unittest.TestCase):
    """Regression tests for review items 19, 20 and 157 (2026-12-21).

    19: a reactivation that restored nothing was recorded as a full
    restoration. 20: a restoration trimmed by the archive capacity
    was also recorded as full. 157: configure_reactivation wrote the
    scale before validating flat_rate, so a rejected call left part
    of the new configuration behind.
    """

    def _archive_record(self, w):
        hl.configure_reactivation(w, scale=0.001)
        w['period'] = 8
        appended = hl.reactivate(w)
        return next(e for e in appended
                    if e['kind'] == 'archive_reactivated'
                    and e['holder'] == 'a')

    def test_full_restoration_is_recorded_as_full(self):
        w = swept_world()
        hl.apply(w)
        record = self._archive_record(w)
        self.assertEqual(record['restored'], 'full')
        self.assertEqual(record['restored_rows'], 3)
        self.assertNotIn('shed_counts', record)

    def test_missing_institution_is_recorded_as_none(self):
        # Item 19: neither the archive nor the institution can be
        # rebuilt from, so nothing is restored.
        w = swept_world()
        hl.apply(w)
        del w['institutions']['a']
        record = self._archive_record(w)
        self.assertEqual(record['restored'], 'none')
        self.assertEqual(record['restored_rows'], 0)

    def test_missing_archive_record_is_none_and_stays_lost(self):
        # Item 19, other half: the recorded archive is gone.
        w = swept_world()
        hl.apply(w)
        del w[ia.RECORD_KEY]['a']
        record = self._archive_record(w)
        self.assertEqual(record['restored'], 'none')
        self.assertEqual(record['restored_rows'], 0)
        # A 'none' record does not count as reactivated: the next
        # rebuild keeps the archive as a lost stub.
        ia.record(w)
        stub = ia.for_institution(w, 'a')
        self.assertTrue(stub['lost'])
        self.assertEqual(stub['history'], [])

    def test_capacity_trimmed_restoration_is_partial(self):
        # Item 20: capacity 1 against 3 rebuilt rows (history shed
        # first, per apply_capacity) leaves 1 row.
        w = swept_world()
        hl.apply(w)
        hl.configure_capacity(w, 1)
        record = self._archive_record(w)
        self.assertEqual(record['restored'], 'partial')
        self.assertEqual(record['restored_rows'], 1)
        self.assertEqual(record['shed_counts'],
                         {'history': 2, 'motions': 0})
        entry = ia.for_institution(w, 'a')
        self.assertEqual(len(entry['history'])
                         + len(entry['motions']), 1)

    def test_failed_configure_reactivation_writes_nothing(self):
        # Item 157: validation happens before any write, in both
        # orders of valid/invalid parameters.
        w = swept_world()
        with self.assertRaises(ValueError):
            hl.configure_reactivation(w, scale=5.0, flat_rate=1.5)
        self.assertNotIn(hl.SCALE_KEY, w)
        self.assertNotIn(hl.FLAT_KEY, w)
        with self.assertRaises(ValueError):
            hl.configure_reactivation(w, scale=-1.0, flat_rate=0.5)
        self.assertNotIn(hl.SCALE_KEY, w)
        self.assertNotIn(hl.FLAT_KEY, w)

    def test_failed_configure_preserves_existing_parameters(self):
        # Item 157: a rejected call must not overwrite a parameter
        # that was already set, either.
        w = swept_world()
        hl.configure_reactivation(w, scale=2.0)
        with self.assertRaises(ValueError):
            hl.configure_reactivation(w, scale=9.0, flat_rate=-0.1)
        self.assertEqual(w[hl.SCALE_KEY], 2.0)
        self.assertNotIn(hl.FLAT_KEY, w)
