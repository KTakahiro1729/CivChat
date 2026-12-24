import copy
import unittest

import decision_trace as trace
import engine as e
import play
import run_compare


def sample_record(**overrides):
    entry = dict(
        version=1, period=3, site='play.upper_selection', actor=None,
        subject=dict(kind='request', id='3:a'),
        state_inputs=dict(upper_eligible=2),
        alternatives=[dict(key='3:a', components=dict(rank=0), total=None),
                      dict(key='3:b', components=dict(rank=1), total=None)],
        chosen='3:a', grounds_refs=[dict(kind='request', id='3:a')])
    entry.update(overrides)
    return entry


class DecisionTraceTests(unittest.TestCase):
    def test_validate_rejects_unknown_forbidden_and_bad_chosen(self):
        trace.validate(sample_record())
        with self.assertRaises(ValueError):
            trace.validate(sample_record(extra=1))
        with self.assertRaises(ValueError):
            trace.validate(sample_record(reason='自由文'))
        with self.assertRaises(ValueError):
            trace.validate(sample_record(chosen='3:zzz'))
        with self.assertRaises(ValueError):
            trace.validate(sample_record(site='not_a_site'))
        with self.assertRaises(ValueError):
            trace.validate(sample_record(
                grounds_refs=[dict(kind='event', note={'nested': 'x'})]))

    def test_record_and_readers(self):
        w = {'period': 3}
        entry = trace.record(w, sample_record())
        self.assertEqual(trace.traces(w), [entry])
        self.assertEqual(trace.traces(w, period=3), [entry])
        self.assertEqual(trace.traces(w, period=4), [])
        self.assertEqual(trace.for_subject(w, 'request', '3:a'), [entry])
        self.assertEqual(trace.for_actor(w, 'nobody'), [])
        entry['state_inputs']['upper_eligible'] = 99
        self.assertEqual(trace.traces(w)[0]['state_inputs']['upper_eligible'], 2)
        self.assertEqual(trace.traces({}), [])

    def test_projection_coverage_marks_window_incomplete(self):
        # E-10: projecting from w['events'] alone uses only the
        # recent window; the coverage form must say so instead of
        # presenting the result as complete.
        event = dict(id=11, period=5, kind='life_choice', actor='a',
                     goal='rest', decision_scores={'rest': 1.0})
        w = {'events': [event], 'institutions': {}, 'requests': [],
             'choices': []}
        rows, coverage = trace.project_existing_with_coverage(w)
        self.assertEqual(len(rows), 1)
        self.assertEqual(coverage['events_source'], 'window')
        self.assertFalse(coverage['events_complete'])

    def test_projection_life_choice(self):
        event = dict(id=11, period=5, kind='life_choice', actor='a',
                     goal='rest', success=True, hours=8,
                     previous_goal='work', baseline='work',
                     decision_scores={'work': 0.4, 'rest': 0.9},
                     needs_before={'rest': 0.8}, values_before={'rest': 0.5},
                     cash_before=120, arrears=0)
        entry = trace.from_life_choice(event)
        self.assertEqual(entry['site'], 'life_choice')
        self.assertEqual(entry['chosen'], 'rest')
        self.assertEqual(entry['state_inputs']['previous_goal'], 'work')
        self.assertEqual(entry['grounds_refs'], [dict(kind='event', id=11)])
        self.assertIsNone(trace.from_life_choice(
            dict(kind='life_choice', actor='a', goal='rest', period=1)))

    def test_projection_references_only(self):
        g = dict(closed=9, close_reason='inactive_members',
                 close_evidence=dict(rule='inactive_members', entries=[1, 2, 3]))
        entry = trace.from_close_evidence('inst:1', g)
        self.assertEqual(entry['grounds_refs'],
                         [dict(kind='close_evidence', id='inst:1')])
        self.assertNotIn('entries', str(entry['alternatives']))
        q = dict(id='4:a', actor='a', period=4,
                 candidate_selection=dict(candidates=[{'name': '候補本文'}],
                                          selected_index=0, mode='preferred',
                                          sha256='ab' * 32))
        entry = trace.from_candidate_selection(q)
        self.assertEqual(entry['chosen'], '0')
        self.assertNotIn('候補本文', str(entry))

    def test_record_upper_selection_uses_given_ranks(self):
        w = {'period': 7}
        ranked = [((1, 1, 0, 3, 5, '7:b'), dict(id='7:b'), {}, []),
                  ((0, 0, 1, 1, 2, '7:a'), dict(id='7:a'), {}, [])]
        entry = trace.record_upper_selection(w, ranked, '7:b')
        self.assertEqual(entry['chosen'], '7:b')
        self.assertEqual([a['key'] for a in entry['alternatives']], ['7:b', '7:a'])
        self.assertEqual(entry['alternatives'][0]['components']['genius'], 1)
        self.assertEqual(trace.traces(w, period=7), [entry])

    def test_advance_non_interference(self):
        def build(enabled):
            w = e.init(40001, 300)
            w.update(request=None, choices=[], reports=[], responses=[],
                     runner='CivChatLive1')
            if enabled:
                w['decision_trace_version'] = 1
            return w

        off = build(False)
        on = build(True)
        p_off = play.advance(off, None, None, 'host')
        p_on = play.advance(on, None, None, 'host')
        events = run_compare.compare_events(off['events'], on['events'])
        self.assertTrue(events['equal'], events)
        world = run_compare.compare_worlds(
            off, on, exclude=('decision_traces', 'decision_trace_version'))
        self.assertTrue(world['equal'], world)
        # Deleting the record mid-run must not change anything either:
        # the trace is write-only and no judgement reads it.
        stripped = copy.deepcopy(on)
        stripped.pop('decision_traces', None)
        world = run_compare.compare_worlds(
            off, stripped, exclude=('decision_trace_version',))
        self.assertTrue(world['equal'], world)


if __name__ == '__main__':
    unittest.main()
