"""Stance adoption proposer tests (stance-proposals unit, 2026-12-20).

Acceptance (start declaration sections 1 and 4): a shared member
hypothesis becomes an adoption candidate and then, through the
ordinary motion -> vote -> apply_stance chain, an adopt version on
the institution's chain; the trigger conditions fail closed (no
sharing, cooldown, a current stance already held); tool candidates
come only from the closed catalog; and with the flag off nothing is
proposed, no RNG is drawn by the segment and no state key appears.
The flag on/off lever at the advance level is covered by the
flag_baseline 'stance_proposals' configuration and the post-merge
short run; here the lever is shown at the endogenous_motion level.
"""
import unittest

import constraint_tools
import engine as e
import governance as gov
import history_base as hb
import institutions as inst
import media
import procedure_versions as pv
import stance_proposals as sp
import stances
import structural_evolution as se

MEMBERS = ['01', '02', '03', '04']
DOMAIN = 'mining:vein'


class Draw:
    """Deterministic rng: every draw passes, choice takes the first."""

    def __init__(self, value=0.0):
        self.value = value
        self.draws = 0

    def random(self):
        self.draws += 1
        return self.value

    def choice(self, items):
        return items[0]


class StubApi:
    """All members draw 0.0: every motion with a positive score passes."""

    def __init__(self):
        self.keys = []

    def live(self, actor):
        return True

    def amount(self, w, k):
        return 10 ** 9

    def rng(self, w, key):
        self.keys.append(key)
        return Draw(0.0)

    def log(self, *args, **kwargs):
        pass


def make_world(proposals_on=True):
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    stances.configure(w, True)
    constraint_tools.configure(w, True)
    if proposals_on:
        sp.configure(w, True)
    e.begin(w)
    inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                  dues_cents=10), e.log)
    g = w['institutions']['a']
    g['members'] = list(MEMBERS)
    g['history'] = [dict(period=1, contributors=4, transfers=0,
                         distributed=0, balance=0)]
    w['period'] = 50
    g['formed'] = w['period'] + 1  # young: no review_cycle candidate
    return w, g


def give_belief(w, k, form, domain=DOMAIN, refs=()):
    store = w.setdefault('beliefs', {}).setdefault(k, {
        'holder_id': k, 'holder_kind': 'person', 'calib': {},
        'hypotheses': {}, 'active': {}, 'surprise': {}})
    hyp_id = f'{k}:h1'
    store['hypotheses'][hyp_id] = {
        'hyp_id': hyp_id, 'holder_id': k, 'domain_key': domain,
        'form': list(form), 'status': 'held'}
    store['active'][domain] = hyp_id
    store['calib'][domain] = {'recent_refs': list(refs)}
    return store


def share_majority(w):
    for k in ('01', '02', '03'):
        give_belief(w, k, (1.0, 2.0), refs=['e101', 'e102'])
    give_belief(w, '04', (3.0, 4.0))


def hold_majority(w, oid='grain', holders=('01', '02', '03')):
    media.configure(w, True)
    for k in holders:
        w['actors'][k].setdefault('inventory', {})[oid] = 5


