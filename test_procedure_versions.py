"""N12 (procedure versions and self-amendment) tests.

Acceptance (plan section 1.7, unit N12): in a self-amendment
harness the version chain and the no-retroactivity rule hold; an
adoption judgment under the old procedure's rules is reproducible.
The world archive's loss of a version leaves validity unconfirmable
as a recorded state, not an error. Flag-off equality is checked via
tools/flag_baseline (new 'procedure_versions' configuration).
"""
import unittest

import engine as e
import governance as gov
import governance_boundary as gb
import institutions as inst
import procedure_versions as pv
import stances
import structural_evolution as se


def make_world(capacity=None):
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    stances.configure(w, True)
    pv.configure(w, True, archive_capacity=capacity)
    e.begin(w)
    inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                  dues_cents=10), e.log)
    g = w['institutions']['a']
    g['members'] = ['01', '02', '03']
    w['period'] = 10
    return w, g


def adopt_procedure(w, g, threshold, stamped=0.5):
    stances.apply_stance(w, g, {
        'action': 'adopt', 'type': 'procedure',
        'content': {'vote_threshold': threshold}}, stamped)
    w['period'] += 1


class SelfAmendment(unittest.TestCase):
    def test_amendment_judged_under_old_procedure(self):
        w, g = make_world()
        # Before any version: the default procedure (0.5) judges.
        self.assertTrue(pv.judge(w, g, motion_period=11,
                                 support_share=0.6))
        # Adopt v1: threshold 0.9. Its own adoption was judged under
        # the default (0.5): a 0.6 share passed it.
        adopt_procedure(w, g, 0.9)
        v1_period = pv.versions(w, g)[0]['period']
        self.assertTrue(pv.judge(w, g, v1_period, 0.6))
        # From the next boundary, v1 governs: 0.6 no longer passes.
        self.assertFalse(pv.judge(w, g, v1_period + 1, 0.6))
        self.assertTrue(pv.judge(w, g, v1_period + 1, 0.95))
        # Amending back down to 0.3 needs the old threshold (0.9):
        # a 0.6 share cannot adopt v2 while v1 governs.
        self.assertFalse(pv.judge(w, g, v1_period + 1, 0.6))

    def test_judge_tie_at_threshold_fails(self):
        # Finding 3 at the judge() level: a share exactly equal to
        # the threshold does not pass (strict comparison, as in the
        # conventional cfg judgment).
        w, g = make_world()
        self.assertFalse(pv.judge(w, g, motion_period=11,
                                  support_share=0.5))

    def test_no_retroactivity(self):
        w, g = make_world()
        adopt_procedure(w, g, 0.9)
        v1_period = pv.versions(w, g)[0]['period']
        before = pv.judge(w, g, v1_period, 0.6)
        adopt_procedure(w, g, 0.3)
        after = pv.judge(w, g, v1_period, 0.6)
        self.assertEqual(before, after)
        self.assertTrue(before)

    def test_version_chain_is_append_only(self):
        w, g = make_world()
        adopt_procedure(w, g, 0.9)
        adopt_procedure(w, g, 0.3)
        rows = pv.versions(w, g)
        self.assertEqual([r['version'] for r in rows], [1, 2])
        self.assertEqual(rows[0]['content']['vote_threshold'], 0.9)
        self.assertEqual(rows[0]['stamped_threshold'], 0.5)

    def test_validation(self):
        self.assertTrue(pv.validate_procedure({'vote_threshold': 0.7}))
        self.assertFalse(pv.validate_procedure({'vote_threshold': 0.0}))
        self.assertFalse(pv.validate_procedure({'vote_threshold': 1.5}))
        self.assertFalse(pv.validate_procedure(
            {'vote_threshold': 0.7, 'external': 'x'}))


