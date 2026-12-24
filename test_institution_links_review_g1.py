"""Large-review group 1, inheritance pointers 10-12 and
190-191/193/195-196: order-independent shares, settled shares
leave the denominator, per-institution rights/duties, rule
conditions evaluated, fail-closed falsy conditions, and
registration/execution records that cannot be mutated afterwards.
"""
import unittest

import institution_links as links
from test_institution_links import Api, FakeLog, fake_rng, make_world
import institutions as inst
import engine as e


class InheritanceReviewG1(unittest.TestCase):
    def test_two_deceased_shares_do_not_depend_on_order(self):
        w, g = make_world()
        api = Api()
        g['members'] = ['01', '02', '03']
        w['money'][g['account']] = 1200
        for a in ('01', '02', '03'):
            w['money'][a] = 0
        links.register_rule(w, 'a', None, [], kind='inheritance',
                            successor='01')
        w['actors']['02']['alive'] = False
        w['actors']['03']['alive'] = False
        # '03' has no living successor rule of its own; use per-member
        # fallback by registering a second rule is not possible for the
        # same institution pair, so settle both through one sweep with
        # successor '01': each deceased's share is 1200/3 = 400.
        made = links.inheritance_sweep(w, fake_rng, FakeLog(), api)
        amounts = sorted(r['operations'][0]['amount']
                         for r in made if r['operations'])
        self.assertEqual(amounts, [400, 400])
        self.assertEqual(w['money']['01'], 800)
        self.assertEqual(w['money'][g['account']], 400)

    def test_settled_share_leaves_the_denominator(self):
        w, g = make_world()
        api = Api()
        w['money'][g['account']] = 900
        w['money']['01'] = 0
        w['money']['03'] = 0
        links.register_rule(w, 'a', None, [], kind='inheritance',
                            successor='01')
        w['actors']['02']['alive'] = False
        links.inheritance_sweep(w, fake_rng, FakeLog(), api)
        self.assertEqual(w['money']['01'], 300)  # 900 / 3
        # Next season: '03' dies. '02' is settled, so the remaining
        # balance 600 is split between '01' and '03' only: 300.
        w['actors']['03']['alive'] = False
        links.register_rule(w, 'a', None, [], kind='inheritance',
                            successor='01')
        # The first rule already covers '03' too; run the sweep again.
        links.inheritance_sweep(w, fake_rng, FakeLog(), api)
        self.assertEqual(w['money']['01'], 600)

    def test_rights_of_other_institution_do_not_move(self):
        w, g = make_world()
        api = Api()
        inst.found(w, '02', 'b', dict(op='organize',
                                      kind='knowledge_commons',
                                      dues_cents=0), e.log)
        gb = w['institutions']['b']
        gb['members'] = ['02', '03']
        # Right granted through institution b's transition.
        links.execute_transition(w, 'b', [
            {'op': 'grant_right', 'holder': '02', 'right': 'b_right'}])
        links.execute_transition(w, 'a', [
            {'op': 'grant_right', 'holder': '02', 'right': 'a_right'}])
        links.register_rule(w, 'a', None, [], kind='inheritance',
                            successor='01')
        links.register_rule(w, 'b', None, [], kind='inheritance',
                            successor='03')
        w['actors']['02']['alive'] = False
        links.inheritance_sweep(w, fake_rng, FakeLog(), api)
        self.assertEqual(links.rights_of(w, '01'), ['a_right'])
        self.assertEqual(links.rights_of(w, '03'), ['b_right'])
        self.assertEqual(links.rights_of(w, '02'), [])

    def test_inheritance_rule_condition_is_evaluated(self):
        w, g = make_world()
        api = Api()
        links.execute_transition(w, 'a', [
            {'op': 'grant_right', 'holder': '02', 'right': 'audit'}])
        # Condition requires the records slot to be 'archive'; make a
        # rule whose condition does not hold (member clause for a
        # non-member).
        links.register_rule(
            w, 'a', {'all': [{'member': '09'}]}, [],
            kind='inheritance', successor='03')
        w['actors']['02']['alive'] = False
        made = links.inheritance_sweep(w, fake_rng, FakeLog(), api)
        self.assertEqual(made, [])
        self.assertEqual(links.rights_of(w, '02'), ['audit'])

    def test_falsy_conditions_fail_closed(self):
        w, g = make_world()
        for bad in (False, 0, [], ''):
            self.assertFalse(links.evaluate_condition(w, g, bad))
        self.assertTrue(links.evaluate_condition(w, g, None))
        self.assertTrue(links.evaluate_condition(w, g, {}))

    def test_registered_rule_cannot_be_mutated_by_caller(self):
        w, g = make_world()
        condition = {'all': [{'slot': 'records', 'equals': 'archive'}]}
        operations = [{'op': 'grant_right', 'holder': '01',
                       'right': 'audit'}]
        rule = links.register_rule(w, 'a', condition, operations)
        condition['all'][0]['equals'] = 'changed'
        operations[0]['right'] = 'changed'
        operations.append({'op': 'grant_right', 'holder': '01',
                           'right': 'extra'})
        stored = w['institution_links']['rules'][0]
        self.assertEqual(stored['condition']['all'][0]['equals'],
                         'archive')
        self.assertEqual(len(stored['operations']), 1)
        self.assertEqual(stored['operations'][0]['right'], 'audit')
        self.assertIs(stored, rule)

    def test_execution_record_cannot_be_mutated_by_caller(self):
        w, g = make_world()
        params = {'level': 1}
        record = links.execute_transition(w, 'a', [
            {'op': 'set_slot', 'slot': 'records', 'choice': 'archive',
             'params': params}])
        params['level'] = 99
        self.assertEqual(
            record['operations'][0]['params']['level'], 1)

    def test_lineage_refusal_blocks_settlement(self):
        w, g = make_world()
        api = Api()
        links.execute_transition(w, 'a', [
            {'op': 'grant_right', 'holder': '02', 'right': 'audit'}])
        # '03' is already an ancestor of '02' in the lineage, so
        # recording child='03', parents=['02'] would close a cycle
        # and record_lineage would refuse it.
        self.assertIsNotNone(links.record_lineage(w, '02', ['03'],
                                                  'split'))
        links.register_rule(w, 'a', None, [], kind='inheritance',
                            successor='03')
        w['actors']['02']['alive'] = False
        made = links.inheritance_sweep(w, fake_rng, FakeLog(), api)
        # The inheritance does not settle without its lineage.
        self.assertEqual(made, [])
        self.assertEqual(links.rights_of(w, '02'), ['audit'])
        self.assertEqual(links.rights_of(w, '03'), [])
        self.assertEqual(w['institution_links']['inheritance_seen'],
                         [])


if __name__ == '__main__':
    unittest.main()
