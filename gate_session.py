"""Opt-in single-writer gate session. Every mutation still commits normally.

The process owns one branch; other writers must not operate on it. EOF or an
error ends the session. A new session always verifies the durable checkpoint.
"""
import json
import sys
import run
import play
import engine
import event_journal
import batch_creation
import development_cycle as cycle
import evolution
import gate_log


class Session:
    def __init__(self, root):
        self.root = root
        self.w = self.p = None
        self.marker = self._marker()
        self.failed = False
        self.verified = {}

    def _marker(self):
        return (self.root / 'LATEST').read_text()

    def execute(self, message):
        if self.failed:
            raise ValueError('failed session must be reopened')
        try:
            if self._marker() != self.marker:
                raise ValueError('checkpoint changed outside session; reopen')
            if not isinstance(message, dict) or set(message) - {'command', 'data'}:
                raise ValueError('expected command and optional data')
            command = message.get('command')
            if command not in ('resume', 'batch-propose', 'batch-answer', 'review', 'status'):
                raise ValueError('unsupported session command')
            # Reload at every season-advance boundary. Keep the live world only
            # between gate operations; historical aliases cannot leak across years.
            if command == 'resume' or self.w is None:
                self.w = self.p = None
                self.verified.clear()
                self.w, self.p = run.load(self.root)
            else:
                # Rule bytes remain checked even when reusing a loaded world.
                evolution.verify(self.w)
            w, p = self.w, self.p
            data = message.get('data')
            if command == 'resume':
                plan = json.loads((self.root / 'plan.json').read_text())
                self.p = run.advance(self.root, w, p, plan)
                result = {'period': w['period'], 'gate': run.gate(w)}
            elif command == 'batch-propose':
                self.verified.clear()
                result = batch_creation.propose(self.root, w, p, data, verified=self.verified)
            elif command == 'batch-answer':
                result = batch_creation.apply(self.root, w, p, data, verified=self.verified)
                self.verified.clear()
            elif command == 'review':
                with event_journal.Capture(self.root, w, engine) as journal:
                    cycle.review(w, data)
                    play.commit(self.root, w, p, journal)
                # Q3: record the applied gate decision for replay.
                gate_log.require(self.root, 'review', w['period'],
                                 {'period': data.get('period')}, data)
                result = {'period': w['period'], 'gate': run.gate(w)}
            else:
                run.status(self.root, w, full=True)
                result = {'period': w['period'], 'gate': run.gate(w)}
            self.marker = self._marker()
            return result
        except BaseException:
            self.failed = True
            self.verified.clear()
            self.w = self.p = None
            raise


def serve(root, source=sys.stdin):
    session = Session(root)
    for line in source:
        result = session.execute(json.loads(line))
        run.emit({'event': 'session_result', 'result': result})
