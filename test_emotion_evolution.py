"""P9 (emotion trait evolution) tests.

Acceptance (plan section 1.6, unit P9): each sub-stage passes its own
gate -- 9a inheritance is element-wise with lineage-separated RNG
streams, 9b transmission carries the commitment/experience bias and a
shuffle drift control, 9c the official profile type guarantees by
construction that no 'prediction came true' notion exists
(has_evaluation_axis is False) and its review trigger is profile
distance / membership turnover, 9d hybridization is limited to
actually co-occurring pairs and uses discrete recombination. With
default (zero) rates the sweeps change nothing. Flag-off equality is
checked via tools/flag_baseline (new 'emotion_evolution'
configuration).
"""
import random
import unittest

import affect_dynamics as dynamics
import emotion_evolution as ee
import emotions
import engine as e
import governance as gov
import institutions as inst
import stances
import structural_evolution as se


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


class FixedRng:
    def __init__(self, value):
        self.value = value

    def random(self):
        return self.value


class FixedApi:
    def __init__(self, value=0.0):
        self.value = value

    def live(self, actor):
        return True

    def amount(self, w, k):
        return 10 ** 9

    def rng(self, w, key):
        return FixedRng(self.value)

    def log(self, *args, **kwargs):
        pass


def make_world(**params):
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    stances.configure(w, True)
    ee.configure(w, True, **params)
    e.begin(w)
    return w


def add_person(w, actor_id, location='site-a', age=30, parents=None):
    w['actors'][actor_id] = {
        'id': actor_id, 'type': 'person', 'alive': True, 'age': age,
        'location': location, 'preferences': {}, 'origin': 'descendant',
        'finances': {'cash': 0.0}}
    if parents:
        w['actors'][actor_id]['parents'] = list(parents)
    return w['actors'][actor_id]


class InheritanceDoesNotFreezeParents(unittest.TestCase):
    def test_inherit_does_not_create_parent_rows(self):
        # C-14: building a child's row must not store rows for the
        # parents; a stored row would freeze the parent's tendencies
        # at this moment under the M1 readout.
        w = make_world()
        add_person(w, 'p1')
        add_person(w, 'p2')
        add_person(w, 'kid', parents=['p1', 'p2'])
        ee.inherit_row(w, 'kid', fake_rng)
        traits = w['emotion_evolution']['traits']
        self.assertNotIn('p1', traits)
        self.assertNotIn('p2', traits)


