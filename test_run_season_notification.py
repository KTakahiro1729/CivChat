"""Season notification ordering tests (review item 7).

run.advance() must not emit a 'season' notification for a season
that has not been persisted yet: the notification goes out only
after play.commit() for the batch containing that season succeeds.
If the history processing after play.advance() or the commit itself
fails, no season notification for the unpersisted season may have
been emitted.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import development_cycle as cycle
import engine
import event_journal
import evolution
import history_base
import history_loss
import play
import run
import sf_mode


def initial(root):
    root.mkdir()
    (root / 'evolution_rules').mkdir()
    evolution.ROOT = root / 'evolution_rules'
    w = engine.init(42, 44, 'full')
    w.update(request=None, choices=[], reports=[], responses=[],
             runner='CivChatLive1', social_dynamics_version=1,
             reform_version=1, metrics={})
    cycle.configure(w, 'off', require_review=False)
    sf_mode.configure(w, False)
    p = play.advance(w, None, origin_root=root)
    with event_journal.Capture(root, w, engine) as journal:
        play.commit(root, w, p, journal)
    return w, p


def plan_for(w, seasons=1):
    start = w['period']
    return dict(start=start, target=start + seasons,
                segments=[dict(end=start + seasons, phase='keep')])


class SeasonNotificationOrdering(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, evolution, 'ROOT', evolution.ROOT)

    def test_season_emitted_only_after_its_checkpoint_exists(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'source'
            w, p = initial(root)
            seen = []
            real_emit = run.emit

            def checking_emit(data):
                if data.get('event') == 'season':
                    saved, _ = run.load(root)
                    seen.append((data['period'], saved['period']))
                return real_emit(data)

            with patch.object(run, 'emit', side_effect=checking_emit):
                run.advance(root, w, p, plan_for(w, 2))
            self.assertEqual([period for period, _ in seen],
                             [w['period'] - 1, w['period']])
            for period, saved_period in seen:
                self.assertGreaterEqual(saved_period, period)

    def test_commit_failure_emits_no_season(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'source'
            w, p = initial(root)
            emitted = []
            with patch.object(run, 'emit', side_effect=emitted.append):
                with patch.object(play, 'commit',
                                  side_effect=OSError('simulated failure')):
                    with self.assertRaises(OSError):
                        run.advance(root, w, p, plan_for(w, 1))
            self.assertEqual(
                [x for x in emitted if x.get('event') == 'season'], [])

    def test_history_processing_failure_emits_no_season(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / 'source'
            w, p = initial(root)
            history_base.configure(w, True)
            emitted = []
            with patch.object(run, 'emit', side_effect=emitted.append):
                with patch.object(history_loss, 'apply',
                                  side_effect=RuntimeError('simulated failure')):
                    with self.assertRaises(RuntimeError):
                        run.advance(root, w, p, plan_for(w, 1))
            self.assertEqual(
                [x for x in emitted if x.get('event') == 'season'], [])


if __name__ == '__main__':
    unittest.main()
