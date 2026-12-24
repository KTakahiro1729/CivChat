"""Review3 group 3: teacher index and learning adoption.

- #23: the teacher index's validity check must see an in-place
  change to a hypothesis's taught_from, not only dict identity/size.
- #24: a partial index update must not certify changes made through
  another path that the index does not reflect.
- #25: the process-wide teacher index cache is bounded and can be
  dropped per world.
- #58: the mining trial index must see an in-place edit of an
  already-indexed trial row.
- #59: trial counts for past periods are pruned; only the current
  period's counts are retained.
- #203: adoption's teaching-trust term uses the record's
  uncertainty: at equal mean, a well-observed record earns more
  threshold relief than a barely-observed one.
- #204/#206 (loss side): archive loss is attributed to the members
  recorded on the loss row, and the processed position does not
  advance when processing a row raises.
"""
import unittest

import learning
import learning_mining
import rule_experience as rx
from test_learning import Scenario, TeachingTest, fake_rng
from test_rule_experience import Api, FakeLog, add_hyp, make_world


def sweep_losses(w, rows):
    w['history_loss_log'] = rows
    return rx.formation_sweep(w, fake_rng, FakeLog(), Api())


class TeacherIndexContentTests(unittest.TestCase):
    def test_in_place_taught_from_change_is_detected(self):
        w, _g = make_world()
        add_hyp(w, '02', 'h1', taught_from='08')
        sweep_losses(w, [{'kind': 'belief_lost', 'holder_kind': 'person',
                          'holder': '07', 'hypotheses': []}])
        # In-place edit: same dict, same size, different teacher.
        store = w['beliefs']['02']
        store['hypotheses']['h1']['taught_from'] = '09'
        out = sweep_losses(w, [
            {'kind': 'belief_lost', 'holder_kind': 'person',
             'holder': '07', 'hypotheses': []},
            {'kind': 'belief_lost', 'holder_kind': 'person',
             'holder': '09', 'hypotheses': []}])
        self.assertEqual(out['losses'], 1)
        entries = [e for e in rx.experience_of(w, '02')
                   if e['kind'] == 'teacher_lost']
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]['detail']['teacher'], '09')

    def test_partial_update_does_not_certify_unnoted_change(self):
        w, _g = make_world()
        sender = add_hyp(w, '09', 'src1')
        sender['hypotheses']['src1']['status'] = 'held'
        receiver = learning.get_store(w, '02', 'person', fake_rng)
        sweep_losses(w, [{'kind': 'belief_lost', 'holder_kind': 'person',
                          'holder': '07', 'hypotheses': []}])
        # An un-noted, direct addition to another holder's store.
        other = learning.get_store(w, '03', 'person', fake_rng)
        other['hypotheses']['hx'] = {
            'hyp_id': 'hx', 'holder_id': '03', 'domain_key': 'd',
            'form': [0, 1], 'status': 'held', 'origin': 'taught',
            'taught_from': '09', 'evidence_refs': []}
        # A noted transmission updates the index partially; it must
        # not certify the direct addition above.
        new_id = learning.teach_candidate(w, sender, receiver, 'src1',
                                          5, FakeLog())
        self.assertIsNotNone(new_id)
        out = sweep_losses(w, [
            {'kind': 'belief_lost', 'holder_kind': 'person',
             'holder': '07', 'hypotheses': []},
            {'kind': 'belief_lost', 'holder_kind': 'person',
             'holder': '09', 'hypotheses': []}])
        self.assertEqual(out['losses'], 2)  # both holders found

    def test_cache_is_bounded_and_droppable(self):
        worlds = []
        for _ in range(rx._TEACHER_INDEX_MAX_WORLDS + 3):
            w, _g = make_world()
            add_hyp(w, '02', 'h1', taught_from='09')
            rx._teacher_index(w)
            worlds.append(w)
        self.assertLessEqual(len(rx._TEACHER_INDEX),
                             rx._TEACHER_INDEX_MAX_WORLDS)
        w = worlds[-1]
        self.assertIn(id(w['beliefs']), rx._TEACHER_INDEX)
        rx.drop_teacher_index(w)
        self.assertNotIn(id(w['beliefs']), rx._TEACHER_INDEX)