class FlagOff(unittest.TestCase):
    def test_season_end_creates_nothing(self):
        w = e.init(42, 44)
        out = ee.season_end(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(out, {})
        self.assertNotIn('emotion_evolution', w)


class Inheritance(unittest.TestCase):
    def test_discrete_recombination_from_both_parents(self):
        w = make_world()
        add_person(w, 'p1')
        add_person(w, 'p2')
        add_person(w, 'kid', parents=['p1', 'p2'])
        state = w['emotion_evolution']
        r1 = ee.ensure_row(w, 'p1', fake_rng)
        r2 = ee.ensure_row(w, 'p2', fake_rng)
        for label in emotions.ALL:
            r1['m1'][label] = 0.11
            r2['m1'][label] = 0.99
        row = ee.inherit_row(w, 'kid', fake_rng)
        values = {row['m1'][label] for label in emotions.ALL}
        self.assertTrue(values <= {0.11, 0.99})
        self.assertEqual(row['inherited_from'], ['p1', 'p2'])
        self.assertEqual(state['stats']['inheritances'], 1)
        # M2 elements also come from one parent or the other.
        for label in emotions.ALL:
            for dim in range(len(dynamics.DIMS)):
                self.assertIn(row['m2'][label][dim],
                              (r1['m2'][label][dim], r2['m2'][label][dim]))

    def test_hybrid_child_label_inherited_from_one_parent(self):
        # Regression: a hybrid child label carried by only one parent
        # has no dynamics.VECTORS entry; when the per-dimension source
        # draw picks the other parent, inherit_row used to raise
        # KeyError (P10 treatment/baseline segment 1, 2026-12-19).
        w = make_world()
        add_person(w, 'p1')
        add_person(w, 'p2')
        state = w['emotion_evolution']
        r1 = ee.ensure_row(w, 'p1', fake_rng)
        ee.ensure_row(w, 'p2', fake_rng)
        child_label = '不安×恥'
        vector = [0.25] * len(dynamics.DIMS)
        state['children'][child_label] = {
            'parents': ['不安', '恥'], 'bearer': 'p1',
            'vector': list(vector), 'born_period': w['period'] + 1}
        r1['m2'][child_label] = list(vector)
        r1['extra_labels'].append(child_label)
        for n in range(8):
            kid = f'kid{n}'
            add_person(w, kid, parents=['p1', 'p2'])
            row = ee.inherit_row(w, kid, fake_rng)
            self.assertEqual(row['m2'][child_label], vector)
            self.assertIn(child_label, row['extra_labels'])

    def test_hybrid_child_label_inherited_from_second_parent(self):
        # C-17 (second half): a child label carried only by the
        # second-listed parent is inherited too.
        w = make_world()
        add_person(w, 'p1')
        add_person(w, 'p2')
        add_person(w, 'kid', parents=['p1', 'p2'])
        state = w['emotion_evolution']
        ee.ensure_row(w, 'p1', fake_rng)
        r2 = ee.ensure_row(w, 'p2', fake_rng)
        child_label = '不安×恥'
        vector = [0.25] * len(dynamics.DIMS)
        state['children'][child_label] = {
            'parents': ['不安', '恥'], 'bearer': 'p2',
            'vector': list(vector), 'born_period': w['period'] + 1}
        r2['m2'][child_label] = list(vector)
        r2['extra_labels'].append(child_label)
        row = ee.inherit_row(w, 'kid', fake_rng)
        self.assertIn(child_label, row['extra_labels'])
        self.assertEqual(row['m2'][child_label], vector)

    def test_hybrid_child_label_can_be_drawn(self):
        # C-17 (first half): a child label in the bearer's personal
        # vocabulary joins the ordinary draw in contexts where a
        # parent label is usual, weighted by the parents' mean
        # tendency, instead of being registered but unreachable.
        w = make_world()
        w['emotion_version'] = 1
        k = next(k for k, a in w['actors'].items() if a['type'] == 'person')
        state = w['emotion_evolution']
        row = ee.ensure_row(w, k, fake_rng)
        child_label = '喜び×不安'
        state['children'][child_label] = {
            'parents': ['喜び', '不安'], 'bearer': k,
            'vector': [0.1] * len(dynamics.DIMS),
            'born_period': w['period'] + 1}
        row['m2'][child_label] = [0.1] * len(dynamics.DIMS)
        row['extra_labels'].append(child_label)
        for label in emotions.ALL:
            row['m1'][label] = 0.01
        row['m1']['喜び'] = row['m1']['不安'] = 1.0
        tendencies = ee.m1_tendencies(w, k)
        self.assertEqual(tendencies[child_label], 1.0)
        self.assertEqual(ee.personal_labels(w, k),
                         [(child_label, ['喜び', '不安'])])
        for _ in range(200):
            e.log(w, 'birth', actor=k)
        drawn = [r for r in w['emotion_records'][k]
                 if r['emotion'] == child_label]
        self.assertTrue(drawn)
        self.assertTrue(all(r['sampling_slot'] == 'ordinary' for r in drawn))

    def test_deterministic_per_child_stream(self):
        rows = []
        for _ in range(2):
            w = make_world()
            add_person(w, 'p1')
            add_person(w, 'p2')
            add_person(w, 'kid', parents=['p1', 'p2'])
            rows.append(ee.inherit_row(w, 'kid', fake_rng)['m1'])
        self.assertEqual(rows[0], rows[1])

    def test_copy_error_registers_novel_and_loss(self):
        w = make_world(copy_error_rate=1.0)
        add_person(w, 'p1')
        add_person(w, 'kid', parents=['p1'])
        ee.inherit_row(w, 'kid', fake_rng)
        state = w['emotion_evolution']
        self.assertTrue(state['novel'])
        for entry in state['novel'].values():
            self.assertIn('kid', entry['bearers'])
        w['actors']['kid']['alive'] = False
        lost = ee.loss_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertTrue(lost)
        self.assertTrue(all(row['kind'] == 'trait.lost' for row in lost))

    def test_sweep_assigns_only_to_descendants_with_parents(self):
        w = make_world()
        add_person(w, 'p1')
        add_person(w, 'kid', parents=['p1'])
        add_person(w, 'rootless')
        w['actors']['rootless'].pop('parents', None)
        assigned = ee.inheritance_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(assigned, ['kid'])


class TraitLedger(unittest.TestCase):
    """Review pack 6, H1-H4: the novel-trait ledger must track the
    trait rows -- inheritance registers holders, transmission moves
    them, a loss is recorded once per element, and identification
    uses the trait values' own precision (6 places)."""

    def _novel_world(self):
        w = make_world()
        add_person(w, 'p1')
        row = ee.ensure_row(w, 'p1', fake_rng)
        row['m1']['喜び'] = 0.123456
        ee._register_novel(w, '喜び', 0.123456, 'p1')
        return w

    def test_inherited_novel_value_registers_child(self):
        # H2: no copy error (rate 0) -- the child still becomes a
        # bearer of the parent's novel value it carries unchanged.
        w = self._novel_world()
        add_person(w, 'kid', parents=['p1'])
        ee.inherit_row(w, 'kid', fake_rng)
        entry = w['emotion_evolution']['novel']['喜び@0.123456']
        self.assertIn('kid', entry['bearers'])
        # The parent's death alone does not lose the trait.
        w['actors']['p1']['alive'] = False
        lost = ee.loss_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(
            [r for r in lost if r['label'] == '喜び'], [])
        # The child's death does, exactly once.
        w['actors']['kid']['alive'] = False
        lost = ee.loss_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(len([r for r in lost if r['label'] == '喜び']), 1)

    def test_transmission_removes_stale_bearer(self):
        # H1: overwriting a receiver's novel value removes the
        # receiver from that value's ledger and joins the new one.
        w = make_world(transmission_rate=1.0)
        add_person(w, 'a')
        add_person(w, 'b')
        ra = ee.ensure_row(w, 'a', fake_rng)
        rb = ee.ensure_row(w, 'b', fake_rng)
        for label in emotions.ALL:
            ra['m1'][label] = 0.77
            rb['m1'][label] = 0.22
            ee._register_novel(w, label, 0.77, 'a')
            ee._register_novel(w, label, 0.22, 'b')
        moved = ee.transmission_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertTrue(moved)
        novel = w['emotion_evolution']['novel']
        checked = 0
        for m in moved:
            receiver, label = m['receiver'], m['label']
            if receiver not in ('a', 'b') or m['sender'] not in ('a', 'b'):
                continue
            checked += 1
            sender_value = 0.77 if receiver == 'b' else 0.22
            old_value = 0.22 if receiver == 'b' else 0.77
            self.assertNotIn(
                receiver, novel[ee._novel_key(label, old_value)]['bearers'])
            self.assertIn(
                receiver, novel[ee._novel_key(label, sender_value)]['bearers'])
        self.assertTrue(checked)

    def test_loss_recorded_once_when_bearers_die_together(self):
        # H3: two bearers of one element dying in the same sweep
        # produce a single trait.lost row, and a repeat sweep none.
        w = self._novel_world()
        add_person(w, 'p2')
        row2 = ee.ensure_row(w, 'p2', fake_rng)
        row2['m1']['喜び'] = 0.123456
        ee._register_novel(w, '喜び', 0.123456, 'p2')
        w['actors']['p1']['alive'] = False
        w['actors']['p2']['alive'] = False
        lost = ee.loss_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(len([r for r in lost if r['label'] == '喜び']), 1)
        self.assertEqual(
            ee.loss_sweep(w, fake_rng, FakeLog(), FixedApi()), [])
        self.assertEqual(
            len([r for r in w['emotion_evolution']['stats']['lost']
                 if r['label'] == '喜び']), 1)

    def test_loss_after_last_holder_loses_trait_by_transmission(self):
        # H1 (loss side): once the only holder's value is overwritten,
        # the element has no living holder and is recorded lost once,
        # without waiting for the former bearer's death.
        w = make_world(transmission_rate=1.0)
        add_person(w, 'a')
        add_person(w, 'b')
        ra = ee.ensure_row(w, 'a', fake_rng)
        rb = ee.ensure_row(w, 'b', fake_rng)
        for label in emotions.ALL:
            ra['m1'][label] = 0.77
            rb['m1'][label] = 0.22
        label = emotions.ALL[0]
        ee._register_novel(w, label, 0.22, 'b')
        # Force b to receive from a on the registered label by
        # sweeping until it happens (rate 1: both directions occur).
        ee.transmission_sweep(w, fake_rng, FakeLog(), FixedApi())
        entry = w['emotion_evolution']['novel'][ee._novel_key(label, 0.22)]
        if rb['m1'][label] != 0.22:
            self.assertNotIn('b', entry['bearers'])
            lost = ee.loss_sweep(w, fake_rng, FakeLog(), FixedApi())
            self.assertEqual(
                len([r for r in lost if r['label'] == label]), 1)

    def test_loss_recorded_when_last_holder_overwritten_away(self):
        # Review 21: the last holder losing the element by
        # transmission (deregistered from the ledger) still records
        # the loss, attributed to that holder.
        w = self._novel_world()
        ee._deregister_novel(w, '喜び', 0.123456, 'p1')
        row = w['emotion_evolution']['traits']['p1']
        row['m1']['喜び'] = 0.5
        lost = ee.loss_sweep(w, fake_rng, FakeLog(), FixedApi())
        rows = [r for r in lost if r['label'] == '喜び']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['actor'], 'p1')

    def test_reappearance_after_loss_records_second_loss(self):
        # Review 22: an element lost, then held again, then lost
        # again produces a second trait.lost row.
        w = self._novel_world()
        w['actors']['p1']['alive'] = False
        lost = ee.loss_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(len([r for r in lost if r['label'] == '喜び']), 1)
        add_person(w, 'p2')
        row2 = ee.ensure_row(w, 'p2', fake_rng)
        row2['m1']['喜び'] = 0.123456
        ee._register_novel(w, '喜び', 0.123456, 'p2')
        self.assertEqual(
            ee.loss_sweep(w, fake_rng, FakeLog(), FixedApi()), [])
        w['actors']['p2']['alive'] = False
        lost = ee.loss_sweep(w, fake_rng, FakeLog(), FixedApi())
        rows = [r for r in lost if r['label'] == '喜び']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['actor'], 'p2')
        self.assertEqual(
            len([r for r in w['emotion_evolution']['stats']['lost']
                 if r['label'] == '喜び']), 2)

    def test_novel_identification_uses_trait_precision(self):
        # H4: values differing at the 6th place are distinct
        # elements, and the stored value keeps all 6 places.
        w = make_world()
        add_person(w, 'a')
        add_person(w, 'b')
        ee._register_novel(w, '喜び', 0.500011, 'a')
        ee._register_novel(w, '喜び', 0.500039, 'b')
        novel = w['emotion_evolution']['novel']
        self.assertIn('喜び@0.500011', novel)
        self.assertIn('喜び@0.500039', novel)
        self.assertEqual(novel['喜び@0.500011']['value'], 0.500011)
        self.assertEqual(novel['喜び@0.500011']['bearers'], ['a'])
        self.assertEqual(novel['喜び@0.500039']['bearers'], ['b'])