class ArchiveLoss(unittest.TestCase):
    def test_loss_makes_validity_unconfirmable_not_error(self):
        w, g = make_world(capacity=1)
        adopt_procedure(w, g, 0.9)
        adopt_procedure(w, g, 0.3)
        lost = pv.sync_archive(w, g, 'a')
        self.assertEqual(len(lost), 1)
        self.assertEqual(lost[0]['version'], 1)
        view1 = pv.validity_view(w, g, 'a', 1)
        self.assertEqual(view1['audit'], 'preserved')
        self.assertEqual(view1['world'], 'unconfirmable')
        view2 = pv.validity_view(w, g, 'a', 2)
        self.assertEqual(view2['world'], 'confirmable')
        # The audit chain still reproduces the old judgment.
        v1_period = pv.versions(w, g)[0]['period']
        self.assertTrue(pv.judge(w, g, v1_period, 0.6))

    def test_repeated_sync_is_idempotent(self):
        # U-17: a shed version is never re-registered, so repeated
        # syncs record no further losses and the mirror (and with
        # it every version's confirmability) stays fixed instead
        # of cycling 1 -> 2 -> 3 -> 1.
        w, g = make_world(capacity=2)
        adopt_procedure(w, g, 0.9)
        adopt_procedure(w, g, 0.3)
        adopt_procedure(w, g, 0.7)
        state = w['procedure_versions']
        first = pv.sync_archive(w, g, 'a')
        self.assertEqual([l['version'] for l in first], [1])
        self.assertEqual(state['archive_mirror']['a'], [2, 3])
        for _ in range(3):
            self.assertEqual(pv.sync_archive(w, g, 'a'), [])
            self.assertEqual(state['archive_mirror']['a'], [2, 3])
        self.assertEqual(len(state['archive_losses']), 1)
        self.assertEqual(pv.validity_view(w, g, 'a', 1)['world'],
                         'unconfirmable')
        self.assertEqual(pv.validity_view(w, g, 'a', 2)['world'],
                         'confirmable')

    def test_sync_after_new_adoption_sheds_next_oldest_once(self):
        # U-17, continued: the shed set survives new adoptions --
        # adopting v4 sheds v2 exactly once, never v1 again.
        w, g = make_world(capacity=2)
        adopt_procedure(w, g, 0.9)
        adopt_procedure(w, g, 0.3)
        adopt_procedure(w, g, 0.7)
        pv.sync_archive(w, g, 'a')
        adopt_procedure(w, g, 0.6)
        lost = pv.sync_archive(w, g, 'a')
        self.assertEqual([l['version'] for l in lost], [2])
        state = w['procedure_versions']
        self.assertEqual(state['archive_mirror']['a'], [3, 4])
        self.assertEqual([l['version'] for l in state['archive_losses']],
                         [1, 2])
        self.assertEqual(pv.sync_archive(w, g, 'a'), [])

    def test_capacity_zero_sheds_everything_once(self):
        w, g = make_world(capacity=0)
        adopt_procedure(w, g, 0.9)
        lost = pv.sync_archive(w, g, 'a')
        self.assertEqual([l['version'] for l in lost], [1])
        self.assertEqual(pv.sync_archive(w, g, 'a'), [])
        self.assertEqual(len(w['procedure_versions']['archive_losses']), 1)

    def test_judge_in_world_is_unconfirmable_after_loss(self):
        # U-18: with rid given, judge() is the world-internal read
        # and returns None for a motion governed by a version the
        # world archive has lost; the audit read (no rid) still
        # answers, and motions governed by a surviving version or
        # by the default remain judgeable inside the world.
        w, g = make_world(capacity=1)
        adopt_procedure(w, g, 0.9)   # v1, record period 11
        adopt_procedure(w, g, 0.3)   # v2, record period 12
        pv.sync_archive(w, g, 'a')   # mirror keeps only v2
        # Period 12 is governed by v1 (lost): unconfirmable in-world.
        self.assertIsNone(pv.judge(w, g, 12, 0.95, rid='a'))
        self.assertTrue(pv.judge(w, g, 12, 0.95))
        # Period 13 is governed by v2 (kept): judgeable in-world.
        self.assertTrue(pv.judge(w, g, 13, 0.6, rid='a'))
        self.assertFalse(pv.judge(w, g, 13, 0.2, rid='a'))
        # Period 11 predates every version: the default needs no
        # archive record and stays judgeable in-world.
        self.assertTrue(pv.judge(w, g, 11, 0.6, rid='a'))