class Candidates(unittest.TestCase):
    def test_shared_hypothesis_is_the_first_candidate(self):
        w, g = make_world()
        share_majority(w)
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertTrue(cands)
        value, origin, refs = cands[0]
        self.assertEqual(origin, 'endogenous:stance_hypothesis')
        self.assertEqual(value['action'], 'adopt')
        self.assertEqual(value['type'], 'hypothesis')
        content = value['content']
        self.assertEqual(content['form'], [1.0, 2.0])
        self.assertEqual(content['domain_key'], DOMAIN)
        self.assertEqual(content['hypothesis'],
                         f'endogenous:{DOMAIN}:1.0,2.0')
        self.assertEqual(content['evidence_refs'], ['e101', 'e102'])
        self.assertTrue(stances.validate_value(w, g, value))
        self.assertEqual([r['target'] for r in refs], ['e101', 'e102'])

    def test_string_evidence_refs_record_in_history_world(self):
        # Regression (2026-12-25, Actions 51682918553): with
        # --history-records on, proposing the hypothesis candidate
        # raised 'event ref target must be an event id (int)', because
        # the string evidence ids were converted to event refs.
        w, g = make_world()
        hb.configure(w, True)
        share_majority(w)
        value, origin, refs = sp.candidates(
            w, g, 'a', MEMBERS, actor='01')[0]
        self.assertEqual([r['target_kind'] for r in refs],
                         ['experience', 'experience'])
        self.assertEqual([r['target'] for r in refs], ['e101', 'e102'])
        api = StubApi()
        self.assertTrue(gov.propose(w, api, '01', 'a', 'stance', value,
                                    origin, refs=refs))
        recorded = hb.all_recorded_refs(w)
        self.assertEqual(recorded, refs)
        self.assertEqual(hb.check_refs(w, recorded, w['period'] + 1), [])

    def test_no_majority_no_hypothesis_candidate(self):
        w, g = make_world()
        give_belief(w, '01', (1.0, 2.0))
        give_belief(w, '02', (1.0, 2.0))
        give_belief(w, '03', (3.0, 4.0))
        give_belief(w, '04', (5.0, 6.0))
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual([c for c in cands if c[1].endswith('hypothesis')],
                         [])

    def test_single_sharer_is_not_enough(self):
        w, g = make_world()
        give_belief(w, '01', (1.0, 2.0))
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual([c for c in cands if c[1].endswith('hypothesis')],
                         [])

    def test_current_hypothesis_stance_blocks_new_candidate(self):
        w, g = make_world()
        share_majority(w)
        api = StubApi()
        self.assertTrue(gov.propose(
            w, api, '01', 'a', 'stance',
            {'action': 'adopt', 'type': 'hypothesis',
             'content': {'hypothesis': 'already-official'}},
            'ordinary:test'))
        w['period'] += 1
        gov.vote(w, api, 'a', g)
        self.assertIsNotNone(stances.current_stance(w, g, 'hypothesis'))
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual([c for c in cands if c[1].endswith('hypothesis')],
                         [])

    def test_motion_fee_candidate_from_recent_activity(self):
        w, g = make_world()
        p = w['period'] + 1
        g['motions'] = [dict(field='dues', value=5, actor='01',
                             origin='ordinary', period=p - 1,
                             status='passed')
                        for _ in range(sp.MOTION_FEE_MIN_MOTIONS)]
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        tools = [c for c in cands if c[0]['type'] == 'tool']
        self.assertEqual(len(tools), 1)
        value, origin, _refs = tools[0]
        self.assertEqual(origin, 'endogenous:stance_tool:motion_fee')
        self.assertEqual(value['content'],
                         {'tool': 'motion_fee',
                          'params': {'amount': sp.MOTION_FEE_AMOUNT}})
        self.assertTrue(stances.validate_value(w, g, value))

    def test_review_cycle_candidate_from_age(self):
        w, g = make_world()
        g['formed'] = w['period'] + 1 - sp.REVIEW_CYCLE_MIN_AGE
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        tools = [c for c in cands if c[0]['type'] == 'tool']
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0][0]['content'],
                         {'tool': 'review_cycle',
                          'params': {'seasons': sp.REVIEW_CYCLE_SEASONS}})
        self.assertTrue(stances.validate_value(w, g, tools[0][0]))

    def test_dissonance_fine_candidate_needs_open_dissonance(self):
        w, g = make_world()
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual(
            [c for c in cands if 'dissonance_fine' in c[1]], [])
        w['dissonance'] = {'version': 1, 'events': [
            {'id': 'dissonance:1', 'institution': 'a', 'status': 'open'}],
            'open': {'dissonance:1': 0}, 'seq': 1, 'connections': {}}
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='02')
        fines = [c for c in cands if 'dissonance_fine' in c[1]]
        self.assertEqual(len(fines), 1)
        self.assertEqual(fines[0][0]['content']['enforcer'], '02')
        self.assertTrue(stances.validate_value(w, g, fines[0][0]))

    def test_duplicate_window_suppresses_repeat(self):
        w, g = make_world()
        share_majority(w)
        first = sp.candidates(w, g, 'a', MEMBERS, actor='01')[0]
        g['motions'] = [dict(field='stance', value=first[0], actor='01',
                             origin=first[1], period=w['period'] + 1,
                             status='rejected')]
        self.assertEqual(sp.candidates(w, g, 'a', MEMBERS, actor='01'), [])

    def test_flag_off_returns_no_candidates(self):
        w, g = make_world(proposals_on=False)
        share_majority(w)
        self.assertFalse(sp.enabled(w))
        self.assertEqual(sp.candidates(w, g, 'a', MEMBERS, actor='01'), [])

    def test_majority_held_object_is_the_medium_candidate(self):
        w, g = make_world()
        hold_majority(w)
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        medium = [c for c in cands if c[0]['type'] == 'medium']
        self.assertEqual(len(medium), 1)
        value, origin, refs = medium[0]
        self.assertEqual(origin, 'endogenous:stance_medium')
        self.assertEqual(refs, [])
        self.assertEqual(value['action'], 'adopt')
        self.assertEqual(value['content'], {'designations': [{
            'object': 'grain',
            'functions': ['receive', 'unit', 'settle'],
            'dues_units': sp.MEDIUM_DUES_UNITS,
        }]})
        self.assertTrue(stances.validate_value(w, g, value))

    def test_no_majority_holding_no_medium_candidate(self):
        w, g = make_world()
        hold_majority(w, holders=('01', '02'))
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual([c for c in cands if c[0]['type'] == 'medium'],
                         [])

    def test_medium_candidate_needs_media_flag(self):
        w, g = make_world()
        for k in ('01', '02', '03'):
            w['actors'][k].setdefault('inventory', {})['grain'] = 5
        self.assertFalse(media.enabled(w))
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual([c for c in cands if c[0]['type'] == 'medium'],
                         [])

    def test_current_medium_stance_blocks_new_candidate(self):
        w, g = make_world()
        hold_majority(w)
        api = StubApi()
        value = [c for c in sp.candidates(w, g, 'a', MEMBERS, actor='01')
                 if c[0]['type'] == 'medium'][0][0]
        self.assertTrue(gov.propose(
            w, api, '01', 'a', 'stance', value, 'ordinary:test'))
        w['period'] += 1
        gov.vote(w, api, 'a', g)
        self.assertIsNotNone(stances.current_stance(w, g, 'medium'))
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual([c for c in cands if c[0]['type'] == 'medium'],
                         [])

    def test_medium_candidate_precedes_tool_candidate(self):
        w, g = make_world()
        hold_majority(w)
        g['formed'] = w['period'] + 1 - sp.REVIEW_CYCLE_MIN_AGE
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual([c[0]['type'] for c in cands],
                         ['medium', 'tool'])