class Transmission(unittest.TestCase):
    def test_sender_weight_uses_membership_and_experience_only(self):
        w = make_world()
        add_person(w, 'a')
        add_person(w, 'b')
        base_a = ee.sender_weight(w, 'a')
        row_b = ee.ensure_row(w, 'b', fake_rng)
        row_b['transmissions_sent'] = 3
        self.assertGreater(ee.sender_weight(w, 'b'), base_a)

    def test_membership_counts_match_per_actor_count(self):
        # U7 (H15): the one-pass aggregate used by transmission_sweep
        # must give the same weights as recounting per actor, including
        # an actor listed twice by the same institution (counted once).
        w = make_world(transmission_rate=1.0)
        for actor_id in ('a', 'b', 'c'):
            add_person(w, actor_id)
            ee.ensure_row(w, actor_id, fake_rng)
        w['institutions'] = {
            'g1': {'members': ['a', 'b', 'a']},
            'g2': {'members': ['a', 'c']},
            'g3': {'members': []}}
        counts = ee._membership_counts(w)
        for actor_id in ('a', 'b', 'c', 'nobody'):
            self.assertEqual(counts.get(actor_id, 0),
                             ee._membership_count(w, actor_id), actor_id)
            self.assertEqual(ee.sender_weight(w, actor_id, counts),
                             ee.sender_weight(w, actor_id), actor_id)

    def test_transmission_copies_an_element(self):
        w = make_world(transmission_rate=1.0)
        add_person(w, 'a')
        add_person(w, 'b')
        ra = ee.ensure_row(w, 'a', fake_rng)
        rb = ee.ensure_row(w, 'b', fake_rng)
        for label in emotions.ALL:
            ra['m1'][label] = 0.77
            rb['m1'][label] = 0.22
        moved = ee.transmission_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertTrue(moved)
        self.assertTrue(any(rb['m1'][label] == 0.77 or ra['m1'][label] == 0.22
                            for label in emotions.ALL))
        self.assertEqual(w['emotion_evolution']['stats']['transmissions'],
                         len(moved))

    def test_receiver_order_is_randomized_each_season(self):
        # Review 124: receiver processing order must not be fixed by
        # actor ID. The same world and season reproduce the same
        # order, and the next season draws a different one.
        def receiver_order(period):
            w = bare_world(transmission_rate=1.0)
            w['period'] = period
            actor_ids = [f'a{i:02d}' for i in range(12)]
            for actor_id in actor_ids:
                bare_person(w, actor_id)
            moved = ee.transmission_sweep(
                w, fake_rng, FakeLog(), FixedApi())
            return [row['receiver'] for row in moved]

        first = receiver_order(0)
        self.assertEqual(sorted(first),
                         [f'a{i:02d}' for i in range(12)])
        self.assertNotEqual(first, sorted(first))
        self.assertEqual(receiver_order(0), first)
        self.assertNotEqual(receiver_order(1), first)

    def test_random_receiver_order_keeps_asynchronous_updates(self):
        # Review 124 changes only the processing order. A trait
        # received earlier in the sweep is still available to send
        # later in that same sweep.
        w = bare_world(transmission_rate=1.0)
        for actor_id in ('a', 'b', 'c'):
            bare_person(w, actor_id)
            row = ee.ensure_row(w, actor_id, fake_rng)
            for label in emotions.ALL:
                row['m1'][label] = 0.9 if actor_id == 'a' else 0.1

        class OrderRng:
            def shuffle(self, receivers):
                receivers[:] = [
                    ('site-a', 'b'), ('site-a', 'c'), ('site-a', 'a')]

        class ReceiverRng:
            def __init__(self, sender):
                self.sender = sender

            def random(self):
                return 0.0

            def choices(self, pool, weights=None):
                self.assert_sender_in_pool(pool)
                return [self.sender]

            def assert_sender_in_pool(self, pool):
                if self.sender not in pool:
                    raise AssertionError(
                        f'{self.sender} not in sender pool {pool}')

            def choice(self, labels):
                return labels[0]

        senders = {'b': 'a', 'c': 'b', 'a': 'c'}

        def controlled_rng(world, key):
            if ':transmit-order:' in key:
                return OrderRng()
            receiver = key.rsplit(':', 1)[1]
            return ReceiverRng(senders[receiver])

        moved = ee.transmission_sweep(
            w, controlled_rng, FakeLog(), FixedApi())
        self.assertEqual([row['receiver'] for row in moved],
                         ['b', 'c', 'a'])
        label = emotions.ALL[0]
        traits = w['emotion_evolution']['traits']
        self.assertEqual(traits['b']['m1'][label], 0.9)
        self.assertEqual(traits['c']['m1'][label], 0.9)

    def test_transmission_counts_attempts_without_value_change(self):
        # Review 122: transmissions and transmissions_sent are
        # attempt counts. Equal sender and receiver values still
        # count, even though no trait value changes.
        w = bare_world(transmission_rate=1.0)
        for actor_id in ('a', 'b'):
            bare_person(w, actor_id)
            row = ee.ensure_row(w, actor_id, fake_rng)
            for label in emotions.ALL:
                row['m1'][label] = 0.5

        moved = ee.transmission_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(len(moved), 2)
        self.assertEqual(
            w['emotion_evolution']['stats']['transmissions'], 2)
        traits = w['emotion_evolution']['traits']
        self.assertEqual(traits['a']['transmissions_sent'], 1)
        self.assertEqual(traits['b']['transmissions_sent'], 1)
        for actor_id in ('a', 'b'):
            self.assertTrue(all(
                traits[actor_id]['m1'][label] == 0.5
                for label in emotions.ALL))

    def test_shuffle_control_draws_from_other_locations(self):
        w = make_world(transmission_rate=1.0)
        add_person(w, 'a', location='site-a')
        add_person(w, 'b', location='site-a')
        add_person(w, 'c', location='site-b')
        add_person(w, 'd', location='site-b')
        moved = ee.transmission_sweep(w, fake_rng, FakeLog(), FixedApi(),
                                      shuffle=True)
        self.assertTrue(moved)
        self.assertTrue(all(m['shuffled'] for m in moved))

    def test_shuffle_lone_resident_receives_from_other_locations(self):
        # Review 123: under shuffle, a location with a single adult
        # is not skipped; its resident receives from other locations.
        w = bare_world(transmission_rate=1.0)
        bare_person(w, 'a', location='site-a')
        bare_person(w, 'b', location='site-b')
        bare_person(w, 'c', location='site-b')
        moved = ee.transmission_sweep(w, fake_rng, FakeLog(), FixedApi(),
                                      shuffle=True)
        self.assertIn('a', [m['receiver'] for m in moved])
        plain = ee.transmission_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertNotIn('a', [m['receiver'] for m in plain])

    def test_zero_rate_is_inert(self):
        w = make_world()
        add_person(w, 'a')
        add_person(w, 'b')
        self.assertEqual(
            ee.transmission_sweep(w, fake_rng, FakeLog(), FixedApi()), [])