class ConfigureCapacity(unittest.TestCase):
    def test_reconfigure_takes_effect(self):
        # U-30: an explicitly passed capacity replaces the stored
        # one instead of being swallowed by the first configure.
        w, g = make_world(capacity=1)
        pv.configure(w, True, archive_capacity=5)
        self.assertEqual(
            w['procedure_versions']['params']['archive_capacity'], 5)
        adopt_procedure(w, g, 0.9)
        adopt_procedure(w, g, 0.3)
        adopt_procedure(w, g, 0.7)
        self.assertEqual(pv.sync_archive(w, g, 'a'), [])
        # Tightening the capacity afterwards sheds on the next sync.
        pv.configure(w, True, archive_capacity=1)
        lost = pv.sync_archive(w, g, 'a')
        self.assertEqual([l['version'] for l in lost], [1, 2])

    def test_reconfigure_without_capacity_keeps_stored_value(self):
        w, g = make_world(capacity=3)
        pv.configure(w, True)
        self.assertEqual(
            w['procedure_versions']['params']['archive_capacity'], 3)

    def test_negative_capacity_rejected(self):
        w, g = make_world()
        with self.assertRaises(ValueError):
            pv.configure(w, True, archive_capacity=-1)


class Repeal(unittest.TestCase):
    """U-23: a repeal record clears the in-force procedure, as
    stances.current_stance already reported; motions from before
    the repeal keep their governing version (no retroactivity)."""

    def repeal_procedure(self, w, g, stamped=0.9):
        stances.apply_stance(w, g, {'action': 'repeal',
                                    'type': 'procedure'}, stamped)
        w['period'] += 1

    def test_repeal_clears_in_force_procedure(self):
        w, g = make_world()
        adopt_procedure(w, g, 0.9)       # v1 record at period 11
        self.repeal_procedure(w, g)      # repeal record at period 12
        self.assertIsNone(stances.current_stance(w, g, 'procedure'))
        proc = pv.effective_procedure(w, g, 13)
        self.assertEqual(proc['source'], 'default')
        # After the repeal the default judges again...
        self.assertTrue(pv.judge(w, g, 13, 0.6))
        # ...but a motion submitted while v1 governed (period 12 is
        # judged under the version in force then: the repeal takes
        # effect from the next boundary) is still v1's.
        self.assertFalse(pv.judge(w, g, 12, 0.6))
        self.assertTrue(pv.judge(w, g, 12, 0.95))

    def test_adoption_after_repeal_governs_again(self):
        w, g = make_world()
        adopt_procedure(w, g, 0.9)
        self.repeal_procedure(w, g)
        adopt_procedure(w, g, 0.3)
        rows = pv.versions(w, g)
        # The repeal occupies chain version 2; the new adoption is 3.
        self.assertEqual([r['version'] for r in rows], [1, 3])
        proc = pv.effective_procedure(w, g, w['period'] + 1)
        self.assertEqual(proc['source'], 'version:3')
        self.assertEqual(proc['vote_threshold'], 0.3)


class JudgeCfgFallback(unittest.TestCase):
    def test_judge_without_version_reproduces_cfg(self):
        # U-20: for periods before any version, judge() must
        # reproduce the institution's own cfg judgment, not the
        # module default 0.5.
        w, g = make_world()
        gov.settings(g)['vote_threshold'] = 0.7
        proc = pv.effective_procedure(w, g, 99)
        self.assertEqual(proc['source'], 'default')
        self.assertEqual(proc['vote_threshold'], 0.7)
        self.assertFalse(pv.judge(w, g, 99, 0.6))
        self.assertTrue(pv.judge(w, g, 99, 0.8))
        self.assertFalse(pv.judge(w, g, 99, 0.7))

    def test_judge_without_any_settings_uses_module_default(self):
        w, g = make_world()
        self.assertNotIn('governance', g)
        self.assertTrue(pv.judge(w, g, 99, 0.6))
        self.assertFalse(pv.judge(w, g, 99, 0.5))


