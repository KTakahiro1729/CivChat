"""Regression tests for the U-40/U-41/U-42 institution fixes.

U-40: practice-network reinforcement requires an observed successful
contact with another member; a purely personal success in recent
memory must not strengthen the preference or count as a transfer.
U-41: a transfer is counted only when the preference actually moved
(a member already at the 1.0 cap contributes no outcome).
U-42: founding membership and roster-rebuild removals (death,
relocation) leave lifecourse membership transitions.
"""
import unittest

import engine as e
import institutions as inst
import lifecourse


def make_world():
    w = e.init(42, 44)
    e.begin(w)
    w['neighbors'].clear()
    w['ties'].clear()
    people = [k for k, a in w['actors'].items()
              if a['type'] == 'person' and e.live(a)][:3]
    site = w['actors'][people[0]]['location']
    for k in people:
        a = w['actors'][k]
        a.update(location=site, hours=10, arrears=0)
        w['money'][k] = 100 + round(
            a['finances']['annual_expenses'] * 25 * .25) + 1000
        a['preferences']['rest'] = .5
        a['observed_contacts'] = []
        a['memories'] = []
    return w, people, site


def add_network(w, members, site):
    account = 'institution:pn'
    w['money'][account] = 0
    g = dict(founder=members[0], site=site, kind='practice_network',
             dues=10, account=account, members=list(members),
             formed=w['period'] + 1, history=[], practice='rest')
    w.setdefault('institutions', {})['pn'] = g
    return g


class PracticeReinforcement(unittest.TestCase):
    def test_personal_success_without_contact_does_not_reinforce(self):
        w, people, site = make_world()
        a, b = people[0], people[1]
        g = add_network(w, [a, b], site)
        # Recent personal success, but no observed contact with a member.
        w['actors'][a]['memories'] = [
            {'activity': 'rest', 'reward': .9}]
        inst.run(w, e.pay, e.log, e.rng, e.live)
        self.assertEqual(w['actors'][a]['preferences']['rest'], .5)
        self.assertEqual(g['history'][-1]['transfers'], 0)
        self.assertFalse(any(ev['kind'] == 'institution_practice'
                             for ev in w['events']))

    def test_observed_contact_reinforces_and_counts(self):
        w, people, site = make_world()
        a, b = people[0], people[1]
        g = add_network(w, [a, b], site)
        w['actors'][a]['observed_contacts'] = [
            {'period': w['period'], 'activity': 'rest', 'peer': b}]
        inst.run(w, e.pay, e.log, e.rng, e.live)
        self.assertAlmostEqual(w['actors'][a]['preferences']['rest'],
                               .525)
        self.assertEqual(g['history'][-1]['transfers'], 1)

    def test_capped_preference_counts_no_transfer(self):
        w, people, site = make_world()
        a, b = people[0], people[1]
        g = add_network(w, [a, b], site)
        w['actors'][a]['preferences']['rest'] = 1.0
        w['actors'][a]['observed_contacts'] = [
            {'period': w['period'], 'activity': 'rest', 'peer': b}]
        inst.run(w, e.pay, e.log, e.rng, e.live)
        self.assertEqual(w['actors'][a]['preferences']['rest'], 1.0)
        self.assertEqual(g['history'][-1]['transfers'], 0)
        self.assertFalse(any(ev['kind'] == 'institution_practice'
                             for ev in w['events']))


class MembershipTransitions(unittest.TestCase):
    def test_founding_records_founder_membership(self):
        w, people, site = make_world()
        lifecourse.configure(w, True)
        inst.found(w, people[0], 'new',
                   dict(op='organize', kind='mutual_aid', dues_cents=10),
                   e.log)
        transitions = [t for t in w['actors'][people[0]]['transitions']
                       if t['kind'] == 'membership']
        self.assertEqual(len(transitions), 1)
        self.assertIsNone(transitions[0]['from'])
        self.assertEqual(transitions[0]['to'], 'new')

    def test_relocated_member_removal_is_recorded(self):
        w, people, site = make_world()
        lifecourse.configure(w, True)
        a, b = people[0], people[1]
        g = add_network(w, [a, b], site)
        w['actors'][b]['location'] = 'elsewhere'
        inst.run(w, e.pay, e.log, e.rng, e.live)
        self.assertNotIn(b, g['members'])
        transitions = [t for t in w['actors'][b].get('transitions', [])
                       if t['kind'] == 'membership']
        self.assertEqual(len(transitions), 1)
        self.assertEqual(transitions[0]['from'], 'pn')
        self.assertIsNone(transitions[0]['to'])


if __name__ == '__main__':
    unittest.main()