class ShuffleSwitch(unittest.TestCase):
    """Run-level shuffle switch (P10 baseline execution means)."""

    def test_switch_absent_by_default(self):
        w = make_world()
        self.assertNotIn('emotion_transmission_shuffle', w)

    def test_switch_stored_in_world(self):
        w = e.init(42, 44)
        ee.configure(w, True, transmission_shuffle=True)
        self.assertIs(w['emotion_transmission_shuffle'], True)

    def test_configure_without_switch_clears_it(self):
        w = e.init(42, 44)
        ee.configure(w, True, transmission_shuffle=True)
        ee.configure(w, True)
        self.assertNotIn('emotion_transmission_shuffle', w)

    def test_season_end_passes_switch_to_sweep(self):
        seen = {}
        orig = ee.transmission_sweep

        def spy(w, rng, log, api, shuffle=False):
            seen['shuffle'] = shuffle
            return orig(w, rng, log, api, shuffle=shuffle)

        ee.transmission_sweep = spy
        try:
            w = make_world(transmission_rate=1.0)
            ee.season_end(w, fake_rng, FakeLog(), FixedApi())
            self.assertIs(seen['shuffle'], False)
            w2 = e.init(42, 44)
            w2['social_dynamics_version'] = 1
            se.configure(w2)
            stances.configure(w2, True)
            ee.configure(w2, True, transmission_rate=1.0,
                         transmission_shuffle=True)
            e.begin(w2)
            ee.season_end(w2, fake_rng, FakeLog(), FixedApi())
            self.assertIs(seen['shuffle'], True)
        finally:
            ee.transmission_sweep = orig

    def test_shuffled_season_end_draws_across_locations(self):
        w = e.init(42, 44)
        w['social_dynamics_version'] = 1
        se.configure(w)
        stances.configure(w, True)
        ee.configure(w, True, transmission_rate=1.0,
                     transmission_shuffle=True)
        e.begin(w)
        add_person(w, 'a', location='site-a')
        add_person(w, 'b', location='site-a')
        add_person(w, 'c', location='site-b')
        add_person(w, 'd', location='site-b')
        captured = {}
        orig = ee.transmission_sweep

        def spy(w, rng, log, api, shuffle=False):
            moved = orig(w, rng, log, api, shuffle=shuffle)
            captured['moved'] = moved
            captured['shuffle'] = shuffle
            return moved

        ee.transmission_sweep = spy
        try:
            ee.season_end(w, fake_rng, FakeLog(), FixedApi())
        finally:
            ee.transmission_sweep = orig
        self.assertIs(captured['shuffle'], True)
        moved = captured['moved']
        self.assertTrue(moved)
        locations = {pid: a['location'] for pid, a in w['actors'].items()}
        for m in moved:
            self.assertTrue(m['shuffled'])
            self.assertNotEqual(locations[m['sender']],
                                locations[m['receiver']])