class DefaultThresholdHistory(unittest.TestCase):
    """Finding 15: for a version-less period, judge() must use
    the vote threshold in force at the motion's own period, not
    the current cfg value. A motion judged at support 0.6 under
    threshold 0.5 keeps that answer after the threshold is later
    raised to 0.7."""

    def test_season_end_snapshots_pin_past_periods(self):
        w, g = make_world()
        gov.settings(g)['vote_threshold'] = 0.5
        w['period'] = 10
        pv.season_end(w, None, None, None)
        gov.settings(g)['vote_threshold'] = 0.7
        w['period'] = 20
        pv.season_end(w, None, None, None)
        history = w['procedure_versions'][
            'default_threshold_history']['a']
        self.assertEqual(history, [
            {'from_period': 11, 'vote_threshold': 0.5},
            {'from_period': 21, 'vote_threshold': 0.7}])
        # The past motion keeps its original answer...
        self.assertEqual(
            pv.effective_procedure(w, g, 15)['vote_threshold'], 0.5)
        self.assertTrue(pv.judge(w, g, 15, 0.6))
        # ...while a motion from after the change is judged at 0.7.
        self.assertEqual(
            pv.effective_procedure(w, g, 25)['vote_threshold'], 0.7)
        self.assertFalse(pv.judge(w, g, 25, 0.6))
        self.assertTrue(pv.judge(w, g, 25, 0.8))

    def test_repeated_season_end_without_change_records_once(self):
        w, g = make_world()
        gov.settings(g)['vote_threshold'] = 0.5
        w['period'] = 10
        pv.season_end(w, None, None, None)
        w['period'] = 11
        pv.season_end(w, None, None, None)
        self.assertEqual(len(w['procedure_versions'][
            'default_threshold_history']['a']), 1)

    def test_passed_threshold_motion_reconstructs_its_periods(self):
        # No snapshots: the passed motion's own record (value and
        # resolution period) still pins the periods it governs,
        # even if the current cfg value has since moved again.
        w, g = make_world()
        gov.settings(g)['vote_threshold'] = 0.5
        g['motions'] = [dict(field='vote_threshold', value=0.7,
                             actor='01', origin='ordinary',
                             period=11, status='passed',
                             resolved=12)]
        self.assertEqual(
            pv.effective_procedure(w, g, 20)['vote_threshold'], 0.7)
        self.assertFalse(pv.judge(w, g, 20, 0.6))
        self.assertTrue(pv.judge(w, g, 20, 0.8))

    def test_period_before_first_change_reads_previous_value(self):
        # No snapshots and the only recorded change is after the
        # period being re-judged: the threshold then was the value
        # that change replaced, not the current cfg value.
        w, g = make_world()
        gov.settings(g)['vote_threshold'] = 0.7
        g['motions'] = [dict(field='vote_threshold', value=0.7,
                             previous_value=0.5,
                             actor='01', origin='ordinary',
                             period=11, status='passed',
                             resolved=12)]
        self.assertEqual(
            pv.effective_procedure(w, g, 5)['vote_threshold'], 0.5)
        self.assertTrue(pv.judge(w, g, 5, 0.6))
        self.assertFalse(pv.judge(w, g, 20, 0.6))


class StubRng:
    def __init__(self, value):
        self.value = value

    def random(self):
        return self.value


class VoteApi:
    """Deterministic vote draws: members in yes_members draw 0.1,
    everyone else 0.9, against every score used here (dues cut
    0.395+, stance adoption 0.55), so the yes share is set by
    membership alone."""

    def __init__(self, yes_members):
        self.yes_members = set(yes_members)

    def live(self, actor):
        return True

    def amount(self, w, k):
        return 10 ** 9

    def rng(self, w, key):
        parts = key.split(':')
        return StubRng(0.1 if parts[3] in self.yes_members else 0.9)

    def log(self, *args, **kwargs):
        pass


def make_vote_world(versions_on=True, boundary_on=False):
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    stances.configure(w, True)
    if versions_on:
        pv.configure(w, True)
    if boundary_on:
        gb.configure(w, True)
    e.begin(w)
    inst.found(w, '01', 'a', dict(op='organize', kind='mutual_aid',
                                  dues_cents=10), e.log)
    g = w['institutions']['a']
    g['members'] = ['01', '02', '03', '04']
    g['history'] = [dict(period=1, contributors=4, transfers=0,
                         distributed=0, balance=0)]
    return w, g


