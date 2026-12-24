import copy
import unittest

import decision_records as dr
import engine as e
import governance as gov
import history_base as hb
import institutions as inst
import run_compare
import structural_evolution as se


def sample_record(**overrides):
    entry = dict(
        version=2, period=3, institution='a', motion_id='a:M1',
        field='dues', value=5, passed=True, execution='applied',
        yes=2, no=1,
        parties=[
            {'actor': '01', 'stance': 'propose', 'vote': True,
             'adopted': True,
             'emotion': {'labels': ['喜び'], 'profile': 'default'}},
            {'actor': '02', 'stance': 'support', 'vote': True,
             'adopted': True,
             'emotion': {'labels': ['喜び'], 'profile': 'default'}},
            {'actor': '03', 'stance': 'oppose', 'vote': False,
             'adopted': False,
             'emotion': {'labels': ['不安'], 'profile': 'default'}}],
        refs=[])
    entry.update(overrides)
    return entry


class FormTests(unittest.TestCase):
    def test_validate_accepts_symmetric_record(self):
        dr.validate(sample_record())

    def test_validate_rejects(self):
        with self.assertRaises(ValueError):
            dr.validate(sample_record(extra=1))
        with self.assertRaises(ValueError):
            dr.validate(sample_record(
                parties=[{'actor': '01', 'stance': 'propose', 'vote': True,
                          'adopted': True,
                          'emotion': {'labels': ['喜び'],
                                      'profile': 'default'},
                          'reason': '自由文'}]))
        with self.assertRaises(ValueError):  # two proposers
            dr.validate(sample_record(parties=[
                dict(actor='01', stance='propose', vote=True, adopted=True,
                     emotion={'labels': ['喜び'], 'profile': 'default'}),
                dict(actor='02', stance='propose', vote=True, adopted=True,
                     emotion={'labels': ['喜び'], 'profile': 'default'})]))
        with self.assertRaises(ValueError):  # label outside the vocabulary
            dr.validate(sample_record(parties=[
                dict(actor='01', stance='propose', vote=True, adopted=True,
                     emotion={'labels': ['存在しない感情'],
                              'profile': 'default'})]))
        with self.assertRaises(ValueError):  # unknown stance
            dr.validate(sample_record(parties=[
                dict(actor='01', stance='propose', vote=True, adopted=True,
                     emotion={'labels': ['喜び'], 'profile': 'default'}),
                dict(actor='02', stance='abstain', vote=False, adopted=False,
                     emotion={'labels': ['不安'], 'profile': 'default'})]))
        with self.assertRaises(ValueError):  # passed but marked rejected
            dr.validate(sample_record(execution='rejected'))
        with self.assertRaises(ValueError):  # ballot contradicts stance
            dr.validate(sample_record(parties=[
                dict(actor='01', stance='propose', vote=True, adopted=True,
                     emotion={'labels': ['喜び'], 'profile': 'default'}),
                dict(actor='02', stance='support', vote=False, adopted=True,
                     emotion={'labels': ['喜び'], 'profile': 'default'}),
                dict(actor='03', stance='oppose', vote=False, adopted=False,
                     emotion={'labels': ['不安'], 'profile': 'default'})]))


class BuildTests(unittest.TestCase):
    def build(self, members, votes, passed):
        w, _g = make_world(True)
        motion = {'actor': '01', 'field': 'dues', 'value': 5}
        return dr.build(w, 'a', 'a:M1', motion, members, votes, passed,
                        w['period'] + 1)

    def test_proposer_ballot_recoverable(self):
        # U-36: the proposer voted against their own motion; the record
        # must show that instead of fixing them to the motion's outcome.
        row = self.build(['01', '02', '03'], [False, True, True], True)
        proposer = [p for p in row['parties']
                    if p['stance'] == 'propose'][0]
        self.assertEqual(proposer['actor'], '01')
        self.assertIs(proposer['vote'], False)
        self.assertIs(proposer['adopted'], True)
        self.assertEqual(len(row['parties']), 3)

    def test_proposer_absent_from_voters_has_no_ballot(self):
        row = self.build(['02', '03'], [True, False], False)
        proposer = [p for p in row['parties']
                    if p['stance'] == 'propose'][0]
        self.assertIsNone(proposer['vote'])


class RecordGateTests(unittest.TestCase):
    def test_record_enforces_history_gate_itself(self):
        # U-38: record() must not write when history_base recording is
        # off, even when called directly, bypassing governance's check.
        w = {}
        self.assertIsNone(dr.record(w, sample_record()))
        self.assertEqual(w, {})


def make_world(on):
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    if on:
        hb.configure(w, True)
    e.begin(w)
    inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                 dues_cents=10), e.log)
    g = w['institutions']['a']
    g['members'] = ['01', '02', '03']
    g['history'] = [dict(period=1, contributors=3, transfers=0,
                         distributed=0, balance=0)]
    return w, g


