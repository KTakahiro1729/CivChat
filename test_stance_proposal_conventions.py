"""Stance proposal conventions in world state (N-6 unit 2, 2026-12-25).

The five proposal conditions and cadence values (cooldown,
probability, duplicate window, minimum sharers, evidence ref limit)
live in w['stance_proposal_conventions'], seeded with the former
constant values, and their history is recorded through
quasi_parameters. These tests show: the seeded values equal the
constants, a world without the state key reads the constants, state
values actually govern candidates and the governance segment, and
the history records the values and their changes.
"""
import unittest

import constraint_tools
import engine as e
import governance as gov
import institutions as inst
import quasi_parameters as qp
import stance_proposals as sp
import stances
import structural_evolution as se

MEMBERS = ['01', '02', '03', '04']
DOMAIN = 'mining:vein'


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
    constraint_tools.configure(w, True)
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


def give_belief(w, k, form, refs=()):
    store = w.setdefault('beliefs', {}).setdefault(k, {
        'holder_id': k, 'holder_kind': 'person', 'calib': {},
        'hypotheses': {}, 'active': {}, 'surprise': {}})
    hyp_id = f'{k}:h1'
    store['hypotheses'][hyp_id] = {
        'hyp_id': hyp_id, 'holder_id': k, 'domain_key': DOMAIN,
        'form': list(form), 'status': 'held'}
    store['active'][DOMAIN] = hyp_id
    store['calib'][DOMAIN] = {'recent_refs': list(refs)}


def hypothesis_candidates(cands):
    return [c for c in cands
            if c[1] == 'endogenous:stance_hypothesis']


def share_majority(w):
    for k in ('01', '02', '03'):
        give_belief(w, k, (1.0, 2.0), refs=['e101', 'e102'])
    give_belief(w, '04', (3.0, 4.0))


class Conventions(unittest.TestCase):
    def test_configure_seeds_constant_values(self):
        w, _g = make_world()
        self.assertEqual(w['stance_proposal_conventions'], {
            'cooldown': sp.COOLDOWN,
            'probability': sp.PROBABILITY,
            'duplicate_window': sp.DUPLICATE_WINDOW,
            'min_sharers': sp.MIN_SHARERS,
            'max_evidence_refs': sp.MAX_EVIDENCE_REFS,
        })
        self.assertEqual(sp.params(w),
                         w['stance_proposal_conventions'])

    def test_params_fall_back_without_state_key(self):
        w, _g = make_world()
        del w['stance_proposal_conventions']
        self.assertEqual(sp.params(w)['cooldown'], sp.COOLDOWN)
        w['stance_proposal_conventions'] = {'cooldown': 9}
        params = sp.params(w)
        self.assertEqual(params['cooldown'], 9)
        self.assertEqual(params['probability'], sp.PROBABILITY)

    def test_configure_off_removes_state(self):
        w, _g = make_world()
        sp.configure(w, False)
        self.assertNotIn('stance_proposals_version', w)
        self.assertNotIn('stance_proposal_conventions', w)
        self.assertFalse(sp.enabled(w))

    def test_min_sharers_and_evidence_limit_from_state(self):
        w, g = make_world()
        share_majority(w)
        w['stance_proposal_conventions']['max_evidence_refs'] = 1
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        hyp = hypothesis_candidates(cands)
        self.assertEqual(len(hyp), 1)
        self.assertEqual(
            len(hyp[0][0]['content']['evidence_refs']), 1)
        w['stance_proposal_conventions']['min_sharers'] = 4
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual(
            hypothesis_candidates(cands), [])

    def test_duplicate_window_from_state(self):
        w, g = make_world()
        share_majority(w)
        value, _origin, _refs = next(iter(
            sp.candidates(w, g, 'a', MEMBERS, actor='01')))
        p = w['period'] + 1
        g.setdefault('motions', []).append(dict(
            field='stance', value=value, actor='01',
            origin='endogenous:stance_hypothesis', period=p - 5,
            status='rejected'))
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual(
            hypothesis_candidates(cands), [])
        w['stance_proposal_conventions']['duplicate_window'] = 4
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual(
            len(hypothesis_candidates(cands)), 1)

    def test_cooldown_and_probability_from_state(self):
        w, g = make_world()
        share_majority(w)
        p = w['period'] + 1
        g['last_stance_proposal'] = p - 2
        gov._stance_segment(w, StubApi(), 'a', g, MEMBERS, '01', p,
                            Draw(0.0))
        self.assertEqual(g.get('motions', []), [])
        w['stance_proposal_conventions']['cooldown'] = 2
        w['stance_proposal_conventions']['probability'] = 0.5
        gov._stance_segment(w, StubApi(), 'a', g, MEMBERS, '01', p,
                            Draw(0.9))
        self.assertEqual(g.get('motions', []), [])
        w['stance_proposal_conventions']['probability'] = 1.0
        gov._stance_segment(w, StubApi(), 'a', g, MEMBERS, '01', p,
                            Draw(0.9))
        self.assertEqual(len(g['motions']), 1)
        self.assertEqual(g['last_stance_proposal'], p)

    def test_history_records_values_and_changes(self):
        w, _g = make_world()
        qp.record(w)
        w['period'] += 1
        w['stance_proposal_conventions']['cooldown'] = 6
        qp.record(w)
        history = qp.history(w, 'stance_proposal_conventions')
        self.assertEqual([row['cooldown'] for _s, row in history],
                         [sp.COOLDOWN, 6])
        changes = qp.changes(w, 'stance_proposal_conventions')
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0][1]['cooldown'], sp.COOLDOWN)
        self.assertEqual(changes[0][2]['cooldown'], 6)


if __name__ == '__main__':
    unittest.main()