def adopt_v1(w, g, threshold=0.9):
    # A procedure version adopted at period 10; in force for
    # executions in periods > 10.
    w['period'] = 9
    stances.apply_stance(w, g, {
        'action': 'adopt', 'type': 'procedure',
        'content': {'vote_threshold': threshold}}, 0.5)


def dues_motion(period):
    return dict(field='dues', value=5, actor='02', origin='ordinary',
                period=period, status='pending')


def procedure_motion(period, threshold):
    return dict(field='stance', actor='02', origin='ordinary',
                period=period, status='pending',
                value={'action': 'adopt', 'type': 'procedure',
                       'content': {'vote_threshold': threshold}})


class GovernanceConnection(unittest.TestCase):
    """N12 connection (external audit round 2, finding 2):
    governance.vote judges through procedure_versions.judge when
    a version is in force. Category-A lever check (plan section
    3.6): changing the version's threshold changes real vote
    outcomes; without a version in force the conventional cfg
    judgment is kept exactly."""

    def test_version_threshold_governs_vote(self):
        api = VoteApi({'01', '02', '03'})  # 3/4 support
        w, g = make_vote_world()
        adopt_v1(w, g, 0.9)
        w['period'] = 11
        g['motions'] = [dues_motion(11)]
        gov.vote(w, api, 'a', g)
        # 0.75 clears the cfg threshold (0.5) but not v1's 0.9.
        self.assertEqual(g['motions'][0]['status'], 'rejected')

    def test_threshold_change_stamps_previous_value(self):
        # Finding 15, governance side: a passed vote_threshold
        # motion records the value it replaced, so periods before
        # the first threshold snapshot can still be re-judged.
        api = VoteApi({'01', '02', '03', '04'})
        w, g = make_vote_world()
        w['period'] = 11
        g['motions'] = [dict(field='vote_threshold', value=0.7,
                             actor='02', origin='ordinary',
                             period=11, status='pending')]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'passed')
        self.assertEqual(g['motions'][0]['previous_value'], 0.5)
        self.assertEqual(gov.settings(g)['vote_threshold'], 0.7)
        self.assertEqual(
            pv.effective_procedure(w, g, 5)['vote_threshold'], 0.5)
        self.assertTrue(pv.judge(w, g, 5, 0.6))
        self.assertFalse(pv.judge(w, g, 13, 0.6))

    def test_threshold_changes_at_boundary_stamp_in_order(self):
        api = VoteApi({'01', '02', '03', '04'})
        w, g = make_vote_world(boundary_on=True)
        w['period'] = 11
        g['motions'] = [
            dict(field='vote_threshold', value=0.7, actor='02',
                 origin='ordinary', period=11, status='pending'),
            dict(field='vote_threshold', value=0.8, actor='02',
                 origin='ordinary', period=11, status='pending')]
        gov.vote(w, api, 'a', g)
        self.assertEqual(
            [m['previous_value'] for m in g['motions']], [0.5, 0.7])
        self.assertEqual(gov.settings(g)['vote_threshold'], 0.8)

    def test_same_motion_passes_without_a_version(self):
        api = VoteApi({'01', '02', '03'})
        w, g = make_vote_world()
        w['period'] = 11
        g['motions'] = [dues_motion(11)]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'passed')

    def test_amendment_judged_under_old_procedure(self):
        api = VoteApi({'01', '02', '03'})  # 0.75 < 0.9: cannot amend
        w, g = make_vote_world()
        adopt_v1(w, g, 0.9)
        w['period'] = 11
        g['motions'] = [procedure_motion(11, 0.3)]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'rejected')
        self.assertEqual(len(pv.versions(w, g)), 1)

    def test_amendment_adopted_stamps_old_threshold_and_then_governs(self):
        api = VoteApi({'01', '02', '03', '04'})  # unanimous
        w, g = make_vote_world()
        adopt_v1(w, g, 0.9)
        w['period'] = 11
        g['motions'] = [procedure_motion(11, 0.3)]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'passed')
        rows = pv.versions(w, g)
        self.assertEqual(len(rows), 2)
        # Judged (and stamped) under the old procedure's 0.9.
        self.assertEqual(rows[1]['stamped_threshold'], 0.9)
        # From the next boundary v2 (0.3) is the effective one.
        self.assertEqual(
            pv.effective_procedure(w, g, 13)['vote_threshold'], 0.3)

    def test_amendment_at_boundary_stamps_old_threshold(self):
        api = VoteApi({'01', '02', '03', '04'})
        w, g = make_vote_world(boundary_on=True)
        adopt_v1(w, g, 0.9)
        w['period'] = 11
        g['motions'] = [procedure_motion(11, 0.3)]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'passed')
        rows = pv.versions(w, g)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]['stamped_threshold'], 0.9)

    def test_no_version_falls_back_to_cfg_not_default(self):
        # The institution's own cfg is at 0.8; with no procedure
        # version in force a 0.75 share is rejected by cfg -- the
        # module default (0.5) must not take over.
        api = VoteApi({'01', '02', '03'})
        w, g = make_vote_world()
        gov.settings(g)['vote_threshold'] = 0.8
        w['period'] = 11
        g['motions'] = [dues_motion(11)]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'rejected')

    def test_exact_half_share_keeps_conventional_strict_comparison(self):
        api = VoteApi({'01', '02'})  # share exactly 0.5, cfg 0.5
        w, g = make_vote_world()
        w['period'] = 11
        g['motions'] = [dues_motion(11)]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'rejected')

    def test_exact_half_share_under_equal_threshold_version_is_rejected(self):
        # External review 2026-12-20, finding 3: judge() used >=, so
        # adopting a version whose threshold equals the cfg default
        # (0.5) silently flipped tie outcomes. The comparison is now
        # strict on both paths: share == threshold fails.
        api = VoteApi({'01', '02'})  # share exactly 0.5
        w, g = make_vote_world()
        adopt_v1(w, g, 0.5)
        w['period'] = 11
        g['motions'] = [dues_motion(11)]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'rejected')

    def test_vote_threshold_motion_invalid_while_version_in_force(self):
        # External review 2026-12-20, finding 5: while a version
        # governs, judgments never read cfg, so a vote_threshold
        # motion could only rewrite the record. It is invalidated
        # instead; the threshold changes by adopting a new version.
        api = VoteApi({'01', '02', '03', '04'})
        w, g = make_vote_world()
        adopt_v1(w, g, 0.9)
        w['period'] = 11
        g['motions'] = [dict(field='vote_threshold', value=0.6,
                             actor='02', origin='ordinary', period=11,
                             status='pending')]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'invalidated')
        self.assertEqual(gov.settings(g)['vote_threshold'], 0.5)

    def test_vote_threshold_motion_applies_without_a_version(self):
        api = VoteApi({'01', '02', '03', '04'})
        w, g = make_vote_world()
        w['period'] = 11
        g['motions'] = [dict(field='vote_threshold', value=0.6,
                             actor='02', origin='ordinary', period=11,
                             status='pending')]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'passed')
        self.assertEqual(gov.settings(g)['vote_threshold'], 0.6)

    def test_versions_module_off_keeps_cfg_judgment(self):
        api = VoteApi({'01', '02', '03'})
        w, g = make_vote_world(versions_on=False)
        adopt_v1(w, g, 0.9)
        w['period'] = 11
        g['motions'] = [dues_motion(11)]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'passed')


    def test_repeal_restores_cfg_judgment(self):
        # U-23 through the vote path: a passed repeal motion ends
        # the version's rule, so a later motion is judged by cfg
        # again instead of the repealed version's threshold.
        # The repeal itself is judged under the old procedure:
        # v1's 0.9 needs a unanimous vote here.
        api = VoteApi({'01', '02', '03', '04'})
        w, g = make_vote_world()
        adopt_v1(w, g, 0.9)              # v1 record at period 10
        w['period'] = 11
        g['motions'] = [dict(
            field='stance', actor='02', origin='ordinary', period=11,
            status='pending',
            value={'action': 'repeal', 'type': 'procedure'})]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'passed')
        api = VoteApi({'01', '02', '03'})  # 0.75 share from here
        # The repeal record is stamped at period 12 and takes
        # effect from the next boundary: a period-13 motion falls
        # back to cfg (0.5), which 0.75 clears; under v1's 0.9 it
        # would have been rejected.
        w['period'] = 13
        g['motions'] = [dues_motion(13)]
        gov.vote(w, api, 'a', g)
        self.assertEqual(g['motions'][0]['status'], 'passed')