class TrialIndexTests(unittest.TestCase):
    def test_in_place_trial_edit_is_detected(self):
        trials = [{'period': 3, 'actor': 'a'},
                  {'period': 3, 'actor': 'b'},
                  {'period': 3, 'actor': 'a'}]
        self.assertEqual(
            learning_mining._season_trial_count(trials, 3, 'a'), 2)
        trials[1]['actor'] = 'a'  # in-place edit of an indexed row
        self.assertEqual(
            learning_mining._season_trial_count(trials, 3, 'a'), 3)

    def test_past_period_counts_are_pruned(self):
        trials = [{'period': 1, 'actor': 'a'},
                  {'period': 2, 'actor': 'a'},
                  {'period': 2, 'actor': 'b'}]
        self.assertEqual(
            learning_mining._season_trial_count(trials, 2, 'a'), 1)
        entry = learning_mining._trial_index['entry']
        self.assertTrue(all(k[0] >= 2 for k in entry['counts']))


class LossAttributionTests(unittest.TestCase):
    def test_archive_loss_uses_members_recorded_on_the_row(self):
        w, g = make_world()
        g['members'] = ['01']  # membership changed after the loss
        out = sweep_losses(w, [
            {'kind': 'archive_lost', 'holder_kind': 'institution',
             'holder': 'a', 'period': 12, 'members': ['02', '03']}])
        self.assertEqual(out['losses'], 2)
        self.assertEqual(
            [e for e in rx.experience_of(w, '01')
             if e['kind'] == 'archive_lost'], [])
        entry = [e for e in rx.experience_of(w, '02')
                 if e['kind'] == 'archive_lost'][0]
        self.assertEqual(entry['detail']['loss_ref'],
                         'archive_lost:a:12')

    def test_seen_losses_does_not_advance_on_failure(self):
        w, _g = make_world()
        state = w['rule_experience_state']
        before = state['seen_losses']
        w['history_loss_log'] = [
            {'kind': 'belief_lost', 'holder_kind': 'person',
             'holder': '09', 'hypotheses': []}]
        original = rx._teacher_index
        def boom(world):
            raise RuntimeError('index unavailable')
        rx._teacher_index = boom
        try:
            with self.assertRaises(RuntimeError):
                rx.formation_sweep(w, fake_rng, FakeLog(), Api())
        finally:
            rx._teacher_index = original
        self.assertEqual(state['seen_losses'], before)
        # And the row is still processed by a later sweep.
        out = rx.formation_sweep(w, fake_rng, FakeLog(), Api())
        self.assertEqual(state['seen_losses'], before + 1)


class AdoptionUncertaintyTests(unittest.TestCase):
    def _run(self, coef, alpha, beta):
        helper = TeachingTest('test_teaching_flag')
        s, active_id = helper._adopted_sender()
        adapter = dict(s.adapter)
        adapter['sigma'] = 1.0
        adapter['teach_trust_coef'] = coef
        learning.teaching_add(s.store, ('toy',), True, 3, 12.0)
        stats = s.store['teaching'][learning.dkey(('toy',))]
        stats['alpha'] = alpha
        stats['beta'] = beta
        stats['last_season'] = 3
        receiver = learning.get_store(s.w, 'H2', 'person', fake_rng)
        new_id = learning.teach_candidate(s.w, s.store, receiver,
                                          active_id, 3, s.log)
        pairs = [(0.0, 1.0), (0.5, 0.0), (0.5, 0.0), (0.5, 0.0)]
        for i, (o, r) in enumerate(pairs):
            learning.note_outcome(s.w, receiver, adapter, o, r, 3,
                                  event_id=f'rx{i}')
        learning.review_domain(s.w, receiver, adapter, 3, s.log)
        return receiver['hypotheses'][new_id]['status']

    def test_equal_mean_lower_uncertainty_adopts_first(self):
        # Both records have mean 11/12; the well-observed one
        # (alpha=11, beta=1) adopts at coef 3, the barely-observed
        # one (same mean, far larger sd) does not.
        self.assertEqual(self._run(3.0, 11.0, 1.0), 'held')
        self.assertEqual(self._run(3.0, 11 / 6, 1 / 6), 'candidate')


if __name__ == '__main__':
    unittest.main()