class EndogenousSegment(unittest.TestCase):
    def test_proposal_to_adoption_chain(self):
        w, g = make_world()
        share_majority(w)
        api = StubApi()
        gov.endogenous_motion(w, api, 'a', g, MEMBERS, Draw())
        stance_motions = [m for m in g['motions']
                          if m['field'] == 'stance']
        self.assertEqual(len(stance_motions), 1)
        self.assertEqual(stance_motions[0]['origin'],
                         'endogenous:stance_hypothesis')
        self.assertEqual(g['last_stance_proposal'], w['period'] + 1)
        w['period'] += 1
        gov.vote(w, api, 'a', g)
        self.assertEqual(stance_motions[0]['status'], 'passed')
        current = stances.current_stance(w, g, 'hypothesis')
        self.assertIsNotNone(current)
        self.assertEqual(current['content']['form'], [1.0, 2.0])
        self.assertEqual(current['content']['domain_key'], DOMAIN)
        chain = g['stances']['hypothesis']['versions']
        self.assertEqual([r['action'] for r in chain], ['adopt'])

    def test_medium_proposal_to_adoption_chain(self):
        w, g = make_world()
        hold_majority(w)
        api = StubApi()
        gov.endogenous_motion(w, api, 'a', g, MEMBERS, Draw())
        stance_motions = [m for m in g['motions']
                          if m['field'] == 'stance']
        self.assertEqual(len(stance_motions), 1)
        self.assertEqual(stance_motions[0]['origin'],
                         'endogenous:stance_medium')
        w['period'] += 1
        gov.vote(w, api, 'a', g)
        self.assertEqual(stance_motions[0]['status'], 'passed')
        self.assertEqual(media.current_medium(w, g, 'settle'), 'grain')
        self.assertEqual(media.dues_terms(w, g),
                         ('grain', sp.MEDIUM_DUES_UNITS))
        chain = g['stances']['medium']['versions']
        self.assertEqual([r['action'] for r in chain], ['adopt'])

    def test_cooldown_blocks_second_proposal(self):
        w, g = make_world()
        share_majority(w)
        api = StubApi()
        gov.endogenous_motion(w, api, 'a', g, MEMBERS, Draw())
        self.assertEqual(len(g['motions']), 1)
        # A different shared form would be a fresh candidate, but the
        # dedicated cooldown keeps the segment silent this period.
        for k in ('01', '02', '03'):
            give_belief(w, k, (7.0, 8.0))
        gov.endogenous_motion(w, api, 'a', g, MEMBERS, Draw())
        self.assertEqual(len(g['motions']), 1)

    def test_probability_draw_can_decline(self):
        w, g = make_world()
        share_majority(w)
        api = StubApi()
        gov.endogenous_motion(w, api, 'a', g, MEMBERS, Draw(0.99))
        self.assertEqual([m for m in g.get('motions', [])
                          if m['field'] == 'stance'], [])
        self.assertNotIn('last_stance_proposal', g)

    def test_flag_off_segment_is_fully_inert(self):
        w, g = make_world(proposals_on=False)
        share_majority(w)
        api = StubApi()
        draw = Draw()
        gov.endogenous_motion(w, api, 'a', g, MEMBERS, draw)
        self.assertEqual([m for m in g.get('motions', [])
                          if m['field'] == 'stance'], [])
        self.assertNotIn('last_stance_proposal', g)
        # Only the pre-existing leader draw touched the stream; the
        # stance segment drew nothing and proposed nothing.
        self.assertEqual(draw.draws, 0)