def make_merge_world(version_threshold=None):
    """Two overlapping institutions, as in the governance evidence
    merge test (same seed and membership, so the seeded merge vote
    draws are the same: 2/3 in favour in a, 3/4 in b). Optionally a
    procedure version with the given threshold is adopted by both
    institutions at record period 0, in force from period 1."""
    w = e.init(42, 44)
    w['social_dynamics_version'] = 1
    se.configure(w)
    stances.configure(w, True)
    pv.configure(w, True)
    e.begin(w)
    groups = {}
    for name, members in (('a', ['01', '02', '03']),
                          ('b', ['01', '02', '03', '04'])):
        inst.found(w, '01', name, dict(op='organize', kind='mutual_aid',
                                       dues_cents=10), e.log)
        g = w['institutions'][name]
        g['members'] = members
        groups[name] = g
    groups['b']['alternative_of'] = 'a'
    if version_threshold is not None:
        w['period'] = -1
        for g in groups.values():
            stances.apply_stance(w, g, {
                'action': 'adopt', 'type': 'procedure',
                'content': {'vote_threshold': version_threshold}}, 0.5)
        w['period'] = 0
    return w, groups['a'], groups['b']


class MergeProcedure(unittest.TestCase):
    """U-24: the merge vote is judged under each institution's
    in-force procedure, not by reading cfg directly, and the
    applied threshold is what the merge evidence records."""

    def test_merge_blocked_by_version_threshold(self):
        # Seeded support is 2/3 and 3/4: enough for cfg (0.5) but
        # not for the governing version's 0.9, so no merge happens.
        w, a, b = make_merge_world(version_threshold=0.9)
        gov.evolve(w, e)
        self.assertEqual(b.get('status', 'active'), 'active')
        self.assertNotIn('close_evidence', b)
        self.assertEqual(len(a['members']), 3)

    def test_merge_evidence_records_version_threshold(self):
        w, a, b = make_merge_world(version_threshold=0.6)
        gov.evolve(w, e)
        self.assertEqual(b['status'], 'merged')
        evidence = b['close_evidence']
        self.assertEqual([v['threshold'] for v in evidence['votes']],
                         [0.6, 0.6])
        # Evidence is recorded on b (self), so b's vote comes first.
        self.assertEqual([v['yes'] for v in evidence['votes']], [3, 2])
        self.assertTrue(gov.judge_merge(evidence))

    def test_merge_not_policy_equal_when_only_one_has_version(self):
        # Finding 95: cfg matches on both sides, but b alone has an
        # in-force procedure version (threshold 0.6), so the pair
        # is not policy-identical and must not merge as duplicates,
        # even though both seeded votes would pass (2/3 and 3/4).
        w, a, b = make_merge_world()
        w['period'] = -1
        stances.apply_stance(w, b, {
            'action': 'adopt', 'type': 'procedure',
            'content': {'vote_threshold': 0.6}}, 0.5)
        w['period'] = 0
        gov.evolve(w, e)
        self.assertEqual(b.get('status', 'active'), 'active')
        self.assertNotIn('close_evidence', b)
        self.assertEqual(len(a['members']), 3)

    def test_merge_without_version_keeps_cfg_threshold(self):
        w, a, b = make_merge_world()
        gov.evolve(w, e)
        self.assertEqual(b['status'], 'merged')
        self.assertEqual(
            [v['threshold'] for v in b['close_evidence']['votes']],
            [0.5, 0.5])


class FlagOff(unittest.TestCase):
    def test_inert(self):
        w = e.init(42, 44)
        import random
        out = pv.season_end(w, lambda w_, k: random.Random(0), None, None)
        self.assertEqual(out, {})
        self.assertNotIn('procedure_versions', w)


if __name__ == '__main__':
    unittest.main()
