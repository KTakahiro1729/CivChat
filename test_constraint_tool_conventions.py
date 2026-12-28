"""Constraint tool conventions in world state (N-6 unit 3, 2026-12-25).

The seven values (motion_fee amount, its motion count and window,
review_cycle seasons and minimum institution age, the enforcement
review count and cooldown) live in
w['constraint_tools']['conventions'], seeded with the former
constant values, and their history is recorded through
quasi_parameters. These tests show: the seeded values equal the
constants, a state saved before this unit is filled in on
configure, a world without the state reads the constants and
candidate assembly still works, state values govern the candidate
amount and seasons, the trigger thresholds, and the review
conditions, and the history records the values and their changes.
"""
import unittest

import constraint_tools as ct
import engine as e
import governance as gov
import institutions as inst
import quasi_parameters as qp
import stance_proposals as sp
import stances
import structural_evolution as se

MEMBERS = ['01', '02', '03', '04']


class Draw:
    def __init__(self, value=0.0):
        self.value = value

    def random(self):
        return self.value

    def choice(self, items):
        return items[0]


class StubApi:
    def live(self, actor):
        return True

    def amount(self, w, k):
        return 10 ** 9

    def rng(self, w, key):
        return Draw(0.0)

    def log(self, *args, **kwargs):
        pass


def make_world():
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    stances.configure(w, True)
    ct.configure(w, True)
    sp.configure(w, True)
    e.begin(w)
    inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                  dues_cents=10), e.log)
    g = w['institutions']['a']
    g['members'] = list(MEMBERS)
    g['history'] = [dict(period=1, contributors=4, transfers=0,
                         distributed=0, balance=0)]
    w['period'] = 50
    g['formed'] = w['period'] + 1
    return w, g


def add_recent_motions(w, g, count):
    for _ in range(count):
        g.setdefault('motions', []).append(dict(
            field='dues', value={}, actor='01',
            origin='ordinary:test', period=w['period'],
            status='passed'))


def tool_candidates(cands, tool):
    return [c for c in cands
            if c[1] == 'endogenous:stance_tool:' + tool]


