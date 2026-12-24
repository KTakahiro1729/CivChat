import unittest
from copy import deepcopy

import affect_dynamics as affect


class AffectTraceTests(unittest.TestCase):
    def setUp(self):
        # Attribution requires actor profiles outside this minimal world.
        self.world = dict(period=0, affect_state={}, affect_dynamics_version=1,
                          emotion_version=1, attribution_version=0, affect_trace_version=1)
        self.row = dict(id='r1', actor='a', event_id='e1', emotion='喜び',
                        intensity=1.0, context={})

    def test_major_update(self):
        affect.ingest(self.world, self.row)
        self.assertEqual(self.world['affect_traces'], {
            '1': [dict(actor='a', row='r1', event_id='e1', emotion='喜び',
                       intensity=1.0, delta=0.39, dim='social')]
        })

    def test_small_update(self):
        affect.ingest(self.world, dict(self.row, intensity=0.05))
        self.assertFalse(self.world.get('affect_traces'))

    def test_tracing_preserves_state(self):
        disabled = deepcopy(self.world)
        del disabled['affect_trace_version']
        for period, row in enumerate([self.row, dict(self.row, id='r2', emotion='怒り')]):
            for world in (disabled, self.world):
                world['period'] = period
                affect.ingest(world, deepcopy(row))
        self.assertEqual(disabled['affect_state'], self.world['affect_state'])
        self.assertNotIn('affect_traces', disabled)

    def test_actor_traces(self):
        self.world['period'] = 1
        affect.ingest(self.world, self.row)
        affect.ingest(self.world, dict(self.row, actor='b', id='r2'))
        self.world['period'] = 9
        affect.ingest(self.world, dict(self.row, id='r3'))
        traces = self.world['affect_traces']
        self.world['affect_traces'] = {'10': traces['10'], '2': traces['2']}
        self.assertEqual(affect.actor_traces(self.world, 'a'),
                         [(2, traces['2'][0]), (10, traces['10'][0])])

    def test_rapid_suppression_is_traced_against_pre_update_value(self):
        # With social dynamics on, the personal-affect draw for this seed /
        # draw_key takes the rapid-suppression branch (r.random() < .035),
        # scaling the pre-update vector by 0.03..0.30. The trace delta must
        # be measured against the pre-update vector: measured against the
        # suppressed vector the suppression itself would drop out and the
        # remaining diff would stay below the 0.2 threshold.
        world = dict(period=0, seed=12345, affect_dynamics_version=1,
                     emotion_version=1, attribution_version=0,
                     affect_trace_version=1, social_dynamics_version=1,
                     affect_state={'a': dict(
                         vector=dict(social=.9, drive=0., explore=0., focus=0.,
                                     caution=0., rest=0., friction=0.),
                         last_period=0, recent=[], decay=.48)})
        affect.ingest(world, dict(id='r9', actor='a', event_id='e9', emotion='悲しみ',
                                  intensity=0.05, context={}, draw_key='k37'))
        traces = world.get('affect_traces', {}).get('1', [])
        self.assertEqual(len(traces), 1)
        self.assertEqual(traces[0]['dim'], 'social')
        self.assertGreaterEqual(traces[0]['delta'], 0.6)

    def test_unverified(self):
        before = deepcopy(self.world)
        affect.ingest(self.world, dict(self.row, context={'awareness': 'unverified'}))
        self.assertEqual(self.world, before)