def add_belief(w, k, form, domain, refs=()):
    """give_belief with a per-domain hypothesis id (multi-domain)."""
    store = w.setdefault('beliefs', {}).setdefault(k, {
        'holder_id': k, 'holder_kind': 'person', 'calib': {},
        'hypotheses': {}, 'active': {}, 'surprise': {}})
    hyp_id = f'{k}:{domain}'
    store['hypotheses'][hyp_id] = {
        'hyp_id': hyp_id, 'holder_id': k, 'domain_key': domain,
        'form': list(form), 'status': 'held'}
    store['active'][domain] = hyp_id
    store['calib'][domain] = {'recent_refs': list(refs)}
    return store


class DuplicateEvidenceAndSelection(unittest.TestCase):
    def test_duplicate_window_ignores_evidence_update(self):
        # Findings 17/144, test gap 152: after a rejection, new
        # evidence for the same hypothesis does not reopen the
        # duplicate window.
        w, g = make_world()
        share_majority(w)
        first = sp.candidates(w, g, 'a', MEMBERS, actor='01')[0]
        g['motions'] = [dict(field='stance', value=first[0], actor='01',
                             origin=first[1], period=w['period'] + 1,
                             status='rejected')]
        for k in ('01', '02', '03'):
            give_belief(w, k, (1.0, 2.0), refs=['e201', 'e202'])
        self.assertEqual(sp.candidates(w, g, 'a', MEMBERS, actor='01'),
                         [])

    def test_duplicate_window_distinguishes_other_hypothesis(self):
        w, g = make_world()
        share_majority(w)
        first = sp.candidates(w, g, 'a', MEMBERS, actor='01')[0]
        g['motions'] = [dict(field='stance', value=first[0], actor='01',
                             origin=first[1], period=w['period'] + 1,
                             status='rejected')]
        for k in ('01', '02', '03'):
            give_belief(w, k, (7.0, 8.0), refs=['e201', 'e202'])
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual([c[1] for c in cands],
                         ['endogenous:stance_hypothesis'])
        self.assertEqual(cands[0][0]['content']['form'], [7.0, 8.0])

    def test_evidence_selection_ignores_member_listing_order(self):
        # Findings 18/145: the surviving evidence is drawn from
        # every sharer, newest first, whichever order the members
        # are listed in.
        w, g = make_world()
        give_belief(w, '01', (1.0, 2.0), refs=['e100', 'e101', 'e102'])
        give_belief(w, '02', (1.0, 2.0), refs=['e10', 'e11', 'e12'])
        forward = sp.candidates(w, g, 'a', MEMBERS, actor='01')[0]
        reverse = sp.candidates(w, g, 'a', list(reversed(MEMBERS)),
                                actor='01')[0]
        self.assertEqual(forward[0], reverse[0])
        evidence = forward[0]['content']['evidence_refs']
        self.assertEqual(len(evidence), sp.MAX_EVIDENCE_REFS)
        self.assertIn('e102', evidence)
        self.assertIn('e12', evidence)

    def test_tie_decided_by_sharers_not_domain_name(self):
        # Finding 146: two hypotheses with equal sharer counts;
        # the one whose sharers sort first wins, even though its
        # domain name sorts last.
        w, g = make_world()
        for k in ('01', '02'):
            add_belief(w, k, (1.0, 2.0), 'zzz:vein')
            add_belief(w, k, (3.0, 4.0), 'aaa:vein')
        add_belief(w, '03', (1.0, 2.0), 'zzz:vein')
        add_belief(w, '04', (3.0, 4.0), 'aaa:vein')
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='01')
        self.assertEqual(cands[0][0]['content']['domain_key'], 'zzz:vein')

    def test_other_tool_candidate_survives_current_tool_stance(self):
        # Finding 148: holding motion_fee removes motion_fee only;
        # dissonance_fine stays reachable.
        w, g = make_world()
        stances.apply_stance(w, g, {
            'action': 'adopt', 'type': 'tool',
            'content': {'tool': 'motion_fee',
                        'params': {'amount': sp.MOTION_FEE_AMOUNT}}}, 0.5)
        p = w['period'] + 1
        g['motions'] = [dict(field='dues', value=5, actor='01',
                             origin='ordinary', period=p - 1,
                             status='passed')
                        for _ in range(sp.MOTION_FEE_MIN_MOTIONS)]
        w['dissonance'] = {'version': 1, 'events': [
            {'id': 'dissonance:1', 'institution': 'a', 'status': 'open'}],
            'open': {'dissonance:1': 0}, 'seq': 1, 'connections': {}}
        cands = sp.candidates(w, g, 'a', MEMBERS, actor='02')
        origins = [c[1] for c in cands]
        self.assertNotIn('endogenous:stance_tool:motion_fee', origins)
        self.assertIn('endogenous:stance_tool:dissonance_fine', origins)