class OfficialProfile(unittest.TestCase):
    def test_type_guarantees_no_evaluation_axis(self):
        entry = stances.CONTENT_TYPES['emotion_profile']
        self.assertFalse(entry['has_evaluation_axis'])
        self.assertEqual(entry['review_trigger'], 'profile_distance')

    def test_validation(self):
        self.assertTrue(ee.validate_profile({'profile': {'喜び': 0.8}}))
        self.assertFalse(ee.validate_profile(
            {'profile': {'存在しない感情': 0.8}}))
        self.assertFalse(ee.validate_profile({'profile': {'喜び': 1.5}}))
        self.assertFalse(ee.validate_profile({'profile': {}}))

    def _world_with_institution(self):
        w = make_world()
        inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                      dues_cents=10), e.log)
        g = w['institutions']['a']
        for actor_id in ('01', '02', '03'):
            add_person(w, actor_id)
        g['members'] = ['01', '02', '03']
        return w, g

    def test_distance_and_review_motion(self):
        w, g = self._world_with_institution()
        api = FixedApi()
        value = {'action': 'adopt', 'type': 'emotion_profile',
                 'content': {'profile': {'喜び': 0.95}}}
        assert gov.propose(w, api, '01', 'a', 'stance', value, 'ordinary:test')
        w['period'] += 1
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][-1]['status'], 'passed')
        for actor_id in ('01', '02', '03'):
            row = ee.ensure_row(w, actor_id, fake_rng)
            row['m1']['喜び'] = 0.05
        self.assertGreater(ee.profile_distance(w, g), 0.25)
        ee.profile_review_sweep(w, fake_rng, FakeLog(), api)
        ee.profile_review_sweep(w, fake_rng, FakeLog(), api)
        repeals = [m for m in g['motions']
                   if m['value'].get('action') == 'repeal'
                   and m['origin'] == 'review:profile_distance']
        self.assertTrue(repeals)

    def _adopt_matching_profile(self, w, g, api):
        value = {'action': 'adopt', 'type': 'emotion_profile',
                 'content': {'profile': {'喜び': 0.05}}}
        assert gov.propose(w, api, '01', 'a', 'stance', value,
                           'ordinary:test')
        w['period'] += 1
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][-1]['status'], 'passed')
        for actor_id in g['members']:
            ee.ensure_row(w, actor_id, fake_rng)['m1']['喜び'] = 0.05

    def _repeals(self, g):
        return [m for m in g['motions']
                if m['value'].get('action') == 'repeal'
                and m['origin'] == 'review:profile_distance']

    def test_one_member_change_alone_proposes_nothing(self):
        # C-05: distance 0 and one member joining must not propose a
        # repeal; turnover only shortens the distance requirement.
        w, g = self._world_with_institution()
        api = FixedApi()
        self._adopt_matching_profile(w, g, api)
        self.assertEqual(ee.profile_review_sweep(w, fake_rng,
                                                 FakeLog(), api), [])
        add_person(w, '04')
        g['members'].append('04')
        ee.ensure_row(w, '04', fake_rng)['m1']['喜び'] = 0.05
        self.assertEqual(ee.profile_distance(w, g), 0.0)
        self.assertEqual(ee.profile_review_sweep(w, fake_rng,
                                                 FakeLog(), api), [])
        self.assertEqual(self._repeals(g), [])
        # The baseline still holds the first-watched membership.
        watch = w['emotion_evolution']['profile_watch']['a']
        self.assertEqual(watch['members'], ['01', '02', '03'])

    def test_turnover_with_distance_and_cooldown(self):
        # C-05: turnover plus an over-threshold distance is due after
        # one sweep, and a cooldown does not erase the turnover --
        # the motion comes once the cooldown has passed.
        w, g = self._world_with_institution()
        api = FixedApi()
        self._adopt_matching_profile(w, g, api)
        ee.profile_review_sweep(w, fake_rng, FakeLog(), api)
        add_person(w, '04')
        g['members'].append('04')
        for actor_id in g['members']:
            ee.ensure_row(w, actor_id, fake_rng)['m1']['喜び'] = 0.95
        watch = w['emotion_evolution']['profile_watch']['a']
        watch['last_review_period'] = w['period'] + 1
        self.assertEqual(ee.profile_review_sweep(w, fake_rng,
                                                 FakeLog(), api), [])
        self.assertEqual(watch['members'], ['01', '02', '03'])
        w['period'] += 4
        self.assertEqual(ee.profile_review_sweep(w, fake_rng,
                                                 FakeLog(), api), ['a'])
        self.assertTrue(self._repeals(g))
        # After the review the baseline is the current membership.
        self.assertEqual(watch['members'], ['01', '02', '03', '04'])


