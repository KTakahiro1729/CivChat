"""Gate decision log (Q3): the record half of the gate replay mode.

Gate decisions -- the upper model / human answers at creation,
implementation and annual-review gates -- are non-deterministic inputs:
they cannot be recomputed. This module appends every applied gate
decision, in application order, to a sidecar file in the run directory
(gate_decisions.jsonl, one JSON object per line), so that a later run
can replay the same decision sequence (gate_replay) and hash / ablation
comparisons under gated conditions become possible (design 6.4-4, Q3).

The log lives outside the world state: writing it changes no checkpoint,
consumes no RNG and emits no events. Appends happen only after a gate
decision has been successfully applied and committed; failures keep
their existing residual sidecar instead. append() itself returns False
on failure and never masks the gate operation, but every call site that
applies a decision uses require(): a decision whose record failed is
surfaced as an error, because the committed world can no longer be
replayed from its log. The 'plan' entry is no exception (E-06):
record_plan raises too, and its caller records the plan before
advancing, so a failed record stops the run before any season is
committed under a plan the log does not hold. Every write is fsynced
(and the directory too when the log file is first created), so a
record reported as written survives a crash, not only a clean exit.
A replay that finds its log short or out of context fails loudly at
that gate.

Entry: {seq, period, gate, context, payload}
  gate     'plan' | 'batch_propose' | 'batch_answer' | 'answer'
           | 'implement' | 'review'
  context  the identifiers a replay must match before applying the
           payload (pending request ids, current request, batch, ...)
  payload  the decision exactly as given (candidates / answers / answer
           / rule file bytes / review row / run plan)
"""

import fcntl
import hashlib
import json
import os
from pathlib import Path

NAME = 'gate_decisions.jsonl'
GATES = ('plan', 'batch_propose', 'batch_answer', 'answer', 'implement',
         'review')


def path(root):
    return Path(root) / NAME