class GovernanceInteraction(unittest.TestCase):
    def test_stance_proposal_runs_during_ordinary_cooldown(self):
        # Findings 147/153, table row 2: ordinary pool suppressed,
        # stance segment allowed -> a stance proposal happens.
        w, g = make_world()
        share_majority(w)
        g['last_structural_motion'] = w['period'] + 1
        gov.endogenous_motion(w, StubApi(), 'a', g, MEMBERS, Draw())
        stance_motions = [m for m in g['motions']
                          if m['field'] == 'stance']
        self.assertEqual(len(stance_motions), 1)

    def test_stance_proposal_silent_when_both_cooldowns_active(self):
        # Findings 147/153, table row 4.
        w, g = make_world()
        share_majority(w)
        p = w['period'] + 1
        g['last_structural_motion'] = p
        g['last_stance_proposal'] = p
        gov.endogenous_motion(w, StubApi(), 'a', g, MEMBERS, Draw())
        self.assertEqual(g.get('motions', []), [])

    def _blocked_majority_world(self, with_procedure=False):
        w, g = make_world()
        if with_procedure:
            pv.configure(w, True)
            w['period'] = 48
            stances.apply_stance(w, g, {
                'action': 'adopt', 'type': 'procedure',
                'content': {'vote_threshold': 0.7}}, 0.5)
            w['period'] = 50
        gov.settings(g)['vote_threshold'] = 0.6
        g['motions'] = [dict(field='dues', value=5, actor='01',
                             origin='ordinary', period=w['period'],
                             status='rejected', yes=3, no=1)]
        return w, g

    def test_vote_threshold_generated_without_procedure_version(self):
        w, g = self._blocked_majority_world()
        gov.endogenous_motion(w, StubApi(), 'a', g, MEMBERS, Draw())
        self.assertIn('vote_threshold',
                      [m['field'] for m in g['motions']])

    def test_vote_threshold_not_generated_while_procedure_in_force(self):
        # Finding 149.
        w, g = self._blocked_majority_world(with_procedure=True)
        gov.endogenous_motion(w, StubApi(), 'a', g, MEMBERS, Draw())
        self.assertNotIn('vote_threshold',
                         [m['field'] for m in g['motions']])
        self.assertEqual(len(g['motions']), 1)

    def test_invalidation_records_reason_and_period(self):
        # Finding 150: both invalidation sites record the reason,
        # the resolution period and (for the procedure site) the
        # governing procedure.
        w, g = self._blocked_majority_world(with_procedure=True)
        g['motions'] = [dict(field='vote_threshold', value=0.6,
                             actor='01', origin='ordinary:test',
                             period=w['period'], status='pending')]
        gov.vote(w, StubApi(), 'a', g)
        m = g['motions'][0]
        self.assertEqual(m['status'], 'invalidated')
        self.assertEqual(m['invalid_reason'],
                         'procedure_version_in_force')
        self.assertEqual(m['resolved'], w['period'] + 1)
        self.assertEqual(m['invalid_procedure']['vote_threshold'], 0.7)

        w, g = make_world()
        g['motions'] = [dict(field='dues', value=99999, actor='01',
                             origin='ordinary:test',
                             period=w['period'], status='pending')]
        gov.vote(w, StubApi(), 'a', g)
        m = g['motions'][0]
        self.assertEqual(m['status'], 'invalidated')
        self.assertEqual(m['invalid_reason'], 'invalid_value')
        self.assertEqual(m['resolved'], w['period'] + 1)

    def test_vote_rng_key_ignores_evidence_only_change(self):
        # Finding 151: two votes on the same hypothesis whose
        # evidence lists differ draw from the same RNG keys.
        key_sets = []
        for refs in (['e101', 'e102'], ['e901', 'e902']):
            w, g = make_world()
            for k in ('01', '02', '03'):
                give_belief(w, k, (1.0, 2.0), refs=refs)
            give_belief(w, '04', (3.0, 4.0))
            cand = sp.candidates(w, g, 'a', MEMBERS, actor='01')[0]
            self.assertEqual(cand[0]['content']['evidence_refs'], refs)
            api = StubApi()
            self.assertTrue(gov.propose(w, api, '01', 'a', 'stance',
                                        cand[0], cand[1], refs=cand[2]))
            w['period'] += 1
            gov.vote(w, api, 'a', g)
            key_sets.append(api.keys)
        self.assertTrue(key_sets[0])
        self.assertEqual(key_sets[0], key_sets[1])


if __name__ == '__main__':
    unittest.main()