class Hybridization(unittest.TestCase):
    def test_child_only_from_cooccurring_pair_discrete(self):
        w = make_world(hybrid_rate=1.0)
        add_person(w, 'a')
        period = w['period'] + 1
        w['emotion_records'] = {'a': [
            {'period': period, 'emotion': '喜び'},
            {'period': period, 'emotion': '安堵'},
            {'period': period + 1, 'emotion': '怒り'}]}
        born = ee.hybridization_sweep(w, fake_rng, FakeLog(), FixedApi())
        self.assertEqual(born, ['喜び×安堵'])
        child = w['emotion_evolution']['children']['喜び×安堵']
        self.assertEqual(child['bearer'], 'a')
        va = dynamics.VECTORS['喜び']
        vb = dynamics.VECTORS['安堵']
        for i in range(len(dynamics.DIMS)):
            self.assertIn(child['vector'][i], (va[i], vb[i]))
        blend = ee.blend_child('喜び', '安堵')
        self.assertNotEqual(child['vector'], blend)

    def test_cooccurring_pairs_indexed_matches_full_scan(self):
        # U7 (H16): with chronological HistoryRows the pairs come from
        # the period slice; the result must equal scanning all rows.
        w = make_world(hybrid_rate=1.0)
        add_person(w, 'a')
        rows = []
        for period in range(1, 60):
            rows.append({'period': period, 'emotion': '怒り'})
            rows.append({'period': period, 'emotion': '喜び'})
        period = w['period'] + 1
        rows.append({'period': period, 'emotion': '安堵'})
        rows.append({'period': period, 'emotion': '喜び'})
        rows.append({'period': period, 'emotion': '喜び'})
        w['emotion_records'] = {'a': emotions.HistoryRows(rows)}
        full_scan = sorted({r['emotion'] for r in rows
                            if r.get('period') == period})
        expected = [(full_scan[i], full_scan[j])
                    for i in range(len(full_scan))
                    for j in range(i + 1, len(full_scan))]
        self.assertEqual(ee.cooccurring_pairs(w, 'a', period), expected)
        self.assertEqual(ee.cooccurring_pairs(w, 'a', 30),
                         [('喜び', '怒り')])
        self.assertEqual(ee.cooccurring_pairs(w, 'a', 999), [])

    def test_zero_rate_is_inert(self):
        w = make_world()
        add_person(w, 'a')
        period = w['period'] + 1
        w['emotion_records'] = {'a': [
            {'period': period, 'emotion': '喜び'},
            {'period': period, 'emotion': '安堵'}]}
        self.assertEqual(
            ee.hybridization_sweep(w, fake_rng, FakeLog(), FixedApi()), [])