def _sync_dir(directory):
    if hasattr(os, 'O_DIRECTORY'):
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _canonical(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'))


def digest(obj):
    return hashlib.sha256(_canonical(obj).encode('utf-8')).hexdigest()


def load(root):
    file = path(root)
    if not file.exists():
        return []
    entries = []
    for line in file.read_text(encoding='utf-8').splitlines():
        if line.strip():
            entries.append(json.loads(line))
    # Sequence continuity is verified here, on the full read
    # (review 44): append() deliberately reads only the tail for
    # large logs, so a gap left by external damage is caught at
    # load / replay time, before any entry is consumed.
    for expected, entry in enumerate(entries):
        if entry.get('seq') != expected:
            raise ValueError(
                f'gate log sequence is not contiguous: entry '
                f'{expected} has seq {entry.get("seq")!r}')
    return entries


_TAIL_BLOCK = 65536


def _parse_entry(line):
    entry = json.loads(line)
    if not isinstance(entry, dict):
        raise ValueError('gate log line is not an entry object')
    return entry


def _tail_state(file):
    """Recover the tail state of the log by reading only its last lines.

    Returns (entry, keep, terminated):
      entry      the last complete entry, or None when the log has none
      keep       byte offset just past that entry's line, including its
                 newline when present; bytes beyond it are a partially
                 written tail (a write torn before its newline landed)
                 and are not an entry
      terminated whether that entry's line ends with a newline

    Entries carry their own position in 'seq' (verified against real
    logs: seq is 0-based and contiguous, and the file ends with a
    newline), so the entry count is entry['seq'] + 1 and appends never
    need to read or parse the earlier entries. Raises ValueError when
    the last two lines are both unreadable, which a torn write cannot
    produce (it leaves at most one partial line, at the very end).
    """
    if not file.exists():
        return None, 0, True
    size = file.stat().st_size
    if size == 0:
        return None, 0, True
    buf = b''
    pos = size
    with file.open('rb') as f:
        while pos > 0 and buf.count(b'\n') < 2:
            step = min(_TAIL_BLOCK, pos)
            pos -= step
            f.seek(pos)
            buf = f.read(step) + buf
    lines = buf.split(b'\n')
    starts = []
    offset = pos
    for line in lines:
        starts.append(offset)
        offset += len(line) + 1
    if lines and lines[-1] == b'':
        lines.pop()  # artifact of the trailing newline, not a line
        starts.pop()
    last = None
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip():
            last = i
            break
    if last is None:
        return None, 0, True
    try:
        entry = _parse_entry(lines[last])
    except ValueError:
        # A partially written last line (a write torn before its
        # newline landed) is not an entry: the entry before it is
        # the tail. A corrupt line that IS newline-terminated is a
        # completed record that happens to be unreadable, not a
        # torn write: it must not be silently dropped, so this is
        # an error the caller surfaces (review 43).
        if starts[last] + len(lines[last]) < size:
            raise ValueError(
                'gate log last line is corrupt but newline-terminated; '
                'refusing to treat a completed record as a torn write')
        if last == 0:
            return None, 0, True
        entry = _parse_entry(lines[last - 1])
        return entry, starts[last], True
    end = starts[last] + len(lines[last])
    if end < size:
        # A newline follows this line (anything past it is blank), so
        # the line is terminated and its newline is kept.
        return entry, end + 1, True
    # The line runs to the end of the file with no newline after it.
    return entry, size, False


def append(root, gate, period, context, payload):
    """Append one applied decision. Returns True when recorded."""
    if gate not in GATES:
        raise ValueError(f'unknown gate kind: {gate!r}')
    try:
        file = path(root)
        created = not file.exists()
        # The whole read-tail / verify / write sequence runs under
        # an exclusive file lock (review 45): two processes that
        # append concurrently can no longer base their write on the
        # same tail position and seq and overwrite each other.
        with file.open('a+b') as lock_file:
            fcntl.flock(lock_file, fcntl.LOCK_EX)
            try:
                last, keep, terminated = _tail_state(file)
                size = file.stat().st_size if file.exists() else 0
                if gate == 'plan' and last is not None \
                        and last['gate'] == 'plan' \
                        and last['payload'] == payload:
                    # Same plan re-entered (resume); already recorded.
                    # A torn tail is still repaired on this path
                    # (review 42): the early return must not skip
                    # the truncation the write path would have done.
                    if keep < size:
                        with file.open('r+b') as f:
                            f.truncate(keep)
                            f.flush()
                            os.fsync(f.fileno())
                    return True
                seq = last['seq'] + 1 if last is not None else 0
                entry = {'seq': seq, 'period': period, 'gate': gate,
                         'context': context, 'payload': payload}
                line = (_canonical(entry) + '\n').encode('utf-8')
                if size == 0:
                    with file.open('wb') as f:
                        f.write(line)
                        f.flush()
                        os.fsync(f.fileno())
                    if created:
                        _sync_dir(file.parent)
                    return True
                with file.open('r+b') as f:
                    if keep < size:
                        f.truncate(keep)  # drop a partially written tail
                    f.seek(keep)
                    if last is not None and not terminated:
                        f.write(b'\n')  # finish the last entry's line first
                    f.write(line)
                    f.flush()
                    os.fsync(f.fileno())
                return True
            finally:
                fcntl.flock(lock_file, fcntl.LOCK_UN)
    except (OSError, TypeError, ValueError, KeyError):
        return False


def require(root, gate, period, context, payload):
    """Append one applied decision, raising if it could not be recorded.

    For applied decisions the gate operation itself has already been
    committed when this is called, so the raise cannot roll it back;
    its purpose is to make a missing replay record impossible to miss
    (review包1 #23). Callers must treat the run as non-replayable from
    this decision onward. record_plan calls this before advancing, so
    there the raise stops the run before anything is committed.
    """
    if not append(root, gate, period, context, payload):
        raise RuntimeError(
            f'gate decision could not be recorded in {NAME} '
            f'(gate={gate!r}, period={period}); '
            f'the run is not replayable past this decision')
    return True


def record_plan(root, plan):
    # Raising, like require() (E-06): the caller records the plan
    # before advancing, so surfacing the failure here stops the run
    # before any season is committed under an unrecorded plan.
    # plan.json holding the same plan is not a substitute: replay
    # reads the plan sequence from this log.
    return require(root, 'plan', plan.get('start'), {}, plan)


def decisions(root):
    """The decision entries (plan entries excluded), in order."""
    return [entry for entry in load(root) if entry['gate'] != 'plan']


def target_period(root):
    plans = [entry['payload'] for entry in load(root)
             if entry['gate'] == 'plan']
    return plans[-1]['target'] if plans else None


class Cursor:
    """Sequential consumer for replay, with context verification."""

    def __init__(self, entries):
        self.entries = list(entries)
        self.index = 0

    def peek(self):
        if self.index < len(self.entries):
            return self.entries[self.index]
        return None

    def take(self, gate, period, context):
        entry = self.peek()
        if entry is None:
            raise ValueError(
                f'gate log exhausted at {gate} gate (period {period})')
        if entry['gate'] != gate:
            raise ValueError(
                f"gate log mismatch: next entry is {entry['gate']} "
                f"(seq {entry['seq']}) but the run stopped at {gate}")
        if entry['period'] != period:
            raise ValueError(
                f"gate log mismatch: entry seq {entry['seq']} is for "
                f"period {entry['period']}, run is at period {period}")
        for key, expected in context.items():
            if entry['context'].get(key) != expected:
                raise ValueError(
                    f"gate log context mismatch at seq {entry['seq']}: "
                    f'{key} is {entry["context"].get(key)!r}, '
                    f'run presents {expected!r}')
        self.index += 1
        return entry

    def exhausted(self):
        return self.index >= len(self.entries)