class Conventions(unittest.TestCase):
    def test_configure_seeds_constant_values(self):
        w, _g = make_world()
        self.assertEqual(w['constraint_tools']['conventions'], {
            'motion_fee_amount': sp.MOTION_FEE_AMOUNT,
            'motion_fee_min_motions': sp.MOTION_FEE_MIN_MOTIONS,
            'motion_fee_window': sp.MOTION_FEE_WINDOW,
            'review_cycle_seasons': sp.REVIEW_CYCLE_SEASONS,
            'review_cycle_min_age': sp.REVIEW_CYCLE_MIN_AGE,
            'review_enforcement_count': ct.REVIEW_ENFORCEMENT_COUNT,
            'review_cooldown': ct.REVIEW_COOLDOWN,
        })
        self.assertEqual(ct.conventions(w),
                         w['constraint_tools']['conventions'])

    def test_configure_fills_saved_state_without_overwriting(self):
        w, _g = make_world()
        del w['constraint_tools']['conventions']
        ct.configure(w, True)
        self.assertEqual(
            w['constraint_tools']['conventions']['motion_fee_amount'],
            sp.MOTION_FEE_AMOUNT)
        w['constraint_tools']['conventions']['motion_fee_amount'] = 25
        ct.configure(w, True)
        self.assertEqual(
            w['constraint_tools']['conventions']['motion_fee_amount'],
            25)

    def test_fallback_without_state(self):
        w, g = make_world()
        add_recent_motions(w, g, sp.MOTION_FEE_MIN_MOTIONS)
        del w['constraint_tools']
        self.assertEqual(ct.conventions(w)['review_cooldown'],
                         ct.REVIEW_COOLDOWN)
        self.assertEqual(sp.tool_params(w)['motion_fee_amount'],
                         sp.MOTION_FEE_AMOUNT)
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        fee = tool_candidates(cands, 'motion_fee')
        self.assertEqual(len(fee), 1)
        self.assertEqual(fee[0][0]['content']['params']['amount'],
                         sp.MOTION_FEE_AMOUNT)

    def test_amount_and_seasons_from_state(self):
        w, g = make_world()
        add_recent_motions(w, g, sp.MOTION_FEE_MIN_MOTIONS)
        g['formed'] = w['period'] + 1 - sp.REVIEW_CYCLE_MIN_AGE
        w['constraint_tools']['conventions']['motion_fee_amount'] = 25
        w['constraint_tools']['conventions']['review_cycle_seasons'] = 12
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        fee = tool_candidates(cands, 'motion_fee')
        self.assertEqual(fee[0][0]['content']['params']['amount'], 25)
        cycle = tool_candidates(cands, 'review_cycle')
        self.assertEqual(cycle[0][0]['content']['params']['seasons'],
                         12)

    def test_trigger_thresholds_from_state(self):
        w, g = make_world()
        add_recent_motions(w, g, sp.MOTION_FEE_MIN_MOTIONS)
        g['formed'] = w['period'] + 1 - sp.REVIEW_CYCLE_MIN_AGE
        stored = w['constraint_tools']['conventions']
        stored['motion_fee_min_motions'] = sp.MOTION_FEE_MIN_MOTIONS + 1
        stored['review_cycle_min_age'] = sp.REVIEW_CYCLE_MIN_AGE + 1
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual(tool_candidates(cands, 'motion_fee'), [])
        self.assertEqual(tool_candidates(cands, 'review_cycle'), [])
        stored['motion_fee_min_motions'] = sp.MOTION_FEE_MIN_MOTIONS
        stored['motion_fee_window'] = 1
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual(tool_candidates(cands, 'motion_fee'), [])

    def test_review_conditions_from_state(self):
        w, g = make_world()
        api = StubApi()
        value = dict(action='adopt', type='tool',
                     content={'tool': 'motion_fee',
                              'params': {'amount': sp.MOTION_FEE_AMOUNT}})
        assert gov.propose(w, api, '01', 'a', 'stance', value,
                           'ordinary:test')
        w['period'] += 1
        gov.vote(w, api, 'a', g)
        assert g['motions'][-1]['status'] == 'passed'
        stance = ct.current_tool(w, g)
        state = w['constraint_tools']
        for _ in range(2):
            state['enforcements'].append(dict(
                institution='a', outcome='charged', actor='02'))
        watch = {'members': list(MEMBERS),
                 'last_review_period': None}
        watch['last_review_period'] = w['period'] - 1
        self.assertNotIn('enforcement_accumulation',
                         ct.review_signals(w, 'a', g, stance, watch))
        stored = state['conventions']
        stored['review_enforcement_count'] = 2
        self.assertIn('enforcement_accumulation',
                      ct.review_signals(w, 'a', g, stance, watch))
        self.assertEqual(ct._review_sweep(w, api, 'a', g, stance,
                                          watch), [])
        stored['review_cooldown'] = 2
        made = ct._review_sweep(w, api, 'a', g, stance, watch)
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0]['kind'], 'review')
        self.assertEqual(g['motions'][-1]['origin'], 'tool:review')

    def test_history_records_values_and_changes(self):
        w, _g = make_world()
        qp.record(w)
        w['period'] += 1
        w['constraint_tools']['conventions']['motion_fee_amount'] = 25
        qp.record(w)
        history = qp.history(w, 'constraint_tool_conventions')
        self.assertEqual(
            [row['motion_fee_amount'] for _s, row in history],
            [sp.MOTION_FEE_AMOUNT, 25])
        changes = qp.changes(w, 'constraint_tool_conventions')
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0][1]['motion_fee_amount'],
                         sp.MOTION_FEE_AMOUNT)
        self.assertEqual(changes[0][2]['motion_fee_amount'], 25)


if __name__ == '__main__':
    unittest.main()