def bare_world(**params):
    """A minimal world carrying only what the observation readout
    and the transmission sweep touch (no engine init population)."""
    merged = dict(ee.DEFAULT_PARAMS)
    merged.update(params)
    return {'seed': 42, 'period': 0, 'actors': {}, 'institutions': {},
            'emotion_evolution': {
                'version': 1, 'params': merged, 'traits': {},
                'children': {}, 'novel': {}, 'profile_watch': {},
                'stats': {'inheritances': 0, 'transmissions': 0,
                          'hybrids': 0, 'lost': [], 'lost_seen': [],
                          'divergence': []}}}


def bare_person(w, actor_id, location='site-a', age=30):
    w['actors'][actor_id] = {
        'id': actor_id, 'type': 'person', 'alive': True, 'age': age,
        'location': location, 'preferences': {}}
    return w['actors'][actor_id]


class DivergenceReadout(unittest.TestCase):
    def test_population_is_all_living_adults_not_only_registered(self):
        # H7: with no trait rows registered at all, the readout
        # still covers the whole adult population (base rows,
        # derived purely -- nothing is written into the state).
        w = bare_world()
        for actor_id in ('a', 'b', 'c'):
            bare_person(w, actor_id)
        value = ee.divergence(w, fake_rng)
        self.assertIsNotNone(value)
        rows = [ee.base_row(w, actor_id, fake_rng)
                for actor_id in ('a', 'b', 'c')]
        total = 0.0
        pairs = 0
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                total += sum(abs(rows[i]['m1'][label]
                                 - rows[j]['m1'][label])
                             for label in emotions.ALL) / len(emotions.ALL)
                pairs += 1
        self.assertEqual(value, round(total / pairs, 6))
        self.assertEqual(w['emotion_evolution']['traits'], {})

    def test_registered_rows_are_used_as_they_are(self):
        w = bare_world()
        for actor_id in ('a', 'b', 'c'):
            bare_person(w, actor_id)
        row = ee.ensure_row(w, 'a', fake_rng)
        for label in emotions.ALL:
            row['m1'][label] = 0.5
        base_b = ee.base_row(w, 'b', fake_rng)
        base_c = ee.base_row(w, 'c', fake_rng)
        expected_rows = [row, base_b, base_c]
        total = 0.0
        pairs = 0
        for i in range(len(expected_rows)):
            for j in range(i + 1, len(expected_rows)):
                total += sum(abs(expected_rows[i]['m1'][label]
                                 - expected_rows[j]['m1'][label])
                             for label in emotions.ALL) / len(emotions.ALL)
                pairs += 1
        self.assertEqual(ee.divergence(w, fake_rng),
                         round(total / pairs, 6))

    def test_fewer_than_two_adults_is_not_computable_not_zero(self):
        # H8: an empty or single-bearer population has no mean
        # pairwise distance; reporting 0.0 would read as perfect
        # agreement.
        w = bare_world()
        self.assertIsNone(ee.divergence(w, fake_rng))
        bare_person(w, 'a')
        self.assertIsNone(ee.divergence(w, fake_rng))
        bare_person(w, 'kid', age=10)
        self.assertIsNone(ee.divergence(w, fake_rng))
        bare_person(w, 'b')
        self.assertIsNotNone(ee.divergence(w, fake_rng))

    def test_shuffle_in_a_single_location_world_keeps_opportunities(self):
        # H9: with every actor at one location, the shuffled pool
        # (other locations) is empty; the sweep falls back to the
        # local pool so the realized transmission count matches
        # the unshuffled sweep's instead of dropping to zero.
        def run(shuffle):
            w = bare_world(transmission_rate=1.0)
            bare_person(w, 'a')
            bare_person(w, 'b')
            return ee.transmission_sweep(w, fake_rng, FakeLog(),
                                         FixedApi(), shuffle=shuffle)

        plain = run(False)
        shuffled = run(True)
        self.assertEqual(len(plain), 2)
        self.assertEqual(len(shuffled), len(plain))
        self.assertTrue(all(m['shuffled'] for m in shuffled))