class GovernanceRecordingTests(unittest.TestCase):
    def world(self, on):
        return make_world(on)

    def drive_vote(self, w, g):
        refs = [hb.history_ref('a', 1)]
        self.assertTrue(gov.propose(w, e, '01', 'a', 'dues', 5, 'ordinary',
                                    refs=refs))
        w['period'] += 1
        gov.vote(w, e, 'a', g)
        return g['motions'][0]

    def test_flag_off_records_nothing(self):
        w, g = self.world(False)
        motion = self.drive_vote(w, g)
        self.assertIn(motion['status'], ('passed', 'rejected'))
        for key in hb.RECORD_KEYS:
            self.assertNotIn(key, w)
        self.assertEqual(dr.records(w), [])

    def test_flag_on_records_symmetrically(self):
        w, g = self.world(True)
        motion = self.drive_vote(w, g)
        rows = dr.records(w)
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual(row['motion_id'], 'a:M1')
        self.assertEqual(row['passed'], motion['status'] == 'passed')
        # U-37: the record separates the resolution from its execution.
        self.assertEqual(row['execution'],
                         'applied' if row['passed'] else 'rejected')
        # U-36: the proposer's own ballot is on their row.
        proposer = [p for p in row['parties']
                    if p['stance'] == 'propose'][0]
        self.assertIn(proposer['vote'], (True, False))
        self.assertEqual(row['yes'] + row['no'], 3)
        stances = {p['actor']: p['stance'] for p in row['parties']}
        self.assertEqual(stances['01'], 'propose')
        self.assertEqual(len(row['parties']), 3)
        for party in row['parties']:
            expected = row['passed'] if party['stance'] != 'oppose' \
                else not row['passed']
            self.assertEqual(party['adopted'], expected)
            self.assertEqual(party['emotion']['profile'], 'default')
            self.assertTrue(party['emotion']['labels'])
        # A-1: the motion's grounds were recorded in the record layer.
        self.assertEqual(hb.motion_refs(w, 'a:M1'),
                         [hb.history_ref('a', 1)])
        self.assertEqual(row['refs'], [hb.history_ref('a', 1)])
        # Soundness: every recorded ref resolves, nothing dangling/future.
        self.assertEqual(hb.check_refs(w, row['refs'], row['period']), [])
        # Residual port: one decision_record entry, pointing at the motion.
        residual = [x for x in w['residual_log']
                    if x['kind'] == 'decision_record']
        self.assertEqual(len(residual), 1)
        self.assertEqual(residual[0]['ref']['motion_id'], 'a:M1')
        # Readers.
        self.assertEqual(dr.for_motion(w, 'a:M1'), rows)
        self.assertEqual(dr.for_actor(w, '02'), rows)

    def test_endogenous_blocked_majority_refs(self):
        w, g = self.world(True)
        g['motions'] = [dict(field='dues', value=5, actor='02',
                             origin='ordinary', period=1, status='rejected',
                             yes=3, no=2)]
        gov.settings(g)['vote_threshold'] = .6

        class StubRng:
            def random(self):
                return 0.0

            def choice(self, seq):
                return seq[0]

        gov.endogenous_motion(w, e, 'a', g, ['01', '02', '03'], StubRng())
        self.assertEqual(len(g['motions']), 2)
        new = g['motions'][1]
        self.assertEqual(new['origin'], 'ordinary:blocked_majority')
        refs = hb.motion_refs(w, 'a:M2')
        self.assertEqual(refs, [hb.motion_ref('a:M1')])
        self.assertEqual(hb.check_refs(w, refs, new['period']), [])


class NonInterferenceTests(unittest.TestCase):
    def strip(self, w):
        w = copy.deepcopy(w)
        rows = w.get('residual_log', [])
        w['residual_log'] = [x for x in rows
                             if x['kind'] != 'decision_record']
        return w

    def drive(self, w, g):
        refs = [hb.history_ref('a', 1)]
        self.assertTrue(gov.propose(w, e, '01', 'a', 'dues', 5, 'ordinary',
                                    refs=refs))
        p = None
        target = w['period'] + 2
        for _ in range(40):
            if w['period'] >= target:
                break
            p, _ok = e.step(w, p)
        self.assertGreaterEqual(w['period'], target)
        return g['motions'][0]

    def test_step_non_interference(self):
        off, g_off = make_world(False)
        on, g_on = make_world(True)
        motion_off = self.drive(off, g_off)
        motion_on = self.drive(on, g_on)
        self.assertIn(motion_off['status'], ('passed', 'rejected'))
        self.assertEqual(motion_off['status'], motion_on['status'])
        # The flag-on world did record the decision; the flag-off did not.
        self.assertEqual(len(dr.records(on)), 1)
        self.assertEqual(dr.records(off), [])
        events = run_compare.compare_events(off['events'], on['events'])
        self.assertTrue(events['equal'], events)
        world = run_compare.compare_worlds(
            self.strip(off), self.strip(on), exclude=hb.RECORD_KEYS)
        self.assertTrue(world['equal'], world)
        # The record layer itself, deleted, changes nothing either.
        stripped = self.strip(on)
        for key in hb.RECORD_KEYS:
            stripped.pop(key, None)
        world = run_compare.compare_worlds(self.strip(off), stripped)
        self.assertTrue(world['equal'], world)


if __name__ == '__main__':
    unittest.main()