class DivergenceEquivalence(unittest.TestCase):
    """U2: divergence() computes the pairwise sum from sorted values
    with position weights instead of enumerating pairs. Its return
    value must match the pairwise-enumeration computation over the
    current population definition (every living adult, H7; fewer
    than two is not computable, H8); that enumeration is kept here
    as the reference oracle."""

    @staticmethod
    def reference_divergence(w):
        state = ee._state(w)
        rows = []
        for actor_id in sorted(w['actors']):
            actor = w['actors'][actor_id]
            if actor.get('type') != 'person' \
                    or not actor.get('alive', True) \
                    or actor.get('age', 0) < 18:
                continue
            row = state['traits'].get(actor_id)
            if row is None:
                row = ee.base_row(w, actor_id, fake_rng)
            rows.append(row)
        if len(rows) < 2:
            return None
        total = 0.0
        pairs = 0
        for i in range(len(rows)):
            for j in range(i + 1, len(rows)):
                total += sum(abs(rows[i]['m1'][label] - rows[j]['m1'][label])
                             for label in emotions.ALL) / len(emotions.ALL)
                pairs += 1
        return round(total / pairs, 6)

    def _world_with_rows(self, specs):
        # specs: (actor_id, age, alive, values) where values is either
        # a single number used for every label or a {label: value}
        # dict (labels not mentioned get 0.0).
        w = make_world()
        traits = w['emotion_evolution']['traits']
        for actor_id, age, alive, values in specs:
            add_person(w, actor_id, age=age)
            w['actors'][actor_id]['alive'] = alive
            if isinstance(values, dict):
                m1 = {label: values.get(label, 0.0)
                      for label in emotions.ALL}
            else:
                m1 = {label: values for label in emotions.ALL}
            traits[actor_id] = {'m1': m1}
        return w

    def check(self, w):
        self.assertEqual(ee.divergence(w, fake_rng),
                         self.reference_divergence(w))

    def test_no_rows(self):
        self.check(self._world_with_rows([]))

    def test_one_row(self):
        self.check(self._world_with_rows([('a', 30, True, 0.42)]))

    def test_two_rows(self):
        self.check(self._world_with_rows([
            ('a', 30, True, 0.1),
            ('b', 45, True, {'\u559c\u3073': 0.9, '\u5b89\u5831': 0.35}),
        ]))

    def test_all_rows_identical(self):
        # The six added rows are identical; the readout still covers
        # the whole living-adult population (H7), so the value is
        # the oracle's, not 0.0.
        specs = [(f'p{i}', 20 + i, True, 0.5) for i in range(6)]
        w = self._world_with_rows(specs)
        self.check(w)

    def test_mixed_with_excluded_rows(self):
        # A dead adult and a living minor carry extreme values; both
        # are outside the population and must not move the result.
        specs = [
            ('a', 30, True, {'\u559c\u3073': 0.12, '\u6012\u308a': 0.87}),
            ('b', 61, True, {'\u559c\u3073': 0.66, '\u4e0d\u5b89': 0.03}),
            ('c', 18, True, 0.5),
            ('d', 40, False, 1.0),
            ('e', 12, True, 0.0),
            ('f', 25, True, {'\u611f\u8b1d': 0.9999, '\u559c\u3073': 0.0001}),
        ]
        self.check(self._world_with_rows(specs))

    def test_larger_deterministic_set(self):
        rng = random.Random(20261221)
        specs = []
        for i in range(80):
            values = {label: round(rng.random(), 4)
                      for label in emotions.ALL}
            specs.append((f'p{i:02d}', 18 + (i % 60), True, values))
        w = self._world_with_rows(specs)
        self.assertGreater(ee.divergence(w, fake_rng), 0.0)
        self.check(w)


if __name__ == '__main__':
    unittest.main()
